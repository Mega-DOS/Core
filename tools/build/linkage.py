"""tools/build/linkage.py  |  Check source ownership on the exact COFF link inputs.

The compiler's include paths cannot stop a handwritten extern. This check
reads object symbols and denies unapproved references before the linker runs.
See ../../docs/tools/build.md for image selection and the native checks.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from pathlib import Path
import re
from stat import S_ISREG
from struct import unpack_from


from tools.build.guest_sources import EXCEPTIONS, PORTABLE, UNLINKED_PORTABLE
from tools.build.ports import CPUS, PLATFORMS

# Check the link against ownership independently of the port's build list.
# ArmVirt stops after the protected EL1 checkpoint. Q35 has all
# classified privileged units except unlinked checks and the Arm-specific
# stubs and board.
SHARED_EFI = {"hal/firmware/uefi/loader.c", "hal/firmware/uefi/map.c", "microkernel/memory.c", "executive/lib/display/font.c"}
ARM_ONLY = {"hal/firmware/uefi/aarch64/efi.S", "hal/cpu/aarch64/takeover.S",
            "hal/cpu/aarch64/protection.c", "hal/cpu/aarch64/protect.S", "hal/board/virt/retire.c",
            "hal/board/virt/start.c", "hal/board/virt/binding.c", "hal/board/virt/tree.c"}
EFI_SOURCES = {
    "virt": SHARED_EFI | ARM_ONLY,
    "q35": (set(PORTABLE) | set(EXCEPTIONS)) - ARM_ONLY - set(UNLINKED_PORTABLE),
}
NVME_START = Path("drivers/nvme/cpu/x86_64/driver_start.S")
NVME = Path("drivers/nvme/nvme.c")
NVME_SUPPORT = Path("drivers/nvme/cpu/x86_64/support.c")
NVME_API = {"driver_exit", "driver_order", "driver_relax"}
PROGRAM_ENTRY = Path("test/guest/x86_64/start.S")
PROGRAMS = {"copy": "examples", "count": "examples",
            "arena": "probes", "grid": "probes", "pause": "probes",
            "probe": "probes", "producer": "probes"}
# Each cc65 proof links the exported file from one private case directory.
# Only the chosen loop helper and program_main may come from that file.
PROOF_SOURCE = Path("output.s")
PROOFS = {"proof-scale": ("program_main", "scale"), "proof-shift": ("program_main", "shift"),
          "proof-increments": ("program_main",), "proof-hand": ("program_main",),
          "proof-locals": ("program_main",)}
EFI_ENTRY = Path("hal/firmware/uefi/loader.c")

# Firmware belongs to HAL. Its links to CPU and board code are checked
# below. Only the pure GPT parser from drivers belongs in EFI.
EFI_OWNERS = {"hal": "hal", "microkernel": "microkernel", "monitor": "monitor",
              "executive": "executive", "drivers/gpt/gpt.c": "drivers"}

# Stage 0 crosses these internal HAL boundaries. Each CPU supplies its
# own enter stub, so these names are scoped to the selected port.
HAL_IMPORTS = {
    ("hal/cpu/x86_64/protection.c", "hal/cpu/x86_64/layout.c"): "x64_build_user x64_remove_user",
    ("hal/cpu/x86_64/execution.c", "hal/cpu/x86_64/layout.c"): "x64_can_return",
    ("hal/cpu/x86_64/layout.c", "hal/cpu/x86_64/protection.c"): "cpu_prepare_frame cpu_write_frame",
    ("hal/board/q35/console/keyboard.c", "hal/input/keys.c"): "decode_key",
    ("hal/board/q35/devices.c", "hal/cpu/x86_64/cpu.c"): "cpu_addressable cpu_apic_id cpu_physical_bits",
    ("hal/board/q35/devices.c", "hal/firmware/uefi/route.c"): "q35_boot_route",
    ("hal/board/q35/discovery.c", "hal/firmware/uefi/map.c"): "map_confirms",
    ("hal/board/q35/dma/vtd.c", "hal/cpu/x86_64/cpu.c"): "cpu_flush_lines",
    ("hal/board/q35/evidence.c", "hal/cpu/x86_64/presentation.c"): "cpu_translation_status",
    ("hal/board/virt/binding.c", "hal/firmware/uefi/map.c"): "map_count map_entry map_extent map_tree_bytes",
    ("hal/board/virt/start.c", "hal/firmware/uefi/loader.c"): "bootstrap",
    ("hal/board/virt/start.c", "hal/cpu/aarch64/protect.S"): "arm_prepare arm_probe arm_difference",
    ("hal/board/virt/start.c", "hal/cpu/aarch64/protection.c"): "arm_check_handoff arm_protect arm_open arm_close arm_program",
    ("hal/board/virt/retire.c", "hal/cpu/aarch64/protect.S"): "arm_order",
    ("hal/board/virt/retire.c", "hal/firmware/uefi/map.c"): "map_count map_extent",
    ("hal/cpu/aarch64/protection.c", "hal/firmware/uefi/loader.c"): "bootstrap",
    ("hal/cpu/aarch64/takeover.S", "hal/board/virt/start.c"): "kernel_entry",
    ("hal/cpu/x86_64/cpu.c", "hal/board/q35/console/serial.c"): "stop",
    ("hal/cpu/x86_64/entry.S", "hal/board/q35/console/serial.c"): "console_interrupt stop",
    ("hal/cpu/x86_64/protection.c", "hal/board/q35/console/serial.c"): "quiesce_console stop",
    ("hal/cpu/x86_64/protection.c", "hal/board/q35/console/video.c"): "video_span",
    ("hal/cpu/x86_64/protection.c", "hal/board/q35/devices.c"): "driver_dma_start driver_dma_stop quiesce_devices boot_machine takeover_devices",
    ("hal/cpu/x86_64/protection.c", "hal/board/q35/evidence.c"): "report_takeover",
    ("hal/cpu/x86_64/protection.c", "hal/board/q35/interrupt/apic.c"): "apic_eoi",
    ("hal/cpu/x86_64/protection.c", "hal/board/q35/interrupt/timer.c"): "arm_slice_timer disarm_slice_timer",
    ("hal/cpu/x86_64/protection.c", "hal/firmware/uefi/loader.c"): "bootstrap",
    ("hal/cpu/x86_64/switch.S", "hal/board/q35/interrupt/apic.c"): "apic_eoi",
    ("hal/firmware/uefi/loader.c", "hal/board/virt/binding.c"): "platform_prepare",
    ("hal/firmware/uefi/loader.c", "hal/cpu/aarch64/takeover.S"): "enter",
    ("hal/firmware/uefi/loader.c", "hal/cpu/x86_64/takeover.S"): "enter",
}

# Each public edge gives the exact consumer, provider and exported names.
# Most references stay within a module and use its private interfaces.
# Keep the Stage 0 stream adapter here rather than granting the microkernel
# direct access to Monitor buffer naming, lifetime or export operations.
EFI_IMPORTS = {
    ("hal/cpu/x86_64/layout.c", "microkernel/frames.c"): "working_next",
    ("microkernel/process.c", "hal/cpu/x86_64/layout.c"): "cpu_user_tables",
    ("hal/firmware/uefi/loader.c", "executive/lib/display/font.c"): "stage0_font",
    ("hal/board/q35/discovery.c", "microkernel/memory.c"): "memory_account frame_inventory",
    ("hal/board/q35/evidence.c", "monitor/monitor.c"): "text",
    ("hal/board/q35/evidence.c", "monitor/io/format.c"): "number",
    ("hal/board/virt/start.c", "microkernel/memory.c"): "memory_account",
    ("hal/board/virt/binding.c", "microkernel/memory.c"): "memory_account",
    ("hal/cpu/x86_64/presentation.c", "monitor/monitor.c"): "text",
    ("hal/cpu/x86_64/presentation.c", "monitor/io/format.c"): "number",
    ("hal/cpu/x86_64/takeover.S", "microkernel/cpu/x86_64/kernel_start.S"): "kernel_start",
    ("microkernel/memory.c", "hal/firmware/uefi/map.c"): "map_count map_extent",
    ("microkernel/frames.c", "hal/cpu/x86_64/protection.c"): "cpu_prepare_frame",
    ("microkernel/frames.c", "hal/board/q35/console/serial.c"): "stop",
    ("microkernel/process.c", "hal/cpu/x86_64/protection.c"): "driver_bind driver_unbind user_code user_map user_ready user_unmap user_map_resident cpu_write_frame",
    ("microkernel/process.c", "hal/board/q35/devices.c"): "driver_namespace",
    ("microkernel/process.c", "hal/board/q35/console/serial.c"): "process_break stop",
    ("microkernel/process.c", "hal/cpu/x86_64/execution.c"): "cpu_answer cpu_clear cpu_finish_timer cpu_fixture cpu_prepare "
                                                         "cpu_prepare_layout cpu_safe cpu_snapshot cpu_stage_driver cpu_step cpu_timer_progress",
    ("microkernel/process.c", "monitor/buffers/buffers.c"): "stage0_stream_append stage0_stream_read",
    ("microkernel/start.c", "hal/board/q35/dma/nvme_probe.c"): "prove_dma",
    ("microkernel/start.c", "hal/cpu/x86_64/protection.c"): "install_exceptions protect_image retired_frames",
    ("microkernel/start.c", "hal/board/q35/devices.c"): "account_board boot_machine contain_devices",
    ("microkernel/start.c", "hal/board/q35/console/serial.c"): "route_console serial_init stop",
    ("microkernel/start.c", "monitor/monitor.c"): "monitor",
    ("monitor/storage/disk.c", "hal/firmware/uefi/route.c"): "q35_boot_route",
    ("monitor/storage/disk.c", "drivers/gpt/gpt.c"): "gpt_esp",
    ("monitor/monitor.c", "hal/firmware/uefi/map.c"): "map_count map_entry",
    ("monitor/monitor.c", "executive/lib/display/font.c"): "stage0_font",
    ("monitor/monitor.c", "executive/lib/display/text.c"): "terminal_init terminal_present terminal_put",
    ("monitor/monitor.c", "hal/cpu/x86_64/protection.c"): "raw_handoff dma_takeover",
    ("monitor/monitor.c", "hal/board/q35/evidence.c"): "board_free_pages board_screen board_status",
    ("monitor/monitor.c", "hal/board/q35/console/serial.c"): "console_read stop",
    ("monitor/monitor.c", "hal/cpu/x86_64/presentation.c"): "cpu_banner cpu_registers cpu_result",
    ("monitor/monitor.c", "microkernel/process.c"): "process_snapshot process_test",
    ("monitor/monitor.c", "microkernel/frames.c"): "frame_status frame_pressure",
    ("monitor/run/lifecycle.c", "hal/board/q35/console/serial.c"): "stop",
    ("monitor/run/lifecycle.c", "hal/cpu/x86_64/presentation.c"): "cpu_result",
    ("monitor/run/lifecycle.c", "microkernel/process.c"): "process_abort process_continue process_run process_run_image process_snapshot",
    ("monitor/storage/checks.c", "hal/board/q35/evidence.c"): "board_disk_controller board_disk_requester",
    ("monitor/storage/checks.c", "hal/cpu/x86_64/presentation.c"): "cpu_print_driver_result",
    ("monitor/storage/checks.c", "microkernel/process.c"): "process_driver",
    ("monitor/run/program.c", "hal/cpu/x86_64/presentation.c"): "program_target",
    ("monitor/io/stream.c", "hal/board/q35/console/serial.c"): "serial_write",
    ("monitor/io/transfer.c", "hal/board/q35/console/serial.c"): "serial_after_reset serial_read serial_write serial_write_data",
}
EFI_EXPORTS = {name: Path(provider) for (_, provider), names in EFI_IMPORTS.items() for name in names.split()}
EFI_EXPORTS["efi_main"] = EFI_ENTRY
EFI_EXPORTS["efi_entry"] = Path("hal/firmware/uefi/x86_64/efi.S")
EFI_EXPORTS["kernel_entry"] = Path("microkernel/start.c")
ARM_ENTRY = Path("hal/board/virt/start.c")
TUI_API = {"tui_init", "tui_clear", "tui_fill", "tui_border", "tui_label", "tui_cursor",
           "tui_controls_init", "tui_open", "tui_input", "tui_menu", "tui_list", "tui_entry"}
TUI_PRIVATE = {"field_begin", "field_write", "field_finish", "field_text",
               "field_hex", "field_next", "field_insert", "field_edit"}
USER_EXPORTS = NVME_API | TUI_API | TUI_PRIVATE | {"driver_start", "nvme_main", "program_main", "start"}


def _name(data, field, strings, end, unit):
    # COFF puts short names in the field and long names in the string table.
    if field[:4] != b"\0" * 4 and field[:1] != b"/":
        return field.split(b"\0", 1)[0]
    index = (int(field[1:].rstrip(b"\0")) if field[:1] == b"/"
             else int.from_bytes(field[4:], "little"))
    offset = strings + index
    stop = data.find(b"\0", offset, end)
    if index < 4 or stop <= offset:
        raise ValueError(f"{unit}: invalid COFF string offset")
    return data[offset:stop]


def _symbols(data, machine, unit):
    if data.startswith((b"!<arch>\n", b"!<thin>\n")):
        raise ValueError(f"{unit}: link selected archive members individually")
    if len(data) < 20:
        raise ValueError(f"{unit}: truncated COFF header")
    actual, sections, _, table, count, optional, flags = unpack_from("<HHIIIHH", data)
    if actual != machine:
        raise ValueError(f"{unit}: COFF machine {actual:#06x}, expected {machine:#06x}")
    strings = table + 18 * count
    if (optional or flags or not sections or not count
            or table < 20 + 40 * sections or strings + 4 > len(data)):
        raise ValueError(f"{unit}: invalid ordinary COFF object")
    length, = unpack_from("<I", data, strings)
    end = strings + length
    if length < 4 or end > len(data):
        raise ValueError(f"{unit}: invalid COFF string table")

    section_data = []
    for offset in range(20, 20 + 40 * sections, 40):
        name = _name(data, data[offset:offset+8], strings, end, unit)
        if name.startswith(b".drectve"):
            raise ValueError(f"{unit}: linker directives are forbidden")
        size, raw, _, _, relocations, _, characteristics = unpack_from("<IIIIHHI", data, offset+16)
        section_data.append((name, size, raw, relocations, characteristics))

    definitions, references, literals = set(), set(), {}
    # Clang pools readonly string constants across translation units. Record
    # selection and contents so only identical, relocation-free literals merge.
    mergeable = set()
    externals = []
    index = 0
    while index < count:
        offset = table + 18 * index
        value, section, kind, storage, aux = unpack_from("<IhHBB", data, offset+8)
        index += 1 + aux
        if index > count or section > sections:
            raise ValueError(f"{unit}: invalid COFF symbol record")
        # Clang keeps the original C basename in the COFF FILE record,
        # even when we assemble the inspected .s output ourselves.
        if storage == 103:
            filename = data[offset+18:offset+18*(1+aux)].split(b"\0", 1)[0]
            if filename.endswith(b".c") and filename != unit.name.encode():
                raise ValueError(f"{unit}: wrong COFF source {filename!r}")
        if storage == 3 and aux == 1 and section > 0 and data[offset+32] == 2:
            mergeable.add(section)
        if storage == 2:
            name = _name(data, data[offset:offset+8], strings, end, unit).decode("ascii")
            externals.append((name, value, section, kind, aux))
        elif storage not in (3, 6, 103):
            raise ValueError(f"{unit}: unsupported COFF symbol storage class {storage}")

    for name, value, section, kind, aux in externals:
        if aux or section < 0 or (section == 0 and value):
            raise ValueError(f"{unit}: unsupported external symbol {name}")
        if name in definitions or name in references or name in literals:
            raise ValueError(f"{unit}: duplicate external symbol {name}")
        if section == 0:
            references.add(name)
            continue
        segment, size, raw, relocations, characteristics = section_data[section-1]
        if characteristics & 0x1000 or name.startswith("??_C@"):
            if (not name.startswith("??_C@") or not characteristics & 0x1000
                    or segment != b".rdata" or characteristics & 0xe0000000 != 0x40000000
                    or value or kind or section not in mergeable or relocations
                    or not size or raw < 20 + 40 * sections or raw + size > table
                    or data[raw+size-1] != 0):
                raise ValueError(f"{unit}: unsupported external COMDAT {name}")
            literals[name] = data[raw:raw+size]
        else:
            definitions.add(name)
    if machine == 0x8664:
        from tools.build.x86_native import check_native
        check_native(data, unit)
    return definitions, references, literals


def check_tui(cpu, objects):
    """Check the portable library on its own, outside any EFI image."""
    for member, exports, imports in (("tui", TUI_API, TUI_PRIVATE), ("field", TUI_PRIVATE, set())):
        obj = objects / (member + ".obj")
        source = Path("tui/lib") / (member + ".c")
        defined, used, _ = _symbols(obj.read_bytes(), cpu.machine, source)
        if defined != exports or used - imports:
            raise ValueError(f"{obj}: TUI export differences {sorted(defined ^ exports)}, "
                             f"forbidden references {sorted(used - imports)}")


def _efi_owner(source):
    return EFI_OWNERS.get(source.as_posix()) or EFI_OWNERS.get(source.parts[0])


def _membership(port, image):
    if image == "efi":
        sources = tuple(port.sources())
        if any(not src.parts or src.is_absolute() or ".." in src.parts
               or str(src) not in EFI_SOURCES[port.platform] or _efi_owner(src) is None for src in sources):
            raise ValueError("efi: invalid privileged source inventory")
        return sources, {"efi_main": EFI_ENTRY}
    if (port.cpu.arch, port.platform) == ("x86_64", "q35"):
        if image == "nvme":
            return (NVME_START, NVME, NVME_SUPPORT), {
                "driver_start": NVME_START, "nvme_main": NVME, **dict.fromkeys(NVME_API, NVME_SUPPORT)}
        if image in PROOFS:
            return (PROGRAM_ENTRY, PROOF_SOURCE), {
                "start": PROGRAM_ENTRY, **dict.fromkeys(PROOFS[image], PROOF_SOURCE)}
        if image in PROGRAMS:
            main = Path(f"test/guest/{PROGRAMS[image]}/{image}.c")
            return (PROGRAM_ENTRY, main), {"start": PROGRAM_ENTRY, "program_main": main}
    raise ValueError(f"unsupported link image {image} on {port.cpu.arch}/{port.platform}")


def _read_object(obj, seen, image):
    try:
        stat = obj.stat()
        if not S_ISREG(stat.st_mode):
            raise ValueError(f"{image}: not a regular object: {obj}")
        identity = (stat.st_dev, stat.st_ino)
        if identity in seen:
            raise ValueError(f"{image}: duplicate object input {obj}")
        seen.add(identity)
        return obj.read_bytes()
    except OSError as error:
        raise ValueError(f"{image}: cannot read object {obj}: {error.strerror}") from error


def _allowed(image, source, provider, name):
    if image == "efi":
        if source.parts[0] == provider.parts[0] == "hal" and source.parts[1] != provider.parts[1]:
            return name in HAL_IMPORTS.get((source.as_posix(), provider.as_posix()), "").split()
        return (_efi_owner(source) == _efi_owner(provider)
                or name in EFI_IMPORTS.get((source.as_posix(), provider.as_posix()), "").split())
    if image == "nvme":
        if source == NVME_START:
            return provider == NVME and name == "nvme_main"
        return source == NVME and provider == NVME_SUPPORT and name in NVME_API
    return source == PROGRAM_ENTRY and name == "program_main"


def check_link(port, image, inputs):
    """Check (original source, exact object) pairs before passing objects to the linker."""
    arch = port.cpu.arch
    machine = CPUS[arch].machine if arch in CPUS else None
    if machine is None or PLATFORMS.get(arch) != port.platform or port.cpu.machine != machine:
        raise ValueError(f"unsupported link image {image} on {arch}/{port.platform}")
    expected, required = _membership(port, image)
    expected_set = set(expected)
    sources = [source for source, _ in inputs]
    actual_set = set(sources)
    if len(actual_set) != len(sources) or len(expected_set) != len(expected):
        raise ValueError(f"{image}: duplicate source in link inputs or source inventory")
    if actual_set != expected_set:
        missing = sorted(str(src) for src in expected_set - actual_set)
        extra = sorted(str(src) for src in actual_set - expected_set)
        raise ValueError(f"{image}: wrong image membership, missing {missing}, unexpected {extra}")

    providers, imports, pooled, seen = {}, {}, {}, set()
    for source, obj in inputs:
        definitions, references, literals = _symbols(_read_object(obj, seen, image), machine, source)
        imports[source] = references
        for name, content in literals.items():
            if name in pooled and pooled[name] != content:
                raise ValueError(f"{image}: ambiguous COFF literal {name}")
            pooled[name] = content
        for name in sorted(definitions):
            if name in providers:
                raise ValueError(f"{image}: duplicate provider for {name}: {providers[name]} and {source}")
            providers[name] = source
    for name, source in providers.items():
        if image == "efi":
            owner = ARM_ENTRY if arch == "aarch64" and name == "kernel_entry" else EFI_EXPORTS.get(name, source)
            allowed = name not in USER_EXPORTS and owner == source
        else:
            allowed = required.get(name) == source
        if name == "__ImageBase" or not allowed:
            raise ValueError(f"{image}: forbidden provider for {name}: {source}")
    for name, source in sorted(required.items()):
        if providers.get(name) != source:
            raise ValueError(f"{image}: missing provider for {name} from {source}")
    for source, references in imports.items():
        for name in sorted(references):
            # Only the selected CPU's image protector can use the linker base.
            if name == "__ImageBase" and image == "efi" and source == Path("hal/cpu", arch, "protection.c"):
                continue
            provider = providers.get(name)
            if provider is None:
                raise ValueError(f"{image}: {source}: missing provider for {name}")
            if not _allowed(image, source, provider, name):
                raise ValueError(f"{image}: {source}: forbidden reference to {name} from {provider}")


def extract_member(archive, name, output):
    """Extract one named short member to a fresh path for check_link and lld-link."""
    encoded = name.encode("ascii")
    short_name = rb"[A-Za-z0-9_.-]{1,15}"
    if not re.fullmatch(short_name, encoded) or encoded in (b".", b"..", b"__.SYMDEF"):
        raise ValueError(f"{archive}: invalid short archive member name {name}")
    try:
        data = archive.read_bytes()
    except OSError as error:
        raise ValueError(f"{archive}: cannot read archive: {error.strerror}") from error
    if not data.startswith(b"!<arch>\n"):
        raise ValueError(f"{archive}: expected ordinary archive")

    matched = None
    offset = 8
    while offset < len(data):
        header = data[offset:offset+60]
        length = header[48:58].strip()
        if header[58:] != b"`\n" or not length.isdigit():
            raise ValueError(f"{archive}: malformed archive member header")
        start = offset + 60
        end = start + int(length)
        offset = end + (end & 1)
        if offset > len(data) or (offset != end and data[end:offset] != b"\n"):
            raise ValueError(f"{archive}: invalid archive member size or padding")
        field = header[:16].rstrip(b" ")
        if field in (b"/", b"/SYM64/"):
            continue  # An archive index plays no part in explicit selection.
        member = field.removesuffix(b"/")
        if not re.fullmatch(short_name, member) or member in (b".", b".."):
            raise ValueError(f"{archive}: unsupported archive member name {field!r}")
        if member == encoded:
            if matched is not None:
                raise ValueError(f"{archive}: ambiguous archive member {name}")
            matched = data[start:end]
    if matched is None:
        raise ValueError(f"{archive}: missing archive member {name}")
    try:
        with output.open("xb") as stream:
            stream.write(matched)
    except OSError as error:
        raise ValueError(f"{archive}: cannot extract to {output}: {error.strerror}") from error
    return output
