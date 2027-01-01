"""tools/qemu/virt.py  |  Check two clean AArch64 boots through ArmVirt.

The guest stops at a native PL011 checkpoint. The host must end QEMU.
Adapted from Design scripts/probe-uefi/run.py. See ../../docs/tools/README.md.

Copyright (c) 2026 Mega-DOS contributors. Co-authored with OpenAI Codex.
MIT, see LICENSE.
"""

import argparse
import json
import math
import os
from pathlib import Path
import shlex
import socket
import subprocess
import tempfile
import time

from tools.qemu.engine import MACHINES, flash
from tools.build.ports import BUILD, selected



def qemu_memory_map(control, deadline, snapshot=None, work=None):
    # This socket belongs to the QEMU process running the serial check.
    # It has no guest or firmware producer. Ignore asynchronous events
    # while waiting for each reply to a host-only command.
    with control.makefile("rb") as stream:
        def receive():
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("Timed out waiting for QEMU memory map")
                control.settimeout(remaining)
                line = stream.readline(131073)
                if not line:
                    raise EOFError("Arm QMP closed before reply")
                if not line.endswith(b"\n") or len(line) > 131072:
                    raise ValueError("Missing or oversized QMP message for Arm checkpoint")
                message = json.loads(line)
                if not isinstance(message, dict):
                    raise ValueError("Invalid QMP message for Arm checkpoint")
                if "event" not in message:
                    return message

        def execute(command, **arguments):
            control.sendall(json.dumps(dict(execute=command, arguments=arguments)).encode() + b"\n")
            reply = receive()
            if "error" in reply or "return" not in reply:
                raise ValueError(f"QMP {command} failed for Arm checkpoint")
            return reply["return"]

        try:
            if "QMP" not in receive():
                raise ValueError("Missing QMP greeting for Arm checkpoint")
            execute("qmp_capabilities")
            if snapshot is not None:
                execute("stop")
                if execute("query-status").get("running") is not False:
                    raise ValueError("Could not pause Arm checkpoint")
                snapshot.capture(execute, work, deadline)
            return execute("human-monitor-command", **{"command-line": "info mtree -f"})
        except (socket.timeout, TimeoutError) as error:
            raise TimeoutError("Timed out waiting for QEMU memory map") from error


def observe(command, work, timeout, *, terminals, log=None, watch=None):
    # Capture only PL011. A message from QEMU on stdout or stderr is
    # never guest evidence. Each invocation has a fresh working directory.
    log = log or work / "serial.log"
    log.touch(exist_ok=False)

    def read():
        with log.open("rb") as stream:
            serial = stream.read(65537)
        if len(serial) > 65536:
            raise ValueError("Excessive PL011 output")
        if watch:
            watch.sample(serial)
        return serial

    mtree = None
    host, child = socket.socketpair()
    with host, child:
        snapshot = watch.snapshot if watch else None
        if snapshot is not None:
            # The socket is local to the private launch directory. Attach
            # only after PL011 reaches a terminal state and QMP stops TCG.
            command = [*command, "-gdb", "unix:regs,server=on,wait=off"]
        command = [*command, "-chardev", f"socket,id=qmp,fd={child.fileno()}",
                   "-mon", "chardev=qmp,mode=control"]
        print(shlex.join(map(str, command)), flush=True)
        with subprocess.Popen(command, cwd=work, stdin=subprocess.DEVNULL, pass_fds=(child.fileno(),)) as proc:
            child.close()
            try:
                deadline = time.monotonic() + timeout
                while True:
                    serial = read()
                    if proc.poll() is not None:
                        raise RuntimeError(f"QEMU exited ({proc.returncode}), PL011: {serial[-512:]!r}")
                    if any(marker in serial for marker in terminals):
                        # The checkpoint halts in place. Give a reset right
                        # after the last byte time to reach -no-reboot.
                        try:
                            proc.wait(timeout=0.15)
                        except subprocess.TimeoutExpired:
                            break
                        raise RuntimeError(f"QEMU exited ({proc.returncode}) after PL011 checkpoint")
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"Timed out waiting for PL011 checkpoint: {serial[-512:]!r}")
                    time.sleep(0.05)
                if terminals[0] in serial:
                    try:
                        mtree = qemu_memory_map(host, min(deadline, time.monotonic() + 5), snapshot, work)
                    except EOFError as error:
                        # A reset can also land after the marker grace
                        # period. Closing the descriptor precedes waitpid
                        # readiness. Neither outcome can qualify this boot.
                        try:
                            proc.wait(timeout=max(0, min(0.15, deadline - time.monotonic())))
                        except subprocess.TimeoutExpired:
                            raise ValueError(str(error)) from error
                        raise RuntimeError(f"QEMU exited ({proc.returncode}) during Arm QMP") from error
                    if proc.poll() is not None:
                        raise RuntimeError(f"QEMU exited ({proc.returncode}) after PL011 checkpoint")
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        proc.kill()
    # Include anything emitted between spotting the marker and stopping.
    return read(), mtree


def boot(qemu, resources, code, variables, disk, timeout, *, terminals, evidence_dir=None, watch=None):
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        (work / "disk.raw").write_bytes(disk)
        fmt = flash(work, code, variables)
        log = (evidence_dir or work) / "serial.log"
        command = [str(qemu), *MACHINES["virt"].arguments(),
                   "-serial", "file:" + str(log),
                   "-drive", "if=pflash,format=raw,readonly=on,unit=0,file=code.fd",
                   "-drive", f"if=pflash,format={fmt},unit=1,file=vars.fd",
                   "-drive", "if=none,id=d,file=disk.raw,format=raw,snapshot=on",
                   "-device", "nvme,serial=MD0001,bus=pcie.0,addr=0x1,drive=d,bootindex=1"]
        if resources:
            command.extend(["-L", str(resources.resolve())])
        if watch:
            command.extend(watch.options())
        return observe(command, work, timeout, terminals=terminals, log=log, watch=watch)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-dir", type=Path)
    parser.add_argument("--record", type=Path, help="write checked PL011 and QEMU memory map evidence")
    parser.add_argument("--qemu")
    parser.add_argument("--code", type=Path)
    parser.add_argument("--vars", type=Path)
    parser.add_argument("--resources", type=Path)
    parser.add_argument("--timeout", type=float, default=30, help="seconds per boot")
    parser.add_argument("--negative", action="store_true", help="also require invalid.efi to refuse")
    args = parser.parse_args()
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("--timeout requires a finite positive number of seconds")
    if args.record and os.path.lexists(args.record):
        parser.error("Use a fresh record path")
    port = selected()
    if (port.cpu.arch, port.platform) != ("aarch64", "virt"):
        parser.error("Arm checkpoint requires ARCH=aarch64 PLATFORM=virt")
    if args.evidence_dir is None:
        parent = BUILD / "regression"
        parent.mkdir(parents=True, exist_ok=True)
        args.evidence_dir = Path(tempfile.mkdtemp(dir=parent, prefix="virt-"))
    print("Arm evidence", args.evidence_dir.resolve(), flush=True)

    from test.virt.suite import run
    run(port, args, boot)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as error:
        raise SystemExit(str(error))
