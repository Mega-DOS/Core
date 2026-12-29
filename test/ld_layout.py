"""Run LD's unchanged layout function on one staged section.

The source fixture lives in the pinned Buildchain checkout so both compiler
projects consume exactly the case covered by Buildchain's host tests.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from hashlib import sha256
import importlib.util
import re

from test.compiler import COPY_AS, COPY_CC, COPY_LD
from test.ld_sections import TABLE
from test.q35.execution.assembler_output import HEADER, SECTION

BUILDCHAIN = "d27773bf0f55680b6ace0f39d62a4652080d7d0c"
ADAPTER = "02c0abb9c050a91ef59a63740355e0c0f495db2762c90cdc5eb98607fce5291c"
FIXTURE_SHA256 = "05ed25921f1804be782628d536c7d33c6ce04fafa54c3d6e12876a741b639dc1"
SOURCE_SHA256 = "bd2329785a566b82849424abf6ddef9559e02deeb47520f815016ed7339cb00e"
CASE = "layout"
VECTORS = {CASE: 0}
TOOLS = {
    "CC": dict(COPY_CC, buildchain=BUILDCHAIN, bytes=38912,
               source_sha256="e629c8d61daa471391ef55457dea45348f45fe521acf9c1ff2c7dac0b9668e3c",
               sha256="36fe797c479ba678d60887cfcc09bb454f00ca3efca32fa062116364699526f7"),
    "AS": dict(COPY_AS, buildchain=BUILDCHAIN, bytes=15360,
               source_sha256="642be04154db07c0c6d00809394429663db006b7254ff0452ff97ce822f0afa5",
               sha256="8c7899ae5d1150587aec13f2dbd3bd6d41a429788f4b857b86263c65a4f4660a"),
    "LD": dict(COPY_LD, buildchain=BUILDCHAIN, bytes=8704,
               source_sha256="63d0e11a4697a261386fcfed8ff3cd6473d7ea75d6b523d83b92ba5a3dc4bffe",
               sha256="fdfca1eb5a66aa7852abcd3915f1cc95ee7f133dead89cc6e48bffa0e56f941f"),
}


def examples(build, ld):
    """Load the one shared fixture only after the checkout pin is verified."""
    path = build / "experiments/ld-trial/layout_case.py"
    if sha256(path.read_bytes()).hexdigest() != FIXTURE_SHA256:
        raise ValueError("Unexpected layout fixture")
    spec = importlib.util.spec_from_file_location("megados_layout_case", path)
    if not spec or not spec.loader:
        raise ValueError("Cannot load layout fixture")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if module.LD != ld or sha256(module.SOURCE).hexdigest() != SOURCE_SHA256:
        raise ValueError("Unexpected layout source")
    yield CASE, module.SOURCE, VECTORS[CASE]


def check_calls(assembly):
    """Check the call graph and calculate the deepest emitted stack path."""
    lines = [line.strip() for line in assembly.splitlines()]
    graph = {b"align": [], b"write_le": [], b"copy": [],
             b"layout": [b"align"]*3 + [b"copy"]*6 + [b"write_le"]*20,
             b"program_main": [b"layout"]}
    if [line for line in lines if line.startswith(b".globl ")] != [b".globl program_main"]:
        raise ValueError("Only program_main may be exported")
    for label in (b"obj:", b"image:", b"output:", b"sections:", b"by_index:",
                  b"dos:", b"message:"):
        if lines.count(label) != 1:
            raise ValueError(f"Missing or duplicate object {label!r}")
    if not any(line.startswith(b"movb %") for line in lines) or b"shrq %cl, %rax" not in lines:
        raise ValueError("Missing byte store or variable right shift")
    names = list(graph)
    peaks = {}
    for i, name in enumerate(names):
        if lines.count(name + b":") != 1:
            raise ValueError(f"Missing or duplicate function {name!r}")
        first = lines.index(name + b":")
        last = lines.index(names[i+1] + b":") if i+1 < len(names) else len(lines)
        body = lines[first+1:last]
        if body and body[-1] == b".globl program_main":
            body = body[:-1]
        frame = re.fullmatch(rb"subq \$(\d+), %rsp", body[2]) if len(body) >= 5 else None
        if (body[:2] != [b"pushq %rbp", b"movq %rsp, %rbp"] or not frame or
                int(frame[1]) % 16 or body[-2:] != [b"leave", b"retq"] or
                any((a == b"leave") != (b == b"retq") for a, b in zip(body, body[1:]))):
            raise ValueError(f"Incomplete frame for {name!r}")
        size = int(frame[1])
        if any(int(offset) > size for line in body
               for offset in re.findall(rb"-(\d+)\(%rbp\)", line)):
            raise ValueError(f"Slot beyond frame in {name!r}")
        calls = sorted(line[5:] for line in body if line.startswith(b"call "))
        if calls != sorted(graph[name]):
            raise ValueError(f"Unexpected calls from {name!r}: {calls!r}")
        peaks[name] = 16 + size + max((peaks[target] for target in calls), default=0)
    if peaks[b"program_main"] > 16384:
        raise ValueError("Layout extract exceeds LD's default stack")
    return peaks[b"program_main"]


def check_object(case, obj):
    if case != CASE:
        raise ValueError("Unknown layout case")
    _, count, _, _, _, _, _ = HEADER.unpack_from(obj)
    rows = [SECTION.unpack_from(obj, HEADER.size + i*SECTION.size) for i in range(count)]
    sections = {row[0].rstrip(b"\0"): row for row in rows}
    if set(sections) != {b".text", b".rdata", b".data", b".bss", b".mdabi"}:
        raise ValueError("Unexpected layout object sections")
    read_only = sections[b".rdata"]
    initialized = sections[b".data"]
    rdata = obj[read_only[4]:read_only[4]+read_only[3]]
    data = obj[initialized[4]:initialized[4]+initialized[3]]
    if (bytes((17, 34, 51, 68)) not in rdata or b"Mega-DOS" not in rdata or
            TABLE not in data or sections[b".bss"][3] < 135228):
        raise ValueError("Missing layout storage")

