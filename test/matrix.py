"""test/matrix.py | Compare two QEMU engines on the same two Stage 0 machines.

Build once before entry. Each suite uses a fresh directory and private
disks. See docs/tools/qemu.md. Mega-DOS contributors and OpenAI Codex.
MIT, see LICENSE.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import tempfile
import time

from test import short_boot
from test.q35.storage.check_dma import EVENTS
from test.regression import ARM, PC, PAIRS, firmware, pc_evidence, run_guest, save, verify_pair
from test.virt.suite import SCENARIOS
from tools.build.ports import BUILD, ROOT
from tools.qemu.engine import MACHINES, PROFILES, check_engine, resolve


# ArmVirt uses the same flash templates as the QEMU 10 control.
ARM_FLASH = {
    "code_sha256": "ee769c4bf42a5350d33345fc1b16d00156fe0c25fb3c68debd003bd844e4e3fa",
    "vars_sha256": "7b0a7f26192011e6e98c770694269b40f8b70620ca58fc4973a232fb223600d5",
}
TARGETS = ("virt", *PAIRS)
SHORT_TARGETS = ("virt", "q35")
PROGRAMS = {"producer.exe", "count.exe", "probe.exe", "copy.exe", "pause.exe", "tiny.exe", "arena.exe"}


def check_traces(output):
    missing = set(EVENTS) - set(output.splitlines())
    if missing:
        raise ValueError("Missing Q35 trace events: " + ", ".join(sorted(missing)))


def probe(engine, profile, board, record):
    def query(*args):
        command = [str(engine.qemu), *args]
        record.setdefault("probe_commands", []).append(command)
        return subprocess.check_output(command, text=True, stderr=subprocess.STDOUT, timeout=15)

    record["qemu_sha256"] = sha256(engine.qemu.read_bytes()).hexdigest()
    record["version"] = query("--version").partition("\n")[0]
    check_engine(record["version"], profile)
    if board == "q35":
        check_traces(query("-trace", "help"))
        record["traces"] = list(EVENTS)


def check_result(row, engine, manifest, identity, *, short_folder=None):
    for key, value in identity.items():
        if row.get(key) != value:
            raise ValueError(f"Guest {key} differs from preflight")
    if sha256(engine.qemu.read_bytes()).hexdigest() != identity["qemu_sha256"]:
        raise ValueError("Engine changed during the run")
    if short_folder is not None:
        short_boot.check_reply(row["board"], short_folder, row["reply"], row["attempt"])
    elif row["target"] == "virt":
        if tuple(row["scenarios"]) != SCENARIOS:
            raise ValueError("Incomplete ArmVirt observations")
    else:
        pc_evidence(row, manifest)
        if set(row["program_sha256"]) != PROGRAMS:
            raise ValueError("Incomplete native program inventory")
        unavailable = ["iommu-no-dma-drain"] if row["profile"] == "qemu11" else []
        if row.get("unavailable_scenarios", []) != unavailable:
            raise ValueError("Missing or incorrect Q35 fixture differences")


def run_one(args, root, revision, profile, name, manifest):
    port = ARM if name == "virt" else PC
    board = port.platform
    folder = root / profile / name
    folder.mkdir(parents=True)
    start = time.monotonic()
    row = dict(revision=revision, run=root.name, profile=profile, target=name,
               arch=port.cpu.arch, board=board, **asdict(MACHINES[board]))
    save(folder, row, "pending")
    try:
        selected = getattr(args, f"{board}_{profile}")
        if name == "virt":
            pair = (args.virt_code, args.virt_vars)
            if (pair[0] is None) != (pair[1] is None):
                raise ValueError("Supply both --virt-code and --virt-vars")
        else:
            pair = firmware(args, name)
        engine = resolve(port.cpu.arch, folder, selected, args.resources, *pair)
        flash = (engine.code, engine.variables)
        verify_pair(flash, manifest)
        row["engine_path"] = str(engine.qemu)
        probe(engine, profile, board, row)
        if not args.preflight:
            identity = {key: row[key] for key in ("version", "qemu_sha256")}
            identity.update({key: manifest[key] for key in ("code_sha256", "vars_sha256")})
            # Force the runner to record its own observed identities.
            row["preflight"] = identity
            del row["version"], row["qemu_sha256"]
            print(profile, name, "booting", flush=True)
            if args.short:
                short_boot.run(port, engine, folder, row, args.timeout)
            else:
                options = argparse.Namespace(timeout=args.timeout, virt_timeout="30",
                                             virt_code=str(engine.code), virt_vars=str(engine.variables))
                setattr(options, board + "_qemu", str(engine.qemu))
                setattr(options, board + "_resources", str(engine.resources) if engine.resources else None)
                with (folder / "console.log").open("w") as log:
                    run_guest(port, options, row, log, name, flash, folder, build=False)
            verify_pair(flash, manifest)
            check_result(row, engine, manifest, identity, short_folder=folder if args.short else None)
        outcome = "passed"
    except (OSError, RuntimeError, ValueError, KeyError, IndexError, TypeError,
            subprocess.SubprocessError) as error:
        outcome = "failed"
        row["error"] = str(error)
    row["seconds"] = round(time.monotonic() - start, 3)
    save(folder, row, outcome)
    print(profile, name, outcome, row["seconds"], row.get("error", ""), flush=True)
    return dict(row, outcome=outcome)


def compare(rows, *, short=False):
    """Allow firmware allocations to move. The input bytes and workload must agree."""
    by_target = {(row["profile"], row["target"]): row for row in rows}
    targets = SHORT_TARGETS if short else TARGETS
    required = {(p, n) for p in PROFILES for n in targets}
    if len(rows) != len(required) or set(by_target) != required:
        raise ValueError(f"Expected all {len(required)} distinct reports")
    if any(row["outcome"] != "passed" for row in rows):
        raise ValueError("One or more short boots failed" if short else "One or more suites failed")
    images = ("efi_sha256", "disk_sha256")
    arm = () if short else ("invalid_efi_sha256", "invalid_disk_sha256")
    pc = () if short else ("alternate_disk_sha256",)
    for group, keys in [
        (rows, ("revision", "run")),
        ([r for r in rows if r["target"] == "virt"], images + arm),
        ([r for r in rows if r["target"] in PAIRS], images + pc + ("program_sha256",)),
    ]:
        for key in keys:
            if not group[0].get(key) or any(r.get(key) != group[0][key] for r in group[1:]):
                raise ValueError(f"Missing or differing {key} for {group[0]['target']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for board in ("q35", "virt"):
        for profile in PROFILES:
            parser.add_argument(f"--{board}-{profile}", required=profile == "qemu11")
    for prefix in ("q35", "utm", "virt"):
        for key in ("code", "vars"):
            parser.add_argument(f"--{prefix}-{key}")
    parser.add_argument("--resources", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--preflight", action="store_true")
    mode.add_argument("--short", action="store_true", help="boot reference Q35 and ArmVirt once per engine")
    parser.add_argument("--jobs", type=int, choices=(1, 2, 3, 4), default=1)
    parser.add_argument("--timeout", type=int, default=600)
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error("Expected positive timeout")
    root = BUILD / "matrix"
    root.mkdir(parents=True, exist_ok=True)
    if args.preflight:
        prefix = "check-"
    elif args.short:
        prefix = "short-"
    else:
        prefix = "run-"
    folder = Path(tempfile.mkdtemp(dir=root, prefix=prefix))
    print("Evidence", folder, flush=True)
    manifest = json.loads((ROOT / "tools/qemu/ovmf.json").read_text())
    manifest["virt"] = ARM_FLASH
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    start = time.monotonic()
    targets = SHORT_TARGETS if args.short else TARGETS
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        tasks = [pool.submit(run_one, args, folder, revision, profile, name, manifest[name])
                 for name in targets for profile in PROFILES]
        rows = [task.result() for task in tasks]
    summary = dict(revision=revision, preflight=args.preflight, jobs=args.jobs,
                   results=[{k: r[k] for k in ("target", "profile", "outcome", "seconds")} for r in rows],
                   seconds=round(time.monotonic() - start, 3))
    try:
        if args.preflight:
            if any(row["outcome"] != "passed" for row in rows):
                raise ValueError("Engine preflight failed")
        elif args.short:
            summary["short"] = True
            compare(rows, short=True)
        else:
            compare(rows)
            summary["unavailable"] = {"qemu11": ["iommu-no-dma-drain"]}
    except ValueError as error:
        save(folder, dict(summary, error=str(error)), "failed")
        raise SystemExit(str(error))
    save(folder, summary, "passed")
    if args.preflight:
        print("Preflight passed")
    elif args.short:
        print("Four short boots passed. Arm stops at the native PL011 checkpoint.")
    else:
        print("Matrix passed for the profile inventories. Only QEMU 10 tested dma-drain=off.")


if __name__ == "__main__":
    main()
