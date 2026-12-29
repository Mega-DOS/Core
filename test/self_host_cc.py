"""test/self_host_cc.py | Prove CC, AS and LD form a seed-free Q35 toolset.

This focused qualification accepts one immutable Buildchain checkout and its
clean seed manifests. It does not expand the platform matrix. See
docs/test/self-host-cc.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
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

BUILDCHAIN = "6698caea5fabd7b58629777fc0dd2a15754d69d6"
TOOLS = {
    "CC": dict(COPY_CC, buildchain=BUILDCHAIN, bytes=47104,
               source_sha256="4abccb20f5d9e9fc2bb2d7ebb52c63531b88d08118a36487412a6150fe237025",
               sha256="844e046a649c37ab39178d27f43b8faa3f038191de7c3badd91d9c398f2ca57d"),
    "AS": dict(COPY_AS, buildchain=BUILDCHAIN, bytes=15360,
               source_sha256="bb2bdb188dfff6fdc1478bf4245d25514f73685375ae60c61feb3b51fca58752",
               sha256="9a684d65b3434ff2e71643d47537423665c73ec8ff9d69e972388f76b0d89cb0"),
    "LD": dict(COPY_LD, buildchain=BUILDCHAIN, bytes=8704,
               source_sha256="782aa81cab740004c0894b2260d020f8bc190f8aec1d48158e5366af707c0f56",
               sha256="32fbdb190cd6f4583ce038cbd0e2cb71035ef29ff114faa0d2c246ce7a29e519"),
}
SOURCES = {
    "cc": {"bytes": 63891,
           "sha256": "d8413d5eca258cf99dde77a11a3503418fddc2231dca2e6fa74b51decdf469fd"},
    "ordinary_cc": {"bytes": 61054, "sha256": TOOLS["CC"]["source_sha256"]},
    "as": {"bytes": 28336,
           "sha256": "788a8d258c6ca048fb198764ef142fb4a3e14afa1b4a8b2fe5244f0912863f39"},
    "ld": {"bytes": 15674,
           "sha256": "0b879f03e1f465abffb0743fa87c8a4f2f03380a3779711c96683ad1ccc10742"},
}
SECOND = b"long program_main(void) { return 29; }\n"
EXPECTED = {
    "cc_assembly": {"bytes": 425843,
                    "sha256": "106fe73962803d19e46f79e0f87becb44acd902111dae36be7bbc58ec6925cd3"},
    "cc_object": {"bytes": 98771,
                  "sha256": "694c7ab14aad2649d5dc4ce46cd51a6578b91278855c093565faa6dc47baddf3"},
    "new_cc": {"bytes": 79872,
               "sha256": "f3dae3b078e3e246818fd4813d4004f8dcebde499dcfa342930cf51df9edd5da"},
    "as_assembly": {"bytes": 182206,
                    "sha256": "986b527c29903805d75b566d8f990cbf938cb1bd78a1a94fa31f4fe205e8eeb8"},
    "as_object": {"bytes": 40078,
                  "sha256": "3960d0982d74c2be8c30e579714e7818e443de8f959a484ede8380cbcaa96a0d"},
    "new_as": {"bytes": 35840,
               "sha256": "24a2a88a4e37ec2cfb5ccd5d2ec1095034c8e7bf1f4328e99c83ed19cc7c525d"},
    "ld_assembly": {"bytes": 87750,
                    "sha256": "4ec8caac235c06bdc66769bb526d1e8f3bc0983b5391d505cf28ece39e150500"},
    "ld_object": {"bytes": 18914,
                  "sha256": "a17fb7474514ae50a5c9942c1d2c923a5db04d6f76e289a8ed40184f81bfe518"},
    "new_ld": {"bytes": 17920,
               "sha256": "491fca49b677f51a960c22d72d65f6f7b6f9edd74c795091f8e9a69e4b2ca11d"},
    "second_assembly": {"bytes": 98,
                       "sha256": "ad4c4701d9d70ef8afdbca2face831bf61aa197c10f5f83a18a6d89e7f3d5ee1"},
    "second_object": {"bytes": 164,
                     "sha256": "ba7082d721f8a73a0402aa54e97d863eae5b30206d6de91ef6bc15f9bce8b36b"},
    "second_image": {"bytes": 1024,
                    "sha256": "3cbc87b46d86915a15bc60968de33b7a72f854aa8301604dbd54d4bb7a523e54"},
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
    folder = Path(tempfile.mkdtemp(prefix="self-host-cc-", dir=args.evidence_root)).resolve()
    print("Self-hosted CC evidence", folder, flush=True)
    record = dict(suite="seed-free CC, AS and LD", compiler_rebuilt=True,
                  assembler_rebuilt=True, linker_rebuilt=True,
                  seeds_removed=True, second_program_result=29,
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
        paths = {"ordinary_cc": build / "experiments/ccstream/cc.c",
                 "cc": build / "experiments/ccstream/bootstrap.c",
                 "as": build / "experiments/as/bootstrap.c",
                 "ld": build / "experiments/ld/bootstrap.c"}
        sources = {name: checked_source(path, SOURCES[name], name + " source")
                   for name, path in paths.items()}
        record["sources"] = {name: dict(pin) for name, pin in SOURCES.items()}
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
        from test.q35.execution.check_self_host_cc import observe
        with guest(*machine, disk, extra=STANDARD_VGA, evidence_dir=folder) as port:
            observe(port, folder, images, sources, SECOND, EXPECTED, record)
        verify_pair(pair, fixture)
    except Exception as exc:
        save(folder, dict(record, error=str(exc)), "failed")
        raise
    save(folder, record, "passed")
    print("Rebuilt CC, AS and LD built and ran the second C program on Q35")


if __name__ == "__main__":
    main()
