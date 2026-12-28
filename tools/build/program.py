"""tools/build/program.py | Produce examples in the Stage 0 static PE32+ subset.

The upload profile is experimental ABI 0. The kernel and UEFI image use separate writers.
They are for monitor image validation and operator experiments, not production.
See ../../monitor/docs/program.md for launch constraints.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from pathlib import Path
import argparse
import struct

# These assignments belong to the disposable x64 program experiment (#66).
# Schema 1, size 32, generation 0, AMD64, LP64, SysV, program, no extensions.
PE_OFFSET = 0xc0
SUBSYSTEM = 0x444d
PROGRAM_RECORD = struct.pack("<8s4H4B3I", b"Mega-DOS", 1, 32, 0, 0x8664, 1, 1, 1, 0, 0, 0, 0)


def dos_header():
    # A DOS loader sees a 64-byte header, six paragraphs of code and
    # message, and a private 256-byte stack above them. DS starts at the
    # PSP. Set it to CS to print the $-terminated message, then exit 1.
    stub = bytes.fromhex("0e 1f ba0e00 b409 cd21 b8014c cd21")
    message = b"This program requires Mega-DOS.\r\nYour DOS is insufficiently Mega.\r\n$"
    header = bytearray(PE_OFFSET)
    struct.pack_into("<2s13H", header, 0, b"MZ", 0xa0, 1, 0, 4, 16, 0xffff,
                     6, 256, 0, 0, 0, 0x40, 0)
    struct.pack_into("<I", header, 60, PE_OFFSET)
    header[64:64+len(stub+message)] = stub + message
    header[-32:] = PROGRAM_RECORD
    return header


SPIN = bytes.fromhex("48ffc0ebfb")  # inc rax; loop, leaving RSP untouched
EXIT = bytes.fromhex("b82a000000cd80")  # exit status 42 through the Stage 0 trap


def find_writer(role, load):
    """Find one role and load its handle, or exit 1 before writing."""
    # EAX is the failure status. R8D counts remaining entries and R9
    # points at the current one. Leave RDI intact for a second lookup.
    # Use the grant count in the kernel's read-only MDLP header.
    return bytes.fromhex(
        "b801000000 448b4720 4c8d4f30 "  # MOV EAX,1 / MOV R8D,[RDI+32] / LEA R9,[RDI+48]
        "4585c0 7502 cd80 "              # TEST R8D,R8D / JNZ past exit / INT 80h
        f"418339{role:02x} 7409 "        # CMP dword [R9],role / JE to handle load
        "4983c110 41ffc8 ebea "          # ADD R9,16 / DEC R8D / JMP back to TEST
        + load)


# For each byte, load EAX=1 (write), EDX=byte and call INT 81h. A
# nonzero status branches straight to the program's final INT 80h.
def hello():
    message = b"Hello, Mega-DOS!"
    code = bytearray(find_writer(2, "418b4904"))  # MOV ECX,[R9+4]
    for i, byte in enumerate(message):
        code.extend(bytes.fromhex("b801000000 ba") + struct.pack("<I", byte))
        code.extend(bytes.fromhex("cd81 85c0 0f85") + struct.pack("<i", 20 * (len(message)-1-i)))
    return bytes(code) + bytes.fromhex("cd80")


def mix():
    """Interleave binary output and a short diagnostic using both writers."""
    # Preserve the two handles before the first call reuses RCX and RDX.
    code = bytearray(find_writer(2, "418b7104"))  # MOV ESI,[R9+4]
    code.extend(find_writer(3, "418b7904"))       # MOV EDI,[R9+4]
    code.extend(bytes.fromhex("31db"))            # XOR EBX,EBX
    output = bytes.fromhex("8bce")       # MOV ECX,ESI
    diagnostics = bytes.fromhex("8bcf")  # MOV ECX,EDI
    for handle, byte in ((output, 0), (diagnostics, ord("R")),
                         (output, 0x80), (diagnostics, ord("u")),
                         (output, 0xff), (diagnostics, ord("n")),
                         (diagnostics, 13), (diagnostics, 10)):
        # Select the handle, MOV EAX,1 (write), MOV EDX,byte, INT 81h.
        # OR EBX,EAX remembers any failure while the other stream can
        # still make progress. Return the combined status via INT 80h.
        code.extend(handle + bytes.fromhex("b801000000 ba") + struct.pack("<I", byte))
        code.extend(bytes.fromhex("cd81 09c3"))
    return bytes(code) + bytes.fromhex("89d8 cd80")


def _image(sections, entry, stack):
    """Lay out fixed x64 fixtures in section order, with no import or fixup tables."""
    opt = PE_OFFSET + 24
    table = opt + 240
    headers = (table + 40 * len(sections) + 511) & ~511
    pe = bytearray(headers)
    pe[:PE_OFFSET] = dos_header()
    struct.pack_into("<4sHHIIIHH", pe, PE_OFFSET, b"PE\0\0", 0x8664, len(sections),
                     0, 0, 0, 240, 0x22)
    rva = 4096
    sizes = [0, 0, 0]
    for i, (name, content, extent, flags) in enumerate(sections):
        raw = (len(content) + 511) & ~511
        struct.pack_into("<8sIIII12xI", pe, table + 40 * i, name, extent, rva,
                         raw, len(pe) if raw else 0, flags)
        if name == b".text":
            sizes[0] += raw
        elif name == b".bss":
            sizes[2] += extent
        else:
            sizes[1] += raw
        pe.extend(content)
        pe.extend(bytes(raw - len(content)))
        rva += (extent + 4095) & ~4095
    struct.pack_into("<H2x5IQII", pe, opt, 0x20b, *sizes, entry, 4096, 0x40000000, 4096, 512)
    struct.pack_into("<II", pe, opt + 56, rva, headers)
    struct.pack_into("<H", pe, opt + 68, SUBSYSTEM)
    struct.pack_into("<QQ", pe, opt + 72, stack, stack)
    return bytes(pe)


def executable(code):
    """Wrap the small examples that the current one-page mapper can run."""
    if not code or len(code) > 4096:
        raise ValueError("code must contain 1..4096 bytes")
    return _image([(b".text", code, len(code), 0x60000020)], 4096, 4096)


def sample_image():
    """Enter on the second code page. The 16 MiB arena costs no file bytes."""
    text = b"\x90" * 4096 + EXIT
    return _image([(b".text", text, len(text), 0x60000020),
                   (b".rdata", b"hello", 5, 0x40000040),
                   (b".data", b"abc", 3, 0xc0000040),
                   (b".bss", b"", 16 * 1024 * 1024, 0xc0000080)],
                  8192, 256 * 1024)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", nargs="?", type=Path, default=Path("."))
    args = parser.parse_args()
    args.directory.mkdir(parents=True, exist_ok=True)
    sample = args.directory / "LAYOUT.EXE"
    sample.write_bytes(sample_image())
    print(f"Wrote {sample} (validation only)")
    for name, payload in (("SPIN.EXE", SPIN), ("EXIT.EXE", EXIT), ("HELLO.EXE", hello()),
                          ("MIX.EXE", mix())):
        path = args.directory / name
        path.write_bytes(executable(payload))
        print(f"Wrote {path} ({len(payload)} code bytes, 1024 image bytes)")


if __name__ == "__main__":
    main()
