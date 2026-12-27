"""test/q35/startup/check_frames.py  |  Independently account for Q35 frames.

Read firmware rows over COM1. Check the active pool against the QEMU
machine independently. See microkernel/docs/frames.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""
from array import array
from itertools import groupby
import re
from struct import pack, unpack_from
import sys

from test.q35.startup.check_guest import banner, check_status, require

# The published lesson omits the independent QMP probes and disk read.
FRAME_LESSON = [
    "map", "status", "test conventional", "status", "test frames", "test frames",
    "status", "test release", "test release", "status", "map",
]


def inventory(memory_map, status):
    # Decode the raw rows, independent of HAL's normalized ownership.
    ordinary, eligible = set(), set()
    candidates = low = unsafe = conventional = 0
    for row in memory_map[:-3].split("\r\n")[4:]:
        kind, base, pages, flags = (int(word, 16) for word in row.split())
        if kind not in (3, 4, 7):
            continue
        require(base % 4096 == 0 and 0 < pages <= 32768 and
                base + pages * 4096 <= 128 << 20, f"Bad RAM range {row}")
        for frame in range(base // 4096, base // 4096 + pages):
            if kind == 7:
                conventional += not (flags >> 63)
                if flags == 15 and frame >= 256:
                    ordinary.add(frame)
                continue
            candidates += 1
            if flags != 15:
                unsafe += 1
            elif frame < 256:
                low += 1
            else:
                eligible.add(frame)
    record = (f"Boot candidates {candidates}  low {low}  unsafe {unsafe}  held 0"
              f"  eligible {len(eligible)}  conventional held {conventional - len(ordinary)}\r\n")
    require(record in status, f"Missing release evidence {record!r} in {status}")
    require(ordinary and eligible and ordinary.isdisjoint(eligible), "Bad frame partition")
    return ordinary, eligible


def check_words(port, frames):
    from test.q35.monitor.check_buffers import ram
    # Snapshot contiguous runs, with bounded host buffers for large ranges.
    for _, run in groupby(enumerate(sorted(frames)), lambda pair: pair[1] - pair[0]):
        pages = [frame for _, frame in run]
        for first in range(pages[0], pages[-1] + 1, 1024):
            start = first * 4096
            end = min(first + 1024, pages[-1] + 1) * 4096
            tag = 0xa5c37e4b00000000
            words = array("Q", range(tag + start, tag + end, 8))
            if sys.byteorder != "little":
                words.byteswap()
            require(ram(port, start, end - start) == words.tobytes(),
                    f"Pressure pattern mismatched at {start:X}..{end - 1:X}")


def pressure(port, command, count):
    port.write(b"test " + command + b"\r\n")
    reply = port.until(b"*", timeout=20)
    action = "Returned" if command == b"release" else "Held"
    require(reply == f"{action} {count} frames\r\n*".encode(), repr(reply))


def exception_stacks(port, image, base):
    # CR3 and its identity leaves were checked by check_status. Verify
    # that faults, NMI and entry from user mode also stay in that image.
    registers = port.hmp("info registers")
    def table(name, pattern, limit):
        match = re.search(pattern + r" +([0-9a-f]+) ([0-9a-f]+)", registers)
        require(match, f"Missing native {name}")
        address, last = (int(value, 16) for value in match.groups())
        require(last == limit and base <= address <= base + len(image) - last - 1,
                f"{name} still outside image or wrong size")
        return address - base

    table("GDT", "GDT=", 55)
    table("IDT", "IDT=", 4095)
    tss = table("TSS", "TR =0018", 103)
    # Offsets in a long-mode TSS for RSP0 and IST1..3.
    tops = {unpack_from("<Q", image, tss + i)[0] for i in (4, 36, 44, 52)}
    require(len(tops) == 4, "Shared privileged stacks")
    for top in tops:
        bottom = top - 4 * 4096
        require(top % 4096 == 0 and base + 4096 <= bottom and top <= base + len(image)
                and port.hmp(f"gva2gpa {bottom - 1:#x}").strip() == "Unmapped",
                f"Missing in-image guard below {top:X}")
    print("QMP    native GDT, IDT, TSS and four guarded privilege and exception stacks")


def handoff(port, status, memory_map):
    # Locate the one armed QMD0 v3 in physical image RAM. In this
    # temporary ABI the last 8 pages of the record hold the raw map.
    from test.q35.monitor.check_buffers import ram
    base = int(re.search(r"image ([0-9A-F]+)  map entries", status)[1], 16)
    size = int(re.search(r"  image (\d+)  retained", status)[1]) * 4096
    require(base >= 0x100000 and 0 < size <= (128 << 20) - base, "Bad image extent")
    image = ram(port, base, size)
    exception_stacks(port, image, base)
    header = 744
    length = header + 8 * 4096
    prefix = pack("<4sIIIQQ", b"QMD0", 3, length, 1, base, size)
    start = image.find(prefix)
    require(start >= 0 and start % 8 == 0 and start + length <= size and image.count(prefix) == 1,
            "No unique in-image QMD0 v3 record")
    record = image[start:start + length]
    map_bytes, stride = unpack_from("<QQ", record, 40)
    version, = unpack_from("<I", record, 64)
    require(version == 1 and 40 <= stride <= map_bytes <= length - header
            and stride % 8 == 0 and map_bytes % stride == 0, "Invalid retained map layout")
    # EFI physical start, page count and attributes follow the type.
    # Skip padding and the virtual-address field. Keep the full bytes too.
    rows = [unpack_from("<I4xQ8xQQ", record, i) for i in range(header, header + map_bytes, stride)]
    serial = [tuple(int(word, 16) for word in row.split())
              for row in memory_map[:-3].split("\r\n")[4:]]
    require(rows == serial, "COM1 descriptors differ from physical handoff")
    print(f"QMP    QMD0 at {base + start:X}, {len(rows)} raw descriptors, stride {stride}")
    return base + start, record, rows


def check_frames(port, disk, vga, output):
    from test.q35.monitor.check_screen import video_bytes
    from test.q35.storage.check_storage import check_read
    steps = []

    def request(command):
        steps.append(command)
        return port.line(command.encode()).decode()

    def hold_or_release(command, count):
        steps.append("test " + command)
        pressure(port, command.encode(), count)

    ready = banner(port)
    memory_map = request("map")
    status = port.line(b"status").decode()
    video = video_bytes(port) if vga else None
    check_status(port, ready, status, video)
    address, record, rows = handoff(port, status, memory_map)
    (output / "qmd0.bin").write_bytes(record)
    ordinary, eligible = inventory(memory_map, status)
    total = len(ordinary) + len(eligible)
    retained = 32768 - total

    def balance(owned, peak):
        record = (f"Frames before {len(ordinary)}  released {len(eligible)}  free {total - owned}"
                  f"  owned {owned}  peak {peak}  stack 0\r\n")
        status = request("status")
        require(record in status, f"Missing {record!r} in {status}")
        print(f"POOL   {record.strip()}  withheld {retained}")
        return status

    balance(0, 0)
    hold_or_release("conventional", len(ordinary))
    balance(len(ordinary), len(ordinary))
    check_words(port, ordinary)
    print(f"QMP    {len(ordinary)} conventional frames held before drawing on released RAM")
    hold_or_release("frames", len(eligible))
    hold_or_release("frames", 0)
    check_status(port, ready, balance(total, total), video)
    check_read(port, disk)
    check_words(port, ordinary | eligible)
    print(f"QMP    {total} distinct frames verified after native reads")
    hold_or_release("release", total)
    hold_or_release("release", 0)
    balance(0, total)
    require(request("map") == memory_map, "Firmware map changed under pressure")
    require(steps == FRAME_LESSON, f"Reclaimed RAM lesson changed: {steps}")
    return memory_map, rows, address, record
