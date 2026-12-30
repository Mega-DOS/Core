"""test/link_object.py | Run LD's pure linking core on one staged object.

The independently packed object and byte-identical linker extract live in the
pinned Buildchain checkout. See docs/test/link-object.md. Mega-DOS
contributors and OpenAI Codex. MIT, see LICENSE.
"""

from hashlib import sha256
import importlib.util
from struct import pack

from test.assembly_frames import check_frames
from test.compiler import COPY_AS, COPY_CC, COPY_LD
from test.ld_sections import TABLE
from test.q35.execution.assembler_output import HEADER, SECTION
from test.self_host import APPLE
from tools.build.program import _image

BUILDCHAIN = "fff82fac3d6d199bb93756ccf0cbd23e651e533d"
ADAPTER = "d7b38f8453fc47acaa491477b284e2674c9586ca8f3928b1014c68c38717dc48"
FIXTURE_SHA256 = "5a590ebbd598650306fda9ecf8699db21a4f5a1dbac1b0df004c545d041b7341"
SOURCE_SHA256 = "fd87cd1b145265668a0c5937d8cd1ba18d781391608d060f108bc986caecd665"
OBJECT_SHA256 = "f1576f0b9c7fbc6edb2baa5740638839a49ec070b247c91e77e3958f84108f50"
CASE = "link-object"
COMPLETE = "link-object-full"
COMPLETE_SOURCE_SHA256 = "4bbbaab4cf092b0a9dbdd87bf4a09087446fb2f5b1a8a8408f934ec28dd4fd68"
VECTORS = {CASE: 0, COMPLETE: 0}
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

# One alternate host build of the same revision, sizes, inputs and writer.
# Select the adapter and all three binaries together. Never mix profiles.
APPLE_ADAPTER = "7b5445ead98d4cc87ba2c2044904c3b38034e6e803d06a7be7644558e46e1a22"
APPLE_TOOLS = {
    name: dict(TOOLS[name], **APPLE, sha256=digest)
    for name, digest in {
        "CC": "57c7a448db4822f9db51a246899d57e780eda29d2750b6b50e3ad3a9487dc382",
        "AS": "194663845ba52201c0f9841efef36a5b7f8d2351d729fa7529fc88c57fc18d5a",
        "LD": "62939cb7039081f213eff901d4b29072dc72766c1b90e16790181ac274e93f13",
    }.items()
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


def expected_image():
    """Construct the inner answer using Core's independent ABI 0 writer."""
    # The stub's CALL crosses seven trap/padding bytes and six object bytes
    # to program_main. The object's own CALL skips one byte to the same RET.
    code = bytes.fromhex("e8 0d000000 cd80 0f0b cccccc e8 01000000 c3 c3 90")
    # The address is the fixed base + .text RVA + 12-byte stub + symbol offset 6.
    pointer = pack("<Q", 0x40001012)
    return _image([(b".text", code, len(code), 0x60000020),
                   (b".rdata", pointer, 8, 0x40000040),
                   (b".data", pointer, 8, 0xc0000040),
                   (b".bss", b"", 16, 0xc0000080)], 4096, 16384)


def complete_source(source):
    """Keep the historical LD extract, input and state checks verbatim."""
    # The pinned caller sampled 13 bytes. Only this second caller checks
    # every byte of the inner image, while it is still live in guest memory.
    before, entry, caller = source.partition(b"long program_main(void)")
    setup = caller[:caller.index(b"    if (output !=")]
    state = caller[caller.index(b"    if (sections[CODE]"):]
    values = b",".join(str(value).encode() for value in expected_image())
    return (before + b"static const uint8_t expected[] = {" + values + b"};\n"
            + entry + setup
            + b"    if (output != sizeof expected) return 2;\n"
              b"    for (unsigned j = 0; j < sizeof expected; ++j) if (image[j] != expected[j]) return 3;\n"
            + state)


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
    source = complete_source(module.SOURCE)
    if sha256(source).hexdigest() != COMPLETE_SOURCE_SHA256:
        raise ValueError("Unexpected full-image caller")
    yield COMPLETE, source, VECTORS[COMPLETE]


def check_calls(assembly):
    """Check every static call site and calculate the deepest stack path."""
    labels = (b"obj:", b"image:", b"length:", b"output:", b"sections:",
              b"by_index:", b"symbols:", b"culprit:", b"where:", b"site:",
              b"range:", b"value:", b"input:")
    return check_frames(assembly, CALLS, labels)


def check_expected(rdata):
    if expected_image() not in rdata:
        raise ValueError("Missing or changed inner image reference")


def check_object(case, obj):
    """Require the independent input, initialized records and large workspace."""
    if case not in VECTORS:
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
    if case == COMPLETE:
        check_expected(rdata)
    # Recover the canonical input from the pinned fixture identity without
    # importing the Buildchain checkout during object inspection.
    if len(rdata) < 325 or not any(
            sha256(rdata[i:i + 325]).hexdigest() == OBJECT_SHA256
            for i in range(len(rdata) - 324)):
        raise ValueError("Missing canonical link input")
