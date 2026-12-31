"""test/two_source.py | Repeat a production C link on two fresh Q35 boots.

Only the live observer can establish a result. See docs/test/two-source.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

import argparse
from hashlib import sha256
from pathlib import Path
from secrets import token_hex
from tempfile import mkdtemp

from test.compiler import artifact
from test.guest.probes.two_source import REFUSALS, SOURCES
from test.native_objects import TOOLS as OBJECT_TOOLS
from test.q35.execution.check_two_source import WINDOWS, observe
from test.q35.execution.toolchain import identity
from test.q35.startup.check_guest import require
from test.regression import REPORTS, save, verify_pair
from test.self_host import checked_source, checkout, prepare_machine
from test.toolchain import LOCK, TOOLS as SEEDS
from tools.build.ports import ROOT
from tools.qemu.engine import check_engine
from tools.qemu.q35 import STANDARD_VGA, guest

# The published compiler revision contains byte-identical #24 tools.
# Keep the older assembly-only qualification on its own clean revision.
REVISION = "94743ce83a9f0bf731bce2671b33a26fcac2fd4c"
TOOLS = {k: dict(pin, buildchain=REVISION) for k, pin in OBJECT_TOOLS.items()}
SOURCE = dict(bytes=21763, sha256="a9a98e3f03df0e7919e0156c686ba1d3a3947547fda72ec3c63e494470eed7da")
COMPILER = {
    "CC": dict(bytes=130230, sha256="2fab3a71612429b7d1d0ca4dc97d7b600b3e4dad1143562e455193fb18567335"),
    "AS": dict(bytes=31903, sha256="d319fad2e6dbd47983ca91f5c69769fc7f9290bd0cf037ccb4334e820f754823"),
    "LD": dict(bytes=26112, sha256="45881f5c85838e05393f47ae92aff812cf8684e15a67369d897cbe6c9fb16c82"),
}


def admit(build, revision, pins, folder):
    require(checkout(build) == (revision, False), f"Expected clean Buildchain {revision} in {build}")
    folder.mkdir()
    images, manifests = {}, {}
    for name, pin in pins.items():
        images[name], manifests[name] = artifact(build/".build"/pin["experiment"], folder/name, pin)
    return images, manifests


def run(args, profile, folder, row, seeds, tools, source):
    folder.mkdir()
    row.update(engine_profile=profile, challenge="C"+token_hex(7))
    machine_args = argparse.Namespace(engine_profile=profile, qemu=getattr(args, profile),
                                      resources=args.resources, code=None, vars=None)
    machine, disk = prepare_machine(machine_args, folder, row)
    save(folder, row, "pending")
    with guest(*machine, disk, extra=STANDARD_VGA, evidence_dir=folder) as port:
        observe(port, folder, row, seeds, tools, source, COMPILER)
    verify_pair((machine.code, machine.variables), row["firmware"])
    row["serial"] = check_fresh(folder, row)
    row["products"] = {name: identity(data) for name, data in products(folder).items()}
    print(profile, "returned 42 then 43, recovered", row["final"]["free"], "frames")


def check_fresh(folder, row):
    serial = (folder/"com1.bin").read_bytes()
    challenge = b"\r\n" + row["challenge"].encode() + b" "
    require(serial.count(challenge) == 1, "Stale or mixed COM1 evidence")
    require(serial.endswith(row["empty"].encode()), "Missing final buffer inventory")
    # With these pinned inputs the three seeds, CC source and replacement
    # AS and LD are the only large transfers. Every other LOAD is a C unit.
    require(serial.count(b"READY LOAD FRAMES\r\n") == 6 and
            serial.count(b"READY LOAD\r\n") == len(SOURCES), "Unexpected serial upload count")
    cursor = serial.index(challenge)
    require(serial.count(b"\r\nUser CS 33  exit ") == len(row["commands"]), "Wrong exit count")
    for command in row["commands"]:
        reply = command["run_reply"].encode()
        match = serial.find(reply, cursor)
        require(match >= 0, f"Missing serial reply for {command['command']}")
        cursor = match + len(reply)
    return identity(serial)


def product_names():
    # Require the same complete set even if a file is absent on both boots.
    yield from ("compiler/" + name for name in
                ("source.c", "unit.s", "unit.obj", "unit.exe", "CC.log", "AS.log", "LD.log"))
    for k in "AHDULR":
        yield from (k + ext for ext in (".c", ".s", ".obj", ".cc.log", ".as.log"))
    yield from (key + ".tx" for key in WINDOWS)
    for label in ("first", "edit", "retry", "retry-edit"):
        yield from (label + ext for ext in (".mdl", ".ld.log", ".exe"))
    for label, _, _ in REFUSALS:
        yield from (label + ext for ext in (".mdl", ".ld.log", ".exe.incomplete"))
    yield from ("bad-role.c", "role.s.incomplete", "short.s.incomplete", "role.cc.log",
                "short.cc.log", "A.after-edit", "U.retained", "L.retained")
    yield from (k + ".retained" for k in ("A.C", "H.C", "A.O", "H.O", "D.O", "GOOD", "EDIT"))


def products(folder):
    return {name: (folder/name).read_bytes() for name in sorted(product_names())}


def comparable(value):
    if isinstance(value, list):
        return [comparable(v) for v in value]
    if isinstance(value, dict):
        return {k: comparable(v) for k, v in value.items() if not k.endswith("_ms")}
    return value


def compare(folder, runs):
    """Compare only in-memory results of this invocation and their original files."""
    first, second = runs["qemu10"], runs["qemu11"]
    require(first["challenge"] != second["challenge"], "Reused guest evidence")
    outputs = {}
    for profile, row in runs.items():
        require(row.get("outcome") == "passed", f"Incomplete {profile} run")
        require(row["engine_profile"] == profile, "Wrong engine report")
        check_engine(row["qemu_version"], profile)
        require(set(row["handoffs"]) == set(WINDOWS) and set(row["units"]) == set("AHDULR"),
                "Incomplete handoffs")
        exits = {k: v.get("exit") for k, v in row["links"].items()}
        require(exits == {"first": 42, "edit": 43, "retry": 42, "retry-edit": 43,
                          **{k: None for k, _, _ in REFUSALS}}, "Incomplete guest links")
        require(row["initial"]["owned"] == 0 and
                dict(row["final"], peak=row["initial"]["peak"]) == row["initial"],
                "Outstanding guest frames")
        require(check_fresh(folder/profile, row) == row["serial"], "Changed serial evidence")
        outputs[profile] = products(folder/profile)
        require(row["products"] == {k: identity(v) for k, v in outputs[profile].items()},
                f"{profile} changed products")
    for key in ("monitor_sha256", "disk_sha256", "machine", "firmware", "builds", "commands",
                "handoffs", "units", "links", "initial", "final", "empty", "peak_buffer_bytes",
                "direct_buffer_bytes"):
        require(comparable(first[key]) == comparable(second[key]), f"Engine disagreement on {key}")
    left, right = outputs["qemu10"], outputs["qemu11"]
    require(left == right, "Different guest output bytes")
    listing = "".join(f"{sha256(data).hexdigest()}  {name}\n" for name, data in left.items())
    return dict(files=len(left), sha256=sha256(listing.encode()).hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--buildchain", type=Path, required=True)
    parser.add_argument("--stage0", type=Path, required=True)
    parser.add_argument("--qemu10")
    parser.add_argument("--qemu11", required=True)
    parser.add_argument("--resources")
    parser.add_argument("--evidence-root", type=Path, default=REPORTS)
    args = parser.parse_args()
    args.evidence_root.mkdir(parents=True, exist_ok=True)
    folder = Path(mkdtemp(prefix="two-source-", dir=args.evidence_root)).resolve()
    print("Two-source C evidence", folder, flush=True)
    record = dict(buildchain=REVISION, stage0=LOCK["revision"], compiler_source=SOURCE,
                  inputs={k: identity(v) for k, v in SOURCES.items()}, runs={})
    try:
        record["core"], record["dirty"] = checkout(ROOT)
        seeds, record["seeds"] = admit(args.stage0, LOCK["revision"], SEEDS, folder/"seeds")
        tools, record["tools"] = admit(args.buildchain, REVISION, TOOLS, folder/"tools")
        source = checked_source(args.buildchain/"compiler/cc.c", SOURCE, "production CC")
        for profile in ("qemu10", "qemu11"):
            row = record["runs"][profile] = {}
            save(folder, record, "pending")
            try:
                run(args, profile, folder/profile, row, seeds, tools, source)
            except Exception as exc:
                save(folder/profile, dict(row, error=str(exc)), "failed")
                raise
            row["outcome"] = "passed"
            save(folder/profile, row, "passed")
        record["comparison"] = compare(folder, record["runs"])
    except Exception as exc:
        save(folder, dict(record, error=str(exc)), "failed")
        raise
    save(folder, record, "passed")
    print("Two-source C passed", record["comparison"])


if __name__ == "__main__":
    main()
