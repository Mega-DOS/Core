"""test/q35/execution/check_arena.py  |  Qualify one resident C tool.

Drive the Monitor over COM1. Compare exports against a host transformation
and inspect the live process through QMP. See docs/test/guest-programs.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from hashlib import sha256
import json
import re
from struct import pack, unpack_from
import time

from monitor.tools.artifacts import upload
from test.guest.x86_64.multipage import BAD_STACK, image as fixture
from test.q35.execution.check_multipage import Layout, retired, walk
from test.q35.execution.check_stack import PAGE, frames, live_process, register
from test.q35.execution.check_streams import (check_parked, command, image_memory,
                                              install, interrupt_after)
from test.q35.monitor.check_buffers import check_bytes, ram
from test.q35.startup.check_frames import inventory, pressure
from test.q35.startup.check_guest import require

SOURCE = bytes((17*i + 31*(i//256)) % 256 for i in range(8192))
EXPECTED = SOURCE[::-1].hex().upper().encode()
RUN = "run ARENA SRC BIN LOG"
DONE = "Running\r\nUser CS 33  exit 0"
# Three code pages, one constant page, one writable counter page,
# 4,096 arena pages, MDLP and 64 stack pages. One guard has no frame.
ARENA = 0x40006000
LARGE = Layout(0x40004000, 0x41006000, 0x41048000, 4166, 9)
CHARGE = LARGE.users + LARGE.tables


def destinations(port, size=len(EXPECTED), log=6):
    command(port, f"create BIN {size}")
    command(port, f"create LOG {log}")


def results(port, output=EXPECTED, log=b"done\r\n", *, partial=False, lost=False):
    for name, data, incomplete in (("BIN", output, partial), ("LOG", log, lost)):
        check_bytes(port, name, data, incomplete)
        if incomplete:
            command(port, f"save {name}", "Incomplete output. Use dump")
            command(port, f"run ARENA {name}", "RUN refused Input requires a complete buffer")
        command(port, f"drop {name}")


def mapped_bytes(port, mapping, start, size):
    # Adjacent user pages need not have adjacent physical backing.
    # Read one physical run per QMP request, capped at 1 MiB.
    data = bytearray()
    va = start
    while va < start + size:
        pa = mapping.backing[va]
        span = PAGE
        while (span < 1 << 20 and va + span < start + size
               and mapping.backing[va + span] == pa + span):
            span += PAGE
        data.extend(ram(port, pa, span))
        va += span
    return data


def compute_break(port, pool, image, diagnostics):
    # Stop the emulator only for a coherent page-table observation.
    # Then resume the CPU. The guest handles a real UART BREAK through
    # its own timer while the C loop is checking uninitialized storage.
    port.write((RUN if diagnostics else "run ARENA SRC BIN").encode() + b"\r\n")
    port.expect(b"Running\r\n")
    registers = live_process(port)
    port.execute("stop")
    try:
        mapping = walk(port, registers, pool, LARGE)
        # Compare the actual linked bytes and their page tails. The
        # independent file check fixes the first two PE section offsets.
        for header, va, pages in ((456, 0x40001000, 3), (496, LARGE.constants, 1)):
            extent, _, _, offset = unpack_from("<IIII", image, header + 8)
            expected = image[offset:offset + extent].ljust(pages * PAGE, b"\0")
            require(mapped_bytes(port, mapping, va, pages * PAGE) == expected,
                    f"Incorrect image or uncleared padding at {va:X}")
        grants = [(1, 10, 1, 0x00010100), (2, 11, 2, 0x00080100)]
        if diagnostics:
            grants.append((3, 12, 2, 0x00080100))
        size = LARGE.users * PAGE
        length = 48 + 16 * len(grants)
        record = pack("<4sHHIIQQIIQ", b"MDLP", 1, 48, length, 0, size, size, len(grants), 0, 0)
        record += b"".join(pack("<IIII", *grant) for grant in grants)
        require(ram(port, mapping.backing[LARGE.record], PAGE) == record.ljust(PAGE, b"\0"),
                "Wrong job guarantee, arguments, grants or launch page padding")
        # No input or recursion yet. Even on reuse only the top stack
        # page holds C frames. The initial counter occupies four bytes.
        require(ram(port, mapping.backing[ARENA - PAGE], PAGE) == pack("<I", 1 << 24).ljust(PAGE, b"\0"),
                "Dirty counter page")
        require(not any(mapped_bytes(port, mapping, LARGE.top - 64 * PAGE, 63 * PAGE)),
                "Stale deep stack on entry")
    finally:
        port.execute("cont")
    require(port.send_break() == b"BREAK  suspended\r\n*", "Missed computation")
    # A proper prefix of marked pages proves a timer stop during the
    # scan. A restarted process would see its own earlier marks as dirt.
    data = mapped_bytes(port, mapping, ARENA, 1 << 24)
    marked = data[::PAGE].count(0xa5)
    require(0 < marked < 4096 and data[::PAGE] == b"\xa5" * marked + bytes(4096 - marked),
            f"BREAK missed the arena scan ({marked} pages)")
    data[0:marked * PAGE:PAGE] = bytes(marked)
    require(not any(data), "Nonzero arena tail")
    print(f"ARENA  BREAK during scan after {marked} of 4096 pages, {len(grants)} grants")
    return mapping, marked


def parked(port, mapping, root, amount):
    retired(port, mapping, root, LARGE)
    check_parked(port, "ARENA", EXPECTED[:amount], b"")
    saved = port.line(b"regs")
    rip, rsp = (int(n, 16) for n in re.search(rb"RIP (\w+)  RSP (\w+)", saved).groups())
    require(0x40002000 <= rip < LARGE.constants and LARGE.top - 64 * PAGE <= rsp < LARGE.top,
            f"Wrong C context {saved!r}")
    return saved.decode().splitlines()[0]


def check_continuation(port, pool, root, idle, image):
    destinations(port)
    memory = image_memory(port)
    mapping, marked = compute_break(port, pool, image, True)
    active = idle._replace(free=idle.free - CHARGE, owned=CHARGE)
    require(frames(port) == active, "Wrong parked balance")
    scan = parked(port, mapping, root, 0)

    # After INT 81h the pending read result lives in registers. The
    # bytes already stored in the arena form an earlier complete prefix.
    interrupt_after(port, "cont", SOURCE[:16], (mapping.backing[ARENA], 16))
    reading = parked(port, mapping, root, 0)
    copied = (1 << 24) - int.from_bytes(ram(port, mapping.backing[ARENA - PAGE], 4), "little")
    require(0 < copied < len(SOURCE) and copied % 8 == 0, f"Missed input BREAK at {copied}")
    prefix = bytearray(len(SOURCE))
    prefix[::PAGE] = b"\xa5" * (len(SOURCE) // PAGE)
    prefix[:copied] = SOURCE[:copied]
    require(mapped_bytes(port, mapping, ARENA, len(SOURCE)) == prefix and frames(port) == active,
            "Input BREAK lost progress or backing")

    interrupt_after(port, "cont", EXPECTED[:16], memory)
    amount = written(port)
    writing = parked(port, mapping, root, amount)
    require(mapped_bytes(port, mapping, ARENA, len(SOURCE)) == SOURCE and frames(port) == active,
            "Output BREAK lost the arena or backing")
    require(any(ram(port, mapping.backing[LARGE.top - 3 * PAGE], PAGE)), "No deep recursive stack")
    print(f"ARENA  BREAK after {copied} bytes stored, then {amount} bytes written")

    # Retain only this process's frames. Once it exits the next launch
    # must use exactly these pages, including the prior record and stack.
    pressure(port, b"frames", active.free)
    full = active._replace(free=0, owned=idle.free, peak=idle.free)
    require(frames(port) == full, "Pressure missed a frame")
    command(port, "cont", DONE)
    retired(port, mapping, root, LARGE)
    results(port)
    available = full._replace(free=CHARGE, owned=active.free)
    require(frames(port) == available, "Leaked frames after continuation")

    # Omit the third grant on forced reuse. The entire record, zero
    # storage and deeper stack are inspected again before the first read.
    command(port, "create BIN 16K")
    again, _ = compute_break(port, pool, image, False)
    require(again == mapping and frames(port) == full, "Did not force exact reuse")
    retired(port, again, root, LARGE)
    interrupt_after(port, "cont", EXPECTED[:16], memory)
    partial = written(port)
    command(port, "abort", "Output incomplete\r\nAborted")
    retired(port, again, root, LARGE)
    check_bytes(port, "BIN", EXPECTED[:partial], incomplete=True)
    command(port, "drop BIN")
    require(frames(port) == available, "Abort did not release the entire charge")
    pressure(port, b"release", active.free)
    print(f"ARENA  reused {CHARGE} cleared frames, no stale log grant, abort after {partial} bytes")
    return dict(marked_pages=marked, input_stored=copied, output_written=amount,
                aborted_prefix=partial, scan=scan, reading=reading, writing=writing)


def written(port):
    row = re.search(rb"^BIN +(\d+) +\d+  IN USE\r$", port.line(b"buffers"), re.M)
    require(row and 0 < int(row[1]) < len(EXPECTED), "Missed output BREAK")
    return int(row[1])


def check_outcomes(port, idle, image):
    # Shorten just one writer at a time. A missing byte in the log
    # leaves a good artifact that another real program can use.
    destinations(port, size=len(EXPECTED) - 1, log=32)
    command(port, RUN, "Running\r\nOutput incomplete\r\nUser CS 33  exit 5")
    results(port, EXPECTED[:-1], b"write failed\r\n", partial=True)
    require(frames(port) == idle, "Short output leaked frames")
    destinations(port, log=5)
    command(port, RUN, "Running\r\nDiagnostics incomplete\r\nUser CS 33  exit 0")
    command(port, "create LENGTH 8")
    command(port, "run COUNT BIN LENGTH", DONE)
    check_bytes(port, "LENGTH", b"16384")
    command(port, "drop LENGTH")
    results(port, log=b"done\r", lost=True)
    require(frames(port) == idle, "Short log leaked frames")

    for line, code, error in (("run ARENA - BIN LOG", 1, b"missing stream\r\n"),
                              ("run TINY SRC BIN LOG", 4, b"arena full\r\n")):
        destinations(port, log=32)
        command(port, line, f"Running\r\nOutput incomplete\r\nUser CS 33  exit {code}")
        results(port, b"", error, partial=True)
        require(frames(port) == idle, f"Leaked frames after {line}")
    print("ARENA  short output, short log, missing input and exhaustion kept independent outcomes")

    # Keep the C instructions intact. Reduce both size fields to one
    # usable page so recursion actually reaches its absent lower guard.
    short = bytearray(image)
    opt = int.from_bytes(short[60:64], "little") + 24
    short[opt + 72:opt + 88] = pack("<QQ", PAGE, PAGE)
    command(port, "create SHALLOW 12K")
    upload(port, "SHALLOW", bytes(short))
    destinations(port)
    fault = port.line(b"run SHALLOW SRC BIN LOG")
    require(re.fullmatch(rb"Running\r\nOutput incomplete\r\nDiagnostics incomplete\r\n"
                         rb"User CS 33  fault 14  error 6  address 41007[0-9A-F]{3}\r\n\*", fault),
            f"Expected a write to the guard: {fault!r}")
    results(port, b"", b"", partial=True, lost=True)
    command(port, "drop SHALLOW")
    require(frames(port) == idle, "Guard fault leaked frames")
    print("ARENA ", fault.decode().splitlines()[3])

    # A separate controlled program parks with an invalid RSP. Refused
    # continuation must leave all four reservations intact for abort.
    command(port, "create UNSAFE 8K")
    upload(port, "UNSAFE", fixture(BAD_STACK))
    destinations(port)
    command(port, "run UNSAFE SRC BIN LOG", "Running\r\nUnsafe context  suspended")
    saved, busy = port.line(b"regs"), frames(port)
    command(port, "cont", "CONT refused Unsafe context")
    check_parked(port, "UNSAFE", b"", b"")
    require(port.line(b"regs") == saved and frames(port) == busy and busy.owned == 1548,
            "Unsafe continuation lost context or pages")
    command(port, "abort", "Output incomplete\r\nDiagnostics incomplete\r\nAborted")
    results(port, b"", b"", partial=True, lost=True)
    command(port, "drop UNSAFE")
    require(frames(port) == idle, "Unsafe abort leaked frames")
    return fault.decode().splitlines()[3]


def check_retry(port, idle):
    destinations(port)
    before = port.line(b"buffers")
    command(port, "run ARENA SRC BIN BIN", "RUN refused Output and diagnostics must differ")
    pressure(port, b"frames", idle.free)
    command(port, RUN, "Running\r\nLaunch refused")
    require(port.line(b"buffers") == before and frames(port) == idle._replace(free=0, owned=idle.free),
            "Admission refusal changed pins, writers or frame balance")
    pressure(port, b"release", idle.free)
    command(port, RUN, DONE)
    results(port)
    require(frames(port) == idle, "Retry leaked frames")
    print("ARENA  refused at zero free, retried with the original reservations")


def check_arena(port, directory, build_output, program_hashes):
    port.ready()
    initial = frames(port)
    empty = port.line(b"buffers")
    tiny = install(port, build_output / "tiny.exe", "TINY", program_hashes)
    root = register(port.hmp("info registers"), "CR3")
    ordinary, reclaimed = inventory(port.line(b"map").decode(), port.line(b"status").decode())
    pool = {n * PAGE for n in ordinary | reclaimed}
    image = install(port, build_output / "arena.exe", "ARENA", program_hashes)
    command(port, "create SRC 8K")
    upload(port, "SRC", SOURCE)
    destinations(port)
    require(b"2043904 / 2097152 bytes free" in port.line(b"buffers"), "Wrong five-buffer charge")
    start = time.monotonic()
    command(port, RUN, DONE)
    elapsed = time.monotonic() - start
    results(port)
    check_bytes(port, "SRC", SOURCE)
    check_bytes(port, "ARENA", image)
    idle = frames(port)
    require(idle == initial._replace(peak=CHARGE), "Bad resident charge")
    print(f"ARENA  {len(SOURCE)} to {len(EXPECTED)} bytes in {elapsed:.4f} s, peak {CHARGE}")
    progress = check_continuation(port, pool, root, idle, image)
    final = frames(port)
    require(final == idle._replace(peak=initial.free), "Pressure leaked backing")
    install(port, build_output / "count.exe", "COUNT", program_hashes)
    fault = check_outcomes(port, final, image)
    check_retry(port, final)
    for name, payload in (("ARENA", image), ("TINY", tiny), ("SRC", SOURCE)):
        check_bytes(port, name, payload)
        command(port, "drop " + name)
    command(port, "drop COUNT")
    last = frames(port)
    require(port.line(b"buffers") == empty and last == final, "Final balance changed")
    summary = dict(programs={name: program_hashes[name] for name in ("arena.exe", "tiny.exe")},
                   input_sha256=sha256(SOURCE).hexdigest(), output_sha256=sha256(EXPECTED).hexdigest(),
                   user_pages=LARGE.users, tables=LARGE.tables, frames_before=initial._asdict(),
                   after_run=idle._asdict(), final=last._asdict(), seconds=elapsed,
                   guard=fault, **progress)
    (directory / "arena.json").write_text(json.dumps(summary, indent=2) + "\n")
