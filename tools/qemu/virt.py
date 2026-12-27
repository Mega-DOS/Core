"""tools/qemu/virt.py  |  Check two clean AArch64 boots through ArmVirt.

The guest stops at a native PL011 checkpoint. The host must end QEMU.
Adapted from MD-Design scripts/probe-uefi/run.py. See ../../docs/tools/README.md.

Copyright (c) 2026 Mega-DOS contributors. Co-authored with OpenAI Codex.
MIT, see LICENSE.
"""

import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import shlex
import socket
import subprocess
import tempfile
import time

from tools.build.disk import disk_image
from tools.qemu.engine import MACHINES, describe, evidence, flash, resolve
from tools.build.ports import check_efi, selected

from test.virt.checkpoint import SUCCESS, REFUSAL, report


def qemu_memory_map(control, deadline):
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
            return execute("human-monitor-command", **{"command-line": "info mtree -f"})
        except (socket.timeout, TimeoutError) as error:
            raise TimeoutError("Timed out waiting for QEMU memory map") from error


def observe(command, work, timeout, negative=False):
    # Capture only PL011. A message from QEMU on stdout or stderr is
    # never guest evidence. Each invocation has a fresh working directory.
    log = work / "serial.log"
    log.touch(exist_ok=False)

    def read():
        with log.open("rb") as stream:
            serial = stream.read(65537)
        if len(serial) > 65536:
            raise ValueError("Excessive PL011 output")
        return serial

    mtree = None
    host, child = socket.socketpair()
    with host, child:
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
                    if SUCCESS in serial or REFUSAL in serial:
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
                if not negative and SUCCESS in serial:
                    mtree = qemu_memory_map(host, min(deadline, time.monotonic() + 5))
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
    return report(read(), negative, mtree=mtree), mtree


def boot(qemu, resources, code, variables, disk, timeout, negative=False):
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        (work / "disk.raw").write_bytes(disk)
        fmt = flash(work, code, variables)
        command = [str(qemu), *MACHINES["virt"].arguments(),
                   "-serial", "file:serial.log",
                   "-drive", "if=pflash,format=raw,readonly=on,unit=0,file=code.fd",
                   "-drive", f"if=pflash,format={fmt},unit=1,file=vars.fd",
                   "-drive", "if=none,id=d,file=disk.raw,format=raw,snapshot=on",
                   "-device", "nvme,serial=MD0001,bus=pcie.0,addr=0x1,drive=d,bootindex=1"]
        if resources:
            command.extend(["-L", str(resources.resolve())])
        return observe(command, work, timeout, negative)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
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
    port = selected()
    if (port.cpu.arch, port.platform) != ("aarch64", "virt"):
        parser.error("Arm checkpoint requires ARCH=aarch64 PLATFORM=virt")

    images = [port.output / "checkpoint.efi"]
    if args.negative:
        images.append(port.output / "invalid.efi")
    images_to_boot = []
    for path in images:
        data = path.read_bytes()
        check_efi(data, port.cpu, path.name)
        images_to_boot.append((path, data))

    engine = resolve(port.cpu.arch, port.output, args.qemu,
                     args.resources, args.code, args.vars)
    boots = []
    for path, data in images_to_boot:
        negative = path.name == "invalid.efi"
        disk = disk_image(data, port.cpu.arch)
        if negative:
            inputs.update(invalid_efi_sha256=sha256(data).hexdigest(),
                          invalid_disk_sha256=sha256(disk).hexdigest())
            print("Invalid handoff EFI", inputs["invalid_efi_sha256"], "disk", inputs["invalid_disk_sha256"])
        else:
            inputs = describe(engine, data, disk)
        evidence(args.record, inputs, [])
        for attempt in range(1 if negative else 2):
            print(f"Boot {attempt + 1} of {path.name}")
            serial, mtree = boot(*engine, disk, args.timeout, negative)
            boots.append((serial.decode("ascii"), mtree))
    # Keep evidence paired until serialization. All runner reports expose
    # ordered markers, but only successful Arm boots have a matching map.
    markers = [serial for serial, _ in boots]
    machine_maps = [mtree for _, mtree in boots if mtree is not None]
    evidence(args.record, dict(inputs, machine_maps=machine_maps), markers)
    for marker in markers:
        print(marker, end="")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as error:
        raise SystemExit(str(error))
