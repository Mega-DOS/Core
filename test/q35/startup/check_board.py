"""test/q35/startup/check_board.py  |  Vary Q35 console and PCI fixtures.

For each serial refusal, check the same terminal COM1 contract and verify
that firmware used NVMe without native takeover. See docs/test/regression.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from pathlib import Path
import tempfile

from test.q35.monitor.check_screen import check_no_serial
from test.q35.startup.check_guest import require
from test.q35.startup.refusal import check_refusal
from test.q35.storage.check_dma import EVENTS, check_before_takeover, trace_options
from tools.qemu.q35 import COM1_BASE


def check_pci_refusals(guest, base, directory, scenario):
    for name, arguments, options, fixture, count, reason in (
        ("pci-extra-xhci", ("-device", "qemu-xhci,addr=0x3"), {},
         "dev: qemu-xhci,", 1, "unsupported PCI device"),
        ("pci-second-nvme", ("-device", "nvme,serial=MD0002,addr=0x4"), {"nvme_slot": 3},
         "dev: nvme,", 2, "unsupported PCI device"),
        ("pci-unsupported-bridge", ("-device", "pcie-root-port,addr=0x4,chassis=1"), {"nvme_slot": 3},
         "dev: pcie-root-port,", 1, "unsupported PCI device"),
        ("pci-nvme-extra-decoder", ("-global", "nvme.cmb_size_mb=1"), {},
         "cmb_size_mb = 1", 1, "NVMe BAR type"),
    ):
        with scenario(name) as output:
            trace = output / f"{name}.trace"
            extra = (*arguments, *trace_options(trace, EVENTS))
            with guest(*base, extra=extra, **options) as port:
                tree = port.hmp("info qtree")
                require(tree.count(fixture) == count, f"Expected QEMU device evidence for {fixture!r}")
                check_refusal(port, reason)
            check_before_takeover(trace)


def check_serial_firmware(guest, base, scenario):
    # QEMU supplies the SDT header and checksum. The SPCR payload describes
    # a byte-spaced 16550 and the monitor's 115200 8N1 format.
    body = bytearray(44)
    body[4:8] = bytes((1, 8, 0, 1))  # System I/O, 8 bits, bit offset zero, byte access
    body[16] = 1  # legacy PIC interrupt
    body[22] = 7  # 115200 bps
    body[24] = 1  # one stop bit
    body[28:32] = b"\xff" * 4  # no PCI device or vendor ID
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "spcr"
        extra = ("-acpitable", f"sig=SPCR,rev=2,data={path}")
        for name, address, irq in (("spcr-com1", COM1_BASE, 4), ("spcr-com2-refusal", 0x2f8, 3)):
            with scenario(name):
                body[8:16] = address.to_bytes(8, "little")
                body[17] = irq
                path.write_bytes(body)
                with guest(*base, extra=extra) as port:
                    if address == COM1_BASE:
                        require(port.ready().endswith(b"COM1  BREAK armed\r\n*"),
                                "Matching SPCR did not arm COM1")
                        print("ACPI   matching SPCR, COM1 armed")
                    else:
                        # Verify the real UART differs from the advertised
                        # port before asking why startup refused the table.
                        serial = port.io_regions().get("serial")
                        require(serial == [(COM1_BASE, COM1_BASE + 7)]
                                and int.from_bytes(path.read_bytes()[8:16], "little") == 0x2f8,
                                "Expected a COM1 machine with a COM2 SPCR")
                        print("QMP    COM1 present, SPCR advertises COM2")
                        check_refusal(port, "Q35 console resources")


def check_missing_console(guest, base, image, vga, directory, scenario):
    for name, options in (("no-com1-vga", vga), ("no-com1-headless", ())):
        with scenario(name) as output, guest(*base, extra=options, serial_present=False) as port:
            check_no_serial(port, image, output / "no-serial.png" if options else None)
