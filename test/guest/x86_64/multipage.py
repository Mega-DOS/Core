"""test/guest/x86_64/multipage.py  |  Build a controlled Q35 mapping fixture.

These integer-only programs enter on page two. No C wrapper or implicit
stack store precedes the host's observations. See hal/docs/user.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from struct import pack

from tools.build.program import EXIT, SPIN, _image

# Save the entry RSP in R12 and move just into the next stack page.
# Load all four user selectors once. INT 81h, timer entry and CONT must
# restore them even though IRETQ consumes only the CS and SS selectors.
SETUP = bytes.fromhex("4989e4 4881ec10100000 b92b000000 8ed9 8ec1 8ee1 8ee9")
TAG = b"PagePair"

# MOVABS RBX,tag / MOV [RSP],RBX / MOV [401ffffc],RBX. The last store
# straddles two leaf tables. Its high half is where the driver sees BAR0.
STAMP = bytes.fromhex("48bb") + TAG + bytes.fromhex("48891c24 48891c25 fcff1f40")
# Assemble 'ok' from .rdata and .data in DL and DH. The only grant is
# output. Fetch its handle from [RDI+52] and request two bytes. Any
# unexpected status or count leads to UD2.
WRITE = bytes.fromhex("8a1425 00300040 8a3425 00400040 8b4f34 b802000000 41b802000000 cd81 "
                      "85c0 7506 4183f802 7402 0f0b")
MARKED = STAMP + WRITE + SPIN

# MOV EAX,40004000 / JMP RAX requests instruction fetch from .data.
# XORPS would use SIMD state. TS must trap before execution.
FETCH_DATA = bytes.fromhex("b800400040 ffe0")
SIMD = bytes.fromhex("0f57c0") + EXIT
# MOV ESP,40606ff8 points eight bytes below the usable stack.
# A final INT 81h instead leaves RIP just beyond initialized code.
BAD_STACK = bytes.fromhex("bcf86f6040 ebfe")
PAST_CODE = bytes.fromhex("cd81")


def image(body, *, stack_pages=3):
    text = b"\x90" * 4096 + SETUP + body
    data = bytearray(_image([(b".text", text, len(text), 0x60000020),
                             (b".rdata", b"o", 1, 0x40000040),
                             (b".data", b"k", 1, 0xc0000040),
                             (b".bss", b"", 6 << 20, 0xc0000080)], 0x2000, stack_pages * 4096))
    # Poison the final alignment byte in each initialized section. Only
    # the declared virtual bytes may become visible in a mapped page.
    for end in (5632, 6144, 6656):
        data[end - 1] = 0xdd
    return bytes(data)


def store(address):
    # MOV byte [address],1. Reaching the normal exit would mean the
    # requested store did not raise the expected protection fault.
    return bytes.fromhex("c60425") + pack("<I", address) + b"\x01" + EXIT
