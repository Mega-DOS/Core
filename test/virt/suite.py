"""test/virt/suite.py  |  Check native startup twice and the bad handoff once.

Each ArmVirt guest gets new firmware state. See ../../docs/test/regression.md.

Copyright (c) 2026 Mega-DOS contributors. Co-authored with OpenAI Codex.
MIT, see LICENSE.
"""

from hashlib import sha256
import json

from test.virt.checkpoint import SUCCESS, REFUSAL, report
from test.virt.entry import BootTrace, entry_points, stages
from test.virt.protection import Snapshot, require
from tools.build.disk import disk_image
from tools.qemu.engine import resolve, describe, evidence

SCENARIOS = ("checkpoint-1", "checkpoint-2", "invalid-handoff")


def verify_attempts(output, folder, record):
    """Bind both full-suite readers to the raw captures from this run."""
    attempts = record.get("attempts")
    require(isinstance(attempts, list) and len(attempts) == 3 and record.get("scenarios") == list(SCENARIOS),
            "Missing Arm attempt evidence")
    disk = disk_image((output / "checkpoint.efi").read_bytes(), "aarch64")
    require(sha256(disk).hexdigest() == record["disk_sha256"], "mismatched Arm startup disk")
    sector = disk[512:1024]
    del disk
    for index, (name, attempt) in enumerate(zip(SCENARIOS, attempts)):
        negative = name == "invalid-handoff"
        path = folder / name
        image = (output / ("invalid.efi" if negative else "checkpoint.efi")).read_bytes()
        points = entry_points(image, protected=not negative)
        serial = (path / "serial.log").read_bytes()
        trace = (path / "entry.trace").read_bytes()
        prefix = "invalid_" if negative else ""
        require(attempt == json.loads((path / "progress.json").read_text())
                and attempt["outcome"] == "passed" and attempt["scenario"] == name
                and attempt["efi_sha256"] == record[prefix + "efi_sha256"] == sha256(image).hexdigest()
                and attempt["disk_sha256"] == record[prefix + "disk_sha256"]
                and attempt["trace_sha256"] == sha256(trace).hexdigest()
                and attempt["serial_sha256"] == sha256(serial).hexdigest()
                and attempt["pcs"] == points, "mismatched attempt")
        watch = BootTrace(path, points, attempt["timeout_seconds"],
                          snapshot=None if negative else Snapshot(path, image, sector))
        watch.cpu = trace
        watch.record.update(stages(serial, trace, points))
        watch.require_complete()
        mtree = None if negative else record["machine_maps"][index]
        marker = report(serial, negative, mtree=mtree)
        require(marker.decode("ascii") == record["markers"][index], "mismatched marker")
        if not negative:
            require(watch.snapshot.verify(watch, marker, mtree) == attempt["protection"],
                    "mismatched protection evidence")


def run(port, args, boot):
    images = [port.output / "checkpoint.efi"]
    if args.negative:
        images.append(port.output / "invalid.efi")
    images_to_boot = []
    for path in images:
        data = path.read_bytes()
        images_to_boot.append((path, data, entry_points(data, protected=path.name == "checkpoint.efi")))

    engine = resolve(port.cpu.arch, port.output, args.qemu,
                     args.resources, args.code, args.vars)
    boots, attempts = [], []
    for path, data, points in images_to_boot:
        negative = path.name == "invalid.efi"
        disk = disk_image(data, port.cpu.arch)
        if negative:
            inputs.update(invalid_efi_sha256=sha256(data).hexdigest(),
                          invalid_disk_sha256=sha256(disk).hexdigest())
            print("Invalid handoff EFI", inputs["invalid_efi_sha256"], "disk", inputs["invalid_disk_sha256"])
        else:
            inputs = describe(engine, data, disk)
        evidence(args.record, dict(inputs, attempts=attempts), [])
        for name in (SCENARIOS[2:] if negative else SCENARIOS[:2]):
            print(f"Arm scenario {name} starting", flush=True)
            folder = args.evidence_dir.resolve() / name
            folder.mkdir()
            hashes = dict(efi_sha256=sha256(data).hexdigest(), disk_sha256=sha256(disk).hexdigest())
            snapshot = None if negative else Snapshot(folder, data, disk[512:1024])
            watch = BootTrace(folder, points, args.timeout, snapshot=snapshot, scenario=name, **hashes)
            attempts.append(watch.record)
            try:
                with watch:
                    serial, mtree = boot(*engine, disk, args.timeout,
                                         terminals=(SUCCESS, REFUSAL, b"MD-CORE ARM TAKEOVER REFUSED\r\n"),
                                         evidence_dir=folder, watch=watch)
                    observation = dict(scenario=name, machine_map=mtree, **hashes)
                    (folder / "observation.json").write_text(json.dumps(observation, indent=2) + "\n")
                    serial = report(serial, negative, mtree=mtree)
                    watch.require_complete()
                    if not negative and b"\r\nNative EL1 " not in serial:
                        raise ValueError("PL011 exception level differs from CPU trace")
                    if not negative:
                        observation["protection"] = snapshot.verify(watch, serial, mtree)
                        watch.record["protection"] = observation["protection"]
                    observation["marker"] = serial.decode("ascii")
                    (folder / "checkpoint.json").write_text(json.dumps(observation, indent=2) + "\n")
                    watch.record.update(outcome="passed", terminal="refusal" if negative else "checkpoint")
            finally:
                # An incomplete suite keeps earlier observations, but no
                # checked marker inventory until every boot has passed.
                evidence(args.record, dict(inputs, attempts=attempts), [])
            print(f"Arm scenario {name} passed", flush=True)
            boots.append((serial.decode("ascii"), mtree))
    # Keep evidence paired until serialization. All runner reports expose
    # ordered markers, but only successful Arm boots have a matching map.
    markers = [serial for serial, _ in boots]
    machine_maps = [mtree for _, mtree in boots if mtree is not None]
    evidence(args.record, dict(inputs, attempts=attempts, machine_maps=machine_maps,
                               scenarios=SCENARIOS[:len(boots)]), markers)
    for marker in markers:
        print(marker, end="")
