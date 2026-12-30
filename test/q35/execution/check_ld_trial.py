"""test/q35/execution/check_ld_trial.py | Run both LD extracts on one disposable Q35.

Only CC translates C in the guest. TinyCC supplies text, never an object.
Run the result before inspecting the handoff. See docs/test/ld-trial.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from hashlib import sha256
from time import monotonic

from test import coff_reader, ld_layout, ld_sections, link_object, read_sections
from test.q35.execution.check_compiler import ERROR, OK, elapsed, get, put
from test.q35.execution.check_native_copy import check_abi
from test.q35.execution.check_stack import frames
from test.q35.execution.check_streams import command
from test.q35.execution.compiler_output import proof_reply
from test.q35.startup.check_guest import require
from tools.build.ports import CPUS, check_program


def drop(port, names):
    for name in names.split():
        command(port, "drop " + name)


def rejected(port, folder, expected, prefix=b""):
    # SOURCE stays live. Refuse both ordinary SAVE and reuse as a complete
    # input even when CC filled a short destination with plausible text.
    command(port, f"create ASM {len(prefix) or 32768}")
    command(port, "create LOG 512")
    command(port, "run CC SOURCE ASM LOG", ERROR)
    require(get(port, "ASM", folder / "rejected.s", incomplete=True) == prefix,
            "Wrong extent after rejection")
    log = get(port, "LOG", folder / "rejected.log")
    require(expected in log, f"Unexpected CC failure {log!r}")
    drop(port, "ASM LOG")
    return log.decode().splitlines()[0]


def check_calls(assembly, count):
    lines = [line.strip() for line in assembly.splitlines()]
    require(lines.count(b"align:") == 1 and b".globl align" not in lines
            and lines.count(b"call align") == count, "Expected calls to a local align")


def execute(port, folder, origin, expected, assembly=None, *, calls=1, case=None):
    """Keep the working intermediates inside the guest through the exit trap."""
    folder.mkdir()
    row = dict(origin=origin)
    large = case in link_object.VECTORS
    if assembly is None:
        command(port, "create LOG 512")
        command(port, "create ASM " + ("128K" if large else "32K"))
        start = monotonic()
        command(port, "run CC SOURCE ASM LOG", OK)
        row["cc_ms"] = elapsed(start)
    else:
        put(port, "ASM", assembly)
    command(port, "create OBJ " + ("32K" if large else "16K"))
    command(port, "create ASLOG 512")
    command(port, "create RESULT " + ("32K" if large else "16K"))
    command(port, "create LDLOG 512")
    for line, key in (("run AS ASM OBJ ASLOG", "as"), ("run LD OBJ RESULT LDLOG", "ld")):
        start = monotonic()
        command(port, line, OK)
        row[key + "_ms"] = elapsed(start)
    row["reply"] = command(port, "run RESULT", proof_reply(expected))
    if case == link_object.COMPLETE:
        # RESULT is the outer program. Its caller compares the inner image
        # against the independently constructed table before returning zero.
        row["inner_image_bytes_checked"] = len(link_object.expected_image())
    for name, filename in (("ASM", "unit.s"), ("OBJ", "unit.obj"), ("RESULT", "unit.exe")):
        data = get(port, name, folder / filename)
        row[filename] = dict(size=len(data), sha256=sha256(data).hexdigest())
        if name == "ASM":
            if assembly is not None:
                require(data == assembly, "Uploaded assembly changed")
            if case in coff_reader.VECTORS:
                row["static_stack_bytes"] = coff_reader.check_calls(case, data)
            elif case in ld_sections.VECTORS:
                row["static_stack_bytes"] = ld_sections.check_calls(data)
            elif case in read_sections.VECTORS:
                row["static_stack_bytes"] = read_sections.check_calls(case, data)
            elif case in ld_layout.VECTORS:
                row["static_stack_bytes"] = ld_layout.check_calls(data)
            elif case in link_object.VECTORS:
                row["static_stack_bytes"] = link_object.check_calls(data)
            elif calls:
                check_calls(data, calls)
        if name == "OBJ":
            check_abi(data)
            for trial in (coff_reader, ld_sections, read_sections, ld_layout, link_object):
                if case in trial.VECTORS:
                    trial.check_object(case, data)
        if name == "RESULT":
            check_program(data, CPUS["x86_64"], filename)
    if assembly is None:
        row["cc_log"] = get(port, "LOG", folder / "cc.log").decode().strip()
        drop(port, "LOG")
    for name, message in (("ASLOG", b"assembled\r\n"), ("LDLOG", b"linked\r\n")):
        require(get(port, name, folder / name.lower()) == message, f"Unexpected {name}")
    drop(port, "ASM OBJ RESULT ASLOG LDLOG")
    return row


def coff_control(port, folder):
    """Connect the staged C bytes to real AS output and the seed LD parser."""
    row = execute(port, folder, "assembly", 42, coff_reader.CONTROL, calls=0)
    require((folder / "unit.obj").read_bytes() == coff_reader.OBJECT, "Unexpected control COFF")
    row["damaged"] = reject_object(port, folder, coff_reader.DAMAGED, "section fields", "damaged.obj")
    return row


def reject_object(port, folder, data, diagnostic, filename):
    """A failed seed link preserves the object and leaves no usable prefix."""
    put(port, "OBJ", data)
    command(port, "create RESULT 16K")
    command(port, "create LDLOG 512")
    reply = command(port, "run LD OBJ RESULT LDLOG", ERROR)
    require(get(port, "RESULT", folder / "rejected.exe", incomplete=True) == b"",
            "Seed LD published a rejected image")
    message = get(port, "LDLOG", folder / "rejected.log")
    require(message == diagnostic.encode() + b"\r\n", f"Unexpected LD diagnostic {message!r}")
    require(get(port, "OBJ", folder / filename) == data, "Changed rejected input")
    drop(port, "OBJ RESULT LDLOG")
    return reply


def parser_control(port, folder, case):
    """Exercise the complete Clang-built seed on the very same COFF bytes."""
    data, diagnostic = read_sections.VECTORS[case]
    if not diagnostic:
        source = read_sections.FIXUPS if case == "relocations" else coff_reader.CONTROL
        row = execute(port, folder, "assembly", 42, source, calls=0)
        require((folder / "unit.obj").read_bytes() == data, "Changed parser control")
        return row
    folder.mkdir()
    reply = reject_object(port, folder, data, diagnostic, "unit.obj")
    return dict(reply=reply, diagnostic=diagnostic, output_bytes=0)


def observe(port, folder, images, inputs, record):
    (folder / "boot.txt").write_bytes(port.ready())
    initial, empty = frames(port), port.line(b"buffers")
    record["initial"] = initial._asdict()
    for name, image in images.items():
        put(port, name, image)
    for case, source, expected, text in inputs:
        here = folder / case
        row = record["cases"][case]
        put(port, "SOURCE", source)
        if expected is None:
            row["cc_rejected"] = rejected(port, here, row["diagnostic"].encode())
            if case == "sections":
                record["coff_control"] = coff_control(port, folder / "coff-control")
        else:
            repeat = case in ("unaligned", "flags", "sections", "layout") or case in link_object.VECTORS
            if case == "round-up" or repeat:
                row["short"] = rejected(port, here, b"output full", b".tex")
            if case in read_sections.VECTORS:
                row["seed"] = parser_control(port, here / "seed", case)
            checks = dict(case=case, calls=2 if case == "nested" else 1)
            row["cc"] = execute(port, here / "cc", "guest CC", expected, **checks)
            row["tinycc"] = execute(port, here / "tinycc", "host TinyCC", expected, text, **checks)
            if case == "unaligned" and "section_flags" in record:
                require(row["cc"]["static_stack_bytes"] <= 112, "Reader stack regression")
            if case == "layout":
                require(row["cc"]["static_stack_bytes"] <= 512 and
                        row["tinycc"]["static_stack_bytes"] <= 512,
                        "Layout stack regression")
            if case in link_object.VECTORS:
                require(row["cc"]["static_stack_bytes"] <= 512 and
                        row["tinycc"]["static_stack_bytes"] <= 512,
                        "link_object stack regression")
            if repeat:
                row["repeat"] = execute(port, here / "repeat", "guest CC", expected, **checks)
                for key in ("unit.s", "unit.obj", "unit.exe"):
                    require(row["repeat"][key] == row["cc"][key], f"Retry changed {key}")
            if case == "round-up":
                # Independent assembly control for 513 rounded to 512.
                control = (b".text\n.globl program_main\nprogram_main:\n"
                           b" movq $513, %rax\n addq $511, %rax\n movq $511, %rcx\n"
                           b" notq %rcx\n andq %rcx, %rax\n movl %eax, %eax\n retq\n")
                row["hand"] = execute(port, here / "hand", "assembly", expected, control, calls=0)
        require(get(port, "SOURCE", here / "retained.c") == source, "Changed C input")
        drop(port, "SOURCE")
        print(case, row.get("cc_rejected", expected), flush=True)
    drop(port, "CC AS LD")
    final = frames(port)
    record["final"] = final._asdict()
    require(final == initial._replace(peak=final.peak) and port.line(b"buffers") == empty,
            "Trial did not release all frames and buffers")
