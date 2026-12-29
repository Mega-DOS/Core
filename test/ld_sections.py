"""test/ld_sections.py | Exercise LD's equal function and section records.

Use the same staged COFF bytes and LP64 model as the integer readers.
The host checks the reference layout and guest output independently.
See docs/test/sections.md. Mega-DOS contributors and OpenAI Codex. MIT.
"""

import re
from struct import pack
import subprocess

from test import coff_reader
from test.compiler import COPY_AS, COPY_CC, COPY_LD
from test.q35.execution.assembler_output import HEADER, SECTION

BUILDCHAIN = "be4518cdb074decff0d30a3ff696b6cea762c6fc"
ADAPTER = "f516dad5a4b47e29b41d1104853f9f37b06697c609b0950e549d4d93598a62ab"
TOOLS = {
    "CC": dict(COPY_CC, buildchain=BUILDCHAIN, bytes=30208,
               source_sha256="187c3587fe8530afdb9427f17699b62769d1f07c5086832ded1c9fe048260cee",
               sha256="a427a232baf90dd552a1588e238d36ed51408534090357b9ec6a457a32794f3e"),
    "AS": dict(COPY_AS, buildchain=BUILDCHAIN, bytes=14848,
               source_sha256="913455301420de6bf3f439bed07f1d98c650e61fcb612a4d46cbe7266fbf7695",
               sha256="e4b589a0fc0daba4d8888a0b776e752fa69c68ab2d6ecaee84bbaa19193f8660"),
    "LD": dict(COPY_LD, buildchain=BUILDCHAIN),
}

# The table inside LD has six rows even when the input omits .data and
# .bss. Give the nine-byte name a terminator and three bytes of padding.
ROWS = {
    "CODE": (b".text", 0x60300020), "CONST": (b".rdata", 0x40400040),
    "DATA": (b".data", 0xc0400040), "ZERO": (b".bss", 0xc0400080),
    "STACK": (b".mdstack", 0x00100800), "ABI": (b".mdabi", 0x00100800),
}
TABLE = b"".join(pack("<9s3xI24x", name, flags) for name, flags in ROWS.values())
# Table index, COFF offset, count, optional byte to change, expected exit.
VECTORS = {
    "match": ("CODE", 20, 8, None, 1),
    "empty": ("CODE", 60, 0, None, 1),
    "first": ("CODE", 20, 8, 20, 0),
    "after-nul": ("CODE", 20, 8, 27, 0),
    "prefix": ("CODE", 20, 7, 27, 1),
    "stack-name": ("STACK", 100, 8, None, 1),
    "eighth": ("STACK", 100, 8, 107, 0),
    "mismatch": ("DATA", 60, 8, None, 0),
    "tag": ("ABI", 140, 8, None, 1),
    "flags": ("CONST", 60, 8, None, 0xc0400041),
    "zero-field": ("ABI", 140, 8, None, 1),
}


def payload(case):
    data = bytearray(coff_reader.OBJECT)
    change = VECTORS[case][3]
    if change is not None:
        data[change] ^= 0x80
    return bytes(data)


def examples(ld):
    # The driver has verified the digest of the full file. Keep the loop,
    # enum constants, field declarations and initializers byte-for-byte.
    definitions = (ld[ld.index(b"enum { LIMIT"):ld.index(b"static uint8_t obj")]
                   + ld[ld.index(b"enum kind"):ld.index(b"struct symbol")]
                   + ld[ld.index(b"static bool equal"):ld.index(b"static unsigned u16")])
    for case, (row, offset, count, _, expected) in VECTORS.items():
        data = payload(case)
        matches = data[offset:offset+count] == ROWS[row][0].ljust(9, b"\0")[:count]
        if int(matches) + (ROWS["DATA"][1] if case == "flags" else 0) != expected:
            raise ValueError(f"Unexpected comparison for {case}")
        extra = {"flags": " + sections[DATA].attributes", "zero-field": " + sections[ZERO].file"}.get(case, "")
        # ABI+1 is the last slot. Zero-initialization should make the
        # branch unreachable. A non-null value has its own failure exit.
        caller = ("long program_main(void) { if (by_index[ABI+1]) { return 9; } "
                  f"return equal(obj+{offset}, sections[{row}].name, {count}){extra}; }}\n")
        yield case, coff_reader.initializer(data) + definitions + caller.encode(), expected


