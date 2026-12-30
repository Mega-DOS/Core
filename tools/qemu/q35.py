"""tools/qemu/q35.py  |  Run the temporary developer disk on one headless Q35.

Validate the selected port and PE machine before starting the emulator.
Both interactive use and the guest tests share COM1. Keep QEMU control
and optional keyboard events on a private socket. See docs/tools/README.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

import argparse
import array
from contextlib import ExitStack, contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import select
import socket
import subprocess
import sys
import tempfile
import threading
import time

from monitor.tools.artifacts import file_command
from tools.build.disk import disk_image
from tools.qemu.engine import MACHINES, describe, flash, resolve
from tools.build.ports import BUILD, check_efi, selected
from tools.console.screen import capture, save_screen

BANNER = b"\r\nMEGA-DOS MACHINE MONITOR "
READY = b"READY LOAD\r\n"
RUNNING = b"Running\r\n"
NAK, ENQ, ACK_PROMPT = b"\x15", b"\x05", b"\x06*"
COM1, COM1_BASE = "com1", 0x3f8
STANDARD_VGA = ("-device", "VGA,bus=pcie.0,addr=0x2,vgamem_mb=16")


class Console:
    com1_log = None

    def __init__(self, proc, control, started, *, serial_present=True, com1_log=None, qmp_log=None):
        self.proc, self.control = proc, control
        self.started = started
        self.cancel = threading.Event()
        self.reader = proc.stdout
        self.com1_log = com1_log
        self.qmp_log = qmp_log
        self.link = None
        self.buffer = bytearray()
        self.received = self.finished = False
        if "QMP" not in self._qmp_reply():
            raise RuntimeError("Missing QMP greeting")
        self.execute("qmp_capabilities")
        # The launch command binds the COM1 chardev to the sole ISA UART.
        # Confirm its byte ports before the adapter touches any register.
        serial = self.io_regions().get("serial")
        if not serial_present:
            if serial:
                raise RuntimeError(f"Unexpected serial device in the no-COM1 fixture: {serial!r}")
            self.uart_base = None
            return
        if serial != [(COM1_BASE, COM1_BASE + 7)]:
            raise RuntimeError(f"Expected designated COM1 I/O range 3F8–3FF, got {serial!r}")
        self.uart_base = serial[0][0]

    def _qmp_reply(self):
        reply = json.loads(self.control.readline())
        if self.qmp_log is not None:
            self.qmp_log.write(json.dumps({"received": reply}).encode() + b"\n")
        return reply

    # The QEMU Machine Protocol (QMP) may send unsolicited events between
    # a request and its response. Keep one outstanding request at a time.
    def execute(self, command, *, _fd=None, **args):
        packet = {"execute": command, "arguments": args}
        request = json.dumps(packet).encode() + b"\n"
        if self.qmp_log is not None:
            self.qmp_log.write(json.dumps({"sent": packet}).encode() + b"\n")
        if _fd is None:
            if self.control.write(request) != len(request):
                raise RuntimeError("Short QMP request")
        else:
            # SCM_RIGHTS passes an open socket alongside the QMP request.
            # A file descriptor number alone is meaningful only to its
            # owner. Close our duplicate of the control socket afterward.
            with socket.fromfd(self.control.fileno(), socket.AF_UNIX, socket.SOCK_STREAM) as qmp:
                qmp.settimeout(5)
                rights = [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", [_fd]))]
                if qmp.sendmsg([request], rights) != len(request):
                    raise RuntimeError("Short QMP descriptor handoff")
        while True:
            reply = self._qmp_reply()
            if "event" in reply:
                continue
            if "error" in reply:
                raise RuntimeError(reply["error"])
            return reply["return"]

    def hmp(self, command):
        return self.execute("human-monitor-command", **{"command-line": command})

    def io_regions(self):
        report = self.hmp("info mtree")
        blocks = re.findall(r"^address-space: I/O\r?\n(.*?)(?=^(?:address-space|memory-region):|\Z)",
                            report, re.M | re.S)
        if len(blocks) != 1:
            raise RuntimeError("Expected one QEMU I/O address space")
        rows = blocks[0].splitlines()
        # QEMU 11 labels the root a container. Only this exact root may
        # use either spelling. The port mappings must still be I/O leaves.
        if not rows or not re.fullmatch(r"  0{1,16}-0{0,12}ffff \(prio 0, (?:i/o|container)\): io", rows[0]):
            raise RuntimeError("Invalid QEMU I/O address space")
        regions = {"io": [(0, 0xffff)]}
        for line in rows[1:]:
            match = re.fullmatch(r" +([0-9a-f]+)-([0-9a-f]+) \(prio (-?\d+), ([^)]+)\): (.+)", line)
            if not match:
                if line.endswith((": io", ": serial")):
                    raise RuntimeError("Malformed QEMU I/O mapping")
                continue
            start, end = int(match[1], 16), int(match[2], 16)
            priority, kind, name = match.groups()[2:]
            if name == "io":
                raise RuntimeError("Duplicate QEMU I/O root")
            if name == "serial" and (kind != "i/o" or priority != "0"):
                raise RuntimeError("Invalid UART mapping")
            if kind == "i/o":
                if name != "serial" and start <= COM1_BASE + 7 and end >= COM1_BASE:
                    raise RuntimeError(f"Ambiguous COM1 mapping with {name}")
                regions.setdefault(name, []).append((start, end))
        return regions

    def _uart_port(self, offset):
        if not 0 <= offset < 8:
            raise ValueError("UART register lies outside COM1")
        return self.uart_base + offset

    def uart_in(self, offset):
        address = self._uart_port(offset)
        reply = self.hmp(f"i /b {address:#x}")
        match = re.search(r"= 0x([0-9a-f]{2})$", reply.strip())
        if not match:
            raise RuntimeError(f"Invalid COM1 read at {address:#x}: {reply!r}")
        return int(match[1], 16)

    def uart_out(self, offset, value):
        self.hmp(f"o /b {self._uart_port(offset):#x} {value:#04x}")

    def write(self, data):
        if self.link:
            self.link.sendall(data)
        else:
            while data:
                sent = self.proc.stdin.write(data)
                if not sent:
                    raise RuntimeError("Closed COM1 input")
                data = data[sent:]

    def read(self):
        self.received = True
        chunk = os.read(self.reader.fileno(), 4096)
        self._capture_com1(chunk)
        return chunk

    def _capture_com1(self, data):
        if self.com1_log is not None:
            self.com1_log.write(data)

    def finish(self, timeout, *, fresh=False):
        """Collect pending COM1 output and wait for this guest to exit."""
        if (self.finished or self.link or
                (fresh and (self.received or self.buffer))):
            raise RuntimeError("Expected a single terminal read on the original COM1 stream")
        self.finished = True
        try:
            output, _ = self.proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired as error:
            self._capture_com1(error.output or b"")
            pending = bytes(self.buffer) + (error.output or b"")
            print(f"COM1 before timeout {pending!r}", flush=True)
            raise RuntimeError(f"Timed out waiting for QEMU exit, COM1 tail {pending[-512:]!r}") from error
        self._capture_com1(output)
        return self.proc.returncode, bytes(self.buffer) + output

    def _read_more(self, deadline):
        left = deadline - time.monotonic()
        if left <= 0 or not select.select([self.reader], [], [], left)[0]:
            raise RuntimeError(f"Timed out reading COM1, got {self.buffer[-512:]!r}")
        chunk = self.read()
        if not chunk or len(self.buffer) > 65536:
            raise RuntimeError(f"Closed or excessive serial output: {self.buffer[-512:]!r}")
        self.buffer.extend(chunk)

    def take(self, count):
        # Binary data includes every text delimiter. Read by count and
        # leave any following trailer in the same buffer as until().
        deadline = time.monotonic() + 5
        while len(self.buffer) < count:
            self._read_more(deadline)
        data = bytes(self.buffer[:count])
        del self.buffer[:count]
        return data

    def expect(self, reply):
        # No scanning for ACK inside possibly stale output. Even one
        # unexpected byte invalidates the exchange. Stop on uncertainty.
        deadline = time.monotonic() + 3
        while len(self.buffer) < len(reply) and reply.startswith(self.buffer):
            self._read_more(deadline)
        if self.buffer != reply:
            raise RuntimeError(f"Expected {reply!r}, got {self.buffer[:80]!r}")
        self.buffer.clear()

    def _wait_uart(self, value):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            if self.uart_in(7) == ord(value):
                return
            time.sleep(0.005)
        raise RuntimeError(f"Guest did not reach COM1 recovery state {value}")

    def _replace_link(self):
        # QEMU can still have bytes queued beyond the guest FIFO. Attach
        # a brand-new socket pair in place of BOTH directions of COM1.
        # Only the private QMP connection survives this change.
        link, peer = socket.socketpair()
        try:
            with peer:
                self.execute("getfd", fdname="fresh", _fd=peer.fileno())
                address = {"type": "fd", "data": {"str": "fresh"}}
                self.execute("chardev-change", id=COM1, backend={
                    "type": "socket", "data": {"addr": address, "server": False}})
        except BaseException:
            link.close()
            raise
        if self.link:
            self.link.close()
        else:
            self.proc.stdin.close()
            self.proc.stdout.close()
        self.buffer.clear()
        self.reader = self.link = link
        link.settimeout(5)

    def reset_link(self):
        # UART scratch (COM1 + 7) is a side channel on this Q35 fixture.
        # Tell the guest the link changed only AFTER replacing the queues.
        # BREAK wakes the guest to flush the UART. Wait for its receipt
        # before sending anything, even the synchronization enquiry.
        self._wait_uart("Q")
        self._replace_link()
        self.uart_out(7, ord("C"))  # C = changed
        self.execute("chardev-send-break", id=COM1)
        self._wait_uart("E")

    def recover(self):
        self.reset_link()
        self.write(ENQ)
        self.expect(ACK_PROMPT)

    # A pipe read can split a line or return multiple lines. Consume just
    # through the marker and leave the rest for the next step. This helper
    # only frames text replies. A binary payload could contain any marker.
    def until(self, marker, timeout=3, alternate=None):
        deadline = time.monotonic() + timeout
        # `exam` can print a literal star in its ASCII column. A prompt
        # starts a line, either by itself after an empty command or
        # immediately after CR LF. The pair can straddle two pipe reads.
        boundary = b"\r\n*" if marker == b"*" else marker
        while True:
            if marker == b"*" and self.buffer.startswith(b"*"):
                end = 1
                break
            if alternate and self.buffer.startswith(alternate):
                end = len(alternate)
                break
            pos = self.buffer.find(boundary)
            if pos >= 0:
                end = pos + len(boundary)
                break
            self._read_more(deadline)
        result = bytes(self.buffer[:end])
        del self.buffer[:end]
        return result

    # Firmware talks over COM1 too. Only the native banner followed by a
    # prompt means the guest has finished the hardware checks.
    def ready(self):
        self.until(BANNER, 30)
        return BANNER + self.until(b"\r\n*")

    def line(self, data):
        self.write(data + b"\r\n")
        # `load` yields to the frame receiver instead of printing a star.
        return self.until(b"*", alternate=READY)

    def operator(self, line):
        # Only a host file command may start an export. A text terminal
        # cannot safely display arbitrary control bytes or find its prompt
        # by scanning the payload. Validate edits before sending the line.
        if line == ":break":
            return self.send_break()
        summary = file_command(self, line)
        if summary is not None:
            return (summary + "\r\n*").encode()
        if len(line) > 79 or any(not " " <= c <= "~" for c in line):
            return b"Host expects up to 79 printable ASCII characters\r\n*"
        verb = line.split()[:1]
        if verb == ["go"]:
            # A single CR ends monitor input. The next byte on COM1
            # belongs to the destination or to the emergency STOP path.
            self.write(line.encode("ascii") + b"\r")
            return None
        # A running program has no prompt yet. Let both operator UIs
        # accept a physical BREAK while a spin owns the guest CPU.
        if verb in (["run"], ["cont"]):
            self.write(line.encode("ascii") + b"\r\n")
            reply = self.until(b"*", alternate=RUNNING)
            if reply == RUNNING and (self.buffer or select.select([self.reader], [], [], 0.05)[0]):
                reply += self.until(b"*")
            return reply
        return self.line(line.encode("ascii"))

    # QMP acceptance proves only that QEMU received our request. Wait for
    # the guest's reply on COM1 to establish that the UART event arrived.
    def send_break(self):
        self.execute("chardev-send-break", id=COM1)
        return self.until(b"*")


@contextmanager
def running_process(args, *, com1_log=None, **kwargs):
    """Reap only the child that belongs to this session."""
    with subprocess.Popen(args, **kwargs) as proc:
        try:
            yield proc
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            # A guest can write a diagnostic before the QMP handshake.
            # Drain the original pipe after exit, even if Console failed.
            if com1_log is not None and not proc.stdout.closed:
                com1_log.write(proc.stdout.read())


@contextmanager
def guest(qemu, resources, code, variables, disk, extra=(), *, iommu="intel-iommu",
          nvme_serial="MD0001", nvme_slot=1, nvme_nsid=None, nvme_eui64=0, serial_present=True,
          evidence_dir=None):
    with tempfile.TemporaryDirectory() as temp, ExitStack() as logs:
        work = Path(temp)
        (work / "disk.raw").write_bytes(disk)
        fmt = flash(work, code, variables)
        # Standard input and output carry raw serial bytes. Pass the other
        # end of this private socket to QEMU for control. No TCP listener.
        host, child = socket.socketpair()
        with host, child:
            host.settimeout(5)
            # Attach a GPT disk behind NVMe and let OVMF load the application.
            # The snapshot and private variable store keep each boot disposable.
            # A guest reset ends QEMU so a reboot cannot look like recovery.
            controller = f"nvme,serial={nvme_serial},bus=pcie.0,addr={nvme_slot:#x}"
            if nvme_nsid is None:
                storage = ["-device", controller + ",drive=d,bootindex=1"]
            else:
                # Attach the disk as an explicit namespace so firmware sees
                # its configured NSID and EUI-64 in the loaded device path.
                storage = ["-device", controller + ",id=loader",
                           "-device", f"nvme-ns,bus=loader,drive=d,nsid={nvme_nsid},"
                                      f"eui64={nvme_eui64:#x},bootindex=1"]
            serial = (["-chardev", f"stdio,id={COM1},mux=off,signal=off", "-serial", f"chardev:{COM1}"]
                      if serial_present else ["-serial", "none"])
            args = [qemu, *MACHINES["q35"].arguments(),
                    *(("-device", iommu) if iommu else ()),
                    "-drive", "if=pflash,format=raw,readonly=on,unit=0,file=code.fd",
                    "-drive", f"if=pflash,format={fmt},unit=1,file=vars.fd",
                    "-drive", "if=none,id=d,file=disk.raw,format=raw,snapshot=on",
                    *storage,
                    *serial,
                    "-chardev", f"socket,id=qmp,fd={child.fileno()}", "-mon", "chardev=qmp,mode=control",
                    *extra]
            if resources:
                args.extend(["-L", resources.resolve()])
            # Flush before launch so the supervisor can name even a timed-out boot.
            mode = "vga" if any(arg.startswith("VGA,") for arg in extra) else (
                "serial" if serial_present else "headless")
            command = list(map(str, args))
            print(f"Q35 mode={mode}", json.dumps(command), flush=True)
            com1_log = qmp_log = None
            if evidence_dir is not None:
                launch = dict(machine=MACHINES["q35"].machine, mode=mode,
                              serial_present=serial_present, command=command,
                              disk_sha256=sha256(disk).hexdigest())
                with (evidence_dir / "launch.json").open("x") as stream:
                    json.dump(launch, stream)
                com1_log = logs.enter_context((evidence_dir / "com1.bin").open("xb", buffering=0))
                qmp_log = logs.enter_context((evidence_dir / "qmp.jsonl").open("xb", buffering=0))
            started = time.monotonic()
            with running_process(args, com1_log=com1_log, cwd=work, pass_fds=(child.fileno(),), bufsize=0,
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
                child.close()
                with host.makefile("rwb", buffering=0) as control:
                    port = Console(proc, control, started, serial_present=serial_present,
                                   com1_log=com1_log, qmp_log=qmp_log)
                    try:
                        yield port
                        # Terminal checks explicitly reap QEMU and check
                        # its last bytes. Every other guest stays live.
                        if proc.returncode is None and proc.poll() is not None:
                            raise RuntimeError(f"QEMU exited unexpectedly ({proc.returncode})")
                    finally:
                        if port.link:
                            port.link.close()


def interactive(port, greeting, display=False):
    def show(data):
        if display:
            save_screen(BUILD / "live.png", *capture(port))
        print(data.decode(), end="", flush=True)

    if display:
        print(f"Guest screen at each prompt  {BUILD / 'live.png'}")
    print("Host controls  :break sends serial BREAK, :quit exits QEMU")
    print("Host files  :load NAME PATH   :save NAME PATH   :dump NAME PATH")
    show(greeting)
    try:
        while True:
            line = input()
            if line == ":quit":
                break
            reply = port.operator(line)
            if reply is None:
                print("go submitted. Type :quit to end QEMU.", file=sys.stderr, flush=True)
                while True:
                    readers = select.select([port.reader, sys.stdin], [], [])[0]
                    if port.reader in readers:
                        data = port.read()
                        if not data:
                            return
                        sys.stdout.buffer.write(data)
                        sys.stdout.buffer.flush()
                    if sys.stdin in readers and input() == ":quit":
                        return
            if reply == RUNNING:
                show(reply)
                print("Type :break to suspend the program")
                while True:
                    readers = select.select([port.reader, sys.stdin], [], [])[0]
                    if port.reader in readers:
                        reply = port.until(b"*")
                        break
                    command = input()
                    if command == ":quit":
                        return
                    if command == ":break":
                        reply = port.send_break()
                        break
                    print("Program running. Type :break or :quit")
            if reply == READY:
                # Bare `load` has no host file. Preserve the operator's
                # chance to interrupt the real receiver with BREAK.
                print("READY LOAD\nPress Return to send BREAK and recover COM1")
                input()
                port.execute("chardev-send-break", id="com1")
                port.expect(NAK)
                port.recover()
                reply = b"INCOMPLETE  COM1 recovered\r\n*"
            show(reply)
    except (EOFError, KeyboardInterrupt):
        print()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--test", action="store_true")
    mode.add_argument("--billy", action="store_true", help="exercise hand entry on disposable Q35")
    mode.add_argument("--native", action="store_true", help="exercise processes and native reads")
    mode.add_argument("--dma", action="store_true", help="trace Q35 DMA and test failure paths")
    demo = parser.add_mutually_exclusive_group()
    demo.add_argument("--artifacts", action="store_true", help="round-trip files on a live Q35")
    demo.add_argument("--recovery", action="store_true", help="interrupt uploads on a live Q35")
    mode.add_argument("--display", action="store_true", help="attach VGA and capture each prompt")
    mode.add_argument("--serial", action="store_true", help="stay on COM1 after a demonstration")
    mode.add_argument("--keyboard", action="store_true", help="show guest pixels in a PS/2 window")
    parser.add_argument("--record", type=Path, help="write checked --test evidence to a new file")
    parser.add_argument("--evidence-dir", type=Path, help="write --test scenarios in this run directory")
    parser.add_argument("--qemu")
    parser.add_argument("--resources", type=Path)
    parser.add_argument("--code", type=Path)
    parser.add_argument("--vars", type=Path)
    args = parser.parse_args()
    demonstration = args.recovery or args.artifacts
    if demonstration and (args.billy or args.test or args.display or args.dma or args.native):
        parser.error("A demonstration can run alone or with --serial or --keyboard")
    if not args.test and (args.record is not None or args.evidence_dir is not None):
        parser.error("--record and --evidence-dir require --test")
    if args.record is not None and os.path.lexists(args.record):
        parser.error(f"Report already exists: {args.record}")
    checking = args.test or args.billy or args.native or args.dma
    evidence_dir = args.evidence_dir
    if checking:
        if evidence_dir is None:
            runs = BUILD / "regression"
            runs.mkdir(parents=True, exist_ok=True)
            evidence_dir = Path(tempfile.mkdtemp(prefix="q35-", dir=runs)) / "q35"
            evidence_dir.mkdir()
        elif not evidence_dir.is_dir():
            parser.error(f"Expected a run directory: {evidence_dir}")
        evidence_dir = evidence_dir.resolve()
        print(f"Q35 evidence {evidence_dir}", flush=True)
        if os.path.lexists(evidence_dir / "scenarios"):
            parser.error(f"Scenario evidence already exists: {evidence_dir / 'scenarios'}")
    port_config = selected(q35_only=True)
    image = (port_config.output / "monitor.efi").read_bytes()
    check_efi(image, port_config.cpu, "monitor.efi")
    engine = resolve(port_config.cpu.arch, port_config.output, args.qemu,
                     args.resources, args.code, args.vars)
    disk = disk_image(image)
    inputs = describe(engine, image, disk)
    base = (*engine, disk)
    print("Q35   Expect VT-d permission faults during the NVMe startup check.")
    if checking:
        from test.q35.suite import run

        group = "billy" if args.billy else "native" if args.native else "dma" if args.dma else "full"
        return run(guest, base, image, STANDARD_VGA, BUILD, inputs, group, args.record,
                   evidence_dir=evidence_dir, build_output=port_config.output)

    video = args.display or args.keyboard or demonstration
    with guest(*base, extra=STANDARD_VGA if video else ()) as port:
        if demonstration:
            if args.recovery:
                from test.q35.monitor.check_recovery import check_recovery
                check_recovery(port, BUILD)
            else:
                from test.q35.monitor.check_artifacts import check_artifacts
                check_artifacts(port, BUILD, build_output=port_config.output)
            if not (args.serial or args.keyboard):
                return
        # A demo already consumed the banner. Ask the same guest for its
        # inventory so the operator can work with the surviving buffers.
        greeting = port.line(b"buffers") if demonstration else port.ready()
        if args.keyboard:
            from tools.console.window import operate
            return operate(port, greeting)
        return interactive(port, greeting, args.display)


if __name__ == "__main__":
    main()
