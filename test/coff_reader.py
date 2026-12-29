"""test/coff_reader.py | Compare LD's integer readers on one AMD64 COFF object.

The host stages the initializer. Guest AS must independently reproduce every
byte of it. See docs/test/coff-reader.md for the boundary at read_sections.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

import re
from struct import pack, unpack_from

from test.compiler import COPY_AS, COPY_CC, COPY_LD
from test.q35.execution.assembler_output import HAND, HEADER, RELOCATION, SECTION, SYMBOL
from tools.build.x86_native import ABI

BUILDCHAIN = "ea0d241a27d29542b9572745a8be098b5c77afb4"
ADAPTER = "ebd8525d83a8bfd72db11d0de6e39ad93946b3e0ef16e4668022eb642a75617c"
TOOLS = {
    "CC": dict(COPY_CC, buildchain=BUILDCHAIN, bytes=20992,
               source_sha256="dff9d46ab398b9d736b7cd4878f91917efe0f12198fb8edaa2d90e00c6b87975",
               sha256="a7079ec83b089080bfbaeedad5b0fc55d4e8beca1d7e151d0cc99123ad185f73"),
    "AS": dict(COPY_AS, buildchain=BUILDCHAIN, bytes=14336,
               source_sha256="94f39927bd512befddd69367118ce8bef22edca4853ef418528ffbc2eb3460c8",
               sha256="6ae3961a2580da1cb1c391b5a97b896727a0c076ca6f83100aa70dfb72ca0960"),
    "LD": dict(COPY_LD, buildchain=BUILDCHAIN),
}

# One padding byte makes both the test word and the stack record unaligned.
CONTROL = HAND + b".rdata\n .byte 0\n .quad 18364758544493064720\n.stack 262144\n"
OBJECT = (HEADER.pack(0x8664, 4, 0, 221, 1, 0, 0)
          + pack("<8s8xII12xI", b".text", 8, 180, 0x60300020)
          + pack("<8s8xII12xI", b".rdata", 9, 188, 0x40400040)
          + pack("<8s8xII12xI", b".mdstack", 8, 197, 0x100800)
          + pack("<8s8xII12xI", b".mdabi", 16, 205, 0x100800)
          + bytes.fromhex("48c7c02a000000c3 00 1032547698badcfe")
          + pack("<Q", 262144) + ABI
          + pack("<IIIhHBB", 0, 4, 0, 1, 0, 2, 0)
          + pack("<I", 17) + b"program_main\0")
# read_sections requires zero at row + 8. Keep the low 63 bits untouched.
DAMAGED = OBJECT[:35] + b"\x80" + OBJECT[36:]
VECTORS = {
    "machine": (16, 0, 0x8664),
    "count": (16, 2, 4),
    "symbols": (32, 8, 221),
    "attributes": (32, 56, 0x60300020),
    "upper": (32, 193, 0xfedcba98),
    "stack": (64, 197, 262144),
    "unaligned": (64, 189, 0xfedcba9876543210),
    "reserved": (64, 28, 0),
    "damaged": (64, 28, 1 << 63),
}


def payload(case):
    return DAMAGED if case == "damaged" else OBJECT


def initializer(data):
    return (b"typedef unsigned char uint8_t;\ntypedef unsigned long uint64_t;\n"
            b"static const uint8_t obj[] = {" + b",".join(str(x).encode() for x in data) + b"};\n")


def examples(ld):
    """The shared driver checks the complete LD digest before any extraction."""
    def part(start, end):
        first = ld.index(start)
        return ld[first:ld.index(end, first)]

    # Preserve the declarations and dependencies of the next blocked parser.
    sections = (initializer(OBJECT) + part(b"enum { LIMIT", b"static uint8_t obj")
                + part(b"enum kind", b"struct symbol")
                + part(b"static bool equal", b"static void write_le")
                + part(b"static const char *read_sections", b"static const char *layout")
                + b"long program_main(void) { return read_sections(u16(2), u32(8)) != nullptr; }\n")
    yield "sections", sections, None
    u16, u32, u64 = part(b"static unsigned u16(", b"static void write_le").splitlines(keepends=True)
    readers = {16: u16, 32: u16 + u32, 64: u16 + u32 + u64}
    for case, (width, offset, expected) in VECTORS.items():
        data = payload(case)
        if int.from_bytes(data[offset:offset+width//8], "little") != expected:
            raise ValueError(f"Unexpected worked example for {case}")
        # The third section starts at 20 + 2*40. Follow its raw-data
        # pointer at row + 20, just as LD does for the stack request.
        arg = "u32(120)" if case == "stack" else str(offset)
        caller = f"long program_main(void) {{ return u{width}({arg}); }}\n".encode()
        yield case, initializer(data) + readers[width] + caller, expected


def check_calls(case, assembly):
    """Keep the local call chain visible even when Clang folds the reference."""
    width = VECTORS[case][0]
    lines = [line.strip() for line in assembly.splitlines()]
    if (sum(line.startswith(b"leaq obj(%rip),") for line in lines) != 2 or
            sum(line.startswith(b"movzbq (") for line in lines) != 2 or
            b".globl obj" in lines or lines.count(b"obj:") != 1):
        raise ValueError("Expected two reads from a local byte array")

    # AS permits switching back to .text in mid-function. Count only
    # instructions, so the location of the read-only initializer is immaterial.
    calls = {b"u16": []}
    if width >= 32:
        calls[b"u32"] = [b"u16", b"u16"]
    if width == 64:
        calls[b"u64"] = [b"u32", b"u32"]
    calls[b"program_main"] = [f"u{width}".encode()]
    if case == "stack":
        calls[b"program_main"].insert(0, b"u32")

    harmless = (b".byte ", b".rdata", b".text", b"obj:", b"movq ", b"movl ",
                b"movzbq ", b"leaq ", b"orq ", b"addq ", b"shlq ")
    peaks = {}
    for name, callees in calls.items():
        if lines.count(name + b":") != 1 or (name != b"program_main" and b".globl " + name in lines):
            raise ValueError(f"Expected one local definition of {name!r}")
        start = lines.index(name + b":") + 1
        body = lines[start:lines.index(b"retq", start)]
        if (body[:2] != [b"pushq %rbp", b"movq %rsp, %rbp"] or body[-1:] != [b"leave"]
                or [line[5:] for line in body if line.startswith(b"call ")] != callees):
            raise ValueError(f"Unexpected frame or calls in {name!r}")
        # The entry stub and every nested CALL push eight bytes. The
        # saved RBP accounts for another eight before local allocation.
        depth = peak = 16
        for line in body[2:-1]:
            # The new CC reuses frame slots for intermediate values.
            # A smaller prologue is only valid if it still covers them.
            if any(int(n) > depth - 16 for n in re.findall(rb"-(\d+)\(%rbp\)", line)):
                raise ValueError("Reader slot outside reserved frame")
            if line.startswith(b"call "):
                if depth % 16:
                    raise ValueError("Misaligned reader call")
                peak = max(peak, depth + peaks[line[5:]])
            elif change := re.fullmatch(rb"(addq|subq) \$(\d+), %rsp", line):
                depth += int(change[2]) * (1 if change[1] == b"subq" else -1)
                if depth < 16:
                    raise ValueError("Reader exceeded its frame")
                peak = max(peak, depth)
            elif not line.startswith(harmless) or line.endswith((b", %rsp", b", %esp", b", %rbp", b", %ebp")):
                raise ValueError(f"Unexpected reader instruction {line!r}")
        if peak > 16384:
            raise ValueError("Reader exceeds LD's default stack")
        peaks[name] = peak
    return peaks[b"program_main"]


def check_object(case, obj):
    """Two RIP-relative loads should be the only external work left for LD."""
    _, count, _, table, symbols, _, _ = HEADER.unpack_from(obj)
    text = SECTION.unpack_from(obj, HEADER.size)
    data = SECTION.unpack_from(obj, HEADER.size + SECTION.size)
    if (count != 3 or symbols != 2 or text[0].rstrip(b"\0") != b".text" or text[7] != 2
            or data[0].rstrip(b"\0") != b".rdata" or data[7] or data[9] != 0x40400040
            or obj[data[4]:data[4]+data[3]] != payload(case)):
        raise ValueError("Unexpected reader sections or array bytes")
    previous = 0
    for i in range(2):
        site, index, kind = RELOCATION.unpack_from(obj, text[5] + i * RELOCATION.size)
        at = text[4] + site
        if (index >= symbols or kind != 4 or site < previous+3 or site+4 > text[3]
                or obj[at-3:at-1] != b"\x48\x8d" or obj[at-1] & 0xc7 != 5
                or unpack_from("<I", obj, at)[0]):
            raise ValueError("Expected a RIP-relative REL32 fixup")
        sym = SYMBOL.unpack_from(obj, table + index * SYMBOL.size)
        if sym != (b"obj".ljust(8, b"\0"), 0, 2, 0, 3, 0):
            raise ValueError("Expected local obj at the start of .rdata")
        previous = site + 4
