"""test/compiler.py  |  Qualify CC, CC and AS, or the full CC, AS and LD handoff.

This is a separate host command. The Core suite never needs a Buildchain
checkout or an external tool. See docs/test/{compiler,assembler,linker,tool-images,native-copy}.md.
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


# Keep cc65 and the capacity experiment independently reproducible.
COPY_REVISION = "13897278204afd138409aa6b16c596a986ec02bc"
COPY_SOURCE = "e77ca2fd70127447f16ce48a443c51851ffd538bcaf191855ba76c5a344d3006"
COPY_CC = dict(REFERENCE, experiment="ccstream", buildchain=COPY_REVISION, bytes=16384,
               source_sha256="c34a95c557c643e07e822d9d03ffc0990cb3d0b502569488f1af9bb502fdcc19",
               sha256="41d8a5d056da04b39602dc526b131a3965ae3e237db0b0dab0497da8a864f2e0")
COPY_AS = dict(TOOL_AS, buildchain=COPY_REVISION, bytes=11264,
               source_sha256="78b968efb9dfa8baec39c0810c261ca2aa87a8bf5b52963d023867aaf725f396",
               sha256="85e0e365c416700fc5d7f761bd766efdb54cf025f57d0e8d4148a20bcabed3f7")
COPY_LD = dict(TOOL_LD, buildchain=COPY_REVISION)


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
    from test.q35.execution.check_native_copy import check_native_copy
    observe = {"compiler": check_compiler, "assembler": check_assembler,
               "linker": check_linker, "tool-images": check_tool_images,
               "native-copy": check_native_copy}[role]
    if role == "native-copy":
        example = args.copy_source.read_bytes()
        if sha256(example).hexdigest() != COPY_SOURCE:
            raise ValueError("Unexpected COPY source sha256")
        record["copy_source_sha256"] = COPY_SOURCE
    else:
        # Choose the two computations only once every requested tool is fixed.
        a, b, n, k = args.parameters or [2 + secrets.randbelow(limit) for limit in (8999, 8999, 15, 8999)]
        if not (2 <= n <= 16 and all(2 <= value <= 9000 for value in (a, b, k))):
            raise ValueError("Supply A B N K in 2..9000 with N in 2..16")
        example = record["parameters"] = [a, b, n, k]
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
                boot = observe(port, folder, *images, example)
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
    suite_options = parser.add_mutually_exclusive_group()
    suite_options.add_argument("--native-copy", action="store_true", help="compile and exercise a stream client")
    parser.add_argument("--copy-source", type=Path, help="Buildchain experiments/ccstream/copy.c")
    suite_options.add_argument("--tool-images", action="store_true", help="qualify tool-sized storage and stacks")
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
    if args.copy_source is not None and not args.native_copy:
        parser.error("--copy-source requires --native-copy")
    if args.native_copy and args.parameters is not None:
        parser.error("--parameters selects arithmetic examples only")
    if args.native_copy:
        suite = "native-copy"
        inputs = [("compiler", args.compiler_dir, COPY_CC),
                  ("assembler", args.assembler_dir, COPY_AS),
                  ("linker", args.linker_dir, COPY_LD)]
    else:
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
    if args.native_copy and (args.copy_source is None or not args.copy_source.is_file()):
        missing.append("experiments/ccstream/copy.c with COPY_SOURCE")
    if missing:
        record["reason"] = "Supply " + ", ".join(missing)
        save(run, record, "unexercised")
        print(record["target"], "integration unexercised.", record["reason"])
        return int(args.copy_source is not None or any(directory is not None for _, directory, _ in inputs))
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
            + ("/experiments/ccstream/README.md" if args.native_copy else "/README.md#build-the-first-experiment"))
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
