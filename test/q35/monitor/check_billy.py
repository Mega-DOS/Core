"""test/q35/monitor/check_billy.py  |  Check hand-entered bytes on disposable Q35.

Use the live `status` address. COM1 carries commands, while QMP independently
observes physical memory and mappings. See monitor/docs/billy.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

import re
import select
import time

from monitor.tools.artifacts import upload
from test.q35.startup.check_apic import apic_pages, check_handoff, check_timer_idle, check_timer_running
from test.q35.monitor.check_buffers import check_bytes, examination, inventory, ram
from test.q35.storage.check_driver_dma import check_driver_dma
from test.q35.startup.check_guest import banner, check_status, inspect, require
from test.q35.monitor.check_screen import compare, video_bytes
from test.q35.storage.check_storage import statistics
from tools.console.keyboard import type_keys
from test.q35.execution.check_streams import command


def placed(start, size):
    return f"Placed {start:X}-{start+size-1:X}  {size} bytes"


def check_placement(port):
    from tools.build.program import SPIN, executable
    ready = banner(port)
    status = port.line(b"status").decode()
    lo, hi = check_status(port, ready, status, video_bytes(port))
    page = bytes(range(256))*16
    command(port, "create full 8K")
    upload(port, "full", page)
    command(port, "place full", placed(lo, len(page)))
    require(ram(port, lo, 4096) == page, "Full-page placement changed bytes")
    command(port, "exam full 0", examination(0, page))
    command(port, f"exam {lo:x}", examination(lo, page))
    command(port, "drop full")

    short = b"\x48\x31\xc0"
    command(port, "create test 64")
    command(port, "put test 4831c0")
    command(port, "exam test 0", examination(0, short))
    expected = bytearray(page)
    for offset in (0x2b, 4093):
        start = lo + offset
        command(port, f"place test {start:x}", placed(start, 3))
        expected[offset:offset+3] = short
        command(port, f"exam {start:x}", examination(start, expected[offset:]))
        require(ram(port, lo, 4096) == expected, "Placement changed neighboring bytes")
        check_bytes(port, "test", short)

    command(port, "create zero 1")
    command(port, "put zero -")
    command(port, "create big 8K")
    upload(port, "big", page + b"!")
    command(port, "create idle 4")
    command(port, "create loop 4K")
    upload(port, "loop", executable(SPIN))
    command(port, "create cut 4")
    port.write(b"run loop - cut\r\n")
    port.expect(b"Running\r\n")
    require(port.send_break() == b"BREAK  suspended\r\n*", "Failed to park guest")
    for name in ("loop", "cut"):
        command(port, f"place {name}", "PLACE refused Buffer in use")
    command(port, "abort", "Output incomplete\r\nAborted")
    inventory = port.line(b"buffers")
    outside = "Outside physical scratch. See status"
    for args, reason in (
        ("missing", "No such buffer"), ("idle", "Buffer is empty"),
        ("zero", "No bytes to place"), ("cut", "Incomplete output. Use dump"),
        ("big", outside), (f"test {lo-1:x}", outside), (f"test {hi+1:x}", outside),
        (f"test {hi-1:x}", outside), ("test ffffffffffffffff", outside),
        ("test 10000000000000000", "Expected hexadecimal address"),
        ("test -1", "Expected hexadecimal address"),
    ):
        command(port, "place " + args, "PLACE refused " + reason)
        require(port.line(b"buffers") == inventory, f"Changed inventory for {args}")
        require(ram(port, lo, 4096) == expected, f"Damaged scratch for {args}")
    check_bytes(port, "test", short)
    command(port, "drop test")
    require(ram(port, lo, 4096) == expected, "Scratch depended on source lifetime")
    check_status(port, ready, port.line(b"status").decode(), video_bytes(port))
    print(f"PLACE  {lo:X}-{hi:X} exact fit, {lo+0x2b:X} and {hi-2:X}, refusals preserved page")


def check_patch(port, directory):
    ready = banner(port)
    status = port.line(b"status").decode()
    lo, hi = check_status(port, ready, status, video_bytes(port))
    transcript = ready + "status\r\n" + status
    start = lo + 0x20
    target = start + 1
    original = b"\xb0\x41\xf4"
    patched = b"\xb0\xc1\xf4"
    expected = bytearray(4096)

    def submit(line, response="OK"):
        nonlocal transcript
        transcript += line + "\r\n" + command(port, line, response)

    submit("create test 16")
    submit("put test b0 41 f4")
    submit(f"place test {start:x}", placed(start, 3))
    submit("exam test 0", examination(0, original))
    submit(f"exam {start:x}", examination(start, original.ljust(64, b"\0")))
    submit(f"peek {target:x}", f"Physical {target:X}  41")

    # The serial half-command must stay private while the keyboard
    # changes one byte. Both consoles see the result before `exam` runs.
    port.write(b"ex")
    edit = f"poke {target:x} c1"
    type_keys(port, edit + "\r")
    reply = port.until(b"*").decode()
    require(reply == f"Physical {target:X}  C1\r\n*", f"Keyboard patch failed: {reply!r}")
    transcript += edit + "\r\n" + reply
    compare(port, directory / "patch-keyboard.png", transcript)
    reply = port.line(f"am {start:x}".encode()).decode()
    require(reply == examination(start, patched.ljust(64, b"\0")) + "\r\n*", "Lost EXAM draft")
    transcript += f"exam {start:x}\r\n" + reply
    submit("exam test 0", examination(0, original))
    submit("peek test 1", "test +1  41")
    compare(port, directory / "patch-serial.png", transcript)
    expected[0x20:0x23] = patched
    require(ram(port, lo, 4096) == expected, "Patch changed more than the selected byte")
    require(f"{'test':16}{3:10}{16:10}  COMPLETE\r\n".encode() in port.line(b"buffers"),
            "Physical edit changed the source reservation")
    check_bytes(port, "test", original)
    check_status(port, ready, port.line(b"status").decode(), video_bytes(port))

    command(port, f"place test {start:x}", placed(start, 3))
    expected[0x20:0x23] = original
    require(ram(port, lo, 4096) == expected, "Replacement did not restore original bytes")
    command(port, "drop test")
    command(port, f"peek {target:x}", f"Physical {target:X}  41")
    for address, byte in ((target, 0x80), (lo, 0xaa), (hi, 0x55)):
        command(port, f"poke {address:x} {byte:x}", f"Physical {address:X}  {byte:02X}")
        expected[address-lo] = byte
    command(port, f"exam {lo:x}", examination(lo, expected))
    command(port, f"exam {hi:x}", examination(hi, b"\x55"))
    image = int(re.search(r"image ([0-9A-F]+)  map entries", status)[1], 16)
    for address in (lo-1, hi+1, image, *apic_pages(port)):
        for verb in ("peek", "exam", "poke"):
            suffix = " 00" if verb == "poke" else ""
            command(port, f"{verb} {address:x}{suffix}", "Outside physical scratch. See status")
    for byte in ("1g", "100"):
        command(port, f"poke {target:x} {byte}", "Expected hexadecimal address and byte")
    require(ram(port, lo, 4096) == expected, "Invalid edit changed scratch")
    check_status(port, ready, port.line(b"status").decode(), video_bytes(port))
    print(f"PATCH  {target:X} 41 -> C1 -> 41 -> 80 after drop, both consoles and page limits")


def raw_fixture(port):
    banner(port)
    return raw_layout(port.line(b"status").decode())


def raw_layout(status):
    lo, hi = (int(v, 16) for v in re.search(r"scratch ([0-9A-F]+)-([0-9A-F]+)", status).groups())
    image = int(re.search(r"image ([0-9A-F]+)  map entries", status)[1], 16)
    pages = int(re.search(r"image (\d+)  retained", status)[1])
    require(hi - lo == 4095, "Expected a single scratch page")
    return image, pages, lo


def go_marker(port, marker):
    """One exact payload or a terminal failure, within Console.take's five seconds."""
    deadline = time.monotonic() + 5
    while len(port.buffer) < len(marker) and marker.startswith(port.buffer):
        port._read_more(deadline)
    actual = bytes(port.buffer[:len(marker)])
    if actual == marker:
        del port.buffer[:len(marker)]
        return actual

    # The verdict is final at the first mismatch. Raising immediately on
    # CR would tear down QEMU while the UART is still printing the reason.
    # The same Console read records each byte once, including any read-ahead.
    at = next(i for i, byte in enumerate(actual) if byte != marker[i])
    error = f"Wrong COM1 output {actual!r}, byte {at} {actual[at:at+1]!r}"
    prefix = b"\r\nSTOP  "
    limit = len(prefix) + 255 + 2  # HAL reason[256] excludes the NUL on the wire.
    while prefix.startswith(port.buffer) or port.buffer.startswith(prefix):
        end = port.buffer.find(b"\r\n", len(prefix), limit)
        if end >= 0:
            raise RuntimeError(f"{error}, stop {bytes(port.buffer[:end+2])!r}")
        if len(port.buffer) >= limit:
            break
        try:
            port._read_more(deadline)
        except (RuntimeError, OSError) as cause:
            # EOF, timeout or a broken pipe cannot supersede the wrong byte.
            raise RuntimeError(f"{error}, incomplete {bytes(port.buffer[:limit])!r}") from cause
    raise RuntimeError(f"{error}, incomplete or unexpected {bytes(port.buffer[:limit])!r}")


