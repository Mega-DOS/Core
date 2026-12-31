"""tools/build/_locate_protocol.py | Host-only Q35 LocateProtocol evidence.

Read two exact DXE initializers. Trace direct synchronous stack use and
report why the service stays unbounded. Never select a live target, execute
the PE or authorize a link. See docs/tools/build.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from hashlib import sha256
import json
import lzma
import re
import shutil
from struct import unpack_from
import subprocess

from tools.build.ports import BUILD, CPUS, ROOT, pe_header
from tools.qemu.engine import UTM


# Match the two default regression inputs. The FV offsets and reviewed PE
# identities apply only to these snapshots. Never search for a similar PE.
FOLDERS = {"q35": BUILD / "firmware", "q35-utm": UTM / "Resources/qemu"}
DXE = {
    "q35": (0xD0194, "0af8fdba008de67b15f9b0e95083a202170b7be9e55ff84a52e11a72c8cc6b0a"),
    "q35-utm": (0xE0184, "033c7647aa81279fa68086236def3bd300f5be0e8c8a165709a3d7420cb23891"),
}


def selected_core(pair, folder):
    pins = json.loads((ROOT / "tools/qemu/ovmf.json").read_bytes())
    if not isinstance(pins, dict) or not isinstance(pins.get(pair), dict):
        raise ValueError(f"missing {pair} firmware pins")
    start, digest = DXE[pair]

    def checked(role, name):
        path = folder / name
        if not path.is_file():
            raise FileNotFoundError(f"missing {pair} {role} at {path}")
        with path.open("rb") as f:
            data = f.read((4 << 20) + 1)
        if len(data) > (4 << 20) or sha256(data).hexdigest() != pins[pair].get(role + "_sha256"):
            raise ValueError(f"{pair} {role} mismatch at {path}")
        return data

    # In these pinned images the file at 0x78 contains one GUID-defined
    # LZMA section. Bound both the dictionary and the expanded section.
    code = checked("code", "edk2-x86_64-code.fd")
    checked("vars", "edk2-i386-vars.fd")
    end = 0x78 + int.from_bytes(code[0x8c:0x8f], "little")
    decoder = lzma.LZMADecompressor(format=lzma.FORMAT_ALONE, memlimit=32 << 20)
    fv = decoder.decompress(code[0xa8:end], max_length=16 << 20)
    size = int.from_bytes(fv[start-4:start-1], "little")
    core = fv[start:start+size-4]
    # The DXE_CORE file's first section is PE32. Its 24-byte file header
    # and four-byte section header precede the reviewed DxeCore.dll bytes.
    if (not decoder.eof or decoder.unused_data or not 4 <= size <= len(fv)-start+4
            or fv[start-10] != 5 or fv[start-1] != 0x10
            or sha256(core).hexdigest() != digest):
        raise ValueError("unverified DXE Core")
    return core


def initial_slots(core):
    """Only the two hash-checked images above, with zero base and RVA = file offset."""
    pe = pe_header(core, CPUS["x86_64"], "DXE")
    # Both images also embed the signature in text. Match the system
    # table header including revision and size, then use the same +96
    # field as efi_main, never the first occurrence of a byte string.
    header = b"IBI SYST" + bytes.fromhex("46000200 78000000")
    if core.count(header) != 1 or unpack_from("<Q", core, pe+48)[0]:
        raise ValueError("unverified DXE system table")
    system = core.index(header)
    table, = unpack_from("<Q", core, system+96)
    if (table > len(core)-376 or core[table:table+8] != b"BOOTSERV"
            or unpack_from("<I", core, table+12)[0] != 376):
        raise ValueError("unverified DXE boot table")
    # The Boot Services initializer supplies LocateProtocol and RestoreTPL.
    # Require all three pointer fields to have a DIR64 fixup.
    slots = system + 96, table + 320, table + 32
    reloc, size = unpack_from("<II", core, pe+176)
    end = reloc + size
    fixups = []
    while reloc < end:
        page, length = unpack_from("<II", core, reloc)
        if not 8 <= length <= end-reloc or length % 2:
            raise ValueError("invalid DXE relocations")
        for i in range(reloc+8, reloc+length, 2):
            item, = unpack_from("<H", core, i)
            if item >> 12 == 10:
                fixups.append(page + (item & 4095))
        reloc += length
    if any(fixups.count(slot) != 1 for slot in slots):
        raise ValueError("missing or ambiguous DXE slot relocation")
    return system, *(unpack_from("<Q", core, slot)[0] for slot in slots)


def disassemble(core):
    # Host LLVM supplies instruction boundaries and AT&T operands. A gap
    # on any path below stops the walk, including a missing branch arm.
    command = ["llvm-objdump"] if shutil.which("llvm-objdump") else ["xcrun", "llvm-objdump"]
    listing = subprocess.check_output([*command, "-d", "--section=.text", "-"], input=core)
    code = {}
    for line in listing.decode().splitlines():
        m = re.fullmatch(r"\s*([0-9a-f]+):\s+((?:[0-9a-f]{2}\s+)+)(\S+)\s*(.*)", line)
        if not m:
            continue
        pc = int(m[1], 16)
        raw = bytes.fromhex(m[2])
        end = pc + len(raw)
        if core[pc:end] != raw or pc in code:
            raise ValueError(f"DXE disassembly mismatch at {pc:#x}")
        code[pc] = end, m[3], m[4].split("<")[0].split("#")[0].strip()
    return code


# Only operations encountered at the two pins. This measures RSP movement,
# excluding exceptions and external work. It cannot discharge C6 by itself.
PLAIN = set("""
    adcl adcq addl addq andb andl andq btl btrq btsq cld cltq cmovaeq cmovaq
    cmovbeq cmovbq cmoveq cmovneq cmpb cmpl cmpq cpuid decl decq divq endbr64
    imulq inb incl incq leal leaq movabsq movb movl movq movsbl movsbq movslq
    movw movzbl movzwl negq notq orb orl orq outb pause rdmsr rep sbbl sbbq
    seta setb setbe sete setne shll shlq shrq std subl subq testb testl testq
    testw xchgq xorl xorq