def check_layout(clang, source, folder):
    """Ask the target compiler for field offsets before trusting the byte check."""
    args = clang + ["-Xclang", "-fdump-record-layouts-complete", "-fsyntax-only", "-x", "c", "-"]
    result = subprocess.run(args, input=source, capture_output=True, timeout=30, check=True)
    (folder / "clang-layout.txt").write_bytes(result.stdout)
    body = result.stdout.split(b"| struct section\n")[-1].split(b"***")[0]
    fields = re.findall(rb"(\d+) \|   (?:char\[9\]|unsigned int) (\w+)", body)
    offsets = [(int(offset), name.decode()) for offset, name in fields]
    expected = [(0, "name"), (12, "attributes"), (16, "size"), (20, "raw"),
                (24, "fixups"), (28, "count"), (32, "rva"), (36, "file")]
    if offsets != expected or b"[sizeof=40, align=4]" not in body:
        raise ValueError("Unexpected Clang section layout")
    return offsets


def check_calls(assembly):
    """Only the caller and equal run here. Neither changes RSP inside the loop."""
    lines = [line.strip() for line in assembly.splitlines()]
    if (lines.count(b"equal:") != 1 or b".globl equal" in lines or lines.count(b"program_main:") != 1
            or [s for s in lines if s.startswith(b"call ")] != [b"call equal"]):
        raise ValueError("Expected one call to local equal")
    start, end = lines.index(b"equal:"), lines.index(b"program_main:")
    body = lines[start:end]
    if (sum(s.startswith(b"movzbq (") for s in body) != 2
            or not any(s.startswith(b"jmp ") and s[4:]+b":" in body[:i] for i, s in enumerate(body))
            or not any(s.startswith(b"movq %rdx, ") for s in body)
            or b"call equal" not in lines[end:]):
        raise ValueError("Missing byte loads, loop or third argument")
    depth = 0
    for fn in (body, lines[end:]):
        if fn and fn[-1] == b".globl program_main":
            fn = fn[:-1]
        if len(fn) < 6 or fn[-2:] != [b"leave", b"retq"]:
            raise ValueError("Expected frame teardown")
        frame = re.fullmatch(rb"subq \$(\d+), %rsp", fn[3])
        if (fn[1:3] != [b"pushq %rbp", b"movq %rsp, %rbp"] or not frame or int(frame[1]) % 16
                or any(s.endswith((b"%rsp", b"%esp", b"%rbp", b"%ebp")) or
                       s.startswith((b"pushq ", b"popq ")) for s in fn[4:])):
            raise ValueError("Unexpected section comparison frame")
        size = int(frame[1])
        if any(int(offset) > size for s in fn for offset in re.findall(rb"-(\d+)\(%rbp\)", s)):
            raise ValueError("Slot outside section comparison frame")
        depth += 16 + size  # Return address and saved RBP at each level.
    return depth


def check_object(case, obj):
    check_storage(obj, payload(case))


def check_storage(obj, expected_bytes):
    """Validate the full initialized table and the extent of zero-fill."""
    _, count, _, _, _, _, _ = HEADER.unpack_from(obj)
    if count != 5:
        raise ValueError("Expected five COFF sections")
    rows = [SECTION.unpack_from(obj, HEADER.size + i*SECTION.size) for i in range(count)]
    for row, kind in zip(rows, ("CODE", "CONST", "DATA", "ZERO", "ABI")):
        name, flags = ROWS[kind]
        if row[0].rstrip(b"\0") != name or row[9] != flags:
            raise ValueError("Unexpected COFF name or flags")
    for row, expected in ((rows[1], expected_bytes), (rows[2], TABLE)):
        if row[7] or obj[row[4]:row[4]+row[3]] != expected:
            raise ValueError("Unexpected section bytes")
    if rows[3][3:8] != (56, 0, 0, 0, 0):
        raise ValueError("Expected seven zero-filled pointer slots")
