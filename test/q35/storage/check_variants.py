"""test/q35/storage/check_variants.py  |  Vary the NVMe identity and PCI layout.

Check actual aperture placement and routing before the native driver and
GO, and verify that an alternate namespace can boot and serve reads.
See docs/test/regression.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from hashlib import sha256
import re

from test.q35.monitor.check_billy import check_go
from test.q35.monitor.check_screen import compare, video_bytes
from test.q35.startup.check_apic import check_routes
from test.q35.startup.check_guest import (banner, check_status, nvme_requester, pci_function,
                                         region_range, require)
from test.q35.storage.check_dma import EVENTS, check_memory, check_trace, trace_options
from test.q35.storage.check_driver_dma import msix_pages
from test.q35.storage.check_storage import check_driver, check_read
from tools.build.disk import disk_image


def check_alternate_storage(guest, engine, image, directory):
    """Boot a distinct controller identity, namespace and GPT layout."""
    serial, nsid, eui64 = "MD0001-ALT-123456789", 7, 0x0123456789abcdef
    disk = disk_image(image, alternate=True)
    digest = sha256(disk).hexdigest()
    trace = directory / "alternate-storage.trace"
    extra = trace_options(trace, EVENTS)
    print(f"\nAlternate GPT disk  {len(disk)} bytes  SHA-256 {digest}")
    with guest(*engine, disk, extra=extra, nvme_serial=serial, nvme_nsid=nsid,
               nvme_eui64=eui64) as port:
        banner(port)
        status = port.line(b"status").decode()
        answer, unit = check_memory(port, status, serial=serial)
        check_trace(trace.read_text(), answer, nvme_requester(port), unit)
        path = re.search(rb"^Device path ([0-9A-F]+)\r$", port.line(b"map"), re.M)
        # The NVMe node stores a little-endian NSID followed by the exact
        # eight EUI bytes returned by Identify Namespace.
        node = bytes.fromhex("03 17 10 00") + nsid.to_bytes(4, "little") + eui64.to_bytes(8, "big")
        require(path and node in bytes.fromhex(path[1].decode()), "Wrong firmware namespace path")
        check_driver(port, serial=serial, nsid=nsid, blocks=len(disk) // 512)
        check_read(port, disk)
    return digest


def check_moved(guest, base, directory, scenario):
    # On the last launch OVMF receives a different 64-bit allocation
    # budget and QEMU needs enough private MSI-X state for 513 vectors.
    # Confirm both changes independently before counting the launch.
    for slot, screen in ((3, 2), (1, 4), (3, 4), (1, 2)):
        name = f"moved-{slot}-{screen}"
        options = ["-device", f"VGA,bus=pcie.0,addr={screen:#x},vgamem_mb=16"]
        alternate = (slot, screen) == (1, 2)
        if alternate:
            options.extend(["-fw_cfg", "name=opt/ovmf/X-PciMmio64Mb,string=16384",
                            "-global", "nvme.msix_qsize=513"])
        with scenario(name) as output:
            trace = output / f"{name}.trace"
            options.extend(trace_options(trace, EVENTS))
            with guest(*base, nvme_slot=slot, extra=options) as port:
                ready = banner(port)
                status = port.line(b"status").decode()
                video = video_bytes(port)
                sid = nvme_requester(port)
                require(sid == slot << 3 and pci_function(port, "VGA").requester == screen << 3,
                        "QEMU did not place the expected PCI endpoints")
                check_status(port, ready, status, video)
                aperture = region_range(port, "nvme-bar0")
                if not alternate:
                    ordinary = aperture
                else:
                    _, _, private = msix_pages(port, pci_function(port, "NVMe").configuration, *aperture)
                    require(aperture[0] != ordinary[0] and aperture[1] > ordinary[1] and len(private) > 2,
                            "Expected an alternate NVMe BAR and larger MSI-X allocation")
                    print(f"BAR    alternate {aperture[0]:X} size {aperture[1]:X} private {len(private)}")
                compare(port, output / f"{name}.png", ready + "status\r\n" + status)
                answer, unit = check_memory(port, status)
                # Capture just the native probe before any driver commands.
                check_trace(trace.read_text(), answer, sid, unit)
                memory_map = port.line(b"map").decode()
                check_routes(port, keyboard=True, memory_map=memory_map)
                require("UEFI type" in memory_map and "Device path " in memory_map, "Missing boot map")
                print(name, status, memory_map)
                check_driver(port)
                check_read(port, base[-1])
                check_go(port, status=status, video=video)
                print(f"PCI    NVMe 00:{slot:02x}.0 VGA 00:{screen:02x}.0 through BREAK, READ and GO")
