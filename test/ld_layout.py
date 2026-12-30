"""test/ld_layout.py | Run LD's unchanged layout function on one staged section.

The source fixture lives in the pinned Buildchain checkout so both compiler
projects consume the same input. See docs/test/layout.md and link-object.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from hashlib import sha256
import importlib.util

from test.assembly_frames import check_frames
from test.compiler import COPY_AS, COPY_CC, COPY_LD
from test.ld_sections import TABLE
from test.q35.execution.assembler_output import HEADER, SECTION

BUILDCHAIN = "4263ffdbb04a4de418ca9252f101407e6c5a87ca"
ADAPTER = "02c0abb9c050a91ef59a63740355e0c0f495db2762c90cdc5eb98607fce5291c"
FIXTURE_SHA256 = "e914b15560e511e32f8f6d120904b2ffc68c80fc965a9c56e35d5dbb2f5d1529"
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
    """Check layout-specific evidence before measuring the call graph."""
    graph = {b"align": [], b"write_le": [], b"copy": [],
             b"layout": [b"align"]*3 + [b"copy"]*6 + [b"write_le"]*20,
             b"program_main": [b"layout"]}
    labels = (b"obj:", b"image:", b"output:", b"sections:", b"by_index:", b"dos:", b"message:")
    lines = [line.strip() for line in assembly.splitlines()]
    if not any(line.startswith(b"movb %") for line in lines) or b"shrq %cl, %rax" not in lines:
        raise ValueError("Missing byte store or variable right shift")
    return check_frames(assembly, graph, labels)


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
