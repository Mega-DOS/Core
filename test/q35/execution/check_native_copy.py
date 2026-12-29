"""test/q35/execution/check_native_copy.py  |  Compile a raw stream client on Q35.

Only upload seeds, C and data. Run the resulting COPY before reading any
intermediate. See docs/test/native-copy.md for the buffer lifecycle.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from struct import unpack_from

from monitor.tools.artifacts import export, upload
from test.q35.execution.assembler_output import HEADER, SECTION, MARKER, expect
from test.q35.execution.check_assembler import ASSEMBLE, COMPILE, digest, reservations
from test.q35.execution.check_compiler import ERROR, OK, diagnostics, get, present, put
from test.q35.execution.check_linker import LinkBoot, launch
from test.q35.execution.check_stack import PAGE
from test.q35.execution.check_streams import command
from test.q35.monitor.check_buffers import ram
from test.q35.monitor.check_manual import check_copy_lesson
from test.q35.startup.check_guest import require
from tools.build.ports import CPUS, check_program
from tools.build.program import PE_OFFSET
from tools.build.x86_native import ABI


def variant(source):
    """Change one C expression. The same guest tools must now invert each byte."""
    if source.count(b"return byte;") != 1:
        raise ValueError("Expected a single byte transform in COPY")
    return source.replace(b"return byte;", b"return 255 - byte;")


def complement(data):
    return bytes(255 - byte for byte in data)


def check_abi(obj):
    expect(len(obj) >= HEADER.size, "short COFF header")
    machine, count, _, symbols, _, optional, _ = HEADER.unpack_from(obj)
    first = HEADER.size + count * SECTION.size
    expect(machine == 0x8664 and not optional and 2 <= count <= 6 and
           first <= symbols <= len(obj), "unexpected section table")
    for i in range(count):
        row = SECTION.unpack_from(obj, HEADER.size + i * SECTION.size)
        if i != count - 1:
            expect(row[0].rstrip(b"\0") != MARKER[0], "duplicate ABI")
            continue
        raw = row[4]
        expect(row == (MARKER[0].ljust(8, b"\0"), 0, 0, len(ABI), raw, 0, 0, 0, 0, MARKER[1])
               and first <= raw <= symbols - len(ABI) and obj[raw:raw+len(ABI)] == ABI,
               "wrong experimental ABI")


def charge(image):
    # Each pinned seed fits one leaf table. SizeOfImage includes a page
    # for the unmapped headers. The launch record takes its place in the
    # physical charge. The absent stack guard costs no frame.
    opt = PE_OFFSET + 24
    size, = unpack_from("<I", image, opt + 56)
    stack, commit = unpack_from("<QQ", image, opt + 72)
    require(stack == commit and not (size % PAGE or stack % PAGE)
            and size + 2 * PAGE + stack <= 512 * PAGE, "Unexpected seed layout")
    return (size + stack) // PAGE + 1


def round_trip(port, folder, data, invert=False):
    """Consume the first output in the same guest before inspecting either copy."""
    folder.mkdir()
    size = max(1, len(data))
    for name in ("SRC", "DEST", "NEXT"):
        command(port, f"create {name} {size}")
    upload(port, "SRC", data)
    command(port, "create LOG 32")
    result = dict(input_bytes=len(data))
    launch(port, "run COPY SRC DEST LOG", OK, result, "copy")
    launch(port, "run COPY DEST NEXT", OK, result, "again")
    expected = complement(data) if invert else data
    for name, wanted in (("SRC", data), ("DEST", expected), ("NEXT", data), ("LOG", b"")):
        actual = get(port, name, folder / name)
        require(actual == wanted, f"Wrong {name} in {folder.name}")
        result[name.lower() + "_sha256"] = digest(actual)
        command(port, "drop " + name)
    return result


def failures(port, folder, data):
    """Retain a single complete source across missing grants, overflow and retry."""
    folder.mkdir()
    put(port, "SRC", data)
    result = {}
    for key, args, reply, message in (
            ("input", "- DEST", ERROR, b"copy needs input\r\n"),
            ("output", "SRC -", "Running\r\nUser CS 33  exit 1", b"copy needs output\r\n"),
            ("full", "SRC DEST", "Running\r\nOutput incomplete\r\nUser CS 33  exit 2",
             b"copy output full\r\n")):
        command(port, "create LOG 32")
        if key != "output":
            command(port, "create DEST 11")
        launch(port, f"run COPY {args} LOG", reply, result, key)
        log = get(port, "LOG", folder / (key + ".log"))
        require(log == message, f"Wrong {key} diagnostic {log!r}")
        result[key + "_log_sha256"] = digest(log)
        if key != "output":
            command(port, "save DEST", "Incomplete output. Use dump")
            path, length = export(port, "DEST", folder / key, diagnostic=True)
            partial = path.read_bytes()
            require(length == len(partial) and partial == (data[:11] if key == "full" else b""),
                    "Wrong partial copy")
            if key == "full":
                result.update(prefix_bytes=len(partial), prefix_sha256=digest(partial))
                # A refused launch must leave even the new writer untouched.
                command(port, f"create RETRY {len(data)}")
                command(port, "create AGAIN 32")
                before = port.line(b"buffers")
                result["refusal"] = command(port, "run COPY DEST RETRY AGAIN",
                                            "RUN refused Input requires a complete buffer")
                require(port.line(b"buffers") == before, "Refused COPY consumed a grant")
            command(port, "drop DEST")
        command(port, "drop LOG")

    launch(port, "run COPY SRC RETRY AGAIN", OK, result, "retry")
    for name, wanted in (("SRC", data), ("RETRY", data), ("AGAIN", b"")):
        actual = get(port, name, folder / name)
        require(actual == wanted, f"Wrong {name} after retry")
        result[name.lower() + "_sha256"] = digest(actual)
        command(port, "drop " + name)
    return result


class CopyBoot(LinkBoot):
    def build(self, name, source):
        folder = self.out / name
        folder.mkdir()
        result = self.report["cases"][name] = {}
        (folder / "input.c").write_bytes(source)
        result["upload_ms"] = put(self.port, "SOURCE", source)
        for tool, dest, capacity, line in (("CC", "ASSEMBLY", 32768, COMPILE),
                                           ("AS", "OBJECT", 16384, ASSEMBLE),
                                           ("LD", "COPY", 16384, "run LD OBJECT COPY LDLOG")):
            command(self.port, f"create {dest} {capacity}")
            command(self.port, f"create {tool}LOG 512")
            launch(self.port, line, OK, result, tool.lower())
            result["after_" + tool.lower()] = self.balance(charge(self.tools[tool]))
        # All three producers have exited. Leave the files in the monitor.
        before = self.port.line(b"buffers")
        (folder / "handoff.txt").write_bytes(before)
        return before

    def inspect(self, name, source, handoff):
        """Observe the complete handoff after COPY has run, then release it."""
        port = self.port
        folder = self.out / name
        result = self.report["cases"][name]
        require(port.line(b"buffers") == handoff, "Stream trials changed build reservations")
        snapshot = ram(port, *self.memory)
        rows = []
        files = {}
        for label, filename, size in (("SOURCE", "retained.c", len(source)),
                                      ("ASSEMBLY", "output.s", 32768), ("CCLOG", "cc.log", 512),
                                      ("OBJECT", "output.obj", 16384), ("ASLOG", "as.log", 512),
                                      ("COPY", "copy.exe", 16384), ("LDLOG", "ld.log", 512)):
            data = get(port, label, folder / filename)
            require(data and present(snapshot, data), f"Missing {label} in monitor RAM")
            files[label] = data
            result[label.lower() + "_sha256"] = digest(data)
            result[label.lower() + "_bytes"] = len(data)
            rows.append((label, len(data), size, "COMPLETE"))
        require(files["SOURCE"] == source, "Changed C input")
        diagnostics(files["CCLOG"], b"", result)
        require(files["ASLOG"] == b"assembled\r\n" and files["LDLOG"] == b"linked\r\n",
                "Unexpected assembler or linker diagnostic")
        check_abi(files["OBJECT"])
        check_program(files["COPY"], CPUS["x86_64"], name)
        result["pool_bytes"], _ = reservations(port, folder, self.rows + rows)
        for label in files:
            command(port, "drop " + label)
        require(port.line(b"buffers") == self.idle, "Build leaked buffers")
        result["after"] = self.balance(0)
        print(name, len(files["ASSEMBLY"]), "assembly bytes,", len(files["OBJECT"]),
              "object bytes,", len(files["COPY"]), "program bytes")
        return files


def check_native_copy(port, out, compiler, assembler, linker, source):
    boot = CopyBoot(port, out, compiler, assembler, linker)
    cases = boot.report["cases"]
    handoff = boot.build("copy", source)
    octets = bytes(range(256))
    page = octets * 16
    # Leave five bytes on a second page, including a NUL and a DOS EOF byte.
    for name, data in (("binary", bytes.fromhex("2F 2F 00 1D")), ("empty", b""),
                       ("octets", octets), ("tail", page + b"\xff\r\n\0\x1a")):
        cases[name] = round_trip(port, out / name, data)
        cases[name]["after"] = boot.balance(0)
    cases["failure"] = failures(port, out / "failure", bytes(range(19)))
    original = boot.inspect("copy", source, handoff)

    changed = variant(source)
    handoff = boot.build("invert", changed)
    # Reversing 00..FF would accidentally match a bytewise complement.
    rotated = octets[73:] + octets[:73]
    cases["inverted"] = round_trip(port, out / "inverted", rotated, invert=True)
    other = boot.inspect("invert", changed, handoff)
    for label in ("ASSEMBLY", "OBJECT", "COPY"):
        require(other[label] != original[label], f"Source change did not reach {label}")
    report = boot.finish()
    check_copy_lesson(port, dict(boot.tools, SOURCE=source))
    report["after_lesson"] = boot.balance(0)
    return report
