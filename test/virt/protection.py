"""test/virt/protection.py | Independently reconcile the protected EL1 stop.

Use the linked EFI file, entry registers, QMP physical bytes and debugger
state, never page-table pointers supplied on PL011. See ../../hal/docs/arm.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from hashlib import sha256
import json
import re
from struct import unpack_from

from test.virt.checkpoint import CHECKPOINT, PAGE_BYTES as PAGE, RAM_PAGES, machine_ranges
from test.virt.entry import entry_points, frames
from test.virt.registers import registers


def require(condition, description):
    if not condition:
        raise ValueError("Arm protection: " + description)


def walk(memory, base, root, data, count=6):
    """Decode every reachable descriptor. Forbid blocks and table aliases."""
    pending = [(root, 0, 0)]
    tables, leaves = set(), {}
    while pending:
        address, level, prefix = pending.pop()
        require(address % PAGE == 0 and data <= address <= base + len(memory) - PAGE
                and address not in tables and len(tables) < count, "invalid translation table")
        tables.add(address)
        for index, entry in enumerate(unpack_from("<512Q", memory, address - base)):
            if not entry:
                continue
            require(level or index < 2, "unused root entry")
            va = prefix | (index << (39 - 9 * level))
            require(entry & 3 == 3, "invalid or block descriptor")
            if level != 3:
                require(entry & 4095 == 3, "unexpected table attributes")
                pending.append((entry - 3, level + 1, va))
            else:
                require(entry & 0x0000fffffffff000 == va, "nonidentity mapping")
                leaves[va] = entry ^ va
    require(len(tables) == count, "unexpected table count")
    return tables, leaves


def check_window(memory, base, root, data, tables, leaves, page):
    other, active = walk(memory, base, root, data, count=7)
    require(len(other & tables) == 3 and page not in leaves
            and active == {**leaves, page: 0x60000000000707}, "unexpected temporary alias or rights")
    return other


def inventory(memory, offset, ram, sq, cq, first, old_sp):
    # Recompute physical coverage from QMD0, including the exact descriptor
    # stride. This single-bank profile admits no missing or reserved gaps.
    require(0 <= offset <= len(memory) - 33512, "record outside image")
    require(unpack_from("<4I3Q", memory, offset) == (0x30444d51, 3, 33512, 0, 0x41000000,
                                                    len(memory), 0), "handoff identity")
    length, stride = unpack_from("<QQ", memory, offset + 40)
    require(40 <= stride <= length <= 32768 and stride % 8 == length % stride == 0
            and unpack_from("<I", memory, offset + 64)[0] == 1, "map dimensions")
    owners, external = {}, set()
    for pos in range(offset + 744, offset + 744 + length, stride):
        kind, _, address, _, pages, attr = unpack_from("<II4Q", memory, pos)
        require(address % PAGE == 0 and pages, "unaligned or empty descriptor")
        if kind == 11:
            require((address, pages) not in external, "repeated MMIO")
            external.add((address, pages))
            continue
        require(ram[0] <= address and address + pages * PAGE <= sum(ram), "non-RAM extent")
        for page in range(address, address + pages * PAGE, PAGE):
            require(page not in owners, "overlapping RAM")
            owners[page] = (kind, attr)
    require(len(owners) == RAM_PAGES and external == {(0x4000000, 16384), (0x9010000, 1)},
            "incomplete map or unrecognized aperture")
    image = {a for a, (t, attr) in owners.items() if t in (1, 2) and not attr >> 63}
    conventional = {a for a, (t, attr) in owners.items() if t == 7 and not attr >> 63}
    boot = {a for a, (t, _) in owners.items() if t in (3, 4)}
    require(image == set(range(0x41000000, 0x41000000 + len(memory), PAGE)), "loader coverage")
    require(conventional and first == min(conventional) and sq != cq and {sq, cq} <= boot,
            "queue or conventional candidate mismatch")
    # The SP sampled immediately before the stack switch covers just
    # one observed page. Do not infer the full firmware stack extent.
    stack = old_sp & -PAGE
    require(old_sp % 16 == 0 and stack in boot and stack not in (sq, cq)
            and owners[stack][0] == 4, "unexpected firmware stack backing")
    require(owners[first] == (7, 8), "candidate lacks exact write-back capability")
    return dict(conventional=len(conventional), image=len(image), retained=RAM_PAGES - len(conventional) - len(image),
                boot=len(boot), conventional_attributes=sorted({owners[a][1] for a in conventional}))


def check_loader_read(memory, base, data, record, owned, sector):
    # Compare the full LBA 1 from the disposable boot disk and QMD0's
    # 92-byte disk_header. Only an aligned, separate data page can be
    # the loader's retained buffer. Matching bytes cannot reveal any
    # intermediate firmware buffers or the device's DMA addresses.
    header = record - base + 616
    require(len(sector) == 512 and sector[:8] == b"EFI PART" and memory[header:header+92] == sector[:92],
            "boot sector and handoff disagree")
    pages = [base + pos for pos in range(0, len(memory), PAGE) if memory[pos:pos+512] == sector]
    require(len(pages) == 1 and pages[0] >= data and pages[0] not in owned
            and (pages[0] + PAGE <= record or record + 33512 <= pages[0]), "unexpected loader sector page")


def check_devices(mtree, devices):
    # An SMMU appearing in the command line is insufficient. On the
    # pinned machine QEMU removes the DMA view when BME goes away.
    views = re.split(r"^FlatView #\d+\r?$", mtree, flags=re.M)[1:]
    masters = [v.splitlines() for v in views if ' AS "nvme", root: bus master container' in v.splitlines()]
    require(len(masters) == 1 and masters[0].count(' AS "nvme", root: bus master container') == 1
            and " Root memory region: (none)" in masters[0] and "  No rendered FlatView" in masters[0]
            and not any(re.match(r"  [0-9a-f]{16}-", s) for s in masters[0]), "NVMe bus master still connected")
    pci, nvme = devices["pci"], devices["nvme"]
    require(len(pci) == 36 and pci[0] == 0x00101b36 and pci[1] & 0xffff == 0x402
            and pci[2] >> 8 == 0x010802 and pci[4:6] == [4, 128], "PCI control")
    # Follow the pinned capability offsets independently. Clear bits at
    # unrelated offsets would say nothing about MSI-X or pending work.
    msix = pci[0x34 // 4] & 0xff
    require(pci[1] & (1 << 20) and msix == 0x40
            and pci[msix // 4] & 0xff == 0x11 and not pci[msix // 4] >> 31,
            "MSI-X capability or enable")
    pcie = (pci[msix // 4] >> 8) & 0xff
    require(pcie == 0x80 and pci[pcie // 4] & 0xff == 0x10
            and not pci[(pcie + 8) // 4] & (1 << 21), "PCIe capability or transactions pending")
    power = (pci[pcie // 4] >> 8) & 0xff
    require(power == 0x60 and pci[power // 4] & 0xffff == 1, "power capability or end of list")
    require(len(nvme) == 14 and nvme[0] and not (nvme[5] & 1 or nvme[7] & 3 or any(nvme[9:])),
            "live controller or inherited queues")


def samples(trace, pc):
    previous = None
    for block in frames(trace):
        if block == previous:
            continue
        previous = block
        if block.split()[:1] == [f"PC={pc:016x}".encode()]:
            yield {k.decode(): int(v, 16) for k, v in re.findall(rb"(\w+)=([0-9a-f]+)", block)}


def sample_cpu(trace, pc):
    sample = next(samples(trace, pc), None)
    require(sample is not None, "missing CPU sample")
    return sample


def check_frame(memory, base, root, page, top, final_sp, access, checks, physical):
    """Cross-check translation probes, byte loops, the actual slot and QMP RAM."""
    pointers = [final_sp] + [s["SP"] for s in access + checks]
    require(len(access) == len(checks) == 3 and all(
        top - 4 * PAGE <= sp < top and sp % 16 == 0 for sp in pointers),
        "missing frame observation or invalid stack")
    before, live, after = access
    require(all(s["X00"] == page for s in access), "changed translation target")
    # On a PAR_EL1 fault bit 0 is set and bits 6:1 hold the status.
    # Mask both fields together. Status 6 (L2 translation fault) gives
    # 13 with the fault bit, status 15 (L3 permission fault) gives 31.
    for s in (before, after):
        require(s["X09"] == root and all(s[f"X{i}"] & 0x7f == 13 for i in range(10, 14)),
                "missing L2 translation fault")
    require(live["X09"] != root and live["X12"] & 0x7f == live["X13"] & 0x7f == 31,
            "EL0 access or missing temporary root")
    # With bit 0 clear, bits 63:56 must report Normal write-back (0xff).
    # Bits 47:12 give the output page address, excluding the 4 KiB offset
    # and the other attributes. Check both EL1 translations independently.
    for par in (live["X10"], live["X11"]):
        require(not par & 1 and par >> 56 == 0xff and par & 0x0000fffffffff000 == page,
                "wrong EL1 backing or cache attribute")
    slot = checks[0]["X00"]
    # The stack grows down. Both 64-bit fields must lie in [SP, top)
    # at every translation probe, each comparison and the final stop.
    require(slot % 8 == 0 and max(pointers) <= slot <= top - 16
            and unpack_from("<QQ", memory, slot - base) == (page, PAGE), "lost native charge")
    for s, expected in zip(checks, (0xa5, 0xa5, 0)):
        require((s["X00"], s["X01"], s["X09"], s["X10"], s["X11"])
                == (slot, expected, page, PAGE, 0), "wrong byte comparison")
    require(physical == bytes(PAGE), "incomplete or dirty physical frame")
    return slot


def inspect(image, memory, state, trace, points, serial, mtree, sector, physical):
    ram, uart = machine_ranges(mtree)
    require(ram == (0x40000000, RAM_PAGES * PAGE) and uart == (0x9000000, PAGE), "board ranges")
    check_devices(mtree, state)
    fields = CHECKPOINT.fullmatch(serial).groups()
    native = sample_cpu(trace, points["native"])
    probe = sample_cpu(trace, points["probe"])
    vector = sample_cpu(trace, points["vector"])
    active = state["cpu"]
    regs = state["system"]
    require(regs["TCR_EL1"] == 0x2b5983518 and regs["TTBR1_EL1"] == 0
            and regs["MAIR_EL1"] == 0xff00 and regs["SCTLR"] & 0x81005 == 0x81005,
            "wrong translation controls")
    require(regs["VBAR"] == points["vector"] and regs["SP_EL1"] == vector["SP"]
            and active["PSTATE"] & 0x3ff == 0x3c4, "vector or banked stack")

    opt = unpack_from("<I", image, 60)[0] + 24
    base = unpack_from("<Q", image, opt + 24)[0]
    require(base == 0x41000000 and len(memory) == unpack_from("<I", image, opt + 56)[0]
            and len(memory) % PAGE == 0 and memory[:512] == image[:512], "live PE identity")
    require(native["X01"] == 33512, "handoff length")
    counts = inventory(memory, native["X00"] - base, ram, int(fields[8], 16), int(fields[9], 16),
                       int(fields[11], 16), sample_cpu(trace, points["enter"])["SP"])
    require([counts[k] for k in ("conventional", "image", "retained", "boot")]
            == [int(fields[i]) for i in (5, 6, 7, 10)], "serial page counts")

    # PE flags and the *observed* stacks define the only permissible map.
    # Never infer the expected permissions from the guest's descriptors.
    starts = []
    end = PAGE
    for i, flags in enumerate((0x60000020, 0x40000040, 0xc0000040)):
        header = opt + 240 + 40 * i
        size, rva, raw, pos = unpack_from("<IIII", image, header + 8)
        require(size and rva == end and unpack_from("<I", image, header + 36)[0] == flags, "section layout")
        if i < 2:
            require(size <= raw and memory[rva:rva+size] == image[pos:pos+size], "changed text or constants")
        starts.append(base + rva)
        end += (size + PAGE - 1) // PAGE * PAGE
    text, ro, data = starts
    require(end == len(memory) and text <= points["probe"] < points["vector"] < ro
            and text <= active["PC"] < ro, "executable boundary")
    top, exception = native["SP"], vector["SP"]
    require(top % PAGE == exception % PAGE == 0 and top - int(fields[0]) == active["SP"]
            and top - 4 * PAGE <= probe["SP"] < top and top - 4 * PAGE <= active["SP"] < top,
            "ordinary stack")
    stacks = set(range(top - 4 * PAGE, top, PAGE)) | {exception - PAGE}
    guards = {top - 5 * PAGE, exception - 2 * PAGE}
    tables, leaves = walk(memory, base, regs["TTBR0_EL1"], data)
    page = int(fields[11], 16)
    require(state["frame"] == page and int(fields[12]) + 1 == counts["conventional"],
            "wrong physical capture or charge count")
    access = list(samples(trace, points["access"]))
    checks = list(samples(trace, points["compared"]))
    slot = check_frame(memory, base, regs["TTBR0_EL1"], page, top, active["SP"], access, checks, physical)
    window = check_window(memory, base, access[1]["X09"], data, tables, leaves, page)
    owned = tables | window | guards | stacks
    require(len(owned) == 17 and min(owned) >= data and max(owned) < base + end
            and not any(a < native["X00"] + native["X01"] and native["X00"] < a + PAGE for a in owned),
            "overlapping stack, guard, record or tables")
    check_loader_read(memory, base, data, native["X00"], owned, sector)
    require(unpack_from("<QQ", memory, exception - base - 16) == (0x56000093, points["resumed"]),
            "saved exception syndrome or PC")
    # EL1-only. AF set. All leaves UXN. RAM uses WB slot 1 and inner
    # shareability. Only RX text lacks PXN. Device slot 0 uses outer shareability.
    expected = {uart[0]: 0x60000000000603}
    for a in range(base, base + end, PAGE):
        if a not in guards:
            expected[a] = (0x40000000000787 if text <= a < ro else
                           0x60000000000707 if a in stacks else 0x60000000000787)
    require(leaves == expected, "unexpected mapping or permission")
    return dict(**counts, table_pages=sorted(tables), guards=sorted(guards), stack_pages=sorted(stacks),
                window_tables=sorted(window), frame=page, charge_slot=slot, remaining=int(fields[12]),
                roots=[s["X09"] for s in access],
                translations=[[s[f"X{i}"] for i in range(10, 14)] for s in access],
                comparisons=[[s["X01"], s["X10"], s["X11"]] for s in checks],
                frame_sha256=sha256(physical).hexdigest(),
                code_pages=(ro - text) // PAGE, device=uart[0], lendable=0,
                physical_sha256=sha256(memory).hexdigest())


class Snapshot:
    def __init__(self, folder, image, sector):
        self.folder = folder
        self.image = image
        self.sector = sector

    def capture(self, execute, work, deadline):
        opt = unpack_from("<I", self.image, 60)[0] + 24
        size = unpack_from("<I", self.image, opt + 56)[0]
        require(0 < size <= 2 << 20, "invalid image extent")
        execute("pmemsave", val=0x41000000, size=size, filename=str(self.folder / "physical.bin"))
        # Read exactly one page in the known RAM bank. The independent
        # inventory must later agree on its owner, attributes and address.
        points = entry_points(self.image, protected=True)
        require("access" in points, "missing access probe")
        page = sample_cpu((self.folder / "entry.trace").read_bytes(), points["access"])["X00"]
        require(0x40000000 <= page < 0x48000000 and page % PAGE == 0, "unsafe frame address")
        execute("pmemsave", val=page, size=PAGE, filename=str(self.folder / "frame.bin"))

        def hmp(command):
            return execute("human-monitor-command", **{"command-line": command})

        def words(address, count):
            lines = hmp(f"xp /{count}wx {address:#x}").splitlines()
            result = []
            for line in lines:
                at, _, data = line.partition(":")
                require(int(at, 16) == address + len(result) * 4, "wrong MMIO address")
                result.extend(int(v, 16) for v in data.split())
            require(len(result) == count, "incomplete MMIO evidence")
            return result

        cpu = {k: int(v, 16) for k, v in re.findall(r"\b(PC|SP|PSTATE)=([0-9a-f]+)", hmp("info registers"))}
        state = dict(cpu=cpu, frame=page, system=registers(work / "regs", deadline),
                     pci=words(0x4010008000, 36), nvme=words(0x8000000000, 14))
        with (self.folder / "machine.json").open("x") as stream:
            json.dump(state, stream, indent=2)

    def verify(self, watch, serial, mtree):
        return inspect(self.image, (self.folder / "physical.bin").read_bytes(),
                       json.loads((self.folder / "machine.json").read_text()),
                       watch.cpu, watch.points, serial, mtree, self.sector,
                       (self.folder / "frame.bin").read_bytes())
