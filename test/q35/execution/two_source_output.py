"""test/q35/execution/two_source_output.py | Read back the two C translations.

The host predicts bytes for inspection only. See docs/test/two-source.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from struct import pack, unpack_from

from test.guest.probes.two_source import SOURCES
from test.q35.execution.object_output import ABI, MAIN, NAME, section
from test.q35.startup.check_guest import require
from tools.build.program import _image

# Each System V function saves RBP and reserves 16 bytes. The caller
# keeps 1 at -8 across CALL. The helper saves RDI (40) and the pending
# left operand at -8 and -16. RAX carries both results.
PROLOGUE = bytes.fromhex("55 4889e5 4883ec10")
CALLER = PROLOGUE + bytes.fromhex(
    "48c7c001000000 488945f8 48c7c028000000 4889c7 e8 00000000 "
    "4889c1 488b45f8 4801c8 c9 c3")


def helper(increment):
    return (PROLOGUE + bytes.fromhex("4889f8 488945f8 488b45f8 488945f0 48c7c0")
            + pack("<i", increment) + bytes.fromhex("4889c1 488b45f0 4801c8 c9 c3"))


def object_bytes(unit):
    """COFF headers, code, marker, relocation, symbol and string tables."""
    caller = unit == "A"
    code = CALLER if caller else helper(2 if unit == "D" else 1)
    marker = b"MD0-SYSV-LP64-NR" if unit == "L" else ABI
    end = 100 + len(code) + len(marker)
    # Symbol 0 is program_main in the caller. Symbol 1 is its external
    # helper. The helper object defines its own symbol 0 in section 1.
    reloc = pack("<IIH", 30, 1, 4) if caller else b""
    name = b"unused" if unit == "U" else b"helper"
    symbol = pack("<8sIhHBB", name, 0, 0 if caller else 1, 0, 2, 0)
    return (pack("<HHIIIHH", 0x8664, 2, 0, end+len(reloc), 1+caller, 0, 0)
            + section(b".text", 0x60300020, len(code), 100, end if caller else 0)
            + section(b".mdabi", 0x100800, len(marker), 100+len(code))
            + code + marker + reloc + (MAIN if caller else b"") + symbol
            + (NAME if caller else pack("<I", 4)))


def assembly(unit):
    caller = unit == "A"
    name = b"program_main" if caller else b"unused" if unit == "U" else b"helper"
    role = b"" if unit == "L" else b".role program\n"
    if caller:
        body = (b" movq $1, %rax\n movq %rax, -8(%rbp)\n movq $40, %rax\n"
                b" movq %rax, %rdi\n call helper\n movq %rax, %rcx\n movq -8(%rbp), %rax\n")
    else:
        body = (b" movq %rdi, %rax\n movq %rax, -8(%rbp)\n movq -8(%rbp), %rax\n"
                b" movq %rax, -16(%rbp)\n movq $" + (b"2" if unit == "D" else b"1") + b", %rax\n"
                + b" movq %rax, %rcx\n movq -16(%rbp), %rax\n")
    return (role + b".text\n.globl " + name + b"\n" + (b".extern helper\n" if caller else b"")
            + name + b":\n pushq %rbp\n movq %rsp, %rbp\n subq $16, %rsp\n"
            + body + b" addq %rcx, %rax\n leave\n retq\n")


def check_unit(unit, source, text, obj, log):
    require(source == SOURCES[unit], f"Source changed for {unit}")
    require(text == assembly(unit), f"Unexpected assembly for {unit}")
    require(obj == object_bytes(unit), f"Unexpected COFF for {unit}")
    summary = b"source=%d assembly=%d " % (len(source), len(text))
    require(summary in log and log.endswith(b"\r\ncompiled\r\n"), f"Wrong CC log for {unit}")
    if unit == "A":
        require(b"external helper byte=85 argument=long result=long\r\n" in log,
                "Missing typed call evidence")
        # Follow the first section's relocation pointer in the actual COFF.
        reloc, = unpack_from("<I", obj, 20+24)
        require(unpack_from("<IIH", obj, reloc) == (30, 1, 4), "Expected REL32 to helper")


def image_bytes(increment):
    # The entry stub calls program_main and exits with RAX. LD places
    # the shorter object first, then aligns the caller to four bytes.
    code = (bytes.fromhex("e8 33000000 cd80 0f0b cccccc") + helper(increment) + b"\0\0"
            + CALLER[:30] + pack("<i", 12 - (56+30+4)) + CALLER[34:])
    return _image([(b".text", code, len(code), 0x60000020)], 4096, 16384)


def check_image(image, increment):
    require(image == image_bytes(increment), "Wrong PE, placement or resolved instruction")
    pe, = unpack_from("<I", image, 60)
    header = pe + 24 + unpack_from("<H", image, pe+20)[0]
    raw, = unpack_from("<I", image, header+20)
    caller = 5 + unpack_from("<i", image, raw+1)[0]
    # Signed REL32 is relative to the instruction following the operand.
    disp, = unpack_from("<i", image, raw+caller+30)
    target = caller + 34 + disp
    require((caller, target, disp) == (56, 12, -78), "Call missed helper")
    return dict(caller=caller, helper=target, displacement=disp)
