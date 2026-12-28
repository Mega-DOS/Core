"""test/q35/execution/compiler_output.py  |  Independently check guest assembly.

Choose sources after the compiler arrives. Only the exported assembly goes
to the host assembler. Q35 runs the linked result. See docs/test/compiler.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

import re
from struct import unpack_from
from typing import NamedTuple

from tools.build.build import link, user_start
from tools.build.build_programs import ENTRY
from tools.build.linkage import PROOF_SOURCE
from tools.build.ports import CPUS, Port, check_object, check_program
from tools.build.program import _image
from tools.build.x86_native import assemble


class Example(NamedTuple):
    source: bytes
    result: int
    image: str


def examples(a, b, n, k):
    """Two different loop bodies with independent host sums."""
    def loop(name, expression, initial, limit):
        return f"""long {name}(long x) {{
    return {expression};
}}
long program_main(void) {{
    long i = 0;
    long total = {initial};
    while (i < {limit}) {{
        total = total + {name}(i);
        i = i + 1;
    }}
    return total;
}}
""".encode("ascii")

    linear = loop("scale", f"x * {a} + {b}", k, n)
    square = loop("shift", f"(x + {b}) * (x + {a}) - {k}", 9, n + 3)
    return (Example(linear, k + a * n * (n - 1) // 2 + b * n, "proof-scale"),
            Example(square, 9 + sum((x + b) * (x + a) - k for x in range(n + 3)), "proof-shift"))


def increments(count):
    return Example(b"long program_main(void) {\nlong x = 0;\n" +
                   b"x = x + 1;\n" * count + b"return x;\n}\n", count, "proof-increments")


# The reference compiler emits only text, global names, labels and these
# instructions. Exclude arbitrary assembler directives and file references.
LINE = re.compile(
    r"\.text|\.globl (?:scale|shift|program_main)|(?:scale|shift|program_main|\.L[01]):"
    r"| (?:call (?:scale|shift)|j(?:mp|e) \.L[01]|leave|retq)"
    r"| (?:pushq|movq|subq|addq|imulq|cmpq|setl|movzbq|testq) [a-z0-9%$(), -]+"
)


def assembly_text(data):
    text = data.decode("ascii")
    if (not text.startswith(".text\n") or not text.endswith(" retq\n")
            or any(not LINE.fullmatch(line) for line in text[:-1].split("\n"))):
        raise ValueError("Unexpected cc65 assembly")
    return text


def proof_reply(result):
    # The exit trap preserves all of RAX. The monitor prints that word
    # unsigned, even when program_main returned a negative signed long.
    return f"Running\r\nUser CS 33  exit {result % (1 << 64)}"


def proof_image(folder, data, target):
    """The compiler-only check uses the host assembler on exported text."""
    text = assembly_text(data)
    assemble(CPUS["x86_64"].compiler()[0], text, folder / "output.obj")
    return link_proof(folder, target)


def link_proof(folder, target):
    """Link the existing output.obj. Only the entry stub is assembled here."""
    port = Port(CPUS["x86_64"], "q35")
    start, obj, linked = (folder / name for name in ("start.obj", "output.obj", "proof.linked"))
    user_start(port, ENTRY, start, "start", "program_main")
    check_object(PROOF_SOURCE, port.cpu, obj)
    link(port, target, [ENTRY, PROOF_SOURCE], [start, obj],
         ["/entry:start", "/nodefaultlib", "/fixed", "/base:0x40000000",
          "/subsystem:native", "/timestamp:0", "/out:" + str(linked)])
    raw = linked.read_bytes()
    pe, = unpack_from("<I", raw, 60)
    opt = pe + 24
    section = opt + 240
    size, rva, length, offset = unpack_from("<IIII", raw, section + 8)
    if (raw[pe:pe+6] != b"PE\0\0\x64\x86" or unpack_from("<H", raw, pe + 6)[0] != 1
            or unpack_from("<H", raw, opt)[0] != 0x20b
            or unpack_from("<IIQII", raw, opt + 16) != (4096, 4096, 0x40000000, 4096, 512)
            or any(raw[opt+112:section]) or raw[section:section+8] != b".text\0\0\0"
            or unpack_from("<I", raw, section + 36)[0] != 0x60000020 or rva != 4096
            or not 0 < size <= length or offset + length != len(raw)):
        raise ValueError("Expected a single fixed RX section without dependencies")
    # The long output exceeds one code page. The entry stub calls program_main,
    # which ignores the two launch registers and returns the computed sum in RAX.
    image = _image([(b".text", raw[offset:offset+size], size, 0x60000020)], 4096, 16384)
    check_program(image, port.cpu, "proof.exe")
    (folder / "proof.exe").write_bytes(image)
    return image
