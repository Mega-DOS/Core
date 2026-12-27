"""tools/build/x86_native.py  |  Assemble Clang's native LP64 output as COFF.

Only static, self-contained images are supported. No dynamic relocations,
runtime helpers or Windows C lowering. See ../../docs/tools/build.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from pathlib import Path
import re
from struct import unpack_from
import subprocess

MODEL = Path(__file__).with_name("x86_model.h")
ABI = b"MD0-SYSV-LP64-NR"


def native_ir(command, source):
    # Inspect the same preprocessing choices as code generation, before
    # LLVM can inline, fold recursion or delete a foreign call.
    ir = subprocess.check_output([*command, "-include", MODEL, "-Xclang", "-disable-llvm-passes",
                                  "-S", "-emit-llvm", source, "-o", "-"], text=True)
    if 'target triple = "x86_64-unknown-none-elf"' not in ir:
        raise ValueError(f"{source}: expected native x86-64")
    safe = set(re.findall(r"^attributes (#\d+) = \{.*\bnoredzone\b", ir, re.M))
    for line in ir.splitlines():
        if line.startswith("define ") and not safe.intersection(line.split()):
            raise ValueError(f"{source}: native function permits a red zone")
        if re.search(r"\b(define|declare|call|invoke)\b.*\b(\w+cc|cc \d+)\b", line.split("@")[0]):
            raise ValueError(f"{source}: unexpected calling convention: {line}")
    return ir


def coff_source(source):
    """Translate file directives, keeping the exact instruction stream for stack checks."""
    lines = []
    local = set()
    for line in source.splitlines():
        text = line.strip()
        if not text or text.startswith((".type\t", ".size\t", ".hidden\t", '.section\t".note.GNU-stack"')):
            continue
        if text.startswith(".section"):
            if not re.fullmatch(r'\.section\s+\.(rodata[\w.]*|data.rel.ro),"a[wMS]*",@progbits(,\d+)?', text):
                raise ValueError(f"Unsupported native section: {line}")
            line = '\t.section\t.rdata,"dr"'
        elif text.startswith(".local\t"):
            local.add(text.split()[1])
            continue
        elif text.startswith(".comm\t"):
            name, size, alignment = text.split()[1].split(",")
            if name not in local:
                raise ValueError(f"Unsupported common symbol: {line}")
            local.remove(name)
            line = f"\t.lcomm\t{name},{size},{alignment}"
        elif re.fullmatch(r"callq\s+\w+@PLT", text):
            # All calls bind in this image. There is no dynamic linker.
            line = line.replace("@PLT", "")
        elif re.search(r"@(GOT|PLT|TLS)", line.split("#")[0]):
            raise ValueError(f"Unsupported native relocation: {line}")
        lines.append(line)
    if local:
        raise ValueError(f"Unresolved local symbols: {sorted(local)}")
    return "\n".join(lines) + "\n"


def native_assembly(command, source, asm):
    # Keep outgoing stack arguments in the fixed frame covered by .su.
    subprocess.run([*command, "-include", MODEL, "-mllvm", "-no-x86-call-frame-opt",
                    "-S", "-fstack-usage", source, "-o", asm], check=True)
    code = coff_source(asm.read_text())
    asm.write_text(code)
    return code


def assemble(clang, code, obj):
    # A link-remove section identifies internal ABI 0 inputs, including
    # individual archive members. The final images have their own marker.
    code += '\n.section .mdabi,"yn"\n.ascii "' + ABI.decode() + '"\n'
    subprocess.run([clang, "--target=x86_64-pc-windows-msvc", "-x", "assembler",
                    "-c", "-", "-o", obj], input=code, text=True, check=True)


def check_native(data, unit):
    sections, _, table, symbols = unpack_from("<HIII", data, 2)
    start = 20 + 40 * sections
    if start > table or table + 18 * symbols > len(data):
        raise ValueError(f"{unit}: truncated native COFF")
    markers = []
    for header in range(20, start, 40):
        name = data[header:header+8].rstrip(b"\0")
        size, raw, rel, _, count, _, flags = unpack_from("<IIIIHHI", data, header + 16)
        if name == b".mdabi":
            if not flags & 0x800 or count or raw < start or raw + size > table:
                raise ValueError(f"{unit}: invalid native ABI section")
            markers.append(data[raw:raw+size])
        if count and (rel < start or rel + count * 10 > table):
            raise ValueError(f"{unit}: truncated relocation table")
        for offset in range(rel, rel + count * 10, 10):
            at, symbol, kind = unpack_from("<IIH", data, offset)
            # RIP-relative code, or a full pointer in initialized data.
            width = 4 if kind == 4 and name == b".text" else (
                8 if kind == 1 and name in (b".data", b".rdata") else 0)
            if not width or at + width > size or raw < start or raw + size > table or symbol >= symbols:
                raise ValueError(f"{unit}: unsupported {name} relocation {kind} at {at}")
    if markers != [ABI]:
        raise ValueError(f"{unit}: expected native ABI {ABI.decode()}")
