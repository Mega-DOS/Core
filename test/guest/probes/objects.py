"""test/guest/probes/objects.py | Separate assembly inputs for guest AS.

Only sources and pinned tools enter the guest. See monitor/docs/operator.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

CALLER = b""".role program
.text
.globl program_main
.extern helper
program_main:
 pushq %rbp
 movq %rsp, %rbp
 call helper
 leave
 retq
.rdata
 .quad helper+8
"""
HELPER = b""".role program
.text
.globl helper
helper:
 movq $42, %rax
 retq
"""
THIRD = b".role program\n.text\nretq\n"
EDIT = HELPER.replace(b"42", b"43")
LEGACY = b".text\n.globl program_main\nprogram_main:\n movq $42, %rax\n retq\n"
# 202 bytes of headers, code and metadata plus the data bytes. With
# CALLER (264 bytes) and 16 framing bytes, the pair exceeds 128 KiB by one.
LARGE = HELPER + b".data\n.zero 130591\n"