def surrender(port, fixture, entry, code, marker, video_bytes=None, *, send_go=None):
    image, pages, lo = fixture
    rights = inspect(port, image, pages, lo, video_bytes)
    require(not port.buffer and ram(port, entry, len(code)) == code, "Wrong entry bytes")
    require(not select.select([port.reader], [], [], 0)[0], "Pending COM1 data before GO")
    send = send_go or port.operator
    require(send(f"go {entry:x}") is None, "Host waited for a prompt")
    # Never search for a substring or count a prompt, reset or hang as a pass.
    actual = go_marker(port, marker)
    # COM1 can arrive just before HLT retires. Give the guest a bounded
    # chance to finish without asking the monitor to do anything else.
    deadline = time.monotonic() + 3
    while True:
        regs = port.hmp("info registers")
        if "HLT=1" in regs or time.monotonic() >= deadline:
            break
        time.sleep(0.01)
    rip = int(re.search(r"RIP=([0-9a-f]+)", regs)[1], 16)
    flags = int(re.search(r"RFL=([0-9a-f]+)", regs)[1], 16)
    rsp = int(re.search(r"RSP=([0-9a-f]+)", regs)[1], 16)
    # These particular programs leave the actual jump register unchanged.
    rdi = int(re.search(r"RDI=([0-9a-f]+)", regs)[1], 16)
    require("HLT=1" in regs and rdi == entry and rip == entry + len(code)
            and not (flags & 0x600 or rsp % 4096),
            f"Unexpected stop after GO: {regs[:850]}")
    # IER is clear, IIR reports enabled FIFO and no interrupt, LCR still
    # selects eight data bits, and LSR reports only the empty transmitter.
    require((port.uart_in(1), port.uart_in(2), port.uart_in(3), port.uart_in(5))
            == (0, 0xc1, 3, 0x60), "COM1 is not quiet after GO")
    check_handoff(port)
    check_driver_dma(port)
    after = inspect(port, image, pages, lo, video_bytes, handoff=True)
    require(after == (rights[0] - {lo}, rights[1] | {lo}), "GO changed another mapping")
    require(not port.buffer and not select.select([port.reader], [], [], 0.05)[0],
            "Unexpected trailing COM1 data or guest exit")
    print(f"GO     {entry:X}  {code.hex(' ')}  COM1 {actual!r}  halted at RIP {rip:X}")
    return actual


