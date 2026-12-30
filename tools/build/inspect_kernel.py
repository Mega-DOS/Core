"""tools/build/inspect_kernel.py | Offline inspection of the #49 AMD64 subset.

Decode the file alone. Do not import a writer, launch a guest or consult
a claimed layout. See docs/tools/build.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from hashlib import sha256
from struct import unpack_from


def inspect(data):
    def require(valid, reason):
        if not valid:
            raise ValueError(reason)

    require(512 <= len(data) <= 2097152, "kernel file length")
    require(unpack_from("<2s13H", data) ==
            (b"MZ", 160, 1, 0, 4, 16, 65535, 6, 256, 0, 0, 0, 64, 0)
            and data[28:64] == bytes(32) + b"\xc0\0\0\0", "DOS header")
    dos = (b"\x0e\x1f\xba\x0e\0\xb4\x09\xcd\x21\xb8\x01\x4c\xcd\x21"
           b"This program requires Mega-DOS.\r\nYour DOS is insufficiently Mega.\r\n$")
    require(data[64:160] == dos.ljust(96, b"\0"), "DOS stub or extra declaration")
    record = data[160:192]
    require(unpack_from("<8sHHHHBBBBIII", record) ==
            (b"Mega-DOS", 1, 32, 0, 0x8664, 1, 1, 8, 0, 0, 0, 0), "kernel ABI")
    pe, machine, count, stamp, symbols, number, optional, flags = unpack_from("<4sHHIIIHH", data, 192)
    require((pe, machine, stamp, symbols, number, optional, flags) ==
            (b"PE\0\0", 0x8664, 0, 0, 0, 240, 35), "AMD64 COFF")
    require(1 <= count <= 4 and len(data) >= 456 + 40 * count, "section count")
    opt = data[216:456]
    magic, code, init, zero, entry, code_base, base, page, align = unpack_from("<6IQII", opt)
    require((magic, code_base, base, page) == (0x20b, 4096, 4194304, 4096)
            and align in (512, 4096), "optional header or alignment")
    image, headers, checksum, subsystem, dll, stack, commit = unpack_from("<IIIHHQQ", opt, 56)
    require(subsystem == 0x444d and not (any(opt[40:56]) or checksum or dll or any(opt[88:])),
            "subsystem, reserved field or load fixup")
    require(stack == commit and 0 < stack < 128 * 2**20 and stack % page == 0, "bootstrap stack")
    require(0 < image <= 4194304 and entry >= page, "image window or entry")
    table_end = 456 + 40 * count
    require(headers == (table_end + align - 1) & -align and headers <= len(data)
            and not any(data[table_end:headers]), "header size or padding")

    # Walk the ranges from their declared ends, independently of the writer.
    kinds = {b".text": (0x60000020, 5), b".rdata": (0x40000040, 1),
             b".data": (0xc0000040, 3), b".bss": (0xc0000080, 3)}
    previous, file_end, memory_end = -1, headers, page
    sections = []
    for at in range(456, table_end, 40):
        name, size, rva, raw, offset, reserved, bits = unpack_from("<8sIIII12sI", data, at)
        name = name.rstrip(b"\0")
        require(name in kinds and (at != 456 or name == b".text"), "section name")
        index = list(kinds).index(name)
        require(previous < index and not any(reserved) and bits == kinds[name][0],
                "section order, relocation or permissions")
        previous = index
        extent = (size + page - 1) & -page
        require(size and rva == memory_end and rva + extent <= image, "virtual extent")
        memory_end += extent
        if name == b".bss":
            require(not (raw or offset), "file-backed BSS")
            zero -= size
        else:
            require(offset == file_end and 0 < raw <= len(data) - offset and raw % align == 0,
                    "raw extent")
            file_end += raw
            require(raw <= (size + align - 1) & -align, "excess raw data")
            if name != b".data":
                require(size <= raw, "missing initialized bytes")
            if name == b".text":
                require(entry < rva + size, "entry outside code")
                code -= raw
            else:
                init -= raw
        sections.append(dict(name=name.decode(), offset=offset, raw=raw, rva=rva,
                             initialized=min(size, raw), size=size, extent=extent,
                             rights=kinds[name][1]))
    require(file_end == len(data) and memory_end == image and code == init == zero == 0,
            "inconsistent totals")
    mapped = bytearray(image - page)
    for row in sections:
        start, n = row["offset"], row["initialized"]
        dest = row["rva"] - page
        mapped[dest:dest+n] = data[start:start+n]
    return dict(length=len(data), sha256=sha256(data).hexdigest(), record=record.hex(),
                subsystem=subsystem, base=base, section_alignment=page, file_alignment=align,
                headers=headers, image=image, entry=base+entry, stack=stack, sections=sections,
                mapped_sha256=sha256(mapped).hexdigest()), bytes(mapped)
