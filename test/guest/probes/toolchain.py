"""test/guest/probes/toolchain.py | Original bytes uploaded to the Q35 monitor.

The historical qualification pins include every newline. Keep the assembly
and the seven guarded C results stable. See docs/test/toolchain.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

RETURN_29 = b".text\n.globl program_main\nprogram_main:\n movq $29, %rax\n retq\n"

PROMOTIONS = b"""typedef unsigned char uint8_t;
typedef unsigned long uint64_t;
long program_main(void) {
    uint8_t zero = 0;
    uint8_t one = 1;
    uint8_t two = 2;
    uint8_t max = 255;
    uint64_t flags = (uint64_t)1 << 63;
    if (one - two != -1) return 1;
    if (max + one != 256) return 2;
    if (max + 1 != 256) return 3;
    if (max << 1 != 510) return 4;
    if (~zero != -1) return 5;
    if (!(flags && 1)) return 6;
    if (!(flags || 0)) return 7;
    return 29;
}
"""

# The LP64 monitor returns the full register, including negative longs.
# Deliberately use a variable divisor and a variable fallback arm.
SCALARS = {
    "remainder": (b"return -3 % 2;", -1),
    "variable": (b"unsigned a=7; unsigned b=4; return a % b;", 3),
    "precedence": (b"return 6 + 5 % 4;", 7),
    "conditional": (b"unsigned a=0; return 1 ? -1 : a;", 4294967295),
    "compare": (b"return 4294967295u > 1;", 1),
    "widen": (b"return 4294967295u;", 4294967295),
    "control": (b"unsigned a=7; return a % 4;", 3),
}
PROGRAMS = {name: (b"long program_main(void) { " + body + b" }\n", result)
            for name, (body, result) in SCALARS.items()}
PROGRAMS["nested"] = (
    b"static long f(long x) { return x; }\n"
    b"long program_main(void) { return 1 + f(2); }\n", 3)
PROGRAMS["arguments"] = (
    b"static long f(long x) { return x; }\n"
    b"static long mix(long a,long b,long c) { return 100*a+10*b+c; }\n"
    b"long program_main(void) { return 1 + mix(2,f(3),4+f(5)); }\n", 240)
PROGRAMS["promotions"] = (PROMOTIONS, 29)

# These are assembled and inspected, never run. The pointer has no backing.
OPERANDS = {"al": (b"sete %al", b"\x0f\x94\xc0"), "cl": (b"sete %cl", None),
            "sil": (b"sete %sil", None), "rbx": (b"movzbq (%rbx), %rax", b"\x48\x0f\xb6\x03")}
ASSEMBLY = {name: (b".text\n.globl program_main\nprogram_main:\n " + op + b"\n retq\n", code)
            for name, (op, code) in OPERANDS.items()}
