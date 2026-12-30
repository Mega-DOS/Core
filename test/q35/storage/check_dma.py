"""test/q35/storage/check_dma.py  |  Cross-check the guest's DMA evidence on Q35.

Use separate observations from the COM1 transcript, physical memory and
the pinned QEMU trace. All boots use a private snapshot. See docs/tools/README.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

import re

from test.q35.startup.check_guest import (banner, check_status, check_vtd, nvme_requester, physical,
                         require, vtd_aperture)
from test.q35.monitor.check_screen import compare, video_bytes
from test.q35.startup.refusal import check_refusal
from test.q35.startup.check_apic import check_handoff
from test.q35.storage.check_driver_dma import check_driver_dma
from test.q35.storage.check_storage import statistics

PAGE = 4096
TAKEOVER_EVENTS = ("vtd_dmar_enable", "vtd_dmar_fault", "vtd_iotlb_page_update",
                   "vtd_reg_write", "pci_nvme_mmio_stopped")
EVENTS = (*TAKEOVER_EVENTS, "pci_nvme_identify_ctrl", "pci_nvme_enqueue_req_completion")


def check_before_takeover(trace):
    events = trace.read_text()
    require("pci_nvme_identify_ctrl" in events, "Missing firmware NVMe Identify before refusal")
    require(not any(event in events for event in TAKEOVER_EVENTS),
            "Refusal reached native NVMe stop or VT-d setup")


def check_memory(port, status, *, serial="MD0001", image_status=None):
    unit = vtd_aperture(port)
    require(f"VT-d unit {unit.base:X}  IOTLB {unit.iotlb:X}  fault {unit.fault:X}\r\nVT-d root "
            in status, "STATUS does not match QMP VT-d aperture")

    # Require two valid write faults (reason 05) for the QMP requester.
    # The PASID field is unused on this legacy path, so ignore its value.
    match = re.search(
        r"VT-d root ([0-9A-F]+)  requester ([0-9A-F]+)  RAM mappings cleared\r\n"
        rf"Identify {re.escape(serial)}  allowed write ([0-9A-F]+)\r\n"
        r"Outside buffer ([0-9A-F]+)  fault ([0-9A-F]+)  4 KiB intact\r\n"
        r"After revoke   ([0-9A-F]+)  fault ([0-9A-F]+)  4 KiB intact\r\n", status)
    require(match, "Missing DMA records")
    root, reported, answer, guard, first, revoked, last = (int(v, 16) for v in match.groups())
    sid = nvme_requester(port)
    require(reported == sid, f"STATUS requester {reported:#x} differs from QMP {sid:#x}")
    require(answer == revoked and guard == answer + PAGE, "Wrong protected page")
    for record in first, last:
        require(record & 0xc00000ff8000ffff == 0x8000000500000000 | sid, "Wrong write fault")
    base = int(re.search(r"image ([0-9A-F]+)  map entries", image_status or status)[1], 16)
    end = base + PAGE * int(re.search(r"image (\d+)  retained", status)[1])
    require(all(base <= p < end and not p % PAGE for p in (root, answer - 2*PAGE, guard)),
            "DMA pages outside the image")

    # Observe hardware after teardown. An enabled unit with an empty
    # root admits no RAM transfers. Both invalidations must have completed.
    require(check_vtd(port, unit, retired=True) == root, "STATUS root differs from VT-d root")
    # Read the retired admin queues. Each submission must request
    # Identify Controller and point at exactly the page under test.
    submissions = physical(port, answer - 2*PAGE, "w", 3*16)
    completions = physical(port, answer - PAGE, "w", 3*4)
    for slot, destination in enumerate((answer, guard, answer)):
        cid = slot + 1
        expected = [0]*16
        expected[0], expected[6], expected[10] = cid << 16 | 6, destination, 1
        require(submissions[16*slot:16*cid] == expected, f"Bad Identify command {cid}")
        head, result = completions[4*slot+2:4*cid]
        require(head == cid and result & 0x1ffff == 0x10000 | cid, f"Bad completion {cid}")
        if not slot:
            require(result >> 17 == 0, "Authorized Identify failed")

    # Independently inspect all 8192 protected bytes, including the end
    # of each page. A matching first word alone would miss partial DMA.
    for page, marker in ((guard, 0xa5), (answer, 0x5a)):
        word = int.from_bytes(bytes([marker])*8, "little")
        require(physical(port, page, count=512) == [word]*512, f"DMA changed {page:X}")
    print(f"QMP    VT-d {unit.base:X}, IOTLB {unit.iotlb:X}, fault {unit.fault:X}, "
          "root empty, invalidations complete, 8192 marker bytes intact")
    return answer, unit


def global_drain(unit):
    # Global invalidation with both drain bits in the IOTLB command.
    return f"vtd_reg_write addr {unit.iotlb:#x} size 0x8 value 0x9003000000000000"


def check_trace(log, answer, requester, unit):
    # OVMF also issues Identify. Start where native code enables VT-d.
    before, enabled, native = log.partition("vtd_dmar_enable enable 1")
    invalidate = global_drain(unit)
    _, stopped, after_stop = before.rpartition("pci_nvme_mmio_stopped")
    require(enabled and stopped and invalidate in after_stop
            and "vtd_dmar_enable" not in native, "Missing takeover or translation disabled")
    check_identifies(native, answer, requester, unit)


def check_identifies(native, answer, requester, unit):
    invalidate = global_drain(unit)
    # Observe which translations the remapper actually used. In this
    # fixture the two preceding pages hold the admin queues, in order.
    translations = set()
    for line in native.splitlines():
        if not line.startswith("vtd_iotlb_page_update "):
            continue
        event = re.fullmatch(r"vtd_iotlb_page_update IOTLB page update sid (0x[0-9a-f]+)"
                             r" iova (0x[0-9a-f]+) slpte (0x[0-9a-f]+) domain (0x[0-9a-f]+)", line)
        require(event, f"Unexpected translation {line}")
        sid, addr, entry, domain = (int(v, 16) for v in event.groups())
        require(sid == requester and domain == 1, "Unexpected requester or domain")
        translations.add((addr & -PAGE, entry))
    sq, cq = answer - 2*PAGE, answer - PAGE
    require(translations == {(sq, sq | 1), (cq, cq | 2), (answer, answer | 2)},
            f"Unexpected device translations {translations}")

    # A blocked page can generate many smaller faulting writes. Group
    # them by command, checking every source, operation and destination.
    commands = native.split("pci_nvme_identify_ctrl")
    require(len(commands) == 4 and "vtd_dmar_fault" not in commands[0], "Expected three Identifies")
    clear = f"vtd_reg_write addr {unit.fault + 8:#x} size 0x8 value 0x8000000000000000"
    for cid, expected in enumerate((None, answer + PAGE, answer), 1):
        command = commands[cid]
        faults = [line for line in command.splitlines() if "vtd_dmar_fault" in line]
        require(bool(faults) == (expected is not None), f"Unexpected fault count on command {cid}")
        for line in faults:
            event = re.fullmatch(r"vtd_dmar_fault sid (0x[0-9a-f]+) fault 5"
                                 r" addr (0x[0-9a-f]+) write 1", line)
            require(event and int(event[1], 16) == requester and int(event[2], 16) & -PAGE == expected,
                    f"Unexpected fault {line}")
        completion = f"pci_nvme_enqueue_req_completion cid {cid} cqid 0 "
        require(command.count(completion) == 1, f"Missing admin completion {cid}")
        attempted, after = command.split(completion)
        require("vtd_dmar_fault" not in after, f"Fault after admin completion {cid}")
        require(clear not in attempted and after.count(clear) == int(expected is not None),
                f"Unexpected fault acknowledgement for command {cid}")
        if cid == 2:
            require(invalidate in after.partition(clear)[2], "No drain between denial and retry")
        if cid == 3:
            require(invalidate in after.partition(clear)[2].partition("pci_nvme_mmio_stopped")[2],
                    "No final invalidation after fault acknowledgement and controller stop")
    print(f"Trace  {requester >> 8:02x}:{requester >> 3 & 31:02x}.{requester & 7} domain 1, "
          "SQ read, CQ write, Identify allowed / denied / revoked")



def trace_options(trace, events):
    if trace.exists() or trace.is_symlink():
        raise FileExistsError(f"Trace already exists: {trace}")
    return ("-D", str(trace), *(arg for event in events for arg in ("-trace", event)))


def check_switch(log, old, new, answer, sid, unit):
    # QMP reads RTADDR, which by itself would miss a write without a
    # set-root command. Require the whole transition in the device trace.
    roots = re.findall(r"^vtd_reg_write addr 0x20 size 0x8 value (0x[0-9a-f]+)$", log, re.M)
    require(roots == [hex(old), hex(new)], f"Unexpected VT-d roots {roots}")
    _, enabled, native = log.partition("vtd_dmar_enable enable 1")
    require(enabled and "vtd_dmar_enable" not in native, "VT-d translation gap")
    split = f"vtd_reg_write addr 0x20 size 0x8 value {new:#x}\n"
    prior, start, after = native.partition(split)
    context = "vtd_reg_write addr 0x28 size 0x8 value 0xa000000000000000\n"
    drain = global_drain(unit) + "\n"
    select = "vtd_reg_write addr 0x18 size 0x4 value 0xc0000000\n"
    require(start and prior.endswith(context + drain) and after.startswith(select + context + drain)
            and native.count("vtd_reg_write addr 0x18 ") == 1, "Unsafe VT-d switch sequence")
    _, completed, retired = prior.rpartition("cqid 1 ")
    require(completed and "pci_nvme_mmio_stopped" in retired,
            "Missing driver retirement before root change")
    check_identifies(after, answer, sid, unit)


def check_dma(guest, base, vga, scenario, *, profile=None):
    with scenario("dma-takeover") as output:
        trace = output / "takeover.trace"
        with guest(*base, extra=trace_options(trace, EVENTS)) as port:
            banner(port)
            unit = vtd_aperture(port)
            initial = port.line(b"status").decode()
            sid = nvme_requester(port)
            old = check_vtd(port, unit, retired=True)
            before = statistics(port)
            sector = base[-1][512:1024]
            rows = [sector[i:i + 32].hex().upper() for i in range(0, 512, 32)]
            expected = "READ 1 OK 512 bytes\r\n" + "\r\n".join(rows) + "\r\n*"
            require(port.line(b"read 1") == expected.encode()
                    and statistics(port) - before == 34 * 512, "Missing native sector read")
            check_driver_dma(port)
            require(check_vtd(port, unit, retired=True) == old, "Driver changed the active root")
            require(physical(port, unit.base + 0x38, "w")[0] & (1 << 31),
                    "VT-d fault interrupt unmasked")
            port.operator("go takeover")
            status = port.until(b"TAKEOVER OK\r\n").decode()
            print(status)
            new = check_vtd(port, unit, retired=True)
            require(old != new and not any(physical(port, old, count=512)),
                    "Old root is still active or grants access")
            check_driver_dma(port)
            check_handoff(port)
            answer, _ = check_memory(port, status, image_status=initial)
            require(statistics(port) - before == 34 * 512, "Takeover used media I/O")
            print(f"QMP    retired root {old:X}, new empty root {new:X}")
        check_switch(trace.read_text(), old, new, answer, sid, unit)

    with scenario("dma-isolation") as output:
        trace = output / "dma.trace"
        options = (*vga, *trace_options(trace, EVENTS))
        with guest(*base, extra=options) as port:
            ready = banner(port)
            status = port.line(b"status").decode()
            print(status)
            check_status(port, ready, status, video_bytes(port))
            sid = nvme_requester(port)
            answer, unit = check_memory(port, status)
            compare(port, output / "dma.png", ready + "status\r\n" + status)
            require(port.line(b"run DEMO") == b"RUN refused No such buffer\r\n*",
                    "DMA alone must never authorize a missing program")
        check_trace(trace.read_text(), answer, sid, unit)

    # Caching mode also violates the Q35 contract, for a different reason.
    # Keep both observations distinct in the evidence and coverage inventory.
    if profile == "qemu11":
        capability = ("iommu-caching-mode", "intel-iommu,caching-mode=on")
        scalable = "scalable-mode"
    else:
        capability = ("iommu-no-dma-drain", "intel-iommu,dma-drain=off")
        scalable = "x-scalable-mode"
    for name, iommu, reason, retired in (
        ("iommu-missing", None, "VT-d missing or unsupported", False),
        (*capability, "VT-d capabilities", True),
        ("iommu-no-dma-translation", "intel-iommu,dma-translation=off", "VT-d capabilities", True),
        ("iommu-device-iotlb", "intel-iommu,device-iotlb=on", "VT-d routing", False),
        ("iommu-scalable-mode", f"intel-iommu,{scalable}=on", "VT-d capabilities", True),
    ):
        with scenario(name) as output:
            trace = output / f"{name}.trace"
            with guest(*base, extra=trace_options(trace, EVENTS), iommu=iommu) as port:
                check_refusal(port, reason)
            events = trace.read_text()
            require("pci_nvme_identify_ctrl" in events, "Missing firmware NVMe Identify before refusal")
            require(("pci_nvme_mmio_stopped" in events) == retired,
                    "Unexpected native NVMe teardown")
            require(not any(event in events for event in TAKEOVER_EVENTS
                            if event != "pci_nvme_mmio_stopped"),
                    "Remapper refusal reached native VT-d setup")
