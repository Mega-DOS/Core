"""test/compiler.py  |  Qualify CC, CC and AS, or the full CC, AS and LD handoff.

This is a separate host command. The Core suite never needs a Buildchain
checkout or an external tool. See docs/test/{compiler,assembler,linker,tool-images}.md.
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


ASSEMBLER = {
    "experiment": "as", "file": "AS.EXE", "target": "x86_64-q35", "dirty": False,
    "core": REFERENCE["core"],
    "buildchain": "10d9426680ef92a399cf477eb96cb45e294a63fa",
    "source_sha256": "234ab8ff19115812f3773ad7505f9496c9dbff4571cd15a896261d9cab1f8daa",
    "bytes": 10752,
    "sha256": "8986d5a10973a571f6f9faf0ee1b69a39232155c84747b6921eb44a859190995",
}


LINKER = {
    "experiment": "ld", "file": "LD.EXE", "target": "x86_64-q35", "dirty": False,
    "core": REFERENCE["core"],
    "buildchain": "9be8ab0128ef23b081ff3a18d286f55c770f99c4",
    "source_sha256": "b2f416733318246144ac30144d3001f1954937ce92c37ea8a16804235a724dfa",
    "bytes": 8704,
    "sha256": "3297a53f93ec6e9ce621e7bf708919b863400a91658f0398247ba7e6443c7a16",
}


# Keep the first three handoffs reproducible with their original pins.
# The new AS and LD share a revision and the same page counts as before.
TOOL_REVISION = "0e117ef5da4486f08b205a871906658f6d2e53fb"
TOOL_AS = dict(ASSEMBLER, buildchain=TOOL_REVISION,
               source_sha256="32f1ac91d992855c1ea24b1681623827fdffd5d38744a2f21db25764707025b3",
               sha256="90bfd95bcbe0ea33ba3fe1b8d8c23dcc335c2558ad3f47b64beb6d84862080f3")
TOOL_LD = dict(LINKER, buildchain=TOOL_REVISION,
               source_sha256="63d0e11a4697a261386fcfed8ff3cd6473d7ea75d6b523d83b92ba5a3dc4bffe",
               sha256="62939cb7039081f213eff901d4b29072dc72766c1b90e16790181ac274e93f13")


def artifact(directory, run, reference):
    filename = reference["file"]
    raw = (directory / "manifest.json").read_bytes()
    manifest = json.loads(raw)
    if not isinstance(manifest, dict):
        raise ValueError(f"Expected a manifest.json object for {filename}")
    for key, expected in reference.items():
        actual = manifest.get(key)
        if type(actual) is not type(expected) or actual != expected:
            raise ValueError(f"Unsupported manifest.json {key}, expected {expected!r}")
    for key in ("clang", "lld"):
        if not isinstance(manifest.get(key), str) or not manifest[key].strip():
            raise ValueError(f"Missing manifest.json {key} version")
    image = (directory / filename).read_bytes()
    if len(image) != manifest["bytes"] or sha256(image).hexdigest() != manifest["sha256"]:
        raise ValueError(f"{filename} bytes or sha256 mismatch")
    check_program(image, CPUS["x86_64"], filename)
    run.mkdir(exist_ok=True)
    (run / "manifest.json").write_bytes(raw)
    (run / filename).write_bytes(image)
    return image, manifest


def qualify(args, run, record, images, role):
    from test.q35.execution.check_assembler import check_assembler
    from test.q35.execution.check_linker import check_linker
    from test.q35.execution.check_tool_images import check_tool_images
    observe = {"compiler": check_compiler, "assembler": check_assembler,
               "linker": check_linker, "tool-images": check_tool_images}[role]
    # Choose the two computations only once every requested tool is fixed.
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
                boot = observe(port, folder, *images, record["parameters"])
            verify_pair((code, variables), fixtures[name])
            # Abort intentionally stops at a different prefix on each boot.
            outputs = {case: {k: v for k, v in item.items() if k.endswith("_sha256")}
                       for case, item in boot["cases"].items() if case != "abort"}
            if previous is not None and outputs != previous:
                raise ValueError(f"Firmware or display changed output in {key}")
            previous = outputs
            record["boots"][key] = boot
            save(run, record, "pending")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler-dir", type=Path, help="directory with CC.EXE and manifest.json")
    parser.add_argument("--with-assembler", action="store_true", help="require both CC and AS")
    parser.add_argument("--assembler-dir", type=Path, help="directory with AS.EXE and manifest.json")
    parser.add_argument("--with-linker", action="store_true", help="require CC, AS and LD")
    parser.add_argument("--tool-images", action="store_true", help="qualify tool-sized storage and stacks")
    parser.add_argument("--linker-dir", type=Path, help="directory with LD.EXE and manifest.json")
    parser.add_argument("--evidence-root", type=Path, default=REPORTS)
    parser.add_argument("--parameters", type=int, nargs=4, metavar=("A", "B", "N", "K"))
    parser.add_argument("--qemu")
    parser.add_argument("--resources")
    for prefix, _ in PAIRS.values():
        parser.add_argument(f"--{prefix}-code")
        parser.add_argument(f"--{prefix}-vars")
    args = parser.parse_args()
    args.evidence_root.mkdir(parents=True, exist_ok=True)
    needs_linker = args.with_linker or args.linker_dir is not None or args.tool_images
    inputs = [("compiler", args.compiler_dir, REFERENCE)]
    if needs_linker or args.with_assembler or args.assembler_dir is not None:
        inputs.append(("assembler", args.assembler_dir, TOOL_AS if args.tool_images else ASSEMBLER))
    if needs_linker:
        inputs.append(("linker", args.linker_dir, TOOL_LD if args.tool_images else LINKER))
    suite = "tool-images" if args.tool_images else inputs[-1][0]
    prefix = suite + "-"
    run = Path(tempfile.mkdtemp(prefix=prefix, dir=args.evidence_root)).resolve()
    print("Compiler evidence", run, flush=True)
    target = "+".join(pin["experiment"] for _, _, pin in inputs)
    record = dict(run=run.name, target=target, suite=suite)
    missing = [f"{pin['file']} and manifest.json with {role.upper()}_DIR"
               for role, directory, pin in inputs
               if directory is None or not (directory / pin["file"]).is_file()]
    if missing:
        record["reason"] = "Supply " + ", ".join(missing)
        save(run, record, "unexercised")
        print(record["target"], "integration unexercised.", record["reason"])
        return int(any(directory is not None for _, directory, _ in inputs))
    try:
        images = []
        for role, directory, pin in inputs:
            # Existing CC evidence keeps its manifest beside the report.
            dest = run if role == "compiler" else run / role
            image, record[role] = artifact(directory, dest, pin)
            images.append(image)
            if dest != run:
                record[role + "_build"] = "https://github.com/Mega-DOS/Buildchain/tree/" + pin["buildchain"]
        record["build_instructions"] = (
            "https://github.com/Mega-DOS/Buildchain/blob/" + record["compiler"]["buildchain"]
            + "/README.md#build-the-first-experiment")
        if (ROOT / ".git").exists():
            record["revision"] = subprocess.check_output(
                ["git", "-C", ROOT, "rev-parse", "HEAD"], text=True).strip()
            record["dirty"] = bool(subprocess.check_output(
                ["git", "-C", ROOT, "status", "--porcelain"]))
        save(run, record, "pending")
        qualify(args, run, record, images, suite)
    except Exception as exc:
        save(run, dict(record, error=str(exc)), "failed")
        raise
    save(run, record, "passed")
    print(record["target"], "passed on both OVMF pairs, serial and VGA")
    return 0


if __name__ == "__main__":
    sys.exit(main())
