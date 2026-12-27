"""test/q35/startup/check_frames.py  |  Independently account for Q35 frames.

Read firmware rows over COM1. Check the active pool against the QEMU
machine independently. See microkernel/docs/frames.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""
import re

from test.q35.startup.check_guest import require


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
