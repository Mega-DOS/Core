"""test/guest/probes/four_objects.py | Guest sources for four-member LD.

Match Buildchain ba70dc1 experiments/ld/direct.py. Only AS sources and
pinned tools cross COM1. See monitor/docs/operator.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from test.guest.probes.objects import CALLER

MAIN = CALLER + b""".data
.quad cell
.bss
cell:
.zero 3
"""
HELPER = b""".role program
.text
.globl helper
.extern draw
helper:
 pushq %rbp
 movq %rsp, %rbp
 call draw
 addq $3, %rax
 leave
 retq
"""
DRAW = b""".role program
.text
.globl draw
.extern glyph
draw:
 pushq %rbp
 movq %rsp, %rbp
 call glyph
 addq $2, %rax
 leave
 retq
.data
.quad glyph+1
"""
GLYPH = b""".role program
.text
.globl glyph
glyph:
 movq $37, %rax
 retq
"""

# Grow the caller's .data one byte per extra input byte. Framing costs 24.
LIMIT = 128 * 1024
PADDING = LIMIT - 24 - (380 + 197 + 255 + 162)


def padded(extra):
    return MAIN.replace(b".bss", f".zero {PADDING + extra}\n.bss".encode())


SOURCES = {"A": MAIN, "H": HELPER, "D": DRAW, "G": GLYPH,
           "E": GLYPH.replace(b"37", b"38"),
           "M": GLYPH.replace(b"glyph", b"other"),
           "L": GLYPH.removeprefix(b".role program\n"),
           "F": padded(0), "O": padded(1)}
