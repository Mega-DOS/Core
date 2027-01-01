"""tools/build/kernel_evidence.py | Inspect a fresh Q35 control link, refuse critical output.

This is the combined Stage 0 EFI link. Its stack checks do not close the
separate kernel's C6/N3 obligations. See docs/tools/build.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from graphlib import TopologicalSorter
from hashlib import sha256
from pathlib import Path
import re
from struct import unpack_from
import subprocess
from tempfile import TemporaryDirectory

from hal.tools.x86_efi import BRIDGES, check_adapters
from hal.tools.x86_stack import ASM, SERVICES, check_kernel_stack
from tools.build import _locate_protocol, build, linkage
from tools.build.ports import BUILD, CPUS, Port, check_efi, pe_header


# Keep all affected roots visible. No option or self-attested manifest turns
# these omissions into evidence. See Design 06, First independent kernel build.
MISSING = (
    "loader.c efi_entry -> efi_main: system and service table validation before use",
    "EFI handles, protocol versions, arguments, buffers, status and failure paths",
    "exclusion of bootstrap callbacks into Mega-DOS at " + ", ".join(sorted(SERVICES)),
    "firmware stack provision and live backing through the switch, local nesting and retries",
    "separate loader file I/O, verification, placement, exit and switch paths",
    "A3 kernel_start and first C call with A4, bootstrap guard and image move",
    "resident HAL, monitor BREAK, panic and replacement paths after loader retirement",
    "fault, IRQ, timer, trap, privilege and emergency nesting across stack switches",
    "selected helper and driver roles, embedded extent, entry, lifetime and independent stack proof",
    "complete selected call graph and simultaneous stack bounds for all three links",
)


def identity(data):
    return len(data), sha256(data).hexdigest()


def check_producer(data, selected):
    check_efi(data, CPUS["x86_64"], "Q35 control")
    if identity(data) != selected:
        raise ValueError("stale EFI producer selection")


def link_sections(data):
    """Read only fresh, already checked LLD products, never an upload."""
    pe = pe_header(data, CPUS["x86_64"], "link control")
    count, = unpack_from("<H", data, pe + 6)
    optional, = unpack_from("<H", data, pe + 20)
    for i in range(count):
        start = pe + 24 + optional + i * 40
        section, size, rva, raw, offset, flags = unpack_from("<8s4I12xI", data, start)
        yield section.rstrip(b"\0").decode(), size, rva, raw, offset, flags


def linked_span(image, symbols, symbol, section, rights, length):
    for name, size, rva, raw, offset, flags in link_sections(image):
        delta = symbols[symbol] - rva
        if (name == section and flags == rights and 0 <= delta
                and delta + length <= min(size, raw) and offset + raw <= len(image)):
            return image[offset + delta:offset + delta + length]
    raise ValueError("unverified linked extent for " + symbol)


def check_linked_bytes(image, driver, link_map):
    """Keep the firmware entry, service bridges and native stub distinct."""
    pe = pe_header(image, CPUS["x86_64"], "EFI")
    base, = unpack_from("<Q", image, pe + 48)
    entry, = unpack_from("<I", image, pe + 40)
    tables = {"boot_services", "runtime_services"}
    owners = {**dict.fromkeys({"efi_entry", *SERVICES}, "efi.obj"),
              **dict.fromkeys({"efi_main", *tables}, "loader.obj")}
    required = {"enter", "kernel_start", "kernel_entry", "driver_code", *owners}
    symbols = {}
    for line in link_map.splitlines():
        row = line.split()
        if len(row) >= 3 and row[1] in required:
            if row[1] in symbols:
                raise ValueError("duplicate link symbol")
            if row[1] in owners and row[-1] != owners[row[1]]:
                raise ValueError(f"wrong adapter provider for {row[1]}")
            symbols[row[1]] = int(row[2], 16) - base
    if missing := required - symbols.keys():
        raise ValueError(f"missing Stage 0 symbols: {sorted(missing)}")
    if entry != symbols["efi_entry"] or len(set(symbols.values())) != len(symbols):
        raise ValueError("wrong EFI entry or aliased Stage 0 symbols")

    def text(symbol, length):
        return linked_span(image, symbols, symbol, ".text", 0x60000020, length)

    for name in ("enter", "kernel_entry", "efi_main"):
        text(name, 1)
    # Both table cells must be disjoint, aligned and wholly in writable
    # zero-fill. Their contents and lifetime still need runtime validation.
    for name in sorted(tables):
        cell = symbols[name]
        if cell % 8 or not any(section == ".data" and flags == 0xc0000040
                              and raw <= cell - rva <= size - 8
                              for section, size, rva, raw, _, flags in link_sections(image)):
            raise ValueError("unverified table cell for " + name)
    check_adapters(symbols, text)
    stub = text("kernel_start", 7)
    target = symbols["kernel_start"] + 5 + unpack_from("<i", stub, 1)[0]
    if stub[0] != 0xe8 or stub[5:] != b"\x0f\x0b" or target != symbols["kernel_entry"]:
        raise ValueError("unverified first kernel call")
    (name, size, _, raw, offset, flags), = link_sections(driver)
    if (name != ".text" or flags != 0x60000020 or not 0 < size <= raw
            or offset + raw > len(driver)
            or linked_span(image, symbols, "driver_code", ".rdata", 0x40000040, size)
            != driver[offset:offset+size]):
        raise ValueError("embedded driver bytes differ")
    return symbols


def loader_symbols(obj, targets):
    """Read the external symbol indices of the fresh Q35 loader object."""
    # The regular object checks validate COFF extents, native ABI, REL32
    # patch widths and supported externals. Admit only the current loader
    # layout with efi_main at byte zero of a single text contribution.
    unit = linkage.EFI_ENTRY
    _, imports, _ = linkage._symbols(obj, CPUS["x86_64"].machine, unit)
    if imports != targets | {"stage0_font"} or obj[20:28] != b".text\0\0\0":
        raise ValueError("unreviewed loader.obj imports or text")
    sections, = unpack_from("<H", obj, 2)
    for i in range(sections):
        start = 20 + 40 * i
        relocations, _, flags = unpack_from("<HHI", obj, start + 32)
        # This adapter uses only direct code references. Refuse additional
        # code sections and references carried in data (including callbacks).
        if i == 0:
            if flags & 0xe0000020 != 0x60000020 or not relocations:
                raise ValueError("invalid loader.obj text")
        elif relocations or flags & 0x20000020:
            raise ValueError("unreviewed loader.obj section or data reference")
    table, count = unpack_from("<II", obj, 8)
    strings = table + 18 * count
    end = strings + unpack_from("<I", obj, strings)[0]
    names = {}
    i = 0
    while i < count:
        pos = table + 18 * i
        value, section, _, storage, aux = unpack_from("<IhHBB", obj, pos + 8)
        if storage == 2:
            name = linkage._name(obj, obj[pos:pos+8], strings, end, unit).decode("ascii")
            if name == "efi_main" and (section, value) != (1, 0):
                raise ValueError("unexpected loader.obj efi_main extent")
            names[i] = name
        i += 1 + aux
    if "efi_main" not in names.values():
        raise ValueError("missing loader.obj efi_main")
    return names


def check_loader(image, symbols, obj, assembly):
    """Match selected loader references in assembler input, COFF and final code."""
    targets = {"enter", *SERVICES}
    names = loader_symbols(obj, targets)
    size, raw, rel, _, nrel = unpack_from("<IIIIH", obj, 20 + 16)
    code = obj[raw:raw+size]
    linked = linked_span(image, symbols, "efi_main", ".text", 0x60000020, size)
    # Do not scan for E8 in arbitrary data. Keep every occurrence, even
    # repeated calls from the same function that share a graph edge.
    expected = [name for name in re.findall(r"^\s*callq?\s+(\w+)\b", assembly, re.M)
                if name in targets]
    calls = []
    tables = {"boot_services": 96, "runtime_services": 88}
    seen = set()
    previous = 0
    for offset in range(rel, rel + 10 * nrel, 10):
        site, index, kind = unpack_from("<IIH", obj, offset)
        name = names.get(index)
        if kind != 4 or site < previous or code[previous:site] != linked[previous:site]:
            raise ValueError(f"unmatched loader.obj text or relocation at {site:#x}")
        start = previous
        previous = site + 4
        if name not in targets and name not in tables:
            continue
        # Table stores follow MOV offset(%rsi),%rax. These checks bind
        # the offsets and destination cells, not validity of the pointers.
        if name in tables:
            prefix = bytes.fromhex("488b46") + bytes([tables[name]]) + bytes.fromhex("488905")
            if name in seen:
                raise ValueError("duplicate loader.obj reference to " + name)
            seen.add(name)
        else:
            prefix = b"\xe8"
            calls.append((name, symbols["efi_main"] + site - 1))
        # Another relocation may not rewrite the instruction itself.
        # No addend is permitted on a transfer or table reference.
        if (site - len(prefix) < start or code[site-len(prefix):site] != prefix
                or code[site:site+4] != bytes(4)
                or symbols["efi_main"] + site + 4 + unpack_from("<i", linked, site)[0]
                != symbols[name]):
            raise ValueError(f"unverified loader.obj {name} at .text+{site:#x}")
    if (code[previous:] != linked[previous:] or seen != tables.keys()
            or set(expected) != targets or [name for name, _ in calls] != expected):
        raise ValueError("incomplete loader.obj text, table or call evidence")
    return calls


def firmware_prefixes(graph, frames):
    """Charge the longest local path to each indirect CALL, including its return slot.

    The exact assembly checks cover the transition instructions. The graph
    ends at the bridge because the platform supplies the target at boot.
    Firmware internals are a platform dependency, never a zero-byte frame.
    """
    for name in ("efi_entry", "enter", "kernel_start", *SERVICES):
        if (frames.get(name), graph.get(name)) != ASM[name]:
            raise ValueError(f"unverified Stage 0 boundary: {name}")
    roots = {"kernel_start", "raw_handoff", "irq_entry", "spurious_entry", "fault_entry"}
    if missing := roots - graph.keys():
        raise ValueError(f"missing resident entries: {sorted(missing)}")
    for name, calls in graph.items():
        if name not in frames or frames[name] < 0 or not calls <= graph.keys():
            raise ValueError(f"incomplete frame or call records at {name}")

    # Edges point to callees. Visit callers first, merging shared paths by
    # maximum, never by summing sequential calls or counting retry attempts.
    # Firmware enters with four home slots and one return address already live.
    paths = {"efi_entry": (40 + frames["efi_entry"], ("efi_entry",))}
    resident = roots.copy()
    for caller in reversed(tuple(TopologicalSorter(graph).static_order())):
        if caller in resident:
            resident.update(graph[caller])
        if caller in paths:
            size, path = paths[caller]
            for target in graph[caller]:
                candidate = size + 8 + frames[target], path + (target,)
                if target not in paths or candidate > paths[target]:
                    paths[target] = candidate
    if overlap := resident & {"efi_entry", "efi_main", "enter", *SERVICES}:
        raise ValueError(f"resident path into firmware adapter: {sorted(overlap)}")
    # Only the JMP after enter changes stacks. A normal CALL to the
    # kernel in this graph would keep the loader's stack live underneath.
    if overlap := paths.keys() & (roots | {"kernel_entry"}):
        raise ValueError(f"EFI call across stack switch: {sorted(overlap)}")
    if missing := {"enter", *SERVICES} - paths.keys():
        raise ValueError(f"unreachable EFI boundary: {sorted(missing)}")
    return {name: paths[name] for name in sorted(SERVICES)}


def control(work):
    """Use the regular object and stack checks, leaving EFI publication untouched."""
    port = Port(CPUS["x86_64"], "q35")
    sources = port.sources()
    assembly = build.prepare_assembly(port, work, sources)
    build.build_driver(port, work)
    objects, graph, frames = build.checked_objects(
        port.cpu, work, assembly, port.cpu.flags(), "-Os", ASM)
    check_kernel_stack(port.cpu.stack, graph, frames)
    path, link_map = work / "monitor.efi", work / "control.map"
    build.link(port, "efi", sources, objects, [
        "/subsystem:efi_application", "/entry:efi_entry", "/nodefaultlib", "/base:0x100000",
        "/timestamp:0", "/map:" + str(link_map), "/out:" + str(path)])
    data = path.read_bytes()
    check_efi(data, port.cpu, path.name)
    symbols = check_linked_bytes(data, (work / "driver/driver.exe").read_bytes(), link_map.read_text())
    inputs = dict(zip(sources, objects))
    loader = inputs[linkage.EFI_ENTRY]
    calls = check_loader(data, symbols, loader.read_bytes(), loader.with_suffix(".s").read_text())
    print(f"EFI entry {symbols['efi_entry']:#x} -> efi_main {symbols['efi_main']:#x}")
    for name, rva in calls:
        print(f"loader.obj CALL {rva:#x} -> {name} {symbols[name]:#x}")
    return data, inputs, graph, frames


def describe(work, result):
    data, inputs, graph, frames = result
    print("Stage 0 control only. Tool versions")
    for tool in ([CPUS["x86_64"].compiler()[0]], build.linker()):
        print(subprocess.check_output([*tool, "--version"], text=True).splitlines()[0])
    for name, image in (("EFI", data), ("driver", (work / "driver/driver.exe").read_bytes())):
        pe = pe_header(image, CPUS["x86_64"], name)
        entry, = unpack_from("<I", image, pe + 40)
        subsystem, = unpack_from("<H", image, pe + 92)
        print(name, *identity(image), "subsystem", subsystem, "entry RVA", hex(entry))
        for section, size, rva, raw, offset, flags in link_sections(image):
            print(section, size, hex(rva), raw, offset, hex(flags))
    for source, obj in inputs.items():
        print(source, *identity(obj.read_bytes()))
    for obj in sorted((work / "driver").glob("*.obj")):
        print("driver", obj.name, *identity(obj.read_bytes()))
    for caller in sorted(graph):
        print("Frame", caller, frames[caller], "calls", *sorted(graph[caller]))
    prefixes = firmware_prefixes(graph, frames)
    print("Platform assumptions: conforming x64 UEFI, 128 KiB at entry, 4 KiB at runtime calls")
    for name, (used, path) in prefixes.items():
        print("EFI boundary", name, BRIDGES[name][0], "local bytes", used, "through", SERVICES[name][1],
              "path", " -> ".join(path))
    print("Historical firmware observations only. C6/N3 excludes service internals.")
    _locate_protocol.describe(prefixes["firmware_locate_protocol"][0])
    print((work / "control.map").read_text())


def refuse_critical():
    # There is deliberately no destination path, even if all Stage 0
    # comparison checks succeed. The current link still owns EFI code.
    raise ValueError("C6/N3 proof missing\n" + "\n".join(MISSING))


if __name__ == "__main__":
    try:
        selected = identity((BUILD / "x86_64-q35/monitor.efi").read_bytes())
        with TemporaryDirectory(dir=BUILD) as tmp:
            result = control(Path(tmp))
            check_producer(result[0], selected)
            describe(Path(tmp), result)
        refuse_critical()
    except (OSError, ValueError) as error:
        raise SystemExit(f"Independent kernel refused: {error}") from error
