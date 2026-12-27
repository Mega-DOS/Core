"""test/guest/x86_64/stack.py  |  Tiny uploaded stack lifetime probes.

The host wraps these x64 instruction sequences as one-page executables.
There is no C entry stub to write a return address before observation.
See docs/test/regression.md and monitor/docs/program.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from tools.build.program import EXIT, SPIN

# RDTSC / MOV R8D,EAX; loop RDTSC / SUB EAX,R8D until 2 billion
# guest ticks have elapsed. This gives QMP a bounded read-only window
# before the first store, including when timer interrupts preempt it.
WAIT = bytes.fromhex("0f31 4189c0 0f31 4429c0 3d00943577 72f4")
MARKER = b"StackTag"
# LEA RDI,[RSP-4096]; MOVABS RAX,marker; MOV ECX,512; CLD; REP STOSQ
STAMP = bytes.fromhex("488dbc2400f0ffff 48b8") + MARKER + bytes.fromhex("b900020000 fc f348ab")
# Store one byte immediately below the stack page. The guard must fault.
GUARD = bytes.fromhex("c68424") + (-4097).to_bytes(4, "little", signed=True) + b"\x00"
PREFIX = WAIT + STAMP
SPINNER = PREFIX + SPIN
NORMAL = PREFIX + EXIT
GUARDED = PREFIX + GUARD + EXIT
# Zero ESP before spinning to exercise the saved-context refusal.
UNSAFE = PREFIX + bytes.fromhex("31e4 ebfe")