def check_go(port, *, suspended=False, status=None, video=None):
    fixture = raw_fixture(port) if status is None else raw_layout(status)
    lo = fixture[2]
    # HLT at the base catches a jump that ignores the chosen offset.
    command(port, f"poke {lo:x} f4", f"Physical {lo:X}  F4")
    entry = lo + 0x41
    code = b"\x66\xba" + port.uart_base.to_bytes(2, "little") + bytes.fromhex("b0 21 ee f4")
    for i, byte in enumerate(code):
        command(port, f"poke {entry+i:x} {byte:02x}", f"Physical {entry+i:X}  {byte:02X}")
    if suspended:
        from tools.build.program import SPIN, executable
        command(port, "test nvme", "NVMe MD0001 NS 1 blocks 135168 bytes 512  CS 33")
        command(port, "create loop 4K")
        upload(port, "loop", executable(SPIN))
        port.write(b"run loop\r\n")
        port.expect(b"Running\r\n")
        check_timer_running(port)
        require(port.send_break() == b"BREAK  suspended\r\n*", "No parked process")
        check_timer_idle(port)
    surrender(port, fixture, entry, code, b"!", video_bytes(port) if suspended else video)


def check_bad_go(port, line, reason="entry"):
    _, _, lo = raw_fixture(port)
    line = line.format(lo=lo, end=lo+4096)
    if reason == "UART":
        # Force a readback failure in this disposable guest only. The
        # pinned UART must still be configured for eight data bits.
        port.uart_out(3, 2)
    require(port.operator(line) is None, "Host recovered an invalid GO")
    status, output = port.finish(5)
    require(status == 0 and output == f"\r\nSTOP  GO {reason}\r\n".encode(),
            f"Invalid GO did not stop cleanly, exit {status}, COM1 tail {output[-256:]!r}")
    print(f"STOP   {line!r} reset the guest ({reason})")


