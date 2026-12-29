"""test/self_host_ld.py | Prove a rebuilt LD replaces its seed on Q35.

This focused qualification accepts one immutable Buildchain checkout and its
clean seed manifests. It does not expand the platform matrix. See
docs/test/self-host-ld.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import tempfile

from test.compiler import COPY_AS, COPY_CC, COPY_LD, artifact
from test.regression import PAIRS, REPORTS, PC, save, verify_pair
from tools.build.disk import disk_image
from tools.build.ports import CPUS, ROOT, check_efi
from tools.qemu.engine import MACHINES, resolve
from tools.qemu.q35 import STANDARD_VGA, guest

BUILDCHAIN = "2ca943dfaa8cac21e0f83c3fe814b934739af28c"
TOOLS = {
    "CC": dict(COPY_CC, buildchain=BUILDCHAIN, bytes=45056,
               source_sha256="78c465fe6fe13190377fece29832b62f4a69cafbf224f8610ada5d42a5833c53",
               sha256="f4d046b041f833404b2ce84d72c0846011a6fdc4accecd19b588eba2ff990c24"),
    "AS": dict(COPY_AS, buildchain=BUILDCHAIN, bytes=15360,
               source_sha256="65d195c365c04892f4a7b317c50996660f46dadecb2a92140232f7b77a5ce1c8",
               sha256="8da56a9e2ddaa1e555e883c48e6541a53fcbc61e0ca7a5e6c8b7a4bf015f4651"),
    "LD": dict(COPY_LD, buildchain=BUILDCHAIN,
               source_sha256="63d0e11a4697a261386fcfed8ff3cd6473d7ea75d6b523d83b92ba5a3dc4bffe",
               sha256="fdfca1eb5a66aa7852abcd3915f1cc95ee7f133dead89cc6e48bffa0e56f941f"),
}
SOURCE = {"bytes": 15673,
          "sha256": "ea63d3a0f02ab4df6916b20f1aa7da282fdcbe3e4a9b006d4b26fd4936da6739"}
ORDINARY = {"bytes": 14736, "sha256": TOOLS["LD"]["source_sha256"]}
SECOND = b".text\n.globl program_main\nprogram_main:\n movq $29, %rax\n retq\n"
EXPECTED = {
    "assembly": {"bytes": 90089,
                 "sha256": "ec01251dd0e604e1a3cbcff545b4e079ff773ca88a590d1e91591e74c642ca67"},
    "object": {"bytes": 20319,
               "sha256": "377dabaffca5d7d015b5a24dd403a0aeeca6dd2b49c64cfa360662f98fe7a14f"},
    "replacement": {"bytes": 19456,
                    "sha256": "c9116cdd52edb295be0bb505e93aecb525de245bab996662cd6f9a732018d7ef"},
    "second_object": {"bytes": 159,
                      "sha256": "7259240956a4d639ddc1fc9c27189f6c1b99c08ea985c4a92a68c4032d898a39"},
    "second_image": {"bytes": 1024,
                     "sha256": "24f40a83f11b9cbd1d753c28eaa4a1aa9a5b910081af0e7f00affaccb418d21b"},
}


def checked_source(path, expected, name):
    data = path.read_bytes()
    actual = {"bytes": len(data), "sha256": sha256(data).hexdigest()}
    if actual != expected:
        raise ValueError(f"Unexpected {name} identity {actual!r}")
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--buildchain", type=Path, required=True)
    parser.add_argument("--evidence-root", type=Path, default=REPORTS)
    parser.add_argument("--qemu")
    parser.add_argument("--resources")
    parser.add_argument("--code")
    parser.add_argument("--vars")
    args = parser.parse_args()
    args.evidence_root.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="self-host-ld-", dir=args.evidence_root)).resolve()
    print("Self-hosted LD evidence", folder, flush=True)
    record = dict(suite="self-hosted LD", full_linker_rebuilt=True, second_program_result=29,
                  buildchain=BUILDCHAIN, expected=EXPECTED)
    if (ROOT / ".git").exists():
        record["core"] = subprocess.check_output(
            ["git", "-C", ROOT, "rev-parse", "HEAD"], text=True).strip()
        record["dirty"] = bool(subprocess.check_output(
            ["git", "-C", ROOT, "status", "--porcelain"]))
    try:
        build = args.buildchain.resolve()
        head = subprocess.check_output(["git", "-C", build, "rev-parse", "HEAD"],
                                       text=True).strip()
        dirty = bool(subprocess.check_output(["git", "-C", build, "status", "--porcelain"]))
        if head != BUILDCHAIN or dirty:
            raise ValueError(f"Expected clean Buildchain {BUILDCHAIN} in {build}")
        ordinary = checked_source(build / "experiments/ld/ld.c", ORDINARY, "ordinary LD source")
        source = checked_source(build / "experiments/ld/bootstrap.c", SOURCE, "bootstrap LD source")
        record["ordinary_source"] = dict(ORDINARY)
        record["source"] = dict(SOURCE)
        record["second_source"] = {"bytes": len(SECOND), "sha256": sha256(SECOND).hexdigest()}

        images = {}
        for name, pin in TOOLS.items():
            images[name], record[name] = artifact(
                build / ".build" / pin["experiment"], folder / name, pin)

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
        record.update(qemu=str(machine.qemu),
                      qemu_version=subprocess.check_output(
                          [machine.qemu, "--version"], text=True).splitlines()[0],
                      qemu_sha256=sha256(machine.qemu.read_bytes()).hexdigest(),
                      firmware=fixture)
        save(folder, record, "pending")
        from test.q35.execution.check_self_host_ld import observe
        with guest(*machine, disk, extra=STANDARD_VGA, evidence_dir=folder) as port:
            observe(port, folder, images, ordinary, source, SECOND, EXPECTED, record)
        verify_pair(pair, fixture)
    except Exception as exc:
        save(folder, dict(record, error=str(exc)), "failed")
        raise
    save(folder, record, "passed")
    print("Rebuilt LD linked and ran the second program on Q35")


if __name__ == "__main__":
    main()
