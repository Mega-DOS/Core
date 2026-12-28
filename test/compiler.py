"""test/compiler.py  |  Qualify an identified, external cc65 on both Q35 pairs.

This is a separate host command. The Core suite never needs a Buildchain
checkout, compiler or guest input. See docs/test/compiler.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile

from test.q35.execution.check_compiler import check_compiler
from test.regression import PAIRS, PC, PYTHON, REPORTS, execute, firmware, save, verify_pair
from tools.build.disk import disk_image
from tools.build.ports import CPUS, ROOT, check_efi, check_program
from tools.qemu.engine import resolve
from tools.qemu.q35 import STANDARD_VGA, guest

# This qualification includes a particular linked image layout and dialect.
# Its build-time Core revision is independent of the monitor under test.
REFERENCE = {
    "experiment": "cc65", "file": "CC.EXE", "target": "x86_64-q35", "dirty": False,
    "core": "ac82d547e7a8ab3bd1ab0c38ef29e6761cb0c3ab",
    "buildchain": "68b2dea61d9a88d31c2628d5c374e6e76fc588b4",
    "source_sha256": "d80ba0251c6ac5b7bdc6247f7f0e191e9adb5312a6a957be337e84588b661149",
    "bytes": 9216,
    "sha256": "7aead0722db02570e227bb5e2512e013b69e21b3864ecf0f70beeb61eeb871f5",
}


def compiler(directory, run):
    raw = (directory / "manifest.json").read_bytes()
    manifest = json.loads(raw)
    if not isinstance(manifest, dict):
        raise ValueError("Expected a compiler manifest.json object")
    for key, expected in REFERENCE.items():
        actual = manifest.get(key)
        if type(actual) is not type(expected) or actual != expected:
            raise ValueError(f"Unsupported manifest.json {key}, expected {expected!r}")
    for key in ("clang", "lld"):
        if not isinstance(manifest.get(key), str) or not manifest[key].strip():
            raise ValueError(f"Missing manifest.json {key} version")
    image = (directory / "CC.EXE").read_bytes()
    if len(image) != manifest["bytes"] or sha256(image).hexdigest() != manifest["sha256"]:
        raise ValueError("CC.EXE bytes or sha256 mismatch")
    check_program(image, CPUS["x86_64"], "CC.EXE")
    (run / "manifest.json").write_bytes(raw)
    (run / "CC.EXE").write_bytes(image)
    return image, manifest


def qualify(args, run, record, image):
    # Choose the two computations only once the compiler bytes are fixed.
    a, b, n, k = args.parameters or [2 + secrets.randbelow(limit) for limit in (8999, 8999, 15, 8999)]
    if not (2 <= n <= 16 and all(2 <= value <= 9000 for value in (a, b, k))):
        raise ValueError("Supply A B N K in 2..9000 with N in 2..16")
    record["parameters"] = [a, b, n, k]
    print("Replay with --parameters", a, b, n, k)
    fixtures = json.loads((ROOT / "tools/qemu/ovmf.json").read_text())
    pairs = {name: firmware(args, name) for name in PAIRS}
    for name, pair in pairs.items():
        verify_pair(pair, fixtures[name])
    with (run / "build.log").open("w") as log:
        execute(PYTHON + ["tools.build.build"], dict(os.environ, ARCH="x86_64", PLATFORM="q35"),
                log, 120)
    monitor = (PC.output / "monitor.efi").read_bytes()
    check_efi(monitor, PC.cpu, "monitor")
    (run / "monitor.efi").write_bytes(monitor)
    disk = disk_image(monitor)
    record.update(efi_sha256=sha256(monitor).hexdigest(), disk_sha256=sha256(disk).hexdigest(),
                  boots={}, firmware=fixtures)
    previous = None
    for name, (code, variables) in pairs.items():
        machine = resolve("x86_64", run, args.qemu, args.resources, code, variables)
        for mode in ("serial", "vga"):
            key = name + "-" + mode
            folder = run / key
            folder.mkdir()
            extra = STANDARD_VGA if mode == "vga" else ()
            with guest(*machine, disk, extra=extra, evidence_dir=folder) as port:
                (folder / "boot.txt").write_bytes(port.ready())
                status = port.line(b"status")
                if (b"GOP " in status) != bool(extra) or b"RAM pages 32768 " not in status:
                    raise ValueError(f"Unexpected {key} display or memory")
                boot = check_compiler(port, folder, image, record["parameters"])
            verify_pair((code, variables), fixtures[name])
            outputs = {case: (item["assembly_sha256"], item["log_sha256"])
                       for case, item in boot["cases"].items() if case != "abort"}
            if previous is not None and outputs != previous:
                raise ValueError(f"Firmware or display changed output in {key}")
            previous = outputs
            record["boots"][key] = boot
            save(run, record, "pending")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler-dir", type=Path, help="directory with CC.EXE and manifest.json")
    parser.add_argument("--evidence-root", type=Path, default=REPORTS)
    parser.add_argument("--parameters", type=int, nargs=4, metavar=("A", "B", "N", "K"))
    parser.add_argument("--qemu")
    parser.add_argument("--resources")
    for prefix, _ in PAIRS.values():
        parser.add_argument(f"--{prefix}-code")
        parser.add_argument(f"--{prefix}-vars")
    args = parser.parse_args()
    args.evidence_root.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="compiler-", dir=args.evidence_root)).resolve()
    print("Compiler evidence", run, flush=True)
    record = dict(run=run.name, target="cc65")
    directory = args.compiler_dir
    if directory is None or not (directory / "CC.EXE").is_file():
        record["reason"] = "Supply CC.EXE and manifest.json with COMPILER_DIR"
        save(run, record, "unexercised")
        print("Compiler integration unexercised.", record["reason"])
        return int(directory is not None)
    try:
        image, record["compiler"] = compiler(directory, run)
        record["build_instructions"] = (
            "https://github.com/Mega-DOS/Buildchain/blob/" + record["compiler"]["buildchain"]
            + "/README.md#build-the-first-experiment")
        if (ROOT / ".git").exists():
            record["revision"] = subprocess.check_output(
                ["git", "-C", ROOT, "rev-parse", "HEAD"], text=True).strip()
            record["dirty"] = bool(subprocess.check_output(
                ["git", "-C", ROOT, "status", "--porcelain"]))
        save(run, record, "pending")
        qualify(args, run, record, image)
    except Exception as exc:
        save(run, dict(record, error=str(exc)), "failed")
        raise
    save(run, record, "passed")
    print("cc65 passed on both OVMF pairs, serial and VGA")
    return 0


if __name__ == "__main__":
    sys.exit(main())