def demonstrate(port, directory, *, patch):
    """Start at the native banner. Only typed monitor commands reach COM1."""
    host = bytearray()
    replies = bytearray(banner(port).encode())
    reads = statistics(port)

    def submit(line, expected="OK"):
        require(len(line) <= 79 and line.split()[0].islower(), f"Invalid demo line {line!r}")
        # Save the actual wire bytes in each direction. A final CR alone
        # leaves no LF queued for the new owner of the port.
        last = line.startswith("go ")
        data = line.encode("ascii") + (b"\r" if last else b"\r\n")
        host.extend(data)
        port.write(data)
        if last:
            return
        reply = port.until(b"*")
        replies.extend(reply)
        if expected is not None:
            require(reply == (expected + "\r\n*").encode(), f"{line} returned {reply!r}")
        return reply.decode()

    fixture = raw_layout(submit("status", None))
    origin = fixture[2] + (0x80 if patch else 0)
    original = (b"\x66\xba" + port.uart_base.to_bytes(2, "little")
                + bytes.fromhex("b0 42 ee b0 49 ee b0 4c ee ee b0 59 ee f4"))
    line = "put test " + (original.hex() if patch else original.hex(" "))
    submit("create test 32")
    submit(line[:-1] + "g", "Expected hex byte pairs")
    require(submit("buffers", None) == inventory(2097152 - 4096, ("test", 0, 32, "EMPTY")),
            "Malformed final byte consumed the reservation")
    submit(line)
    submit("exam test 0", examination(0, original))
    submit(f"place test {origin:x}" if patch else "place test", placed(origin, len(original)))
    submit(f"exam {origin:x}", examination(origin, original.ljust(64, b"\0")))
    code = original
    if patch:
        target = origin + 5
        submit(f"poke {target:x} 53", f"Physical {target:X}  53")
        code = original[:5] + b"\x53" + original[6:]
        submit(f"exam {origin:x}", examination(origin, code.ljust(64, b"\0")))
        submit("exam test 0", examination(0, original))

    actual = surrender(port, fixture, origin, code, b"SILLY" if patch else b"BILLY", send_go=submit)
    require(statistics(port) == reads, "Demo read the disk")
    name = "billy-patched" if patch else "billy-auto"
    for suffix, data in (("host.txt", host), ("guest.txt", replies), ("payload.bin", actual)):
        (directory / f"{name}.{suffix}").write_bytes(data)
    print(f"{name}  {len(line)} columns, no disk I/O, separate host, guest and payload captures")


def check_billy(guest, base, vga, scenario):
    with scenario("billy-place"), guest(*base, extra=vga) as port:
        check_placement(port)
    with scenario("billy-patch") as output, guest(*base, extra=vga) as port:
        check_patch(port, output)
    with scenario("go"), guest(*base) as port:
        check_go(port)
    with scenario("go-suspended"), guest(*base, extra=vga) as port:
        check_go(port, suspended=True)
    with scenario("go-uart-refusal"), guest(*base) as port:
        check_bad_go(port, "go {lo:x}", "UART")
    for name, line in (
        ("go-page-end", "go {end:x}"),
        ("go-overflow", "go 10000000000000000"),
        ("go-missing-address", "go"),
        ("go-extra-words", "go {lo:x} extra words"),
        ("go-malformed-address", "go 1g"),
    ):
        with scenario(name), guest(*base) as port:
            check_bad_go(port, line)
    for name, patch in (("billy-auto", False), ("billy-patched", True)):
        with scenario(name) as output, guest(*base) as port:
            demonstrate(port, output, patch=patch)
