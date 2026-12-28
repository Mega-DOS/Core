"""test/q35/execution/check_compiler.py  |  Drive one cc65 qualification boot.

COM1 moves files and controls the program. QMP observes guest memory and
delivers BREAK. See docs/test/compiler.md for the independent checks.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from hashlib import sha256
import json
import re
from struct import pack, unpack_from
import time

from monitor.tools.artifacts import ACK, begin, export, packets, upload
from test.q35.execution.check_arena import mapped_bytes
from test.q35.execution.check_multipage import Layout, retired, walk
from test.q35.execution.check_stack import PAGE, frames, register
from test.q35.execution.check_streams import command, image_memory
from test.q35.execution.compiler_output import examples, increments, proof_image, proof_reply
from test.q35.monitor.check_buffers import inventory as buffers, ram
from test.q35.startup.check_frames import inventory
from test.q35.startup.check_guest import require

RUN = "run CC SOURCE ASSEMBLY DIAGNOSTICS"
OK = "Running\r\nUser CS 33  exit 0"
ERROR = "Running\r\nOutput incomplete\r\nUser CS 33  exit 1"
ABORT = "Output incomplete\r\nDiagnostics incomplete\r\nAborted"
INVALID = b"long program_main(void) {\n    long i = 0;\n    return i + ;\n}\n"
POOL = 2 << 20
STACK = 64 * PAGE
# The pinned image needs two RX, one R and 33 RW pages. MDLP, one
# absent guard and the stack follow. One leaf table covers this range.
CC = Layout(0x40003000, 0x40025000, 0x40067000, 101, 1)
CHARGE = CC.users + CC.tables


def elapsed(start):
    return round((time.monotonic() - start) * 1000, 2)


def put(port, name, data):
    command(port, f"create {name} {len(data)}")
    start = time.monotonic()
    upload(port, name, data)
    return elapsed(start)


def get(port, name, destination, incomplete=False):
    if incomplete:
        command(port, "save " + name, "Incomplete output. Use dump")
        command(port, "run CC " + name, "RUN refused Input requires a complete buffer")
    path, size = export(port, name, destination, diagnostic=incomplete)
    data = path.read_bytes()
    require(len(data) == size, f"Short export of {name}")
    return data


def interrupt_export(port, expected, name="ASSEMBLY"):
    # Interrupt SAVE after its first data frame, before acknowledging
    # those bytes. A fresh SAVE must still start at byte zero.
    before = port.line(b"buffers")
    begin(port, b"SAVE", name, True)
    stream = packets(expected)
    port.expect(next(stream))
    port.write(ACK)
    port.expect(next(stream))
    port.execute("chardev-send-break", id="com1")
    port.recover()
    require(port.line(b"buffers") == before, "Interrupted export changed buffer state")


def present(snapshot, data):
    # Monitor buffers start on page boundaries within the EFI image.
    return any(snapshot.startswith(data, i) for i in range(0, len(snapshot), PAGE))


def check_image(port, mapping, image, folder, layout):
    # Compare both immutable sections and their zero tails with the
    # actual input. The reference file's section headers start at 456.
    code_pages = (layout.constants - 0x40001000) // PAGE
    for header, va, pages in ((456, 0x40001000, code_pages), (496, layout.constants, 1)):
        extent, _, _, offset = unpack_from("<IIII", image, header + 8)
        expected = image[offset:offset + extent].ljust(pages * PAGE, b"\0")
        require(mapped_bytes(port, mapping, va, pages * PAGE) == expected,
                f"Wrong code or constants at {va:X}")
    # The entry stub receives this read-only page and its length in
    # RDI and RSI. No arguments, one read grant and two write grants.
    size = layout.users * PAGE
    record = pack("<4sHHIIQQIIQ", b"MDLP", 1, 48, 96, 0, size, size, 3, 0, 0)
    record += pack("<IIII", 1, 10, 1, 0x00010100)
    record += pack("<IIII", 2, 11, 2, 0x00080100)
    record += pack("<IIII", 3, 12, 2, 0x00080100)
    page = ram(port, mapping.backing[layout.record], PAGE)
    require(page == record.ljust(PAGE, b"\0"), "Wrong launch record or padding")
    (folder / "mdlp.bin").write_bytes(page)


def interrupt(port, folder, image, baseline, initial, result, *, run=RUN, layout=CC,
              destination="ASSEMBLY", prefix_bytes=32):
    charge = layout.users + layout.tables
    memory = image_memory(port)
    ordinary, released = inventory(port.line(b"map").decode(), port.line(b"status").decode())
    pool = {i * PAGE for i in ordinary | released}
    root = register(port.hmp("info registers"), "CR3")
    # Executable headers share an MZ prefix with the tools already in
    # memory. LD must wait for bytes that uniquely identify its output.
    prefix = baseline[:prefix_bytes]
    require(not present(ram(port, *memory), prefix), f"Stale {destination} prefix")
    port.write(run.encode() + b"\r\n")
    port.expect(b"Running\r\n")
    deadline = time.monotonic() + 5
    while not present(ram(port, *memory), prefix):
        require(time.monotonic() < deadline, f"No {destination} in monitor RAM")

    # Freeze only to observe a coherent mapping. The user root stays
    # installed across a stream trap. Resume before sending UART BREAK.
    port.execute("stop")
    try:
        registers = port.hmp("info registers")
        require(register(registers, "CR3") != root, f"Missed {run}")
        mapping = walk(port, registers, pool, layout)
        check_image(port, mapping, image, folder, layout)
    finally:
        port.execute("cont")
    require(port.send_break() == b"BREAK  suspended\r\n*", "Missed BREAK")
    retired(port, mapping, root, layout)
    saved = port.line(b"regs")
    status = port.line(b"buffers")
    (folder / "suspended.txt").write_bytes(saved + status)
    context = re.match(rb"User CS 33  RIP ([0-9A-F]+)  RSP ([0-9A-F]+) ", saved)
    require(context and 0x40001000 <= int(context[1], 16) < layout.constants
            and layout.top - STACK <= int(context[2], 16) < layout.top, f"Bad context {saved!r}")
    match = re.search(rb"^" + destination.encode() + rb" +(\d+) +\d+  IN USE\r$", status, re.M)
    require(match and status.count(b"IN USE") == 4, f"Unpinned streams {status!r}")
    progress = int(match[1])
    require(len(prefix) <= progress < len(baseline) and present(ram(port, *memory), baseline[:progress]),
            f"Expected partial {destination} at BREAK, got {progress} bytes")
    stack = mapped_bytes(port, mapping, layout.top - STACK, STACK)
    live = frames(port)
    require(live == initial._replace(free=initial.free - charge, owned=charge, peak=max(initial.peak, charge)),
            f"Bad suspended ledger {live}")
    result.update(progress=progress, live=live._asdict(), user_pages=len(mapping.backing),
                  leaf_pages=len(mapping.leaves), stack_nonzero_span=len(stack.lstrip(b"\0")))
    return mapping, root


def diagnostics(log, error, result):
    detail = rb"error at line \d+, byte \d+ - " + re.escape(error) + b"\r\n" if error else b""
    match = re.fullmatch(detail + rb"arena=(\d+) stack_sample=(\d+)\r\n", log)
    require(match, f"Bad diagnostics {log!r}")
    arena, stack = map(int, match.groups())
    require(0 < arena <= 131072 and 0 < stack <= STACK, f"Bad measurements {log!r}")
    if error == b"arena exhausted":
        require(arena == 131072, "Premature exhaustion")
    elif error == b"expected expression":
        require(log.startswith(b"error at line 3, byte 57 - "), "Wrong syntax location")
    elif not error:
        require(arena == result["source_bytes"] + result["assembly_bytes"], "Wrong arena use")
    result.update(arena=arena, stack_sample=stack)


def exercise(port, out, image, initial, name, source, *, capacity=16384, error=b"",
             action=None, baseline=b"", retry_export=False):
    folder = out / name
    folder.mkdir()
    (folder / "input.c").write_bytes(source)
    result = dict(case=name, source_sha256=sha256(source).hexdigest(), source_bytes=len(source),
                  capacity=capacity, upload_ms=put(port, "SOURCE", source))
    command(port, f"create ASSEMBLY {capacity}")
    command(port, "create DIAGNOSTICS 512")
    charge = sum((n + PAGE - 1) // PAGE * PAGE for n in (len(image), len(source), capacity, 512))
    result["pool_bytes"] = charge
    before = port.line(b"buffers").decode()
    require(before == buffers(POOL - charge, ("CC", len(image), len(image), "COMPLETE"),
                              ("SOURCE", len(source), len(source), "COMPLETE"),
                              ("ASSEMBLY", 0, capacity, "EMPTY"), ("DIAGNOSTICS", 0, 512, "EMPTY")),
            f"Bad reservations {before!r}")
    (folder / "buffers.txt").write_text(before)
    start = time.monotonic()
    aborted = action == "abort"
    if action:
        mapping, root = interrupt(port, folder, image, baseline, initial, result)
        reply = command(port, action, ABORT if aborted else OK)
    else:
        reply = command(port, RUN, ERROR if error else OK)
    result.update(reply=reply, run_ms=elapsed(start))
    if action:
        retired(port, mapping, root, CC)
    after = frames(port)
    result["after"] = after._asdict()
    require(after == initial._replace(peak=CHARGE), f"Bad frame balance {after}")
    if retry_export:
        interrupt_export(port, baseline)
        result["interrupted_export"] = True
    snapshot = ram(port, *image_memory(port))
    start = time.monotonic()
    asm = get(port, "ASSEMBLY", folder / "output.s", aborted or bool(error))
    result["export_ms"] = elapsed(start)
    log = get(port, "DIAGNOSTICS", folder / "log.txt", aborted)
    require(get(port, "SOURCE", folder / "retained.c") == source, "Changed input")
    require(all(present(snapshot, data) for data in (asm, log, source) if data),
            "Export disagrees with monitor RAM")
    result.update(assembly_bytes=len(asm), assembly_sha256=sha256(asm).hexdigest(),
                  log=log.decode("ascii"), log_sha256=sha256(log).hexdigest())
    if aborted:
        require(asm == baseline[:result["progress"]] and not log, "Wrong abort prefix or log")
    else:
        diagnostics(log, error, result)
        if error:
            expected = baseline[:capacity] if error == b"output full" else b""
            require(asm == expected, "Unexpected assembly on failure")
    for label in ("SOURCE", "ASSEMBLY", "DIAGNOSTICS"):
        command(port, "drop " + label)
    return result, asm, log


def run_proof(port, image, expected, result):
    put(port, "PROOF", image)
    reply = command(port, "run PROOF", proof_reply(expected))
    result.update(proof_sha256=sha256(image).hexdigest(), expected=expected, proof_reply=reply)
    command(port, "drop PROOF")


def check_compiler(port, out, image, parameters):
    initial = frames(port)
    require(initial.owned == initial.peak == 0, f"Not a fresh boot {initial}")
    report = dict(initial=initial._asdict(), cc_upload_ms=put(port, "CC", image), cases={})
    before = port.line(b"buffers")
    report["pool_refusal"] = command(port, "create BIG 2M", "Not enough buffer RAM")
    require(port.line(b"buffers") == before and frames(port) == initial, "Pool refusal leaked")

    def run(name, source, expected=None, target=None, **options):
        result, asm, log = exercise(port, out, image, initial, name, source, **options)
        if expected is not None:
            proof = proof_image(out / name, asm, target)
            run_proof(port, proof, expected, result)
        require(port.line(b"buffers") == before and frames(port) == initial._replace(peak=CHARGE),
                f"Leaked resources after {name}")
        (out / name / "result.json").write_text(json.dumps(result, indent=2) + "\n")
        report["cases"][name] = result
        print(name, len(asm), "bytes", result["run_ms"], "ms", flush=True)
        return asm, log

    linear, square = examples(*parameters)
    first = run("linear", *linear)
    other = run("square", *square)
    require(first[0] != other[0], "Unchanged assembly")
    run("invalid", INVALID, error=b"expected expression")
    run("short", linear.source, capacity=len(first[0]) - 1, error=b"output full", baseline=first[0])
    run("exhaust", increments(1100).source, capacity=150000, error=b"arena exhausted")
    long = increments(560)
    baseline = run("baseline", *long, capacity=110000)
    resumed = run("continue", *long, capacity=110000, action="cont", baseline=baseline[0])
    require(resumed == baseline, "Changed bytes after BREAK")
    run("abort", long.source, capacity=110000, action="abort", baseline=baseline[0])
    retry = run("retry", *linear, capacity=len(first[0]), baseline=first[0], retry_export=True)
    require(retry == first, "Changed exact-fit retry")
    require(get(port, "CC", out / "retained.exe") == image, "Changed compiler")
    command(port, "drop CC")
    require(port.line(b"buffers").decode() == buffers(POOL), "Monitor pool not restored")
    final = frames(port)
    require(final == initial._replace(peak=CHARGE), f"Bad final ledger {final}")
    report["final"] = final._asdict()
    return report
