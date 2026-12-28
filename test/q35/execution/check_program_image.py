"""test/q35/execution/check_program_image.py  | Check bounded program images at `run`.

The public seam is a completed uploaded monitor buffer named by the `run` command.
QMP independently observes user privileges, mappings and the launch record.
See monitor/docs/program.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from monitor.tools.artifacts import upload
from test.q35.monitor.check_buffers import check_bytes, examination


def check_program_image(port):
    """Upload a malformed PE image and require a loader refusal."""
    port.line(b"create BADIMAGE 4K")
    upload(port, "BADIMAGE", b"not a PE image")
    result = port.line(b"run BADIMAGE").decode("ascii")
    if not result.startswith("RUN refused "):
        raise RuntimeError(f"Malformed image was not refused by the loader: {result!r}")
    print(result.rstrip())
    from tools.build.program import EXIT, executable, sample_image
    from test.q35.execution.check_stack import frames
    from test.q35.startup.check_guest import require
    from struct import pack_into, unpack_from
    pe, = unpack_from("<I", executable(EXIT), 60)
    opt = pe + 24
    for offset, value in ((pe-32, 0), (pe+4, 0), (opt+80, 1), (opt+108, 1),
                          (opt+16, len(EXIT)), (opt+240+39, 0xe0)):
        # Stale ABI, wrong CPU, unaligned stack, import directories, padding entry,
        # or writable code. A completed upload alone gives no authority.
        broken = bytearray(executable(EXIT))
        broken[offset] = value
        port.line(b"drop BADIMAGE")
        port.line(b"create BADIMAGE 4K")
        upload(port, "BADIMAGE", bytes(broken))
        require(port.line(b"run BADIMAGE").startswith(b"RUN refused "), "Malformed PE accepted")

    # A well-formed image for another CPU must fail before the monitor
    # acquires a pin or starts either destination.
    foreign = bytearray(executable(EXIT))
    foreign[pe+4:pe+6] = foreign[pe-18:pe-16] = b"\x64\xaa"
    port.line(b"drop BADIMAGE")
    port.line(b"create BADIMAGE 4K")
    upload(port, "BADIMAGE", bytes(foreign))
    for name in (b"OUTCPU", b"LOGCPU"):
        require(port.line(b"create " + name + b" 8") == b"OK\r\n*", "Create target")
    before = port.line(b"buffers")
    require(port.line(b"run BADIMAGE - OUTCPU LOGCPU") == b"RUN refused Unsupported PE machine\r\n*",
            "Wrong machine reached RUN")
    require(port.line(b"buffers") == before, "Wrong machine changed reservations")
    for name in (b"OUTCPU", b"LOGCPU"):
        require(port.line(b"drop " + name) == b"OK\r\n*", "Destination remained pinned")
    print("Arm machine rejected with both destinations intact")

    # Enter on the second code page. The 16 MiB arena, four other
    # section pages, 64 stack pages and MDLP span nine leaf tables.
    require(port.line(b"create LAYOUT 8K") == b"OK\r\n*", "Create sample")
    upload(port, "LAYOUT", sample_image())
    before, initial = port.line(b"buffers"), frames(port)
    result = port.line(b"run LAYOUT")
    require(result == b"Running\r\nUser CS 33  exit 42\r\n*", f"Bad layout exit: {result!r}")
    after = frames(port)
    expected = initial._replace(peak=max(initial.peak, 4165 + 9))
    require(port.line(b"buffers") == before and after == expected,
            f"Layout changed reservations or leaked frames: {initial} -> {after}")
    check_bytes(port, "LAYOUT", sample_image())
    require(port.line(b"drop LAYOUT") == b"OK\r\n*", "Sample remained pinned")
    print("LAYOUT second code page exited 42, image and free balance intact")

    # Keep the file extents consistent while extending the in-memory
    # header into the first page of executable code (RVA 0x1000).
    overlapping = bytearray(executable(EXIT))
    overlapping[512:512] = bytes(4096)
    for offset in (opt + 60, opt + 240 + 20):
        pack_into("<I", overlapping, offset, 4608)
    port.line(b"drop BADIMAGE")
    port.line(b"create BADIMAGE 8K")
    upload(port, "BADIMAGE", bytes(overlapping))
    require(port.line(b"run BADIMAGE").startswith(b"RUN refused "), "Headers overlap code")


def check_exit(port):
    from tools.build.program import EXIT, executable
    from test.q35.startup.check_guest import require
    port.line(b"create DONE 4K")
    require(port.line(b"run DONE").startswith(b"RUN refused "), "Ran empty slot")
    upload(port, "DONE", executable(EXIT))
    for _ in range(2):
        result = port.line(b"run DONE")
        require(result == b"Running\r\nUser CS 33  exit 42\r\n*", f"Bad user exit: {result!r}")

    # MOVABS RAX,2^40 / INT 80h. Losing the high word would promote a
    # failed artifact to COMPLETE. The independent log still succeeds.
    for name in (b"WIDE 4K", b"WO 8", b"WE 8"):
        require(port.line(b"create " + name) == b"OK\r\n*", f"Create {name!r}")
    code = b"\x48\xb8" + (1 << 40).to_bytes(8, "little") + b"\xcd\x80"
    upload(port, "WIDE", executable(code))
    result = port.line(b"run WIDE - WO WE")
    require(result == b"Running\r\nOutput incomplete\r\nUser CS 33  exit 1099511627776\r\n*",
            f"Bad wide exit: {result!r}")
    inventory = port.line(b"buffers").decode()
    for name, state in (("WO", "INCOMPLETE"), ("WE", "COMPLETE")):
        require(f"{name:16}{0:10}{8:10}  {state}\r\n" in inventory, f"Bad {name} completion")
    for name in (b"WIDE", b"WO", b"WE"):
        require(port.line(b"drop " + name) == b"OK\r\n*", f"Drop {name!r}")
    print("Exit 2^40 kept the output incomplete and the log complete")


def check_output(port):
    from test.q35.startup.check_guest import require
    from tools.build.program import executable, hello

    for name in ("HELLO", "DEST"):
        require(port.line(f"create {name} 4K".encode()) == b"OK\r\n*", "Create " + name)
    upload(port, "HELLO", executable(hello()))
    before = port.line(b"buffers")
    for args in (b"BADIMAGE - DEST", b"HELLO - HELLO", b"HELLO - MISSING"):
        require(port.line(b"run " + args).startswith(b"RUN refused "), f"Accepted {args!r}")
        require(port.line(b"buffers") == before, "Refusal changed reservations")
    reply = port.line(b"run HELLO - DEST")
    require(reply == b"Running\r\nUser CS 33  exit 0\r\n*", f"Output launch: {reply!r}")
    require(b"|Hello, Mega-DOS!|" in port.line(b"exam DEST 0"), "Bad output preview")
    require(port.line(b"run HELLO - DEST").startswith(b"RUN refused "), "Overwrote output")
    require(port.line(b"run HELLO").endswith(b"exit 1\r\n*"), "Stale output grant")
    check_bytes(port, "DEST", b"Hello, Mega-DOS!")
    # Send the role number instead of the granted handle, then report
    # success anyway. No byte may escape and the result cannot be saved.
    port.line(b"create WRONG 4K")
    port.line(b"create DENIED 4K")
    upload(port, "WRONG", executable(bytes.fromhex(
        "b902000000 b801000000 ba41000000 cd81 31c0 cd80")))
    result = port.line(b"run WRONG - DENIED")
    require(b"Output incomplete" in result and b"exit 0" in result, f"Bad handle: {result!r}")
    require(b"Outside buffer length" in port.line(b"exam DENIED 0"), "Unauthorized byte")
    print("Output HELLO wrote exactly 16 bytes through its grant")


def check_diagnostics(port, directory):
    """Use the same uploaded producer for complete, short and absent streams."""
    from test.q35.startup.check_guest import require
    from test.q35.monitor.check_screen import compare
    from tools.build.program import executable, mix

    def command(line, expected="OK"):
        reply = port.line(line.encode()).decode()
        require(reply == expected + "\r\n*", f"{line} returned {reply!r}")
        return line + "\r\n" + reply

    # A single grant can now be the log. HELLO requires role 2, so it
    # must never send the greeting to the first handle indiscriminately.
    command("create LOG 32")
    command("run HELLO - - LOG", "Running\r\nUser CS 33  exit 1")
    check_bytes(port, "LOG", b"")
    command("drop LOG")
    command("create MIX 4K")
    upload(port, "MIX", executable(mix()))
    command("create BIN 3")
    command("create LOG 5")
    before = port.line(b"buffers")
    for args in ("BIN BIN", "BIN MISSING", "BIN MIX", "MIX LOG"):
        reply = port.line(f"run MIX - {args}".encode())
        require(reply.startswith(b"RUN refused "), f"Bad pair {args}: {reply!r}")
        require(port.line(b"buffers") == before, "Refusal consumed a reservation")

    binary, log = b"\x00\x80\xff", b"Run\r\n"
    # The last refusal left this inventory on screen. Check the new
    # lengths and compare the pixels, including the entire `run` reply.
    transcript = "*buffers\r\n" + before.decode()
    transcript += command("run MIX - BIN LOG", "Running\r\nUser CS 33  exit 0")
    after = port.line(b"buffers").decode()
    for name, size in (("BIN", 3), ("LOG", 5)):
        require(f"{name:16}{size:10}{size:10}  COMPLETE\r\n" in after, f"Wrong {name} size")
    transcript += "buffers\r\n" + after
    transcript += command("exam BIN 0", examination(0, binary))
    transcript += command("exam LOG 0", examination(0, log))
    compare(port, directory / "diagnostics.png", transcript)
    check_bytes(port, "BIN", binary)
    check_bytes(port, "LOG", log)

    # The producer attempts every write. A full destination must not
    # swallow the explanation, nor can a short log spill into the file.
    for capacity, log_capacity in ((3, 1), (1, 5)):
        command("drop BIN")
        command("drop LOG")
        command(f"create BIN {capacity}")
        command(f"create LOG {log_capacity}")
        loss = "Diagnostics incomplete\r\n" if log_capacity < len(log) else ""
        command("run MIX - BIN LOG", "Running\r\nOutput incomplete\r\n" +
                loss + "User CS 33  exit 1")
        command("save BIN", "Incomplete output. Use dump")
        check_bytes(port, "BIN", binary[:capacity], True)
        check_bytes(port, "LOG", log[:log_capacity], bool(loss))

    command("drop BIN")
    command("drop LOG")
    command("create BIN 3")
    command("run MIX - BIN", "Running\r\nOutput incomplete\r\nUser CS 33  exit 1")
    check_bytes(port, "BIN", b"", True)
    command("drop BIN")
    command("create BIN 3")
    command("run MIX DONE BIN", "Running\r\nOutput incomplete\r\nUser CS 33  exit 1")
    check_bytes(port, "BIN", b"", True)
    command("drop BIN")
    command("create BIN 3")
    command("create LOG 5")
    command("run MIX DONE BIN LOG", "Running\r\nUser CS 33  exit 0")
    check_bytes(port, "BIN", binary)
    check_bytes(port, "LOG", log)
    command("drop BIN")
    command("drop LOG")
    command("drop MIX")

    # A producer may ignore a short write. Load the diagnostics handle
    # from MDLP+68, attempt 'A' and 'B', then XOR EAX,EAX before exit.
    command("create IGNORE 4K")
    upload(port, "IGNORE", executable(bytes.fromhex(
        "8b4f44 b801000000 ba41000000 cd81 b801000000 ba42000000 cd81 31c0 cd80")))
    command("create BIN 3")
    command("create LOG 1")
    command("run IGNORE - BIN LOG", "Running\r\nDiagnostics incomplete\r\nUser CS 33  exit 0")
    check_bytes(port, "LOG", b"A", True)
    check_bytes(port, "BIN", b"")
    for name in ("BIN", "LOG", "IGNORE"):
        command("drop " + name)
    print("Streams separate binary output and diagnostics, exact fits and both short writes")


def check_control(port):
    import re
    import time
    from tools.build.program import SPIN, executable
    from test.q35.startup.check_guest import physical, require

    def interrupt(line, roles=()):
        port.write(line + b"\r\n")
        port.expect(b"Running\r\n")
        # Let several timer slices pass before sampling the selectors.
        time.sleep(0.06)
        # QMP samples the actual processor. Verify real user execution
        # before sending BREAK and inspect the read-only A5 launch page.
        deadline = time.monotonic() + 2
        while True:
            registers = port.hmp("info registers")
            if "CPL=3" in registers:
                break
            require(time.monotonic() < deadline, "Never observed a live ring 3 spin")
        for segment in ("DS", "ES", "FS", "GS"):
            require(f"{segment} =002b " in registers, f"Lost {segment} across {line!r}")
        root = int(re.search(r"CR3=([0-9a-f]+)", registers)[1], 16)
        for index in (0, 1, 0):
            slot, = physical(port, root + 8*index)
            require(slot & 7 == 7, "User branch not accessible")
            root = slot & ~4095
        entries = physical(port, root, count=512)
        require([i for i, v in enumerate(entries) if v] == [1, 3, 5], "Stray user page")
        require([v & ((1 << 63) | 7) for v in (entries[1], entries[3], entries[5])]
                == [5, (1 << 63) | 5, (1 << 63) | 7], "User permissions")
        require(int(re.search(r"RDI=([0-9a-f]+)", registers)[1], 16) == 0x40003000, "Bad MDLP address")
        length = 48 + 16 * len(roles)
        require(int(re.search(r"RSI=([0-9a-f]+)", registers)[1], 16) == length, "Bad MDLP length")
        expected = [0x00300001504c444d, length, 12288, 12288, len(roles), 0]
        for role in roles:
            handle = {1: 10, 2: 11, 3: 12}[role]
            rights, view = (1, 0x00010100) if role == 1 else (2, 0x00080100)
            # Two little-endian pairs of u32 values: role/handle and rights/view.
            expected += [(handle << 32) | role, (view << 32) | rights]
        # Also inspect the unused slots. A new run must not inherit
        # the previous writer's handle in the readable page padding.
        expected.extend([0] * (12 - len(expected)))
        launch = physical(port, entries[3] & 0xffffffffff000, count=len(expected))
        require(launch == expected, f"Bad launch page: {launch!r}")
        port.write(b"\x00")  # ordinary data cannot request a stop
        time.sleep(0.025)
        require(port.send_break() == b"BREAK  suspended\r\n*", "BREAK did not suspend")
        saved = port.line(b"regs")
        match = re.search(rb"User CS 33  RIP 400010(?:0D|10)  RSP 40006000  RAX ([0-9A-F]+)", saved)
        require(match, f"Missing stopped context: {saved!r}")
        return int(match[1], 16)

    require(port.line(b"create LOOP 4K") == b"OK\r\n*", "Create program")
    # MOV ECX,2Bh then load DS, ES, FS and GS once, before INC/JMP.
    # None of the four selectors is in the five-word IRETQ frame.
    setup = bytes.fromhex("b92b000000 8ed9 8ec1 8ee1 8ee9")
    upload(port, "LOOP", executable(setup + SPIN))
    saved = port.line(b"buffers")
    first = interrupt(b"run LOOP")
    require(b"IN USE" in port.line(b"buffers"), "Lost image pin")
    require(port.line(b"drop LOOP") == b"Buffer in use\r\n*", "Dropped live program")
    saved_frame = port.line(b"regs")
    require(port.line(b"run DONE") == b"RUN refused Process suspended\r\n*",
            "Started a second image over the suspended Process")
    require(port.line(b"regs") == saved_frame, "Refusal changed the saved Process")
    require(b"IN USE" in port.line(b"buffers"), "Refusal released the image pin")
    require(port.line(b"test user") == b"Launch refused\r\n*", "Reused live slot")
    second = interrupt(b"cont")
    require(second > first > 0, "CONT failed to advance from the saved counter")
    require(port.line(b"abort") == b"Aborted\r\n*", "ABORT")
    for verb in (b"cont", b"abort"):
        require(port.line(verb) == b"No suspended process\r\n*", "Stale process")
    require(port.line(b"buffers") == saved, "Process lifetime changed inventory")
    require(port.line(b"run DONE").endswith(b"exit 42\r\n*"), "Relaunch failed")
    require(port.line(b"create PARKED 4K") == b"OK\r\n*", "Create parked destination")
    interrupt(b"run LOOP - PARKED", roles=(2,))
    require(port.line(b"drop PARKED") == b"Buffer in use\r\n*", "Dropped live output")
    require(port.line(b"abort") == b"Output incomplete\r\nAborted\r\n*", "Abort output")
    require(port.line(b"drop PARKED") == b"OK\r\n*", "Output still pinned")
    require(port.line(b"create PAIR 4K") == b"OK\r\n*", "Create output")
    require(port.line(b"create NOTES 4K") == b"OK\r\n*", "Create diagnostics")
    interrupt(b"run LOOP - PAIR NOTES", roles=(2, 3))
    require(port.line(b"abort") == b"Output incomplete\r\nDiagnostics incomplete\r\nAborted\r\n*",
            "Abort two writers")
    for name in (b"PAIR", b"NOTES"):
        require(port.line(b"drop " + name) == b"OK\r\n*", "Writer still pinned")
        require(port.line(b"create " + name + b" 4K") == b"OK\r\n*", "Cannot replace writer")
    interrupt(b"run LOOP DONE PAIR NOTES", roles=(1, 2, 3))
    require(port.line(b"drop DONE") == b"Buffer in use\r\n*", "Dropped live input")
    require(port.line(b"drop NOTES") == b"Buffer in use\r\n*", "Dropped live diagnostics")
    require(port.line(b"abort") == b"Output incomplete\r\nDiagnostics incomplete\r\nAborted\r\n*",
            "Abort three streams")
    for name in (b"PAIR", b"NOTES"):
        require(port.line(b"drop " + name) == b"OK\r\n*", "Writer still pinned")
    require(port.line(b"create SOLO 4K") == b"OK\r\n*", "Create solo log")
    interrupt(b"run LOOP - - SOLO", roles=(3,))
    require(port.line(b"abort") == b"Diagnostics incomplete\r\nAborted\r\n*", "Abort log alone")
    require(port.line(b"drop SOLO") == b"OK\r\n*", "Log still pinned")
    interrupt(b"run LOOP DONE", roles=(1,))
    require(port.line(b"abort") == b"Aborted\r\n*", "Abort input alone")
    print(f"RUN    observed ring 3, BREAK / CONT counter {first} -> {second}, ABORT and relaunch")


def check_unsafe(port):
    from test.q35.startup.check_guest import require
    from tools.build.program import executable
    port.line(b"create UNSAFE 4K")
    # Clear ESP, then loop without touching the stack. A saved stack
    # pointer outside the private allocation must prevent `cont`.
    upload(port, "UNSAFE", executable(bytes.fromhex("31e4 ebfe")))
    port.write(b"run UNSAFE\r\n")
    port.expect(b"Running\r\n")
    require(port.until(b"*") == b"Unsafe context  suspended\r\n*", "No unsafe stop")
    saved = port.line(b"regs")
    require(b"User CS 33  RIP " in saved and b"  RSP 0  RAX " in saved,
            f"Missing unsafe stack: {saved!r}")
    reply = port.line(b"cont")
    require(reply == b"CONT refused Unsafe context\r\n*", f"Unsafe CONT: {reply!r}")
    require(port.line(b"regs") == saved, "Refused CONT changed unsafe registers")
    require(port.line(b"abort") == b"Aborted\r\n*", "Cannot clean up unsafe stop")
    print("Unsafe stack remained inspectable across refused CONT until ABORT")
