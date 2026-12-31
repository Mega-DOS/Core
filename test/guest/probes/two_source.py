"""test/guest/probes/two_source.py | Separate inputs for production CC.

Only C source enters the arithmetic build. See docs/test/two-source.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

REQUEST = b"#pragma megados role program\n"
CALLER = b"long helper(long);\nlong program_main(void) { return 1 + helper(40); }\n"
HELPER = b"long helper(long x) { return x + 1; }\n"
SOURCES = {
    "A": REQUEST + CALLER,
    "H": REQUEST + HELPER,
    "D": REQUEST + HELPER.replace(b"+ 1", b"+ 2"),
    "U": REQUEST + HELPER.replace(b"helper", b"unused"),
    "L": HELPER,
    "X": REQUEST.replace(b"program", b"kernel") + HELPER,
}

# Omit the helper by supplying an ordinary definition with a different
# name. Keep a real pair even when the definition is missing.
REFUSALS = (
    ("missing", "UA", "unresolved symbol input 2 OBJECT .text+30 helper"),
    ("missing-reversed", "AU", "unresolved symbol input 1 OBJECT .text+30 helper"),
    ("duplicate", "HAD", "duplicate definition input 3 and input 1 helper"),
    ("duplicate-reversed", "DAH", "duplicate definition input 1 and input 3 helper"),
    ("legacy", "AL", "program ABI input 2"),
    ("legacy-reversed", "LA", "program ABI input 1"),
)
