"""test/q35/execution/check_multipage.py  |  Observe scattered Q35 user mappings.

The monitor owns the files. QMP reads the active root, physical pages and
CPU state independently of the guest's ledger. See hal/docs/user.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from hashlib import sha256
import re
from struct import pack, unpack
import time
from typing import NamedTuple

from monitor.tools.artifacts import upload
from test.guest.x86_64.multipage import (BAD_STACK, FETCH_DATA, MARKED, PAST_CODE, SETUP,
                                         SIMD, TAG, image, store)
from test.q35.execution.check_stack import FRAME_MASK, NX, PAGE, frames, live_process, register
from test.q35.execution.check_streams import command
from test.q35.monitor.check_buffers import check_bytes, ram
from test.q35.startup.check_frames import inventory, pressure
from test.q35.startup.check_guest import check_vtd, region_range, require, vtd_aperture
from tools.build.program import EXIT, SPIN

# Independently worked layout. Two code pages, constants, initialized
# data, 1,536 arena pages, MDLP and three stack pages. Four leaf tables.
BASE = 0x40000000
RECORD = 0x40605000
GUARD = 0x40606000
TOP = 0x4060a000
DEEP = TOP - 0x1010
USER_PAGES = 1544
CHARGE = USER_PAGES + 4


class Mapping(NamedTuple):
    directory: int
    leaves: tuple
    backing: dict


def table(port, address):
    return unpack("<512Q", ram(port, address, PAGE))


class Layout(NamedTuple):
    # Independently worked virtual bounds. Both fixtures use one
    # constant page, a launch record and one absent lower guard.
    constants: int
    record: int
    top: int
    users: int
    tables: int


PAGES = Layout(BASE + 0x3000, RECORD, TOP, USER_PAGES, 4)


def walk(port, registers, pool, layout=PAGES):
    # Walk both halves of the live address space. A detached loading
    # window is as important as read-only code at the user address.
    root = register(registers, "CR3") & FRAME_MASK
    pending = [(root, 39, 0)]
    tables, supervisor, backing, leaves = set(), set(), {}, []
    directory = None
    while pending:
        current, shift, start = pending.pop()
        require(current not in tables, "Duplicate page table")
        tables.add(current)
        for index, entry in enumerate(table(port, current)):
            if not entry & 1:
                continue
            va = start + (index << shift)
            frame = entry & FRAME_MASK
            if shift > 12:
                require(not entry & 0x80, "Unexpected large page")
                if ((shift == 39 and va == 0) or (shift == 30 and va == BASE)
                        or (shift == 21 and start == BASE)):
                    require(entry & (NX | 7) == 7, f"Wrong user branch permissions at {va:X}")
                if shift == 30 and va == BASE:
                    directory = frame
                if shift == 21 and start == BASE:
                    leaves.append(frame)
                pending.append((frame, shift - 9, va))
                continue
            if not BASE <= va < BASE + (1 << 30):
                require(not entry & 4 and va == frame, f"Stray alias at {va:X}")
                supervisor.add(frame)
                continue
            # Ignore only the hardware accessed and dirty bits.
            readonly = va in (layout.constants, layout.record)
            rights = 5 if va < layout.constants else NX | (5 if readonly else 7)
            require(entry & ~0x60 == frame | rights, f"Wrong permissions at {va:X}: {entry:X}")
            backing[va] = frame
    bar, size = region_range(port, "nvme-bar0")
    unit = vtd_aperture(port)
    require(supervisor.isdisjoint(range(bar, bar + size, PAGE)) and unit.base not in supervisor,
            "Controller or remapper still mapped")
    check_vtd(port, unit, retired=True)
    expected = set(range(BASE + PAGE, layout.top, PAGE)) - {layout.record + PAGE}
    require(directory and len(leaves) == layout.tables and set(backing) == expected, "Wrong virtual coverage")
    owned = set(backing.values()) | set(leaves)
    require(len(owned) == layout.users + layout.tables and owned <= pool and not owned & supervisor
            and not tables.intersection(backing.values()), "Shared or unowned backing")
    return Mapping(directory, tuple(leaves), backing)


def contents(port, mapping, marked):
    # Compare every exposed byte, including file alignment filled with
    # 0xdd by the writer, zero tails, the stack and the split store.
    expected = bytearray(TOP - BASE)
    expected[0x1000:0x2000] = b"\x90" * PAGE
    code = SETUP + (MARKED if marked else SPIN)
    expected[0x2000:0x2000 + len(code)] = code
    expected[0x3000:0x3001] = b"o"
    expected[0x4000:0x4001] = b"k"
    length = 64 if marked else 48
    grant = USER_PAGES * PAGE
    record = pack("<4sHHIIQQIIQ", b"MDLP", 1, 48, length, 0, grant, grant, int(marked), 0, 0)
    if marked:
        record += pack("<IIII", 2, 11, 2, 0x00080100)
        expected[DEEP - BASE:DEEP - BASE + 8] = TAG
        expected[0x1ffffc:0x200004] = TAG
    expected[RECORD - BASE:RECORD - BASE + length] = record

    # Coalesce adjacent mappings only when they advance together in
    # both spaces. There is no page to inspect at the guard.
    va = BASE + PAGE
    while va < TOP:
        if va == GUARD:
            va += PAGE
            continue
        pa = mapping.backing[va]
        end = va + PAGE
        while mapping.backing.get(end) == pa + end - va:
            end += PAGE
        require(ram(port, pa, end - va) == expected[va - BASE:end - BASE],
                f"Wrong mapped bytes at VA {va:X}..{end-1:X}, PA {pa:X}")
        va = end


def retired(port, mapping, root, layout=PAGES):
    regs = port.hmp("info registers")
    require("CPL=0" in regs and register(regs, "CR3") == root, "Monitor root not restored")
    for address in (BASE + PAGE, 0x40200000, layout.record, layout.top - 0x1010):
        require(port.hmp(f"gva2gpa {address:#x}").strip() == "Unmapped",
                f"Stale translation at {address:X}")
    for address in (mapping.directory, *mapping.leaves):
        require(not any(table(port, address)), f"Retired table at {address:X} still populated")


def spin(port, line, pool, root, marked):
    port.write(line.encode() + b"\r\n")
    reply = port.until(b"*", alternate=b"Running\r\n")
    require(reply == b"Running\r\n", f"{line} did not launch: {reply!r}")
    # INC RAX / JMP is the only loop. No more voluntary calls can
    # deliver BREAK after the stream write. The timer must regain control.
    loop = BASE + 0x2000 + len(SETUP) + (len(MARKED) - len(SPIN) if marked else 0)
    registers = live_process(port, loop)
    require(register(registers, "RIP") in (loop, loop + 3)
            and register(registers, "R12") == TOP and register(registers, "RSP") == DEEP
            and register(registers, "RDI") == RECORD and register(registers, "RSI") == (64 if marked else 48),
            "Wrong second code page, deep stack or MDLP")
    require("CS =0033 " in registers
            and all(f"{s} =002b " in registers for s in ("SS", "DS", "ES", "FS", "GS"))
            and register(registers, "RFL") & 0x7602 == 0x202
            and register(registers, "CR0") & 0x10008 == 0x10008  # WP and TS
            and register(registers, "EFER") & (1 << 11)
            and not register(registers, "CR4") & ((1 << 7) | (1 << 12) | (1 << 17)),
            "Wrong user selectors, flags, TS or translation mode")
    mapping = walk(port, registers, pool)
    contents(port, mapping, marked)
    time.sleep(0.06)
    require(port.send_break() == b"BREAK  suspended\r\n*", "Could not park the deep stack")
    saved = port.line(b"regs")
    found = re.search(rb"User CS 33  RIP ([0-9A-F]+)  RSP ([0-9A-F]+)  RAX ([0-9A-F]+)", saved)
    require(found and int(found[1], 16) in (loop, loop + 3) and int(found[2], 16) == DEEP
            and int(found[3], 16) > register(registers, "RAX"), f"No spin progress: {saved!r}")
    retired(port, mapping, root)
    return mapping, int(found[3], 16)


def check_terminal_paths(port, mapping, root):
    # With all other RAM held, each launch must use the exact recorded
    # frames. Inspect those same leaf tables after every terminal event.
    idle = frames(port)
    require(idle.free == CHARGE, "Wrong balance before retry")
    probes = (
        (store(BASE + PAGE), "fault 14  error 7  address 40001000"),
        (store(BASE + 3 * PAGE), "fault 14  error 7  address 40003000"),
        (store(RECORD), "fault 14  error 7  address 40605000"),
        (store(GUARD + PAGE - 1), "fault 14  error 6  address 40606FFF"),
        (FETCH_DATA, "fault 14  error 15  address 40004000"),
        (SIMD, "fault 7  error 0"),
        (EXIT, "exit 42"),
    )
    for code, expected in probes:
        command(port, "create BOUNDS 8K")
        upload(port, "BOUNDS", image(code))
        command(port, "run BOUNDS", "Running\r\nUser CS 33  " + expected)
        retired(port, mapping, root)
        require(frames(port) == idle, f"Frame leak after {expected}")
        command(port, "drop BOUNDS")

    for code, field in ((BAD_STACK, b"  RSP 40606FF8 "), (PAST_CODE, b"  RIP 40002019 ")):
        command(port, "create BOUNDS 8K")
        upload(port, "BOUNDS", image(code))
        command(port, "run BOUNDS", "Running\r\nUnsafe context  suspended")
        retired(port, mapping, root)
        saved, parked = port.line(b"regs"), frames(port)
        require(field in saved and not parked.free, f"Unsafe stop lost backing or context: {saved!r}")
        command(port, "cont", "CONT refused Unsafe context")
        require(port.line(b"regs") == saved and frames(port) == parked, "Refusal disturbed ownership")
        command(port, "abort", "Aborted")
        require(frames(port) == idle, "Unsafe abort leaked backing")
        command(port, "drop BOUNDS")
    print("PAGES  RX, R, MDLP, guard, NX and SIMD faults, unsafe RSP and padding RIP, exit 42")


def check_multipage(port):
    before = port.line(b"buffers")
    root = register(port.hmp("info registers"), "CR3")
    initial = frames(port)
    require(not initial.owned, f"Expected an idle pool: {initial}")
    ordinary, reclaimed = inventory(port.line(b"map").decode(), port.line(b"status").decode())
    pool = {frame * PAGE for frame in ordinary | reclaimed}
    require(len(pool) == initial.free, "Guest pool differs from the boot descriptors")
    # Use the same virtual address for the controller, an ordinary RAM
    # store, and (in the following driver tests) the controller again.
    require(b"  CS 33\r\n*" in port.line(b"test nvme"), "Driver failed before large launch")
    command(port, "create PAIR 2")
    command(port, "create PAGES 8K")
    payload = image(MARKED)
    upload(port, "PAGES", payload)
    print("Upload SHA-256 PAGES", sha256(payload).hexdigest())
    live, first = spin(port, "run PAGES - PAIR", pool, root, True)
    backing = {address // PAGE for address in live.backing.values()}
    require(max(backing) - min(backing) >= USER_PAGES, "Fixture did not exercise scattered RAM")
    require(backing & ordinary and backing & reclaimed, "Expected both conventional and reclaimed RAM")
    held = initial.free - CHARGE
    report = frames(port)
    require((report.free, report.owned, report.peak) == (held, CHARGE, max(CHARGE, initial.peak)),
            f"Expected {USER_PAGES} user pages and four table pages: {report}")
    pressure(port, b"frames", held)
    require(not frames(port).free, "Pressure left spare backing")
    again, second = spin(port, "cont", pool, root, True)
    require(again == live and second > first, "Continuation changed backing or restarted the counter")
    command(port, "abort", "Output incomplete\r\nAborted")
    check_bytes(port, "PAIR", b"ok", incomplete=True)
    command(port, "drop PAIR")
    command(port, "drop PAGES")
    print(f"PAGES  BREAK / CONT at RSP {DEEP:X}, progress {first:X} -> {second:X}, stream 'ok'")
    print(f"QMP    {USER_PAGES} user frames + 4 tables, driver VA 40200000 -> RAM {live.backing[0x40200000]:X}")

    # Four stack pages require one more frame than was just returned.
    # The next three-page request must still fit without releasing pressure.
    command(port, "create TALL 8K")
    upload(port, "TALL", image(EXIT, stack_pages=4))
    available = frames(port)
    require(available.free == CHARGE, "Abort returned the wrong number of frames")
    reservations = port.line(b"buffers")
    command(port, "run TALL", "Running\r\nLaunch refused")
    require(frames(port) == available and port.line(b"buffers") == reservations,
            "Refusal one frame short changed ownership")
    retired(port, live, root)
    command(port, "drop TALL")

    # No free alternatives. Prove the same backing is clean after abort,
    # including both halves of the split write and the previous grant.
    command(port, "create CLEAN 8K")
    upload(port, "CLEAN", image(SPIN))
    reused, _ = spin(port, "run CLEAN", pool, root, False)
    require(reused == live, "Failed to force reuse under pressure")
    command(port, "abort", "Aborted")
    command(port, "drop CLEAN")
    check_terminal_paths(port, live, root)
    pressure(port, b"release", held)
    require(frames(port) == initial._replace(peak=initial.free), "Multi-page launch leaked frames")
    require(port.line(b"buffers") == before, "Multi-page launch leaked reservations")
    print("PAGES  one-frame shortage refused, exact fit reused cleared backing, balance restored")
