"""test/link_object.py | Run LD's pure linking core on one staged object.

The independently packed object and byte-identical linker extract live in the
pinned Buildchain checkout. See docs/test/link-object.md. Mega-DOS
contributors and OpenAI Codex. MIT, see LICENSE.
"""

from hashlib import sha256
import importlib.util
import re

from test.compiler import COPY_AS, COPY_CC, COPY_LD
from test.ld_sections import TABLE
from test.q35.execution.assembler_output import HEADER, SECTION

BUILDCHAIN = "fff82fac3d6d199bb93756ccf0cbd23e651e533d"
ADAPTER = "d7b38f8453fc47acaa491477b284e2674c9586ca8f3928b1014c68c38717dc48"
FIXTURE_SHA256 = "5a590ebbd598650306fda9ecf8699db21a4f5a1dbac1b0df004c545d041b7341"
SOURCE_SHA256 = "fd87cd1b145265668a0c5937d8cd1ba18d781391608d060f108bc986caecd665"
OBJECT_SHA256 = "f1576f0b9c7fbc6edb2baa5740638839a49ec070b247c91e77e3958f84108f50"
CASE = "link-object"
VECTORS = {CASE: 0}
TOOLS = {
    "CC": dict(COPY_CC, buildchain=BUILDCHAIN, bytes=44544,
               source_sha256="bda202853576c6012ab29d0eec3d650d82fcce309f7ce039043a5a90b87278ff",
               sha256="d7e7b5f5dfbf0d2c2257bccbcdea8e2e428d5e586dba5038111636a0b9dbdd30"),
    "AS": dict(COPY_AS, buildchain=BUILDCHAIN, bytes=15360,
               source_sha256="65d195c365c04892f4a7b317c50996660f46dadecb2a92140232f7b77a5ce1c8",
               sha256="8da56a9e2ddaa1e555e883c48e6541a53fcbc61e0ca7a5e6c8b7a4bf015f4651"),
    "LD": dict(COPY_LD, buildchain=BUILDCHAIN, bytes=8704,
               source_sha256="63d0e11a4697a261386fcfed8ff3cd6473d7ea75d6b523d83b92ba5a3dc4bffe",
               sha256="fdfca1eb5a66aa7852abcd3915f1cc95ee7f133dead89cc6e48bffa0e56f941f"),
}

# Keep callees before callers. Repeated entries are distinct static call sites.
CALLS = {
    b"align": [], b"equal": [], b"u16": [], b"u32": [b"u16"] * 2,
    b"u64": [b"u32"] * 2, b"write_le": [], b"copy": [],
    b"read_sections": [b"equal"] * 2 + [b"u16"] * 2 + [b"u32"] * 5 + [b"u64"],
    b"layout": [b"align"] * 3 + [b"copy"] * 6 + [b"write_le"] * 20,
    b"valid_name": [],
    b"resolve": [b"equal"] * 2 + [b"u16"] * 2 + [b"u32"] * 4
                 + [b"valid_name", b"write_le", b"copy"],
    b"addr64": [],
    b"patch": [b"u16"] + [b"u32"] * 3 + [b"u64", b"addr64"] + [b"write_le"] * 2,
    b"link_object": [b"u16"] * 2 + [b"u32"] * 4
                     + [b"read_sections", b"u64", b"layout", b"resolve", b"patch"],
    b"program_main": [b"link_object"],
}


def examples(build, ld):
    """Load the shared fixture only after the checkout pin is verified."""
    path = build / "experiments/ld-trial/link_object_case.py"
    if sha256(path.read_bytes()).hexdigest() != FIXTURE_SHA256:
        raise ValueError("Unexpected link_object fixture")
    spec = importlib.util.spec_from_file_location("megados_link_object_case", path)
    if not spec or not spec.loader:
        raise ValueError("Cannot load link_object fixture")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if (module.LD != ld or sha256(module.SOURCE).hexdigest() != SOURCE_SHA256 or
            sha256(module.OBJECT).hexdigest() != OBJECT_SHA256):
        raise ValueError("Unexpected link_object source or input")
    yield CASE, module.SOURCE, VECTORS[CASE]


def check_calls(assembly):
    """Check every static call site and calculate the deepest stack path."""
    lines = [line.strip() for line in assembly.splitlines()]
    if [line for line in lines if line.startswith(b".globl ")] != [b".globl program_main"]:
        raise ValueError("Only program_main may be exported")
    for label in (b"obj:", b"image:", b"length:", b"output:", b"sections:",
                  b"by_index:", b"symbols:", b"culprit:", b"where:", b"site:",
                  b"range:", b"value:", b"input:"):
        if lines.count(label) != 1:
            raise ValueError(f"Missing or duplicate object {label!r}")
    names = list(CALLS)
    peaks = {}
    for i, name in enumerate(names):
        if lines.count(name + b":") != 1:
            raise ValueError(f"Missing or duplicate function {name!r}")
        first = lines.index(name + b":")
        last = lines.index(names[i + 1] + b":") if i + 1 < len(names) else len(lines)
        body = lines[first + 1:last]
        if (len(body) < 5 or b"retq" not in body or body[-1] == b"leave" or
                any((a == b"leave") != (b == b"retq") for a, b in zip(body, body[1:]))):
            raise ValueError(f"Incomplete frame for {name!r}")
        frame = re.fullmatch(rb"subq \$(\d+), %rsp", body[2])
        if (body[:2] != [b"pushq %rbp", b"movq %rsp, %rbp"] or not frame or
                int(frame[1]) % 16 or any(
                    line.endswith((b"%rsp", b"%rbp", b"%esp", b"%ebp")) or
                    line.startswith((b"pushq ", b"popq ")) for line in body[3:])):
            raise ValueError(f"Unexpected frame for {name!r}")
        size = int(frame[1])
        if any(int(offset) > size for line in body
               for offset in re.findall(rb"-(\d+)\(%rbp\)", line)):
            raise ValueError(f"Slot beyond frame in {name!r}")
        calls = sorted(line[5:] for line in body if line.startswith(b"call "))
        if calls != sorted(CALLS[name]):
            raise ValueError(f"Unexpected calls from {name!r}: {calls!r}")
        peaks[name] = 16 + size + max((peaks[target] for target in calls), default=0)
    if peaks[b"program_main"] > 16384:
        raise ValueError("link_object extract exceeds LD's default stack")
    return peaks[b"program_main"]


def check_object(case, obj):
    """Require the independent input, initialized records and large workspace."""
    if case != CASE:
        raise ValueError("Unknown link_object case")
    _, count, _, _, _, _, _ = HEADER.unpack_from(obj)
    rows = [SECTION.unpack_from(obj, HEADER.size + i * SECTION.size) for i in range(count)]
    sections = {row[0].rstrip(b"\0"): row for row in rows}
    if set(sections) != {b".text", b".rdata", b".data", b".bss", b".mdabi"}:
        raise ValueError("Unexpected link_object sections")
    read_only, initialized, zero = sections[b".rdata"], sections[b".data"], sections[b".bss"]
    rdata = obj[read_only[4]:read_only[4] + read_only[3]]
    data = obj[initialized[4]:initialized[4] + initialized[3]]
    if data != TABLE or zero[3] < 269000:
        raise ValueError("Missing link_object storage")
    # Recover the canonical input from the pinned fixture identity without
    # importing the Buildchain checkout during object inspection.
    if len(rdata) < 325 or not any(
            sha256(rdata[i:i + 325]).hexdigest() == OBJECT_SHA256
            for i in range(len(rdata) - 324)):
        raise ValueError("Missing canonical link input")
