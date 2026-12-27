"""test/q35/execution/check_stack.py  |  Observe uploaded stack ownership.

COM1 drives the Monitor lifecycle. QMP reads the actual CPU tables and
physical backing. See monitor/docs/program.md and docs/test/regression.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

import re
import time
from typing import NamedTuple

from monitor.tools.artifacts import upload
from test.q35.monitor.check_buffers import check_bytes, ram
from test.q35.startup.check_guest import physical, require
from tools.build.program import EXIT, SPIN, executable, mix

PAGE = 4096
TEXT = 0x40001000
STACK = 0x40005000
FRAME_MASK = 0x000ffffffffff000
NX = 1 << 63

# RDTSC / MOV R8D,EAX; loop RDTSC / SUB EAX,R8D until 2 billion
# guest ticks have elapsed. This gives QMP a bounded read-only window
# before the first store, including when timer interrupts preempt it.
WAIT = bytes.fromhex("0f31 4189c0 0f31 4429c0 3d00943577 72f4")
MARKER = b"StackTag"
# LEA RDI,[RSP-4096]; MOVABS RAX,marker; MOV ECX,512; CLD; REP STOSQ
STAMP = bytes.fromhex("488dbc2400f0ffff 48b8") + MARKER + bytes.fromhex("b900020000 fc f348ab")


class Frames(NamedTuple):
    before: int
    released: int
    free: int
    owned: int
    peak: int
    stack: int


class Stack(NamedTuple):
    root: int
    leaf: int
    frame: int


def frames(port):
    status = port.line(b"status").decode()
    match = re.search(r"Frames before (\d+)  released (\d+)  free (\d+)  owned (\d+)"
                      r"  peak (\d+)  stack ([0-9A-F]+)\r\n", status)
    require(match, f"Missing frame ledger: {status!r}")
    return Frames(*map(int, match.groups()[:5]), int(match[6], 16))


def live_process(port, minimum_ip=TEXT):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        registers = port.hmp("info registers")
        if "CPL=3" in registers and register(registers, "RIP") >= minimum_ip:
            return registers
        time.sleep(0.01)
    raise RuntimeError("QMP never observed the uploaded program in ring 3")


def register(registers, name):
    return int(re.search(rf"\b{name}=([0-9a-f]+)", registers)[1], 16)


def user_stack(port, registers):
    root = table = register(registers, "CR3") & FRAME_MASK
    for shift in (39, 30, 21):
        entry, = physical(port, table + ((STACK >> shift) & 511) * 8)
        require(entry & 0x87 == 7, f"Unexpected user stack branch at {shift}: {entry:#x}")
        table = entry & FRAME_MASK
    leaf = table + ((STACK >> 12) & 511) * 8
    guard, entry, above = physical(port, leaf - 8, count=3)
    require(guard == above == 0 and entry & (NX | 0x107) == NX | 7,
            f"Unexpected guard or stack permissions: {guard:#x} {entry:#x} {above:#x}")
    require(register(registers, "EFER") & (1 << 11), "Stack NX is disabled")
    require(not register(registers, "CR4") & ((1 << 12) | (1 << 7) | (1 << 17)),
            "Stack proof requires four-level paging and untagged root switches")
    require(register(registers, "RSP") == STACK + PAGE, "Wrong stack top")
    frame = entry & FRAME_MASK
    require(port.hmp(f"gva2gpa {STACK:#x}").strip() == f"gpa: {frame:#x}",
            "QEMU's active translation differs from the walked stack leaf")
    return Stack(root, leaf, frame)


def original_descriptor(memory_map, frame):
    entries = [tuple(int(field, 16) for field in row)
               for row in re.findall(r"^([0-9A-F]+)  ([0-9A-F]+)  ([0-9A-F]+)  ([0-9A-F]+)\r?$",
                                     memory_map, re.M)]
    matches = [entry for entry in entries
               if entry[1] <= frame and frame + PAGE <= entry[1] + entry[2] * PAGE]
    require(len(matches) == 1, f"No unique original UEFI descriptor for {frame:#x}: {matches}")
    descriptor, = matches
    kind, _, _, attributes = descriptor
    require(frame >= 0x100000 and kind in (3, 4) and attributes == 0xf,
            f"Uploaded stack at {frame:#x} lacks reclaimed UEFI backing: {descriptor}")
    return descriptor


def reply(port, command, expected):
    response = port.line(command)
    require(response == expected, f"{command!r} replied {response!r}, expected {expected!r}")


def start(port, command):
    port.write(command + b"\r\n")
    response = port.until(b"*", alternate=b"Running\r\n")
    require(response == b"Running\r\n", f"{command!r} failed to start: {response!r}")
    return user_stack(port, live_process(port))


def upload_program(port, name, code):
    reply(port, f"create {name} 4K".encode(), b"OK\r\n*")
    upload(port, name, executable(code))


def hold_frames(port, count):
    port.write(b"test frames\r\n")
    response = port.until(b"*", timeout=20)
    require(response == f"Held {count} frames\r\n*".encode(), f"Frame pressure replied {response!r}")


def release_frames(port, count):
    port.write(b"test release\r\n")
    response = port.until(b"*", timeout=20)
    require(response == f"Returned {count} frames\r\n*".encode(),
            f"Release pressure replied {response!r}")


def unmapped(port, stack, monitor_root):
    registers = port.hmp("info registers")
    require("CPL=0" in registers and register(registers, "CR3") == monitor_root != stack.root,
            "Monitor did not regain its untagged root")
    # The old process root may be reused. Its exact leaf must already be
    # cleared while the frame is being held or before another run maps it.
    require(physical(port, stack.leaf) == [0], "Retired process still maps its stack")
    require(port.hmp(f"gva2gpa {STACK:#x}").strip() == "Unmapped",
            "The current root can still translate the retired stack")


def clean(port, stack):
    require(ram(port, stack.frame, PAGE) == bytes(PAGE),
            f"Uploaded process saw dirty backing at {stack.frame:#x} before its first store")


def marked(port, stack):
    require(ram(port, stack.frame, PAGE) == MARKER * (PAGE // len(MARKER)),
            f"Full-page ring 3 stack write missing at {stack.frame:#x}")


def spin_progress(port):
    match = re.search(rb"User CS 33  RIP [0-9A-F]+  RSP 40006000  RAX ([0-9A-F]+)",
                      port.line(b"regs"))
    require(match, "Suspended spin lost its ring 3 stack")
    return int(match[1], 16)


def check_break(port, stack, monitor_root, initial):
    # The first probe waits before STAMP, then uses RAX as a counter.
    live_process(port, TEXT + len(WAIT) + len(STAMP))
    marked(port, stack)
    require(port.send_break() == b"BREAK  suspended\r\n*", "BREAK did not park the marked process")
    first = spin_progress(port)
    unmapped(port, stack, monitor_root)
    report = frames(port)
    require((report.free, report.owned, report.stack) == (initial.free - 1, 1, stack.frame),
            f"Suspended stack accounting: {report}")
    for command in (b"test timer", b"read 1"):
        reply(port, command, b"Launch refused\r\n*")

    held = report.free
    hold_frames(port, held)
    report = frames(port)
    require((report.free, report.owned, report.stack) == (0, initial.free, stack.frame),
            f"Pressure included the suspended owner: {report}")
    marked(port, stack)
    require(start(port, b"cont") == stack, "CONT changed stack backing under exhaustion")
    time.sleep(0.06)
    require(port.send_break() == b"BREAK  suspended\r\n*", "Continued process did not suspend")
    second = spin_progress(port)
    require(second > first > int.from_bytes(MARKER, "little"),
            f"CONT did not preserve progress: {first:X} -> {second:X}")
    unmapped(port, stack, monitor_root)
    marked(port, stack)
    reply(port, b"abort", b"Aborted\r\n*")
    unmapped(port, stack, monitor_root)
    print(f"STACK  BREAK and CONT counter {first:X} -> {second:X}; ABORT at capacity")
    return held


def balance(port, free, owned):
    report = frames(port)
    require((report.free, report.owned, report.stack) == (free, owned, 0),
            f"Unexpected idle frame balance: {report}")
    return report


def check_reuse(port, stack, monitor_root, held):
    # Pressure stays in place so each launch can obtain exactly one frame.
    # Each new process waits before writing on the stack. The guard probe
    # first stamps the frame, then stores at the last byte below its base.
    guard = bytes.fromhex("c68424") + (-PAGE - 1).to_bytes(4, "little", signed=True) + b"\x00"
    for name, code, result in (
        ("STACKEXIT", WAIT + STAMP + EXIT, b"User CS 33  exit 42\r\n*"),
        ("STACKGUARD", WAIT + STAMP + guard + EXIT,
         f"User CS 33  fault 14  error 6  address {STACK - 1:X}\r\n*".encode()),
        ("STACKUNSAFE", WAIT + STAMP + bytes.fromhex("31e4 ebfe"), b"Unsafe context  suspended\r\n*"),
    ):
        balance(port, 1, held)
        upload_program(port, name, code)
        reused = start(port, f"run {name}".encode())
        require(reused.frame == stack.frame, f"{name} failed to reuse physical stack under pressure")
        clean(port, reused)
        response = port.until(b"*", timeout=10)
        require(response == result, f"{name} replied {response!r}, expected {result!r}")
        unmapped(port, reused, monitor_root)
        if name == "STACKUNSAFE":
            parked = frames(port)
            require((parked.free, parked.owned, parked.stack) == (0, held + 1, stack.frame),
                    f"Unsafe suspension lost ownership: {parked}")
            saved = port.line(b"regs")
            require(b"  RSP 0  " in saved, f"Unsafe RSP was lost: {saved!r}")
            reply(port, b"cont", b"CONT refused Unsafe context\r\n*")
            require(port.line(b"regs") == saved and frames(port) == parked,
                    "Refused CONT changed the parked context or frame ownership")
            marked(port, reused)
            reply(port, b"abort", b"Aborted\r\n*")
            unmapped(port, reused, monitor_root)
        balance(port, 1, held)
        reply(port, f"drop {name}".encode(), b"OK\r\n*")
    print(f"STACK  forced reuse at {stack.frame:X} after abort, exit and guard fault; all 4096 bytes clean")


def check_pressure_refusal(port, initial):
    upload_program(port, "STACKMIX", mix())
    for name, size in ((b"STACKIN", 8), (b"STACKOUT", 3), (b"STACKLOG", 5), (b"STACKKEEP", 8)):
        reply(port, b"create " + name + f" {size}".encode(), b"OK\r\n*")
    reply(port, b"put STACKIN 00FF", b"OK\r\n*")
    reply(port, b"put STACKKEEP 4D44", b"OK\r\n*")
    inventory = port.line(b"buffers")
    hold_frames(port, initial.free)
    balance(port, 0, initial.free)
    command = b"run STACKMIX STACKIN STACKOUT STACKLOG"
    reply(port, command, b"Running\r\nLaunch refused\r\n*")
    reply(port, b"buffers", inventory)
    check_bytes(port, "STACKIN", b"\x00\xff")
    check_bytes(port, "STACKKEEP", b"MD")
    balance(port, 0, initial.free)
    release_frames(port, initial.free)
    reply(port, command, b"Running\r\nUser CS 33  exit 0\r\n*")
    check_bytes(port, "STACKOUT", b"\x00\x80\xff")
    check_bytes(port, "STACKLOG", b"Run\r\n")
    balance(port, initial.free, 0)
    for name in (b"STACKMIX", b"STACKIN", b"STACKOUT", b"STACKLOG", b"STACKKEEP"):
        reply(port, b"drop " + name, b"OK\r\n*")
    print("STACK  depleted launch rolled back all grants; retry published both streams")


def check_stack(port, memory_map):
    inventory = port.line(b"buffers")
    monitor_root = register(port.hmp("info registers"), "CR3")
    upload_program(port, "STACKPROBE", WAIT + STAMP + SPIN)
    initial = frames(port)
    require(initial.free > 1 and initial.owned == initial.stack == 0 and initial.released > 0,
            f"Expected a clean frame ledger with released capacity: {initial}")

    stack = start(port, b"run STACKPROBE")
    kind, base, pages, attributes = original_descriptor(memory_map, stack.frame)
    clean(port, stack)
    print(f"STACK  VA {STACK:X}..{STACK + PAGE - 1:X} RW/NX -> PA {stack.frame:X}, "
          f"UEFI type {kind} base {base:X} pages {pages:X} attrs {attributes:X}")

    held = check_break(port, stack, monitor_root, initial)
    check_reuse(port, stack, monitor_root, held)
    release_frames(port, held)
    balance(port, initial.free, 0)
    reply(port, b"drop STACKPROBE", b"OK\r\n*")
    check_pressure_refusal(port, initial)
    final = frames(port)
    require(final == initial._replace(peak=initial.free), f"Frame ledger changed: {initial} -> {final}")
    reply(port, b"buffers", inventory)
    reply(port, b"map", memory_map.encode())
    print(f"STACK  initial {initial.free} free; peak {final.peak} owned; final {final.free} free")
