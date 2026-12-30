"""tools/build/kernel_image.py | Emit the experimental AMD64 #49 byte fixture.

No input objects or launch path. Only the checked, non-booting example may
be saved by kernel_fixture.py. See docs/tools/build.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from hashlib import sha256
from struct import pack, pack_into

from tools.build.program import dos_header


# Schema 1, length 32, ABI 0, AMD64, LP64, SysV without red zone,
# kernel role only, no flags, additional CPU, runtime or loader requirements.
RECORD = pack("<8s4H4B3I", b"Mega-DOS", 1, 32, 0, 0x8664, 1, 1, 8, 0, 0, 0, 0)
BASE = 0x400000
STACK = 16384


def image(text, constants=b"", data=b"", *, zero=0, folded=False, alignment=512):
    """Describe what the writer emitted without decoding its own output."""
    if alignment not in (512, 4096) or not text or zero < 0 or (folded and not data):
        raise ValueError("invalid kernel fixture inputs")

    def rounded(n, size=alignment):
        return (n + size - 1) // size * size

    parts = [(".text", text, 0, 0x60000020, 5),
             (".rdata", constants, 0, 0x40000040, 1),
             (".data", data, zero if folded else 0, 0xc0000040, 3),
             (".bss", b"", 0 if folded else zero, 0xc0000080, 3)]
    parts = [p for p in parts if p[1] or p[2]]
    headers = rounded(456 + 40 * len(parts))
    file = bytearray(headers)
    file[:160] = dos_header()[:160]
    file[160:192] = RECORD
    pack_into("<4sHHIIIHH", file, 192, b"PE\0\0", 0x8664, len(parts), 0, 0, 0, 240, 35)
    rows, pages = [], bytearray()
    for index, (name, payload, tail, flags, rights) in enumerate(parts):
        raw = rounded(len(payload))
        length = len(payload) + tail
        extent = rounded(length, 4096)
        rva = 4096 + len(pages)
        if len(file) + raw > 2**21 or rva + extent > 2**22:
            raise ValueError("kernel file or image exceeds Q35 limits")
        offset = len(file) if raw else 0
        pack_into("<8sIIII12xI", file, 456 + index * 40, name.encode(), length, rva,
                  raw, offset, flags)
        file.extend(payload.ljust(raw, b"\0"))
        pages.extend(payload.ljust(extent, b"\0"))
        rows.append(dict(name=name, offset=offset, raw=raw, rva=rva,
                         initialized=min(raw, length), size=length, extent=extent, rights=rights))

    size = len(pages) + 4096
    pack_into("<H2x5IQII", file, 216, 0x20b, rows[0]["raw"],
              sum(row["raw"] for row in rows[1:]), 0 if folded else zero,
              4096, 4096, BASE, 4096, alignment)
    pack_into("<II4xH2xQQ", file, 272, size, headers, 0x444d, STACK, STACK)
    report = dict(length=len(file), sha256=sha256(file).hexdigest(), record=RECORD.hex(),
                  subsystem=0x444d, base=BASE, section_alignment=4096, file_alignment=alignment,
                  headers=headers, image=size, entry=BASE + 4096, stack=STACK, sections=rows,
                  mapped_sha256=sha256(pages).hexdigest())
    return bytes(file), report, bytes(pages)


def example(*, alignment=512, folded=False):
    # CALL pushes the return address. Both paths end at UD2. There is no
    # first C function, hardware entry, or claim of a complete stack proof.
    text = bytes.fromhex("e8 02 00 00 00 0f 0b 0f 0b")
    inert = RECORD[:18] + b"\x04" + RECORD[19:]
    return image(text, inert, b"\x11\x22\x33", zero=2**21, alignment=alignment, folded=folded)
