"""test/short_boot.py | Run one disposable guest for the pre-push matrix.

The matrix supplies a verified engine, fresh directory and deadline.
Use the full suites' launchers and serial observers. See docs/tools/qemu.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import tempfile

from monitor.tools.artifacts import upload
from test.q35.monitor.check_buffers import inventory
from test.q35.startup.check_guest import HELP, banner, require
from test.regression import PYTHON, execute
from test.virt.checkpoint import REFUSAL, SUCCESS, report
from tools.build.disk import disk_image
from tools.build.ports import check_efi, selected
from tools.build.program import EXIT, executable
from tools.qemu import q35, virt
from tools.qemu.engine import Engine, describe


# The same PE and exit trap used by the full Q35 program-image scenario.
PROGRAM = executable(EXIT)
RETURN = "Running\r\nUser CS 33  exit 42\r\n*"


def listing(name):
    return inventory(2097152 - 4096, (name, len(PROGRAM), 4096, "COMPLETE"))


def observe_pc(port, name):
    prompt = banner(port)
    require(port.line(f"create {name} 4K".encode()) == b"OK\r\n*", "Cannot reserve program")
    upload(port, name, PROGRAM)
    result = port.line(f"run {name}".encode()).decode("ascii")
    require(result == RETURN, f"Unexpected protected return {result!r}")
    help_reply = port.line(b"help").decode("ascii")
    require(help_reply == HELP, f"Missing help after exit {help_reply!r}")
    # A previous transcript has a different buffer name even when both
    # engines run the exact same program and report the same exit word.
    buffers = port.line(b"buffers").decode("ascii")
    require(buffers == listing(name), f"Unexpected monitor buffers {buffers!r}")
    return dict(prompt=prompt, result=result, help=help_reply, buffers=buffers)


def check_reply(board, folder, reply, attempt):
    if not isinstance(reply, dict) or reply.get("attempt") != attempt:
        raise ValueError("Stale short boot evidence")
    if board == "virt":
        serial = (folder / "serial.log").read_bytes()
        marker = report(serial, mtree=reply["machine_map"])
        if marker.decode("ascii") != reply["marker"]:
            raise ValueError("Arm marker differs from PL011")
    else:
        serial = (folder / "com1.bin").read_bytes()
        if not isinstance(reply.get("prompt"), str):
            raise ValueError("Missing COM1 prompt")
        prompt = reply["prompt"].encode("ascii")
        if (not prompt.startswith(q35.BANNER) or not prompt.endswith(b"\r\n*")
                or prompt not in serial or reply["result"] != RETURN or reply["help"] != HELP
                or reply["buffers"] != listing(attempt)
                or not serial.endswith((RETURN + HELP + listing(attempt)).encode("ascii"))):
            raise ValueError("Missing current COM1 prompt, protected exit or command reply")


def image_path(port):
    return port.output / ("monitor.efi" if port.platform == "q35" else "checkpoint.efi")


def run(port, engine, folder, row, timeout):
    # Keep a stuck observer and its QEMU in the same disposable process
    # group. No log from another run or stdout can stand in for a reply.
    attempt = row["attempt"] = "P" + secrets.token_hex(6).upper()
    command = PYTHON + ["test.short_boot", str(folder), attempt, *map(str, engine)]
    row["commands"] = [command]
    image = image_path(port).read_bytes()
    row["preflight"].update(efi_sha256=sha256(image).hexdigest(),
                            disk_sha256=sha256(disk_image(image, port.cpu.arch)).hexdigest())
    if port.platform == "q35":
        row["preflight"]["program_sha256"] = sha256(PROGRAM).hexdigest()
    with tempfile.TemporaryDirectory(dir=folder) as scratch, (folder / "console.log").open("x") as log:
        env = dict(os.environ, ARCH=port.cpu.arch, PLATFORM=port.platform, TMPDIR=scratch)
        try:
            execute(command, env, log, timeout)
        finally:
            inputs = folder / "inputs.json"
            if inputs.is_file():
                observed = json.loads(inputs.read_text())
                if not isinstance(observed, dict) or row.keys() & observed.keys():
                    raise ValueError("Invalid guest launch inputs")
                row.update(observed)
    row["reply"] = json.loads((folder / "reply.json").read_text())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("attempt")
    for key in Engine._fields:
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    engine = Engine(*(getattr(args, key) for key in Engine._fields))
    port = selected()
    path = image_path(port)
    image = path.read_bytes()
    check_efi(image, port.cpu, path.name)
    disk = disk_image(image, port.cpu.arch)
    inputs = describe(engine, image, disk)
    if port.platform == "q35":
        inputs["program_sha256"] = sha256(PROGRAM).hexdigest()
    with (args.folder / "inputs.json").open("x") as stream:
        json.dump(inputs, stream, indent=2)

    if port.platform == "q35":
        with q35.guest(*engine, disk, evidence_dir=args.folder) as console:
            reply = observe_pc(console, args.attempt)
    else:
        serial, mtree = virt.boot(*engine, disk, 30, terminals=(SUCCESS, REFUSAL),
                                  evidence_dir=args.folder)
        reply = dict(marker=report(serial, mtree=mtree).decode("ascii"), machine_map=mtree)
    with (args.folder / "reply.json").open("x") as stream:
        json.dump(dict(reply, attempt=args.attempt), stream, indent=2)


if __name__ == "__main__":
    main()