""".split())
TRANSFERS = set("ja jae jb jbe je jg jge jl jle jmp jmpq jne jns jrcxz js loop callq tdcall".split())


def activation(code, entry):
    """Keep depth from entry RSP, excluding the incoming return address."""
    pending = [(entry, 0, None)]
    seen, calls, peak = {}, {}, 0
    while pending:
        pc, depth, bp = pending.pop()
        if pc in seen:
            if seen[pc] != (depth, bp):
                raise ValueError(f"inconsistent DXE frame at {pc:#x}")
            continue
        seen[pc] = depth, bp
        if pc not in code:
            raise ValueError(f"missing DXE instruction at {pc:#x}")
        after, op, args = code[pc]
        if op == "retq":
            if depth or args:
                raise ValueError(f"unbalanced DXE return at {pc:#x}")
            continue
        if op in TRANSFERS:
            # JMP includes tail transfers. Keep the current activation.
            # CALL alone leaves a return slot under a new one. No pruning
            # by argument, lock, pending-event, assertion or debug state.
            if args.startswith("*") or op == "tdcall":
                calls[pc] = None, depth + (8 if op == "callq" else 0)
            elif op == "callq":
                calls[pc] = int(args, 0), depth + 8
            else:
                pending.append((int(args, 0), depth, bp))
            if op.startswith("jmp"):
                continue
        elif op == "pushq":
            depth += 8
        elif op == "popq" and args != "%rsp":
            if args == "%rbp":
                bp = None
            depth -= 8
        elif op == "movq" and args == "%rsp, %rbp":
            bp = depth
        elif op == "leave" and bp is not None:
            depth, bp = bp - 8, None
        elif op == "leaq" and args.endswith("(%rbp), %rsp") and bp is not None:
            depth = bp - int(args.split("(")[0], 0)
        elif op in ("subq", "addq") and args.startswith("$") and args.endswith(", %rsp"):
            step = int(args[1:].split(",")[0], 0)
            depth += step if op == "subq" else -step
        elif (op not in PLAIN or args.endswith(("%rsp", "%esp", "%sp", "%spl"))
              or (op == "rep" and not re.match(r"(movsb|movsq|outsb|stosb|stosq)\s", args))
              or (op == "xchgq" and args.startswith("%rsp,"))
              or (bp is not None and args.endswith("%rbp"))):
            raise ValueError(f"unreviewed DXE instruction at {pc:#x}: {op} {args}")
        if depth < 0:
            raise ValueError(f"negative DXE frame at {pc:#x}")
        peak = max(peak, depth)
        pending.append((after, depth, bp))
    return peak, calls


def trace(code, entry):
    frames, pending = {}, [entry]
    while pending:
        pc = pending.pop()
        if pc not in frames:
            frames[pc] = activation(code, pc)
            pending.extend(t for t, _ in frames[pc][1].values() if t is not None)
    return frames


def closed_paths(frames):
    """Synchronous instruction costs only. Keep cycles and unknown edges open."""
    done = {}
    while True:
        ready = {n for n, (_, calls) in frames.items() if n not in done
                 and all(t in done for t, _ in calls.values())}
        if not ready:
            return done
        for n in ready:
            peak, calls = frames[n]
            # One callee at a time, plus exactly what remained live at CALL.
            done[n] = max([(peak, (n,))] + [(held + done[t][0], (n,) + done[t][1])
                                            for t, held in calls.values()])


# Reviewed CALL RVAs in the exact DXE images. The inner lock release
# reuses the same instruction as the outer one via a different tail JMP.
# (outer release, RestoreTPL, nested release, event, final enable, protocol)
SITES = {
    "q35": (0x40e5, 0x2ea0, 0xdaf3, 0xdb74, 0xdbb3, 0xb607),
    "q35-utm": (0xbdee, 0xbc76, 0x8177, 0x8183, 0x81c1, 0x1881),
}


def report(pair, folder, local):
    core = selected_core(pair, folder)
    system, table, lookup, restore = initial_slots(core)
    code = disassemble(core)
    frames = trace(code, lookup)
    closed = closed_paths(frames)
    outer, call, inner, event, enable, protocol = SITES[pair]

    def path(sites, expected):
        # The loader already charged the return into its bridge. Walk
        # one possible chain at a time, stopping at the callee's entry.
        pc, used, steps = lookup, local, []
        for site in sites:
            if pc not in frames or site not in frames[pc][1] or code[site][1] != "callq":
                raise ValueError(f"missing DXE CALL at {site:#x}")
            target, held = frames[pc][1][site]
            steps.append(f"{pc:#x}@{site:#x} +{held}")
            pc, used = target, used + held
        if pc != expected:
            raise ValueError("different DXE call path")
        return " -> ".join(steps) + f" -> {hex(pc) if pc is not None else '?'} ({used} live bytes)"

    unresolved = sorted({site for _, calls in frames.values()
                         for site, (t, _) in calls.items() if t is None})
    if lookup in closed or restore in closed:
        raise ValueError("unexpected DXE closure")
    print(pair, "DXE Core", len(core), sha256(core).hexdigest(), "system", hex(system), "boot", hex(table),
          "LocateProtocol", hex(lookup), "RestoreTPL", hex(restore))
    print(pair, "direct entries", len(frames), "closed synchronous subsets", len(closed),
          "unresolved transfers", len(unresolved), *map(hex, unresolved))
    print(pair, "possible RestoreTPL cycle", path((outer, call, inner, call), restore))
    print(pair, "possible notification", path((outer, call, event), None))
    print(pair, "possible protocol call", path((outer, call, enable, protocol), None))
    print(pair, "LocateProtocol HOLD, live binding, callbacks and interrupt nesting unproved")


def describe(local):
    # Missing inputs also leave the critical link refused. Keep the other
    # pair and the rest of the combined link's evidence available.
    for pair, folder in FOLDERS.items():
        try:
            report(pair, folder, local)
        except (OSError, ValueError, KeyError, lzma.LZMAError, subprocess.CalledProcessError) as error:
            print(pair, "LocateProtocol HOLD, missing evidence", error)
