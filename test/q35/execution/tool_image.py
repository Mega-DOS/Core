"""test/q35/execution/tool_image.py  |  Independently lay out the tool probe.

These bytes are host expectations. Only the assembly source goes into a
successful guest handoff. See docs/test/tool-images.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from struct import pack

from test.q35.execution.check_multipage import Layout
from test.q35.execution.check_stack import PAGE
from tools.build.ports import CPUS, check_program
from tools.build.program import _image
from tools.build.x86_native import ABI

LIMIT = 512 * 1024
STACK = 256 * 1024
BSS = 0x40009000

# The startup CALL pushes a return address and the probe saves RBP.
# Reserve the remaining stack before touching its lowest eight bytes.
# Follow the relocated pointer in .rdata, read the last word of .bss,
# write all ones and read it back. Zero minus -1 must return 1.
# RSI is the MDLP length. With one grant, park so QMP can inspect the
# live mapping. Bare run restores RSP and RBP and returns to INT 80h.
def source(size):
    return f"""\
.stack 262144
.text
.globl program_main
program_main:
 pushq %rbp
 movq $1073750016, %rbp
 movq (%rbp), %rbp
 movq (%rbp), %rax
 movq $-1, %rcx
 movq %rcx, (%rbp)
 movq (%rbp), %rdx
 subq %rdx, %rax
 subq $262128, %rsp
 movq %rdx, (%rsp)
 cmpq $48, %rsi
 jne park
 addq $262128, %rsp
 popq %rbp
 retq
park:
 jmp park
.rdata
 .quad last
.data
 .zero 24576
.bss
 .zero {size-8}
last:
 .zero 8
""".encode("ascii")


# JNE skips a nine-byte epilogue. The final near JMP targets itself.
CODE = bytes.fromhex("55 48c7c5 00200040 488b6d00 488b4500 48c7c1 ffffffff "
                     "48894d00 488b5500 4829d0 4881ec f0ff0300 48891424 "
                     "4883fe30 0f85 09000000 4881c4 f0ff0300 5d c3 e9 fbffffff")
ENTRY = bytes.fromhex("e8 07000000 cd80 0f0b cccccc")
# Six initialized pages make the replacement write long enough to
# interrupt. They precede .bss, whose extent costs no bytes in the file.
DATA = bytes(6 * PAGE)


def expected_object(size, stack=STACK, marker=ABI):
    text = 20 + 6*40
    pointer = text + len(CODE)
    request = pointer + 8 + len(DATA)
    fixup = request + 8 + 16
    return (pack("<HHIIIHH", 0x8664, 6, 0, fixup+10, 2, 0, 0)
            + pack("<8s8xII12xI", b".text", len(CODE), text, 0x60300020)
            + pack("<8s8xIII4xH2xI", b".rdata", 8, pointer, fixup, 1, 0x40400040)
            + pack("<8s8xII12xI", b".data", len(DATA), pointer+8, 0xc0400040)
            + pack("<8s8xI16xI", b".bss", size, 0xc0400080)
            + pack("<8s8xII12xI", b".mdstack", 8, request, 0x00100800)
            + pack("<8s8xII12xI", b".mdabi", 16, request+8, 0x00100800)
            + CODE + bytes(8) + DATA + pack("<Q", stack) + marker
            + pack("<IIH", 0, 1, 1)  # ADDR64 to the second symbol, last
            + pack("<IIIhHBB", 0, 4, 0, 1, 0, 2, 0)
            + pack("<8sIhHBB", b"last", size-8, 4, 0, 3, 0)
            + pack("<I", 17) + b"program_main\0")


def expected_image(size):
    code = ENTRY + CODE
    return _image([(b".text", code, len(code), 0x60000020),
                   (b".rdata", pack("<Q", BSS+size-8), 8, 0x40000040),
                   (b".data", DATA, len(DATA), 0xc0000040),
                   (b".bss", b"", size, 0xc0000080)], PAGE, STACK)


def layout(size):
    pages = (size + PAGE - 1) // PAGE
    record = BSS + pages*PAGE
    # Eight image pages before .bss, MDLP, an absent guard, 64 stack
    # pages and one separately charged leaf table. Headers stay unmapped.
    return Layout(0x40002000, record, record + 2*PAGE + STACK, 8 + pages + 1 + 64, 1)


def verify(size, obj, image):
    if obj != expected_object(size):
        raise ValueError("Unexpected tool object")
    check_program(image, CPUS["x86_64"], "tool")
    if image != expected_image(size):
        raise ValueError("Unexpected tool program")
