"""test/q35/execution/assembler_output.py  |  Inspect AS.EXE's exported bytes.

The known examples need a narrow, deterministic AMD64 COFF subset. Test
these bytes independently of the assembler and the host linker. See
docs/test/assembler.md. Mega-DOS contributors and OpenAI Codex. MIT.
"""

from struct import Struct, pack, unpack_from

from tools.build.x86_native import ABI

# COFF uses packed little-endian rows. The symbol count determines
# where the string table starts, even for an unaligned first symbol.
HEADER = Struct("<HHIIIHH")
SECTION = Struct("<8sIIIIIIHHI")
SYMBOL = Struct("<8sIhHBB")
RELOCATION = Struct("<IIH")

HAND = b".text\n.globl program_main\nprogram_main:\n movq $42, %rax\n retq\n"
# An unresolved call plus two pointers with opposite signed addends.
# This object is inspected only. It cannot join the executable proofs.
DATA = (b".text\n.extern callee\n.globl program_main\nprogram_main:\n call callee\n retq\n"
        b".rdata\n .quad callee+8\n.data\n .quad callee-4\n.bss\n .zero 16\n")
TEXT = (b".text", 0x60300020)
MARKER = (b".mdabi", 0x100800)
SECTIONS = (TEXT, (b".rdata", 0x40400040), (b".data", 0xc0400040), (b".bss", 0xc0400080), MARKER)
HELPERS = {"proof-scale": "scale", "proof-shift": "shift", "proof-increments": None, "proof-locals": None,
           "proof-hand": None, "data": None}


def expect(condition, message):
    if not condition:
        raise ValueError(f"AS object: {message}")


def symbols(data, table, count):
    strings = table + SYMBOL.size * count
    expect(strings + 4 <= len(data), "short symbol table")
    length, = unpack_from("<I", data, strings)
    # program_main is the only long name in these qualification inputs.
    expect(strings + length == len(data) and length == 17 and
           data[strings+4:] == b"program_main\0", "string table extent or content")
    names, offsets = [], {}
    for i in range(count):
        name, address, section, kind, storage, aux = SYMBOL.unpack_from(data, table + SYMBOL.size * i)
        if name.startswith(bytes(4)):
            index, = unpack_from("<I", name, 4)
            end = data.find(b"\0", strings + index)
            expect(4 <= index < length and end > strings + index, "long symbol name")
            name = data[strings + index:end]
        else:
            name = name.rstrip(b"\0")
        name = name.decode("ascii")
        expect(name not in offsets and kind in (0, 0x20) and storage == 2 and aux == 0,
               f"unexpected symbol {name!r}")
        names.append(name)
        offsets[name] = (section, address)
    return names, offsets


def verify_object(data, target):
    """Return the verified relocation count. Never repair or rewrite an input."""
    helper = HELPERS[target]
    sections = SECTIONS if target == "data" else (TEXT, MARKER)
    cursor = HEADER.size + SECTION.size * len(sections)
    expect(len(data) >= cursor, "truncated COFF headers")
    machine, number, stamp, table, count, optional, flags = HEADER.unpack_from(data)
    expect((machine, number, stamp, optional, flags) == (0x8664, len(sections), 0, 0, 0),
           "expected a deterministic AMD64 object")
    expect(count == 1 + int(bool(helper) or target == "data"), "symbol count")
    names, offsets = symbols(data, table, count)
    payload, sites = {}, []
    for i, (name, rights) in enumerate(sections):
        row = SECTION.unpack_from(data, HEADER.size + SECTION.size * i)
        label, physical, va, size, raw, fixups, lines, nfix, nlines, attrs = row
        expect((label.rstrip(b"\0"), attrs) == (name, rights) and size and
               not (physical or va or lines or nlines), f"section {name!r}")
        if name == b".bss":
            expect(size == 16 and raw == 0, "BSS needs 16 zero-filled bytes")
        else:
            expect(raw == cursor and raw + size <= table, f"raw range {name!r}")
            payload[name] = data[raw:raw+size]
            cursor += size
        if nfix:
            expect(nfix == 1, "relocation count")
            sites.append((name, fixups))
        else:
            expect(fixups == 0, "unused relocation pointer")
    expect(payload[b".mdabi"] == ABI, "wrong ABI")
    text = payload[b".text"]
    main = offsets.get("program_main")
    expect(main and main[0] == 1 and main[1] < len(text), "entry definition")
    if helper:
        expect(offsets.get(helper) == (1, 0) and main[1] > 0, "helper or entry offset")
    else:
        expect(main[1] == 0, "wrong entry offset")
    expected = []
    if target == "data":
        expect(offsets.get("callee") == (0, 0), "expected undefined callee")
        expect(text == bytes.fromhex("e8 00000000 c3"), "external call or addend")
        expect(payload[b".rdata"] == pack("<q", 8) and payload[b".data"] == pack("<q", -4),
               "wrong ADDR64 addends")
        expected = [(b".text", 1, "callee", 4), (b".rdata", 0, "callee", 1), (b".data", 0, "callee", 1)]
    elif target == "proof-hand":
        expect(text == bytes.fromhex("48 c7 c0 2a000000 c3"), "movq $42, %rax and retq")
    else:
        # CC uses the same frame setup for both the helper and the entry.
        prologue = bytes.fromhex("55 4889e5 4881ec 00010000")
        expect(text.startswith(prologue) and text.startswith(prologue, main[1])
               and text.endswith(b"\xc9\xc3"), "unexpected function boundaries")
        if target == "proof-locals":
            # x15 is unused. If both accesses alias it, the answer still matches.
            expect(text.count(bytes.fromhex("488985 78ffffff")) == 1 and
                   text.count(bytes.fromhex("488b85 78ffffff")) == 1, "wrong local at -136(%rbp)")
        if helper:
            call = text.find(b"\xe8\0\0\0\0", main[1])
            expect(call > main[1], "missing call with zero REL32 addend")
            expected = [(b".text", call + 1, helper, 4)]
    expect(len(sites) == len(expected), "missing or extra relocations")
    for (section, pos), (owner, field, symbol, kind) in zip(sites, expected):
        expect(pos == cursor and pos + RELOCATION.size <= table and section == owner, "relocation extent")
        at, index, actual = RELOCATION.unpack_from(data, pos)
        expect(at == field and index < count and names[index] == symbol and actual == kind,
               "relocation site, target or type")
        cursor += RELOCATION.size
    expect(cursor == table, "unclaimed object bytes")
    return len(sites)
