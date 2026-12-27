"""test/q35/startup/check_frames.py  |  Independently account for Q35 frames.

Read firmware rows over COM1. Check the active pool against the QEMU
machine independently. See microkernel/docs/frames.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""
from array import array
from itertools import groupby
import re
import sys

from test.q35.startup.check_guest import banner, check_status, require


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


def check_frames(port, disk, vga):
    from test.q35.monitor.check_screen import video_bytes
    from test.q35.storage.check_storage import check_read
    ready = banner(port)
    memory_map = port.line(b"map").decode()
    status = port.line(b"status").decode()
    video = video_bytes(port) if vga else None
    check_status(port, ready, status, video)
    ordinary, eligible = inventory(memory_map, status)
    total = len(ordinary) + len(eligible)
    retained = 32768 - total

    def balance(owned, peak):
        record = (f"Frames before {len(ordinary)}  released {len(eligible)}  free {total - owned}"
                  f"  owned {owned}  peak {peak}  stack 0\r\n")
        status = port.line(b"status").decode()
        require(record in status, f"Missing {record!r} in {status}")
        print(f"POOL   {record.strip()}  withheld {retained}")
        return status

    def pressure(command, count):
        port.write(b"test " + command + b"\r\n")
        reply = port.until(b"*", timeout=20)
        action = "Returned" if command == b"release" else "Held"
        require(reply == f"{action} {count} frames\r\n*".encode(), repr(reply))

    balance(0, 0)
    pressure(b"conventional", len(ordinary))
    balance(len(ordinary), len(ordinary))
    pressure(b"frames", len(eligible))
    pressure(b"frames", 0)
    check_status(port, ready, balance(total, total), video)
    check_read(port, disk)
    check_words(port, ordinary | eligible)
    print(f"QMP    {total} distinct frames verified after native reads")
    pressure(b"release", total)
    pressure(b"release", 0)
    balance(0, total)
    require(port.line(b"map").decode() == memory_map, "Firmware map changed under pressure")
    return memory_map
