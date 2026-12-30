"""test/q35/suite.py  |  Run and report the required Q35 boot scenarios.

Record a name only after the guest and its observations have passed.
The required inventory stays independent of the scenario execution.
See docs/test/regression.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from contextlib import contextmanager
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from test.q35.coverage import BILLY, DMA, NATIVE, inventory_for, validate_completed
from test.q35.execution.check_native import check_native
from test.q35.monitor.check_artifacts import check_artifacts
from test.q35.monitor.check_billy import check_billy
from test.q35.monitor.check_buffers import check_buffers, inventory
from test.q35.monitor.check_keyboard import check_absent, check_keyboard
from test.q35.monitor.check_manual import check_manual
from test.q35.monitor.check_recovery import check_recovery
from test.q35.monitor.check_screen import check_screen
from test.q35.startup.check_apic import check_routes
from test.q35.startup.check_board import check_missing_console, check_pci_refusals, check_serial_firmware
from test.q35.startup.check_guest import check
from test.q35.storage.check_dma import check_dma
from test.q35.storage.check_variants import check_alternate_storage, check_moved
from tools.qemu.engine import engine_profile, evidence


def run(guest, base, image, vga, directory, inputs, group, record, *,
        evidence_dir=None, build_output=None):
    profile = engine_profile(inputs.get("version", ""))
    if profile:
        inputs["engine_profile"] = profile
    if profile == "qemu11" and group in ("full", "dma"):
        inputs["unavailable_scenarios"] = ["iommu-no-dma-drain"]
        print("Q35  iommu-no-dma-drain unavailable on QEMU 11. Checking caching mode separately.")
    completed = []
    started = set()
    current_output = None
    if evidence_dir is not None:
        scenarios = evidence_dir / "scenarios"
        scenarios.mkdir()
    if record:
        # Reserve only a new path. Even a failed scenario leaves the exact
        # boot inputs, with the checked markers and coverage still empty.
        with record.open("x") as stream:
            json.dump(dict(inputs, scenarios=[], markers=[]), stream)

    @contextmanager
    def scenario(name):
        nonlocal current_output
        if name in started:
            raise RuntimeError(f"Q35 scenario {name} already started")
        started.add(name)
        output = directory
        if evidence_dir is not None:
            output = scenarios / name
            output.mkdir()
            (output / "start.json").write_text(json.dumps({"scenario": name}))
            current_output = output
        print(f"\nQ35 scenario {name} starting", flush=True)
        result = {"outcome": "passed"}
        try:
            yield output
        except BaseException as error:
            result = {"outcome": "failed" if isinstance(error, Exception) else "interrupted",
                      "error": str(error)}
            if isinstance(error, Exception):
                raise RuntimeError(f"Q35 scenario {name}: {error}") from error
            raise
        finally:
            if evidence_dir is not None:
                (output / "result.json").write_text(json.dumps(result))
                current_output = None
        completed.append(name)
        print(f"Q35 scenario {name} passed", flush=True)

    def launch(*arguments, **options):
        if evidence_dir is not None:
            if current_output is None:
                raise RuntimeError("Launch Q35 inside a named scenario")
            options["evidence_dir"] = current_output
        return guest(*arguments, **options)

    if group == "native":
        check_native(launch, base, vga, scenario,
                     build_output=build_output, program_hashes={})
        validate_completed(completed, NATIVE)
        return

    groups = {"billy": (check_billy, BILLY), "dma": (check_dma, DMA)}
    if group in groups:
        check_group, required = groups[group]
        options = {"profile": profile} if group == "dma" else {}
        check_group(launch, base, vga, scenario, **options)
        validate_completed(completed, inventory_for(profile, required))
        return

    program_hashes = {}
    check_billy(launch, base, vga, scenario)
    with scenario("serial-startup") as output, launch(*base) as port:
        serial = check(port, output / "handoff.txt")
    check_pci_refusals(launch, base, scenario)
    check_serial_firmware(launch, base, scenario)
    check_missing_console(launch, base, image, vga, scenario)
    with scenario("vga-startup") as output, launch(*base, extra=vga) as port:
        display = check_screen(port, output, supported=True)
    small_vga = ("-device", "VGA,bus=pcie.0,addr=0x2,vgamem_mb=8")
    with scenario("vga-unsupported-window") as output, launch(*base, extra=small_vga) as port:
        check_screen(port, output, supported=False)
    with scenario("keyboard-manual") as output, launch(*base, extra=vga) as port:
        display["keyboard_help"] = check_keyboard(port, output)
        check_manual(port, build_output)
    with scenario("named-buffers") as output, launch(*base, extra=vga) as port:
        check_buffers(port, output)
    with scenario("no-keyboard") as output, launch(*base, extra=(*vga, "-machine", "i8042=off")) as port:
        check_absent(port, output)
        check_routes(port, keyboard=False, keyboard_present=False)
        if port.line(b"buffers").decode() != inventory(2097152):
            raise RuntimeError("Fresh guest inherited monitor buffers")
    with scenario("com1-recovery") as output, launch(*base, extra=vga) as port:
        check_recovery(port, output)
    with scenario("com1-artifacts") as output, launch(*base, extra=vga) as port:
        check_artifacts(port, output, build_output=build_output, retain_exports=evidence_dir is not None)
    check_dma(launch, base, vga, scenario, profile=profile)
    check_native(launch, base, vga, scenario,
                 build_output=build_output, program_hashes=program_hashes)
    check_moved(launch, base, scenario)
    with scenario("alternate-storage") as output:
        inputs["alternate_disk_sha256"] = check_alternate_storage(launch, base[:-1], image, output)
    validate_completed(completed, inventory_for(profile))
    inputs["scenarios"] = completed
    inputs["boots"] = {"serial": serial, "vga": display}
    inputs["program_sha256"] = program_hashes
    if record:
        with TemporaryDirectory(dir=record.parent) as work:
            staged = Path(work) / record.name
            evidence(staged, inputs, [serial["prompt"], display["prompt"]])
            staged.replace(record)
    print(f"Q35  {len(completed)} required scenarios passed")
