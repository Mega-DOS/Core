"""tools/build/kernel_evidence.py | Inspect a fresh Q35 control link, refuse critical output.

This is the combined Stage 0 EFI link. Its stack checks do not close the
separate kernel's C6/N3 obligations. See docs/tools/build.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from graphlib import TopologicalSorter
from hashlib import sha256
from pathlib import Path
from struct import unpack_from
import subprocess
from tempfile import TemporaryDirectory

from hal.tools.x86_stack import ASM, SERVICES, check_kernel_stack
from tools.build import _locate_protocol, build
from tools.build.ports import BUILD, CPUS, Port, check_efi, pe_header


# Keep all affected roots visible. No option or self-attested manifest turns
# these omissions into evidence. See Design 06, First independent kernel build.
MISSING = (
    "EFI target frames, overlap and synchronous re-entry unknown at " + ", ".join(sorted(SERVICES)),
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


def check_linked_bytes(image, driver, link_map):
    """Keep the firmware entry, service bridges and native stub distinct."""
    pe = pe_header(image, CPUS["x86_64"], "EFI")
    base, = unpack_from("<Q", image, pe + 48)
    entry, = unpack_from("<I", image, pe + 40)
    required = {"efi_entry", "efi_main", "enter", "kernel_start", "kernel_entry", "driver_code",
                "boot_services", *SERVICES}
    symbols = {}
    for line in link_map.splitlines():
        row = line.split()
        if len(row) >= 3 and row[1] in required:
            if row[1] in symbols:
                raise ValueError("duplicate link symbol")
            symbols[row[1]] = int(row[2], 16) - base
    if missing := required - symbols.keys():
        raise ValueError(f"missing Stage 0 symbols: {sorted(missing)}")
    if entry != symbols["efi_entry"] or len(set(symbols.values())) != len(symbols):
        raise ValueError("wrong EFI entry or aliased Stage 0 symbols")

    def span(symbol, section, rights, length):
        for name, size, rva, raw, offset, flags in link_sections(image):
            delta = symbols[symbol] - rva
            if (name == section and flags == rights and 0 <= delta
                    and delta + length <= min(size, raw) and offset + raw <= len(image)):
                return image[offset + delta:offset + delta + length]
        raise ValueError("unverified linked extent for " + symbol)

    for name in sorted(required - {"driver_code", "kernel_start", "boot_services"}):
        span(name, ".text", 0x60000020, 1)
    # Bind the selected firmware probe to the actual bridge. Reserve 40
    # bytes, move SysV arguments into EFI registers, load the table pointer
    # from zero-initialized storage and call +320. The displacement is
    # relative to the instruction after MOV. Only boot can fill that cell.
    bridge = symbols["firmware_locate_protocol"]
    code = span("firmware_locate_protocol", ".text", 0x60000020, 34)
    cell = bridge + 23 + unpack_from("<i", code, 19)[0]
    if (code[:19] != bytes.fromhex("4883ec28 4989c9 4989d0 4889f2 4889f9 488b05")
            or code[23:] != bytes.fromhex("ff9040010000 4883c428 c3")
            or cell != symbols["boot_services"]
            or not any(name == ".data" and flags == 0xc0000040 and raw <= cell-rva <= size-8
                       for name, size, rva, raw, _, flags in link_sections(image))):
        raise ValueError("unverified linked LocateProtocol bridge")
    stub = span("kernel_start", ".text", 0x60000020, 7)
    target = symbols["kernel_start"] + 5 + unpack_from("<i", stub, 1)[0]
    if stub[0] != 0xe8 or stub[5:] != b"\x0f\x0b" or target != symbols["kernel_entry"]:
        raise ValueError("unverified first kernel call")
    (name, size, _, raw, offset, flags), = link_sections(driver)
    if (name != ".text" or flags != 0x60000020 or not 0 < size <= raw
            or offset + raw > len(driver)
            or span("driver_code", ".rdata", 0x40000040, size) != driver[offset:offset+size]):
        raise ValueError("embedded driver bytes differ")
    return symbols


def firmware_prefixes(graph, frames):
    """Charge the longest local path to each indirect CALL, including its return slot.

    The exact assembly checks cover the transition instructions. The graph
    ends at the bridge because the platform supplies the target at boot.
    A missing target cost must never turn into a zero-byte firmware frame.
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
    check_linked_bytes(data, (work / "driver/driver.exe").read_bytes(), link_map.read_text())
    return data, dict(zip(sources, objects)), graph, frames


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
    for name, (used, path) in prefixes.items():
        print("EFI boundary", name, "local bytes", used, "through", SERVICES[name][1],
              "path", " -> ".join(path))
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
