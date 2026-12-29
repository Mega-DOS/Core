"""test/read_sections.py | Run LD's section parser on staged AMD64 COFF.

The two objects are specified independently of guest AS. All mutations
stay within the original staged arrays. See docs/test/read-sections.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

import re

from test import coff_reader, ld_sections
from test.compiler import COPY_AS, COPY_CC, COPY_LD
from test.q35.execution.assembler_output import HAND, HEADER, RELOCATION, SECTION
from tools.build.x86_native import ABI

BUILDCHAIN = "b27c9d7eb7ad1e6b6ac8400a9ebc2932c6f81483"
ADAPTER = "5a9c5fac2a20c7d4d1bef5496f823fb68d1097da5d8cde1fe704816f106282f9"
TOOLS = {
    "CC": dict(COPY_CC, buildchain=BUILDCHAIN, bytes=34816,
               source_sha256="277772e6f026dd03d88959e06a7733060d3523fc7782f1c93b390513c0f1c25a",
               sha256="06bd01c441bff73c270d5d62d78e01671f9beb13fb9cf0d00780ba4cce6a3236"),
    "AS": dict(COPY_AS, buildchain=BUILDCHAIN, bytes=14848,
               source_sha256="45010009bab2a8944ed6fae20bdff27e5f8f6eabab19112d224b3d93488f2683",
               sha256="481034f5f9c889c55cef9e4383e5735810d3c3df3c4fdc6429cea63d8737964d"),
    "LD": dict(COPY_LD, buildchain=BUILDCHAIN),
}

# Five rows end at byte 220. Two ADDR64 sites follow all the raw data
# (including the ABI tag) and precede the symbol table at 280. Both refer
# to symbol zero, program_main. The linked code simply returns 42.
FIXUPS = HAND + b".rdata\n .quad program_main\n.data\n .quad program_main\n.bss\n .zero 16\n"
RELOCATED = (HEADER.pack(0x8664, 5, 0, 280, 1, 0, 0)
             + SECTION.pack(b".text", 0, 0, 8, 220, 0, 0, 0, 0, 0x60300020)
             + SECTION.pack(b".rdata", 0, 0, 8, 228, 260, 0, 1, 0, 0x40400040)
             + SECTION.pack(b".data", 0, 0, 8, 236, 270, 0, 1, 0, 0xc0400040)
             + SECTION.pack(b".bss", 0, 0, 16, 0, 0, 0, 0, 0, 0xc0400080)
             + SECTION.pack(b".mdabi", 0, 0, 16, 244, 0, 0, 0, 0, 0x100800)
             + bytes.fromhex("48c7c02a000000c3") + bytes(16) + ABI
             + 2 * RELOCATION.pack(0, 0, 1) + coff_reader.OBJECT[221:])


def change(data, offset, value):
    """Replace only the low byte of a field. Keep the original extent."""
    return data[:offset] + bytes([value]) + data[offset+1:]


# Mutate a single field per case. Leave the stack extent intact and
# set its relocation count so that the parser reaches the stack check.
CONTROL = coff_reader.OBJECT
VECTORS = {
    "sections": (CONTROL, None),                  # Previous blocked caller, unchanged.
    "indexed": (CONTROL, None),                   # Check the sparse one-based map.
    "relocations": (RELOCATED, None),             # Two sites and no stack request.
    "truncated": (change(CONTROL, 8, 179), "truncated sections"),  # Headers end at 180.
    "name": (change(CONTROL, 27, 1), "unexpected section"),        # Last padding byte.
    "fields": (coff_reader.DAMAGED, "section fields"),            # Reserved bit 63.
    "bss": (change(RELOCATED, 140+20, 1), "BSS payload"),  # BSS raw pointer must be zero.
    "extent": (change(CONTROL, 60+20, 189), "section extent"),  # .rdata should follow byte 187.
    "marker": (change(CONTROL, 205+15, 0), "ABI marker"),  # Last of 16 ABI bytes.
    "stack-size": (change(CONTROL, 100+32, 1), "stack size"),  # Stack relocation count.
    "sites": (change(RELOCATED, 100+24, 15), "relocation extent"),  # 270 becomes 271.
    "short-site": (change(RELOCATED, 8, 23), "relocation extent"),  # 279 leaves nine bytes.
    "gap": (change(CONTROL, 8, 222), "unexpected COFF bytes"),  # Raw data ends at 221.
}


def check_object(case, obj):
    """Check every literal, including terminators and any caller duplicate."""
    data, diagnostic = VECTORS[case]
    strings = (b"truncated sections\0unexpected section\0section fields\0BSS payload\0"
               b"section extent\0" + ABI + b"\0ABI marker\0stack size\0relocation extent\0"
               b"unexpected COFF bytes\0")
    extra = diagnostic.encode() + b"\0" if diagnostic else b""
    ld_sections.check_storage(obj, data + strings + extra)


def caller(case, reason):
    # Exit 1 for an unexpected success, 2 for the wrong diagnostic.
    # Compare the terminator too. A prefix alone must never pass.
    code = "long program_main(void) {\n const char *why = read_sections(u16(2), u32(8));\n"
    if reason:
        code += (" if (!why) return 1;\n const void *p = why;\n const uint8_t *bytes = p;\n"
                 f' if (!equal(bytes, "{reason}", {len(reason)+1})) return 2;\n')
    else:
        code += " if (why) return 3;\n"
        if case == "indexed":
            code += (" if (by_index[0] || by_index[5] || by_index[6]) return 4;\n"
                     " if (by_index[1] != &sections[CODE] || by_index[2] != &sections[CONST] ||\n"
                     "     by_index[3] != &sections[STACK] || by_index[4] != &sections[ABI]) return 5;\n"
                     " if (sections[CODE].size != 8 || sections[CONST].raw != 188 ||\n"
                     "     sections[STACK].raw != 197 || sections[ABI].raw != 205) return 6;\n")
        else:
            code += (" if (by_index[4] != &sections[ZERO] || by_index[5] != &sections[ABI]) return 7;\n"
                     " if (sections[CONST].fixups != 260 || sections[DATA].fixups != 270 ||\n"
                     "     sections[DATA].count != 1 || sections[ZERO].size != 16 ||\n"
                     "     sections[ZERO].raw || sections[STACK].size) return 8;\n")
    return (code + " return 0;\n}\n").encode()


def examples(original):
    """Keep the previous extract intact, including all parser dependencies."""
    yield "sections", original, 0
    definitions = original[len(coff_reader.initializer(CONTROL)):original.index(b"long program_main")]
    for case, (data, reason) in VECTORS.items():
        if case != "sections":
            yield case, coff_reader.initializer(data) + definitions + caller(case, reason), 0


def check_calls(case, assembly):
    """Calculate the deepest emitted path including CALL and saved RBP."""
    lines = [line.strip() for line in assembly.splitlines()]
    # Keep callees before callers. Calls within each function are
    # sequential, so only the deepest child overlaps the current frame.
    graph = {b"equal": [], b"u16": [], b"u32": [b"u16"]*2, b"u64": [b"u32"]*2,
             b"read_sections": [b"equal"]*2 + [b"u16"]*2 + [b"u32"]*5 + [b"u64"],
             b"program_main": [b"read_sections", b"u16", b"u32"]}
    if VECTORS[case][1]:
        graph[b"program_main"].insert(0, b"equal")
    names = list(graph)
    if [line for line in lines if line.startswith(b".globl ")] != [b".globl program_main"]:
        raise ValueError("Only program_main may be exported")
    peaks = {}
    for i, name in enumerate(names):
        if lines.count(name + b":") != 1:
            raise ValueError(f"Missing or duplicate function {name}")
        first = lines.index(name + b":")
        last = lines.index(names[i+1] + b":") if i+1 < len(names) else len(lines)
        body = lines[first+1:last]
        if (len(body) < 5 or b"retq" not in body or body[-1] == b"leave"
                or any((a == b"leave") != (b == b"retq") for a, b in zip(body, body[1:]))):
            raise ValueError(f"Incomplete frame for {name}")
        size = re.fullmatch(rb"subq \$(\d+), %rsp", body[2])
        if (body[:2] != [b"pushq %rbp", b"movq %rsp, %rbp"] or not size or int(size[1]) % 16
                or any(line.endswith((b"%rsp", b"%rbp", b"%esp", b"%ebp")) or
                       line.startswith((b"pushq ", b"popq ")) for line in body[3:])):
            raise ValueError(f"Unexpected frame for {name}")
        if any(int(n) > int(size[1]) for line in body for n in re.findall(rb"-(\d+)\(%rbp\)", line)):
            raise ValueError(f"Slot beyond frame in {name}")
        calls = sorted(line[5:] for line in body if line.startswith(b"call "))
        if calls != graph[name]:
            raise ValueError(f"Unexpected calls from {name}: {calls}")
        # CALL saves RIP and the prologue saves RBP, eight bytes apiece.
        peaks[name] = 16 + int(size[1]) + max((peaks[target] for target in calls), default=0)
    if peaks[b"program_main"] > 16384:
        raise ValueError("Parser exceeds LD's default stack")
    return peaks[b"program_main"]
