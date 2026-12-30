"""test/self_host.py | Admit pinned Q35 toolsets and record qualification.

All suites share the machine and input checks. Only the observer can attest
a guest result. See docs/test/toolchain.md and docs/test/self-host-cc.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import tempfile

from test.compiler import artifact
from test.regression import PAIRS, REPORTS, PC, save, verify_pair
from tools.build.disk import disk_image
from tools.build.ports import CPUS, ROOT, check_efi
from tools.qemu.engine import MACHINES, resolve
from tools.qemu.q35 import STANDARD_VGA, guest

APPLE = {
    "clang": "Apple clang version 21.0.0 (clang-2100.5.3.3)",
    "lld": "LLD 19.1.7 (https://github.com/ziglang/zig-bootstrap de1b01a8c1dddf75a560123ac1c2ab182b4830da)",
}


def check_engine(version):
    if not re.match(r"^QEMU emulator version 10\.0\.12(?:\s|$)", version):
        raise ValueError(f"Qualification requires QEMU 10.0.12, got {version!r}")


def checked_source(path, expected, name):
    data = path.read_bytes()
    actual = {"bytes": len(data), "sha256": sha256(data).hexdigest()}
    if actual != expected:
        raise ValueError(f"Unexpected {name} identity {actual!r}")
    return data


def checkout(path):
    def git(*args):
        return subprocess.check_output(["git", "-C", path, *args], text=True).strip()
    return git("rev-parse", "HEAD"), bool(git("status", "--porcelain"))


def prepare_machine(args, folder, record):
    monitor = (PC.output / "monitor.efi").read_bytes()
    check_efi(monitor, CPUS["x86_64"], "monitor")
    disk = disk_image(monitor)
    profile = MACHINES["q35"]
    record.update(monitor_sha256=sha256(monitor).hexdigest(),
                  disk_sha256=sha256(disk).hexdigest(),
                  machine={"machine": profile.machine, "cpu": profile.cpu,
                           "ram_mib": profile.ram_mib, "cpus": profile.cpus,
                           "accelerator": profile.accelerator})
    default = PAIRS["q35"][1]
    if (args.code is None) != (args.vars is None):
        raise ValueError("Supply both --code and --vars")
    pair = ((default / "edk2-x86_64-code.fd", default / "edk2-i386-vars.fd")
            if args.code is None else (Path(args.code).resolve(), Path(args.vars).resolve()))
    fixture = json.loads((ROOT / "tools/qemu/ovmf.json").read_text())["q35"]
    verify_pair(pair, fixture)
    machine = resolve("x86_64", folder, args.qemu, args.resources, *pair)
    version = subprocess.check_output([machine.qemu, "--version"], text=True,
                                      timeout=10).splitlines()[0]
    record.update(qemu=str(machine.qemu), qemu_version=version,
                  qemu_sha256=sha256(machine.qemu.read_bytes()).hexdigest(),
                  firmware=fixture)
    check_engine(version)
    return machine, disk


def qualify(name, suite, revision, profiles, expected, load, run):
    """One complete seed profile per run. Keep failed and pending evidence honest."""
    parser = argparse.ArgumentParser(description=suite)
    parser.add_argument("--buildchain", type=Path, required=True)
    parser.add_argument("--evidence-root", type=Path, default=REPORTS)
    parser.add_argument("--seed-profile", choices=tuple(profiles), default=next(iter(profiles)))
    parser.add_argument("--qemu")
    parser.add_argument("--resources")
    parser.add_argument("--code")
    parser.add_argument("--vars")
    args = parser.parse_args()
    args.evidence_root.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix=name+"-", dir=args.evidence_root)).resolve()
    print(suite, "evidence", folder, flush=True)
    record = dict(suite=suite, buildchain=revision, seed_profile=args.seed_profile,
                  expected=expected)
    try:
        if (ROOT / ".git").exists():
            record["core"], record["dirty"] = checkout(ROOT)
        build = args.buildchain.resolve()
        if checkout(build) != (revision, False):
            raise ValueError(f"Expected clean Buildchain {revision} in {build}")
        sources = load(build, record)
        images = {}
        for tool, pin in profiles[args.seed_profile].items():
            images[tool], record[tool] = artifact(
                build / ".build" / pin["experiment"], folder / tool, pin)
        machine, disk = prepare_machine(args, folder, record)
        save(folder, record, "pending")
        run(machine, disk, folder, images, sources, record)
        verify_pair((machine.code, machine.variables), record["firmware"])
    except Exception as exc:
        save(folder, dict(record, error=str(exc)), "failed")
        raise
    save(folder, record, "passed")
    print(suite, "passed")


def historical(tool, suite, revision, pins, apple_hashes, expected, load, observe, success):
    apple = {name: dict(pin, **APPLE, sha256=apple_hashes[name])
             for name, pin in pins.items()}

    def run(machine, disk, folder, images, sources, record):
        with guest(*machine, disk, extra=STANDARD_VGA, evidence_dir=folder) as port:
            observe(port, folder, images, *sources, expected, record)
        # All observers check both the first exit word and the retry before returning.
        record.update(success, second_program_result=29)

    qualify("self-host-" + tool, suite, revision, {"original": pins, "apple": apple},
            expected, load, run)
