"""test/q35/execution/linker_output.py  |  Compare a finished guest link.

All host references are built after RUN. No returned text goes into a
host assembler. See docs/test/linker.md for the two independent checks.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from struct import pack

from test.q35.execution.assembler_output import RELOCATION, SECTION, verify_object
from test.q35.execution.compiler_output import link_proof
from tools.build.ports import CPUS, check_program
from tools.build.program import _image
from tools.build.x86_native import ABI

# The entry stub calls program_main with the launch pointer and length
# in RDI and RSI. Save the caller's RBP on the stack before using it
# to follow the pointer at .rdata (0x40002000) to cell's second word.
# Both paths restore RBP before RET so the return address is on top.
# The stub exits through INT 80h with RAX, zero if either word was
# nonzero and 42 otherwise. No program state is live after that trap.
POINTERS = b"""\
.text
.globl program_main
program_main:
 pushq %rbp
 movq $1073750016, %rbp
 movq (%rbp), %rbp
 movq $0, %rax
 movq -8(%rbp), %rcx
 testq %rcx, %rcx
 jne done
 movq (%rbp), %rcx
 testq %rcx, %rcx
 jne done
 movq $42, %rax
done:
 popq %rbp
 retq
.rdata
 .quad cell+8
.data
 .quad cell-4
.bss
cell:
 .zero 16
"""
# The two local branches skip 20 and 7 bytes to the common epilogue.
PROBE = bytes.fromhex("55 48c7c5 00200040 488b6d00 48c7c0 00000000 "
                      "488b4df8 4885c9 0f85 14000000 488b4d00 4885c9 0f85 07000000 "
                      "48c7c0 2a000000 5d c3")


def pointer_object(addend=-4):
    # Five headers end at 220. The 54-byte probe, two pointers and the
    # marker occupy 86 bytes. Two ADDR64 rows precede the symbols.
    return (pack("<HHIIIHH", 0x8664, 5, 0, 326, 2, 0, 0)
            + pack("<8s8xII12xI", b".text", 54, 220, 0x60300020)
            + pack("<8s8xIII4xH2xI", b".rdata", 8, 274, 306, 1, 0x40400040)
            + pack("<8s8xIII4xH2xI", b".data", 8, 282, 316, 1, 0xc0400040)
            + pack("<8s8xI16xI", b".bss", 16, 0xc0400080)
            + pack("<8s8xII12xI", b".mdabi", 16, 290, 0x100800)
            + PROBE + pack("<qq", 8, addend) + ABI
            + pack("<IIH", 0, 1, 1)*2
            + pack("<IIIhHBB", 0, 4, 0, 1, 0, 2, 0)
            + pack("<8sIhHBB", b"cell", 0, 4, 0, 3, 0)
            + pack("<I", 17) + b"program_main\0")


def pointer_program():
    # RDI/RSI retain the launch pair. CALL targets the first instruction
    # after the exit trap, UD2 and alignment bytes. The fourth section
    # begins at 0x40004000 and supplies both pointer targets.
    code = bytes.fromhex("e8 07000000 cd80 0f0b cccccc") + PROBE
    return _image([(b".text", code, len(code), 0x60000020),
                   (b".rdata", pack("<Q", 0x40004008), 8, 0x40000040),
                   (b".data", pack("<Q", 0x40003ffc), 8, 0xc0000040),
                   (b".bss", b"", 16, 0xc0000080)], 4096, 16384)


def check_link(folder, obj, image, target):
    """Require the entire file, including headers, padding and fixed-up code."""
    check_program(image, CPUS["x86_64"], "PROGRAM")
    if target == "pointers":
        if obj != pointer_object():
            raise ValueError("Unexpected pointer object")
        count = 2
        reference = pointer_program()
    else:
        count = verify_object(obj, target)
        # Isolate the host comparison from the directory holding guest
        # exports. The linker receives only a copy of the verified bytes.
        path = folder / "reference"
        path.mkdir(exist_ok=True)
        (path / "output.obj").write_bytes(obj)
        reference = link_proof(path, target)
        if (path / "output.obj").read_bytes() != obj:
            raise ValueError("Changed object during reference link")
    if image != reference:
        raise ValueError(f"Guest program differs from {target} reference")
    return count


def invalid_objects(linear):
    """Separate rejected inputs. Never rewrite a successful handoff."""
    verify_object(linear, "proof-scale")
    yield "empty", b"", b"AMD64 COFF header"
    yield "bad-abi", linear.replace(ABI, bytes(len(ABI))), b"ABI marker"
    yield "truncated", linear[:-1], b"string table"
    # The helper is at text offset zero. The smallest signed addend
    # therefore puts the displacement below INT32_MIN by site + 4.
    _, _, _, _, raw, fixups, *_ = SECTION.unpack_from(linear, 20)
    site, _, _ = RELOCATION.unpack_from(linear, fixups)
    at = raw + site
    value = -(1 << 31) - site - 4
    message = f"REL32 range OBJECT .text+{site} scale [-2147483648,2147483647] value={value}"
    yield "rel32", linear[:at] + pack("<i", -(1 << 31)) + linear[at+4:], message.encode()
