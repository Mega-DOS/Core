"""test/q35/execution/check_grid.py  |  Send a host grid to a protected Q35 application.

Use ordinary monitor input and output buffers. On separate boots check
live COM1 recovery without a usable display. See executive/docs/README.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import tempfile

from monitor.tools.artifacts import NAK, begin, export, upload
from test.host.test_grid import PAIR, build_surface, exercise
from test.q35.execution.check_streams import command, install
from test.q35.monitor.check_buffers import check_bytes, inventory
from test.q35.monitor.check_screen import check_screen
from test.q35.startup.check_guest import HELP, banner, check_status, require
from test.regression import PC, PAIRS, firmware, verify_pair
from tools.build.disk import disk_image
from tools.build.ports import BUILD, ROOT, check_efi
from tools.qemu.engine import PROFILES, check_engine, describe, resolve
from tools.qemu.q35 import STANDARD_VGA, guest


def application(port, folder, label, data, status=0, capacity=8):
    """Export the reply from this run, including a failed writer's exact prefix."""
    source = "-"
    if data is not None:
        source = "SIZE"
        (folder / f"{label}.input").write_bytes(data)
        command(port, f"create SIZE {max(1, len(data))}")
        upload(port, source, data)
    command(port, f"create CELL {capacity}")
    loss = "Output incomplete\r\n" if status else ""
    command(port, f"run GRID {source} CELL", f"Running\r\n{loss}User CS 33  exit {status}")
    if status:
        command(port, "save CELL", "Incomplete output. Use dump")
    path, _ = export(port, "CELL", folder / f"{label}.output", diagnostic=bool(status))
    command(port, "drop CELL")
    if data is not None:
        check_bytes(port, source, data)
        command(port, "drop SIZE")
    return path.read_bytes()


def grids(port, folder, owner, expected, program_hash):
    # Verify the recovery screen independently of the new host surface.
    # Only the measured pixel dimensions cross over, never the framebuffer.
    mode = check_screen(port, folder, supported=True)["gop"]
    w, h = mode["width"], mode["height"]
    require((w, h) == (expected["width"], expected["height"]), "Unexpected GOP mode")
    image = install(port, PC.output / "grid.exe", "GRID", {})
    require(sha256(image).hexdigest() == program_hash, "GRID changed between boots")

    for label, data, status in (("absent", None, 1), ("short", b"\1", 2),
                                ("extra", PAIR.pack(80, 25) + b"!", 2),
                                ("small", PAIR.pack(79, 25), 2)):
        require(application(port, folder, label, data, status) == b"", f"{label} produced output")

    results = []
    for label, width, height, enlarge in (("default", w, h, False), ("large", w, h, True),
                                         ("minimum", 640, 400, False)):
        def run(report):
            if label == "default":
                prefix = application(port, folder, "full", report, status=3, capacity=7)
                require(len(prefix) == 7, "Missing short output")
            reply = application(port, folder, label, report)
            if label == "default":
                require(reply[:7] == prefix, "Retry changed the confirmed prefix")
            return reply

        measured = exercise(owner, width, height, enlarge, run)
        require(measured is not None, "Missing workstation grid")
        columns, rows, scale = measured
        print(f"GRID  {label} {width}x{height} -> {columns}x{rows} at {scale}x, "
              f"painted ({columns-1},{rows-1}) on host")
        results.append(measured)
    wanted = {(1280, 800): [(160, 50, 1), (80, 25, 2)],
              (800, 600): [(100, 37, 1), (100, 37, 1)]}
    require(results == wanted[w, h] + [(80, 25, 1)], "Wrong grid or scale")
    check_bytes(port, "GRID", image)
    command(port, "drop GRID")
    return dict(gop=mode, host_grids=results)


def serial(port, folder, unsupported):
    ready = banner(port)
    status = port.line(b"status").decode()
    require("GOP " not in status, "Unexpected mapped display")
    # The page walk expects no video pages. For a rejected card it also
    # verifies the actual 8 MiB aperture through QMP.
    check_status(port, ready, status, 0 if unsupported else None)
    require(port.send_break() == b"BREAK\r\n*", "No BREAK prompt")
    require(port.line(b"help").decode() == HELP, "Missing serial help")

    command(port, "create CUT 10")
    begin(port, b"LOAD", "CUT", False)
    port.execute("chardev-send-break", id="com1")
    port.expect(NAK)
    port.recover()
    command(port, "save CUT", "Incomplete output. Use dump")
    command(port, "drop CUT")
    command(port, "create RAW 256")
    upload(port, "RAW", bytes(range(256)))
    path, _ = export(port, "RAW", folder / "raw.bin")
    require(path.read_bytes() == bytes(range(256)), "COM1 changed raw bytes")
    command(port, "drop RAW")
    require(port.line(b"help").decode() == HELP, "Lost prompt after reconnect")
    print("COM1  no surface, BREAK, interrupted LOAD, reconnect and 256 raw bytes passed")
    return dict(status=status, raw_sha256=sha256(path.read_bytes()).hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--q35-qemu10")
    parser.add_argument("--q35-qemu11", required=True)
    parser.add_argument("--resources", type=Path, required=True)
    for prefix, _ in PAIRS.values():
        parser.add_argument(f"--{prefix}-code")
        parser.add_argument(f"--{prefix}-vars")
    args = parser.parse_args()

    root = Path(tempfile.mkdtemp(prefix="grid-", dir=BUILD))
    print("Grid evidence", root)
    owner = build_surface(root)
    image = (PC.output / "monitor.efi").read_bytes()
    check_efi(image, PC.cpu, "monitor.efi")
    disk = disk_image(image)
    program_hash = sha256((PC.output / "grid.exe").read_bytes()).hexdigest()
    manifest = json.loads((ROOT / "tools/qemu/ovmf.json").read_text())
    rejected = ("-device", "VGA,bus=pcie.0,addr=0x2,vgamem_mb=8")
    for profile in PROFILES:
        for target in PAIRS:
            case = root / profile / target
            case.mkdir(parents=True)
            pair = firmware(args, target)
            verify_pair(pair, manifest[target])
            engine = resolve(PC.cpu.arch, case, getattr(args, "q35_" + profile),
                             args.resources, *pair)
            inputs = describe(engine, image, disk)
            check_engine(inputs["version"], profile)
            (case / "inputs.json").write_text(json.dumps(dict(inputs, grid_sha256=program_hash)))
            for name, extra in (("application", STANDARD_VGA), ("absent", ()), ("unsupported", rejected)):
                folder = case / name
                folder.mkdir()
                print(profile, target, name, flush=True)
                with guest(*engine, disk, extra=extra, evidence_dir=folder) as port:
                    if name == "application":
                        result = grids(port, folder, owner, manifest[target], program_hash)
                    else:
                        result = serial(port, folder, name == "unsupported")
                    require(port.line(b"buffers").decode() == inventory(2097152), "Buffer leak")
                (folder / "passed.json").write_text(json.dumps(result, indent=2))
    print("GRID and serial recovery passed on both engines and both firmware pairs")


if __name__ == "__main__":
    main()
