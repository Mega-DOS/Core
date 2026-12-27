"""test/q35/suite.py  |  Run and report the required Q35 boot scenarios.

Record a name only after the guest and its observations have passed.
The required inventory stays independent of the scenario execution.
See docs/test/regression.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from contextlib import contextmanager

from test.q35.coverage import BILLY, DMA, NATIVE, REQUIRED, validate_completed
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
from tools.qemu.engine import evidence


def run(guest, base, image, vga, directory, inputs, group, record):
    completed = []

    @contextmanager
    def scenario(name):
        print(f"\nQ35 scenario {name} starting", flush=True)
        try:
            yield
        except Exception as error:
            raise RuntimeError(f"Q35 scenario {name}: {error}") from error
        completed.append(name)
        print(f"Q35 scenario {name} passed", flush=True)

    groups = {"billy": (check_billy, BILLY), "native": (check_native, NATIVE),
              "dma": (check_dma, DMA)}
    if group in groups:
        check_group, required = groups[group]
        check_group(guest, base, vga, directory, scenario)
        validate_completed(completed, required)
        return

    inputs["scenarios"] = []
    evidence(record, inputs, [])
    check_billy(guest, base, vga, directory, scenario)
    with scenario("serial-startup"), guest(*base) as port:
        serial = check(port, directory / "handoff.txt")
    check_pci_refusals(guest, base, directory, scenario)
    check_serial_firmware(guest, base, scenario)
    check_missing_console(guest, base, image, vga, directory, scenario)
    with scenario("vga-startup"), guest(*base, extra=vga) as port:
        display = check_screen(port, directory, supported=True)
    small_vga = ("-device", "VGA,bus=pcie.0,addr=0x2,vgamem_mb=8")
    with scenario("vga-unsupported-window"), guest(*base, extra=small_vga) as port:
        check_screen(port, directory, supported=False)
    with scenario("keyboard-manual"), guest(*base, extra=vga) as port:
        display["keyboard_help"] = check_keyboard(port, directory)
        check_manual(port)
    with scenario("named-buffers"), guest(*base, extra=vga) as port:
        check_buffers(port, directory)
    with scenario("no-keyboard"), guest(*base, extra=(*vga, "-machine", "i8042=off")) as port:
        check_absent(port, directory)
        check_routes(port, keyboard=False, keyboard_present=False)
        if port.line(b"buffers").decode() != inventory(2097152):
            raise RuntimeError("Fresh guest inherited monitor buffers")
    with scenario("com1-recovery"), guest(*base, extra=vga) as port:
        check_recovery(port, directory)
    with scenario("com1-artifacts"), guest(*base, extra=vga) as port:
        check_artifacts(port, directory)
    check_dma(guest, base, vga, directory, scenario)
    check_native(guest, base, vga, directory, scenario)
    check_moved(guest, base, directory, scenario)
    with scenario("alternate-storage"):
        inputs["alternate_disk_sha256"] = check_alternate_storage(guest, base[:-1], image, directory)
    validate_completed(completed)
    inputs["scenarios"] = completed
    inputs["boots"] = {"serial": serial, "vga": display}
    evidence(record, inputs, [serial["prompt"], display["prompt"]])
    print(f"Q35  {len(completed)} required scenarios passed")
