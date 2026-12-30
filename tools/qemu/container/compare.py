"""tools/qemu/container/compare.py | Run both Q35 profiles on both OVMF pairs.

Run from the archived Core checkout after one guest build. See docs/tools/qemu.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from argparse import Namespace
from hashlib import sha256
import json
from pathlib import Path
import re
import tempfile
import time

from test import matrix
from test.q35.monitor.check_buffers import inventory
from test.regression import PAIRS, save
from tools.build.ports import BUILD, ROOT
from tools.qemu.engine import PROFILES


# Only the two device ROMs from UTM 5.0.9, with no default ROMs in the image.
ROMS = {
    "vgabios-stdvga.bin": "651513519f9e0d5b99d3b051a8f5c68db69e987339b59a441d371068c34c146b",
    "kvmvapic.bin": "cdf057a71b07e3b52b19cbe210bdefa59250d01a9810b960f7fe1f98eed95a27",
}


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def verify_roms(folder, expected=ROMS):
    if set(p.name for p in folder.iterdir()) != set(expected):
        raise ValueError("Expected only the pinned Q35 device ROMs")
    for name, identity in expected.items():
        path = folder / name
        if path.is_symlink() or not path.is_file() or digest(path) != identity:
            raise ValueError(f"Incorrect Q35 device ROM {name}")


def recovered(status):
    # The pressure test held all eligible frames and released them again.
    rows = re.findall(rb"^Frames before (\d+)  released (\d+)  free (\d+)  owned 0  peak (\d+)  stack 0\r\n",
                      status, re.M)
    if len(rows) != 1:
        raise ValueError("Missing or ambiguous recovered frame ledger")
    before, released, free, peak = map(int, rows[0])
    if not 0 < free == before + released == peak <= 32768:
        raise ValueError("Unbalanced frame recovery")
    return free


def check_scenario(folder):
    """Check retained evidence even when the live observer already passed."""
    def record(name):
        path = folder / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Missing regular file {path}")
        return path

    def read_object(data):
        value = json.loads(data)
        if not isinstance(value, dict):
            raise ValueError(f"Expected a JSON object in {folder}")
        return value

    if read_object(record("start.json").read_bytes()).get("scenario") != folder.name:
        raise ValueError(f"Wrong scenario in {folder}")
    if read_object(record("result.json").read_bytes()).get("outcome") != "passed":
        raise ValueError(f"Incomplete Q35 scenario {folder.name}")
    launch = read_object(record("launch.json").read_bytes())
    serial = folder.name not in ("no-com1-vga", "no-com1-headless")
    argv = launch.get("command")
    if launch.get("serial_present") is not serial or not isinstance(argv, list) or not argv:
        raise ValueError(f"Wrong launch in {folder}")
    if bool(record("com1.bin").stat().st_size) != serial:
        raise ValueError(f"Unexpected COM1 recording in {folder}")
    check_qmp(record("qmp.jsonl"))


def check_qmp(path):
    """Console sends one command at a time. Events cannot close a request."""
    def packet(line, direction):
        row = json.loads(line)
        if not isinstance(row, dict) or set(row) != {direction} or not isinstance(row[direction], dict):
            raise ValueError(f"Expected {direction} QMP record in {path}")
        return row[direction]

    with path.open("rb") as stream:
        hello = packet(stream.readline(), "received")
        if set(hello) != {"QMP"} or not isinstance(hello["QMP"], dict):
            raise ValueError(f"Missing QMP greeting in {path}")
        pending = False
        count = 0
        opening = ("qmp_capabilities", "human-monitor-command")
        for line in stream:
            if not pending:
                request = packet(line, "sent")
                command = request.get("execute")
                if not isinstance(command, str) or not command:
                    raise ValueError(f"Invalid QMP command in {path}")
                if count < len(opening) and command != opening[count]:
                    raise ValueError(f"Unexpected QMP command in {path}")
                if count == 1 and request.get("arguments") != {"command-line": "info mtree"}:
                    raise ValueError(f"Missing initial I/O map request in {path}")
                pending = True
                continue
            reply = packet(line, "received")
            kinds = reply.keys() & {"event", "return", "error", "QMP"}
            if kinds == {"event"}:
                continue
            if kinds != {"return"}:
                raise ValueError(f"Unmatched QMP record in {path}")
            result = reply["return"]
            if count == 0 and result != {}:
                raise ValueError(f"Invalid capability reply in {path}")
            if count == 1 and (not isinstance(result, str) or "address-space: I/O" not in result):
                raise ValueError(f"Missing initial I/O map in {path}")
            count += 1
            pending = False
        if pending or count < len(opening):
            raise ValueError(f"Incomplete QMP exchange in {path}")


def producer_digest(path):
    # The pinned Core's 16 plans have deterministic transcripts, including
    # empty saves, failed writes and faults. Four equally truncated logs
    # would otherwise compare equal. Review this fixture when repinning Core.
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Missing producer log {path}")
    data = path.read_bytes()
    identity = sha256(data).hexdigest()
    expected = "3d76c5d84831af183c547bdecc595dea8402d0ec9dcad6bf8433f7284eae5a6e"
    if data.count(b"Plan ") != 16 or identity != expected:
        raise ValueError(f"Expected all 16 producer results in {path}")
    return identity


def observations(folder, row):
    # run_one already verified both live consoles, the exact trace names,
    # executable, firmware, machine inputs and profile-specific coverage.
    scenarios = folder / "scenarios"
    for name in row["scenarios"]:
        check_scenario(scenarios / name)
    row["frames_free"] = {mode: recovered((scenarios / ("frames-" + mode) / "frames.txt").read_bytes())
                          for mode in ("serial", "vga")}
    buffers = (scenarios / "named-buffers/com1.bin").read_bytes()
    row["empty_listings"] = buffers.count(inventory(2097152).encode())
    if row["empty_listings"] < 2:
        raise ValueError("Missing empty buffer inventory after reuse")
    exports = scenarios / "com1-artifacts/exports"
    names = {"boot copy.efi", "bytes", "partial.incomplete", "retry", "zero"}
    if set(path.name for path in exports.iterdir()) != names:
        raise ValueError("Unexpected retained export inventory")
    retained = {name: digest(exports / name) for name in sorted(names)}
    if not retained["boot copy.efi"] == retained["retry"] == row["efi_sha256"]:
        raise ValueError("Recovered export differs from the boot image")
    retained["completion.log"] = producer_digest(scenarios / "program-streams/completion.log")
    row["retained"] = retained


def compare(rows):
    pairs = {(profile, target) for profile in PROFILES for target in PAIRS}
    if len(rows) != len(pairs) or {(r["profile"], r["target"]) for r in rows} != pairs:
        raise ValueError("Expected four distinct Q35 results")
    if any(r["outcome"] != "passed" for r in rows):
        raise ValueError("One or more Q35 suites failed")
    # Firmware allocation and device addresses can differ. Compare the
    # checked recovery outcomes and the bytes that must be invariant.
    for key in ("revision", "run", "efi_sha256", "disk_sha256", "alternate_disk_sha256",
                "program_sha256", "retained"):
        if not rows[0].get(key) or any(r.get(key) != rows[0][key] for r in rows):
            raise ValueError(f"Missing or differing Q35 {key}")


def suites(args, root, revision, manifest):
    # Match the serial matrix default. Parallel trials lost keyboard
    # edits and a recovery connection. Keep every failure and run the
    # remaining suites without retrying or extending any deadline.
    return [matrix.run_one(args, root, revision, profile, name, manifest[name])
            for name in ("q35-utm", "q35") for profile in PROFILES]


def main():
    inputs = Path("/inputs")
    manifest = json.loads((ROOT / "tools/qemu/ovmf.json").read_text())
    pins = json.loads((inputs / "revisions.json").read_text())
    args = Namespace(resources=inputs / "roms", timeout=600, short=False, preflight=False)
    for profile in PROFILES:
        setattr(args, "q35_" + profile, f"/opt/{profile}/qemu-system-x86_64")
    for name, (prefix, _) in PAIRS.items():
        setattr(args, prefix + "_code", inputs / name / "edk2-x86_64-code.fd")
        setattr(args, prefix + "_vars", inputs / name / "edk2-i386-vars.fd")

    root = Path(tempfile.mkdtemp(dir=BUILD, prefix="comparison-"))
    print("Evidence", root, flush=True)
    started = time.monotonic()
    summary = dict(pins, roms=ROMS, results=[])
    save(root, summary, "pending")
    try:
        verify_roms(args.resources)
        rows = suites(args, root, pins["Core"], manifest)
        for row in rows:
            result = {k: row[k] for k in ("profile", "target", "outcome", "seconds")}
            summary["results"].append(result)
            if row["outcome"] == "passed":
                try:
                    observations(root / row["profile"] / row["target"], row)
                    result.update({k: row[k] for k in ("frames_free", "empty_listings", "retained")})
                except (OSError, ValueError, KeyError) as error:
                    row.update(outcome="failed", error=str(error))
            if row["outcome"] != "passed":
                result.update(outcome="failed", error=row["error"])
        verify_roms(args.resources)
        compare(rows)
    except Exception as error:
        summary.update(seconds=time.monotonic() - started, error=str(error))
        save(root, summary, "failed")
        raise
    summary.update(seconds=time.monotonic() - started)
    save(root, summary, "passed")
    print("Four Q35 suites passed", summary["seconds"], "seconds")


if __name__ == "__main__":
    main()
