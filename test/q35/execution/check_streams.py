"""test/q35/execution/check_streams.py  |  Exercise real Stage 0 programs over COM1.

Upload each PE image like any other file. Check replies and compare exports
on the host independently of the program. See docs/test/guest-programs.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from hashlib import sha256
import re
import time

from monitor.tools.artifacts import ACK, begin, packets, upload
from test.q35.monitor.check_buffers import check_bytes, examination, ram
from test.q35.startup.check_guest import banner, require
from test.q35.monitor.check_screen import compare
from tools.build.ports import CPUS, check_program
from tools.console.keyboard import type_keys


def command(port, line, expected="OK"):
    reply = port.line(line.encode()).decode()
    require(reply == expected + "\r\n*", f"{line} returned {reply!r}, expected {expected!r}")
    return reply


def install(port, path, name, program_hashes):
    image = path.read_bytes()
    check_program(image, CPUS["x86_64"], path)
    command(port, f"create {name} {len(image)}")
    program_hashes[path.name] = sha256(image).hexdigest()
    print("Upload SHA-256", path.name, program_hashes[path.name], flush=True)
    upload(port, name, image)
    return image


def check_result(port, name, data, complete, interrupt=False):
    before = port.line(b"buffers")
    preview = examination(0, data) if data else "Outside buffer length"
    command(port, f"exam {name} 0", preview)
    if interrupt:
        # Stop `dump` after the prefix has arrived but before its ACK.
        begin(port, b"DUMP", name, True)
        header, first, _ = packets(data)
        port.expect(header)
        port.write(ACK)
        port.expect(first)
        port.execute("chardev-send-break", id="com1")
        port.recover()
    check_bytes(port, name, data, not complete)
    require(port.line(b"buffers") == before, "Export or inspection changed eligibility")
    command(port, "create LENGTH 8")
    if complete:
        command(port, f"run COUNT {name} LENGTH", "Running\r\nUser CS 33  exit 0")
        check_bytes(port, "LENGTH", str(len(data)).encode())
    else:
        command(port, f"save {name}", "Incomplete output. Use dump")
        command(port, f"run {name}", "RUN refused Incomplete output. Use dump")
        command(port, f"run COUNT {name} LENGTH", "RUN refused Input requires a complete buffer")
        command(port, "put LENGTH -")  # refusal did not consume the reservation
    command(port, "drop LENGTH")


def check_producer(port, directory):
    # The plan supplies the exit choice and the two counts the producer
    # must observe. Compare against the independent results in spec 12.
    # Capacity zero means absent. E requests zero bytes on both writers.
    cases = (
        # mode, capacity o/e, complete o/e (None means no such result)
        ("0", 3, 3, True, True), ("0", 3, 2, True, False),
        ("0", 2, 3, False, True), ("0", 2, 2, False, False),
        ("7", 3, 3, False, True), ("7", 3, 2, False, False),
        ("7", 2, 3, False, True), ("7", 2, 2, False, False),
        ("F", 3, 3, False, False), ("F", 2, 3, False, False),
        ("0", 0, 3, None, True), ("0", 3, 0, True, None),
        ("0", 0, 0, None, None), ("0", 0, 2, None, False),
        ("7", 0, 3, None, True), ("E", 3, 3, True, True),
    )
    with (directory / "completion.log").open("w") as record:
        for mode, output, log, good_output, good_log in cases:
            destinations = (("BIN", output, b"\x00\x80\xff", good_output),
                            ("LOG", log, b"Run", good_log))
            command(port, "create PLAN 3")
            upload(port, "PLAN", bytes((ord(mode), output, log)))
            for name, size, _, _ in destinations:
                if size:
                    command(port, f"create {name} {size}")
            run = f"run PRODUCER PLAN {'BIN' if output else '-'} {'LOG' if log else '-'}"
            loss = "Output incomplete\r\n" if good_output is False else ""
            if good_log is False:
                loss += "Diagnostics incomplete\r\n"
            end = {"0": "exit 0", "7": "exit 7", "F": "fault 6  error 0", "E": "exit 0"}[mode]
            reply = command(port, run, f"Running\r\n{loss}User CS 33  {end}")
            print(f"Plan {mode}, capacities {output}/{log}\n*{run}\n{reply}", file=record)
            for name, size, data, complete in destinations:
                if size:
                    expected = b"" if mode == "E" else data[:size]
                    check_result(port, name, expected, complete,
                                 interrupt=(mode == "0" and name == "LOG" and output == 3 and log == 2))
                    print(name, "save" if complete else "dump", expected.hex(" "), file=record)
                    command(port, f"drop {name}")
            command(port, "drop PLAN")
    command(port, "create LOG 3")
    command(port, "run PRODUCER - - LOG", "Running\r\nUser CS 33  exit 0")
    check_bytes(port, "LOG", b"Run")
    command(port, "drop LOG")
    print(f"Results  {len(cases)} producer cases, interrupted DUMP, reader and export checks passed")


def check_input(port):
    # Make a one-page hole before a live reservation. A multi-page source
    # must skip the obstacle, while the unused tail stays outside EOF.
    command(port, "create HOLE 4K")
    command(port, "create GAP 4K")
    command(port, "put GAP DEADBEEF")
    command(port, "drop HOLE")
    command(port, "create SRC 12K")
    command(port, "create DEST 32")
    before = port.line(b"buffers")
    for args in ("GONE DEST", "SRC DEST", "COUNT DEST", "GAP GAP", "GAP DEST GAP",
                 "GAP DEST DEST", "GAP DEST MISSING", "DEST DEST"):
        reply = port.line(f"run COUNT {args}".encode())
        require(reply.startswith(b"RUN refused "), f"Accepted {args!r}: {reply!r}")
        require(port.line(b"buffers") == before, "Input refusal changed inventory")

    command(port, "run COUNT GAP DEST - GAP", "Too many arguments")
    require(port.line(b"buffers") == before, "Extra role consumed a reservation")
    payload = bytes(range(256)) * 32 + b"\x00\r\n\x1a\xff"
    upload(port, "SRC", payload)
    check_bytes(port, "SRC", payload)
    for _ in range(2):
        command(port, "run COUNT SRC DEST", "Running\r\nUser CS 33  exit 0")
        check_bytes(port, "DEST", b"8197")
        command(port, "drop DEST")
        command(port, "create DEST 32")
    command(port, "run COUNT SRC", "Running\r\nUser CS 33  exit 0")
    check_bytes(port, "SRC", payload)
    check_bytes(port, "GAP", bytes.fromhex("deadbeef"))
    command(port, "drop SRC")
    command(port, "create SRC 1")
    upload(port, "SRC", b"")
    command(port, "run COUNT", "Running\r\nUser CS 33  exit 1")
    command(port, "run COUNT SRC DEST", "Running\r\nUser CS 33  exit 0")
    check_bytes(port, "DEST", b"0")
    for name in ("GAP", "SRC", "DEST"):
        command(port, "drop " + name)
    print("COUNT  absent vs empty, 8197 bytes twice across disjoint pages, source intact")


def check_rights(port):
    for data in (None, b"", bytes(range(256))):
        if data is not None:
            command(port, "create SRC 4K")
            upload(port, "SRC", data)
        command(port, "create BIN 1")
        command(port, "create LOG 1")
        count = len(data or b"")
        source = "SRC" if data is not None else "-"
        command(port, f"run PROBE {source} BIN LOG",
                "Running\r\n" + ("Output incomplete\r\n" if count else "") +
                f"User CS 33  exit {count}")
        if data is not None:
            check_bytes(port, "SRC", data)
            command(port, "drop SRC")
        for name in ("BIN", "LOG"):
            check_bytes(port, name, b"", name == "BIN" and count != 0)
            command(port, "drop " + name)
    print("PROBE  zero requests, wrong directions, 256 octets, partial read and stable EOF")


def interrupt_after(port, line, prefix, memory, copies=1):
    port.write(line.encode() + b"\r\n")
    port.expect(b"Running\r\n")
    # Wait for real bytes at the start of an image page, not a fixed
    # sleep after launch. Inspect only the disposable guest via QMP.
    deadline = time.monotonic() + 3
    while True:
        snapshot = ram(port, *memory)
        if sum(snapshot.startswith(prefix, i) for i in range(0, len(snapshot), 4096)) >= copies:
            break
        require(time.monotonic() < deadline, f"{line} never produced {prefix!r}")
        if line == "cont":
            # PAUSE must finish 65,536 traps between its two writes. Each
            # pmemsave copies the whole monitor image and stalls emulation.
            # Let it run between observations. Keep the original deadline.
            time.sleep(0.01)
    stopped = port.send_break()
    require(stopped == b"BREAK  suspended\r\n*", f"{line} failed to stop: {stopped!r}")


def image_memory(port):
    status = port.line(b"status").decode()
    base = int(re.search(r"image ([0-9A-F]+)  map entries", status)[1], 16)
    pages = int(re.search(r"image (\d+)  retained", status)[1])
    return base, pages * 4096


def check_parked(port, program, output, log):
    saved = port.line(b"regs")
    require(saved.startswith(b"User CS 33  RIP "), f"Missing user frame: {saved!r}")
    inventory = port.line(b"buffers")
    for name in (program, "SRC", "BIN", "LOG"):
        require(re.search(fr"^{name} +\d+ +\d+  IN USE\r$".encode(), inventory, re.M),
                f"{name} was not pinned: {inventory!r}")
        for verb, message in (("drop", "Buffer in use"), ("save", "Buffer in use"),
                              ("dump", "Buffer in use"), ("load", "Buffer is not empty")):
            command(port, f"{verb} {name}", message)
        command(port, f"put {name} 00 ff", "Buffer is not empty")
    command(port, "run COUNT SRC FRESH", "RUN refused Process suspended")
    require(port.line(b"regs") == saved and port.line(b"buffers") == inventory,
            "Refusal changed the parked frame or buffer inventory")
    for name, prefix in (("BIN", output), ("LOG", log)):
        command(port, f"exam {name} 0", examination(0, prefix) if prefix else "Outside buffer length")


def check_lifetime(port, directory, pause):
    from tools.build.program import executable
    memory = image_memory(port)
    data = b"ABCDEFGHIJKLMNOPQRSTUVWX"
    command(port, "create SRC 64")
    upload(port, "SRC", data)
    command(port, "create FRESH 8")
    for capacity, abort in ((2, False), (6, True), (6, False)):
        command(port, "create BIN 24")
        command(port, f"create LOG {capacity}")
        log = b"A1\nA2\n"[:capacity]
        for line, step in (("run PAUSE SRC BIN LOG", 1), ("cont", 2)):
            prefix = data[:8*step].lower()
            interrupt_after(port, line, prefix, memory)
            check_parked(port, "PAUSE", prefix, log[:3*step])
        if abort:
            command(port, "abort", "Output incomplete\r\nDiagnostics incomplete\r\nAborted")
            check_bytes(port, "BIN", data[:16].lower(), True)
            check_bytes(port, "LOG", log, True)
        else:
            # Submit `cont` on the emulated keyboard. Its entire reply
            # arrives on COM1 too. Compare the last screenful of both.
            transcript = ""
            for _ in range(3):
                transcript += "buffers\r\n" + port.line(b"buffers").decode()
            type_keys(port, "cont\r")
            reply = port.until(b"*").decode()
            loss = "Diagnostics incomplete\r\n" if capacity == 2 else ""
            require(reply == f"Running\r\n{loss}User CS 33  exit 0\r\n*", repr(reply))
            compare(port, directory / f"streams-{capacity}.png", transcript + "cont\r\n" + reply)
            check_bytes(port, "BIN", data.lower())
            check_bytes(port, "LOG", log, capacity == 2)
        check_bytes(port, "SRC", data)
        check_bytes(port, "PAUSE", pause)
        command(port, "cont", "No suspended process")
        for name in ("BIN", "LOG"):
            command(port, "drop " + name)
    # A bad user stack blocks `cont`, but preserves every pin until `abort`.
    command(port, "create UNSAFE 4K")
    upload(port, "UNSAFE", executable(bytes.fromhex("31e4 ebfe")))
    command(port, "create BIN 24")
    command(port, "create LOG 9")
    command(port, "run UNSAFE SRC BIN LOG", "Running\r\nUnsafe context  suspended")
    command(port, "cont", "CONT refused Unsafe context")
    check_parked(port, "UNSAFE", b"", b"")
    command(port, "abort", "Output incomplete\r\nDiagnostics incomplete\r\nAborted")
    command(port, "run COUNT SRC FRESH", "Running\r\nUser CS 33  exit 0")
    check_bytes(port, "FRESH", b"24")
    for name in ("UNSAFE", "SRC", "BIN", "LOG", "FRESH"):
        command(port, "drop " + name)
    # Reuse the old names and slots. The new Process gets no grants.
    # Trying all three previous local numbers must have no effect.
    for name in ("SRC", "BIN", "LOG"):
        command(port, "create " + name + " 8")
    command(port, "put SRC 0102")
    before = port.line(b"buffers")
    command(port, "run PROBE", "Running\r\nUser CS 33  exit 0")
    require(port.line(b"buffers") == before, "Retired handles reached replacement buffers")
    check_bytes(port, "SRC", b"\x01\x02")
    for name in ("SRC", "BIN", "LOG"):
        command(port, "drop " + name)
    print("BREAK  stopped at 8 and 16 bytes, retained all four pins, resumed or aborted safely")


def check_copy(port):
    ok = "Running\r\nUser CS 33  exit 0"
    # Leave a live page between the first and second source pages.
    # A different pattern in each catches a repeated page or skipped byte.
    page = bytes(range(256))*16
    multi = page + page[::-1] + bytes(range(256)) + b"\x00\r\n\x1a\xff"
    for data in (b"", bytes(range(256)), multi):
        size = max(1, len(data))
        command(port, "create HOLE 4K")
        command(port, "create GAP 4K")
        command(port, "drop HOLE")
        command(port, f"create SRC {size}")
        upload(port, "SRC", data)
        command(port, f"create DEST {size}")
        command(port, f"create NEXT {size}")
        command(port, "create LOG 32")
        before = port.line(b"buffers")
        for args in ("copy SRC DEST LOG", "COPY src DEST LOG", "COPY SRC dest LOG", "COPY SRC DEST log"):
            command(port, "run " + args, "RUN refused No such buffer")
            require(port.line(b"buffers") == before, f"Wrong case consumed a grant for {args}")
        command(port, "run COPY SRC DEST LOG", ok)
        # The second copy consumes the first result before any export.
        command(port, "run COPY DEST NEXT", ok)
        for name in ("SRC", "DEST", "NEXT", "LOG"):
            check_bytes(port, name, b"" if name == "LOG" else data)
            command(port, "drop " + name)
        command(port, "drop GAP")
        print(f"COPY   {len(data)} bytes, two launches in RAM, all exports match")

    data = b"copy test\x00\xff\x1a"
    command(port, "create SRC 24")
    upload(port, "SRC", data)
    for args, error, code in (("- DEST", b"copy needs input\r\n", 1),
                              ("SRC -", b"copy needs output\r\n", 1),
                              ("SRC DEST", b"copy output full\r\n", 2)):
        command(port, "create DEST 11")
        command(port, "create LOG 32")
        loss = "Output incomplete\r\n" if "DEST" in args else ""
        command(port, f"run COPY {args} LOG", f"Running\r\n{loss}User CS 33  exit {code}")
        check_bytes(port, "LOG", error)
        check_bytes(port, "SRC", data)
        if "DEST" in args:
            check_result(port, "DEST", data[:11] if code == 2 else b"", False)
        command(port, "drop DEST")
        command(port, "drop LOG")
    command(port, "drop SRC")
    print("COPY   missing input/output and short destination left separate, useful logs")


def check_copy_break(port):
    # Only SRC begins with this marker at launch. Wait for a second
    # matching page before interrupting the ordinary, unmodified copy.
    data = b"COPY in flight\r\n" + b"".join(bytes([i])*4096 for i in range(16))
    memory = image_memory(port)
    command(port, f"create SRC {len(data)}")
    upload(port, "SRC", data)
    for verb in ("abort", "cont"):
        command(port, f"create BIN {len(data)}")
        command(port, "create LOG 32")
        interrupt_after(port, "run COPY SRC BIN LOG", data[:16], memory, copies=2)
        row = re.search(rb"^BIN +(\d+) +\d+  IN USE\r$", port.line(b"buffers"), re.M)
        require(row and 0 < int(row[1]) < len(data), "Copy did not stop part way")
        count = int(row[1])
        command(port, "exam BIN 0", examination(0, data[:count]))
        if verb == "abort":
            command(port, verb, "Output incomplete\r\nDiagnostics incomplete\r\nAborted")
            check_result(port, "BIN", data[:count], False)
            check_bytes(port, "LOG", b"", True)
        else:
            command(port, verb, "Running\r\nUser CS 33  exit 0")
            check_bytes(port, "BIN", data)
            check_bytes(port, "LOG", b"")
        check_bytes(port, "SRC", data)
        print(f"COPY   BREAK at {count}/{len(data)}, {verb}, byte comparison passed")
        command(port, "drop BIN")
        command(port, "drop LOG")
    command(port, "drop SRC")


def check_streams(port, directory, build_output, program_hashes):
    banner(port)
    install(port, build_output / "producer.exe", "PRODUCER", program_hashes)
    install(port, build_output / "count.exe", "COUNT", program_hashes)
    check_input(port)
    check_producer(port, directory)
    install(port, build_output / "probe.exe", "PROBE", program_hashes)
    check_rights(port)
    install(port, build_output / "copy.exe", "COPY", program_hashes)
    check_copy(port)
    check_copy_break(port)
    pause = install(port, build_output / "pause.exe", "PAUSE", program_hashes)
    check_lifetime(port, directory, pause)
