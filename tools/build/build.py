"""tools/build/build.py  |  Build the guest on the host with Clang and lld-link.

Follow compile_image for the two compiler passes, assembly and final link.
The port selects sources and compiler settings. The x64 stack checks
assume the exact preprocessed stubs described in ../../docs/tools/README.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

import os
from pathlib import Path
import shutil
from struct import unpack_from
import subprocess
import tempfile

from hal.tools.x86_stack import ASM, calls, bounds, check_budget, check_assembly, check_kernel_stack, check_start
from drivers.tools.driver_objects import check_driver, support
from tools.build.linkage import check_link
from tools.build.x86_native import assemble, native_assembly, native_ir
from tools.build.headers import checked_flags
from tools.build.ports import BUILD, ROOT, check_object, check_pe, publish, selected


def linker():
    zig = BUILD / "tools/ziglang/zig"
    path = os.getenv("LLD_LINK") or shutil.which("lld-link")
    return [path] if path else [zig if zig.exists() else "zig", "lld-link"]


def link(port, image, sources, objects, options):
    if len(sources) != len(objects):
        raise ValueError(f"{image}: missing link input")
    for source, obj in zip(sources, objects):
        expected = source.stem + ".obj"
        if obj.name != expected:
            raise ValueError(f"{source}: expected {expected}, received {obj}")
    check_link(port, image, list(zip(sources, objects)))
    subprocess.run(linker() + options + objects, check=True)
    if port.cpu.arch == "x86_64":
        # Only fresh links of verified objects can acquire the Stage 0
        # image marker in the reserved DOS header words.
        from tools.build.x86_native import ABI
        output, = [Path(arg[5:]) for arg in options if arg.startswith("/out:")]
        data = bytearray(output.read_bytes())
        if data[0x24:0x34] != bytes(16):
            raise ValueError(f"{image}: occupied DOS header")
        data[0x24:0x34] = ABI
        check_pe(data, port.cpu, image)
        output.write_bytes(data)


def prepare_assembly(port, work, sources):
    if len(set(s.stem for s in sources)) != len(sources):
        raise ValueError("Duplicate object name")
    # Bind the board constants first. Check the exact assembly we will
    # hand to the assembler, including macros expanded for this pairing.
    if port.cpu.arch != "x86_64":
        raise ValueError("No assembly and stack proof for this CPU")
    checked = []
    for src in sources:
        if src.suffix == ".S":
            asm = work / (src.stem + ".s")
            subprocess.run(port.cpu.compiler() + port.assembly_flags(src)
                           + ["-E", "-P", ROOT / src, "-o", asm], check=True)
            checked.append(asm)
        else:
            checked.append(src)
    check_assembly([p for p in checked if p.suffix == ".s"], port.cpu.stack)
    return checked


def checked_objects(cpu, work, sources, flags, optimization, stubs):
    """Compile one restricted output with its own call graph and frame records."""
    compiler = cpu.compiler()
    early = {n: targets.copy() for n, (_, targets) in stubs.items()}
    final = early.copy()
    frames = {n: size for n, (size, _) in stubs.items()}
    objects = []
    for src in sources:
        obj = work / (src.stem + ".obj")
        if obj in objects:
            raise ValueError(f"Duplicate object {obj}")
        objects.append(obj)
        if src.suffix == ".s":
            assemble(compiler[0], src.read_text(), obj)
            check_object(src, cpu, obj)
            continue
        scoped = checked_flags(src, cpu.arch, compiler + flags + [optimization],
                               generated=work / "driver_image.h")
        command = compiler + flags + scoped + [optimization]
        ir = native_ir(command, src)
        for name, targets in calls(ir, True).items():
            early.setdefault(name, set()).update(targets)
        # Compile a second time for size. -S stops at assembly. The matching
        # .su report records each function's own stack bytes. Assemble this exact
        # .s file so the linker gets the instructions we just checked.
        asm = obj.with_suffix(".s")
        code = native_assembly(command, src, asm)
        compiled = calls(code, False)
        # Clang emits no .su for a translation unit containing only data.
        report = asm.with_suffix(".su")
        rows = report.read_text().splitlines() if compiled or report.exists() else ()
        for line in rows:
            location, size, kind = line.split("\t")
            name = location.split(":")[-1]
            if kind != "static" or name in frames:
                raise ValueError(f"Unverified frame {line}")
            frames[name] = int(size)
        final.update(compiled)
        assemble(compiler[0], code, obj)
        check_object(src, cpu, obj)

    if frames.keys() != final.keys():
        raise ValueError(f"Missing stack records or functions: {frames.keys() ^ final.keys()}")
    bounds(early, dict.fromkeys(early, 0))
    return objects, final, frames


def user_start(port, source, obj, name, target):
    code = subprocess.check_output(port.cpu.compiler() + port.assembly_flags(source)
                                   + ["-E", "-P", ROOT / source], text=True)
    check_start(code, name, target)
    assemble(port.cpu.compiler()[0], code, obj)
    check_object(source, port.cpu, obj)


def build_driver(port, work):
    # Link separately. The EFI image carries only immutable bytes, never
    # a privileged call target. Internal relative calls stay in .text.
    # Stage 0 critical user target. Controller access can change media.
    # The startup CALL pushes the only eight-byte return slot.
    # Interrupts switch to a kernel stack, never this private user stack.
    target = work / "driver"
    target.mkdir()
    sources = [Path("drivers/nvme/nvme.c"), support(port.cpu.arch)]
    objects, graph, frames = checked_objects(port.cpu, target, sources, port.cpu.flags(), "-Os", {})
    check_driver(port.cpu, *objects)
    check_budget(bounds(graph, frames), "nvme_main", 8, 4096)
    entry_source = Path("drivers/nvme/cpu/x86_64/driver_start.S")
    entry_object = target / "driver_start.obj"
    user_start(port, entry_source, entry_object, "driver_start", "nvme_main")
    sources.insert(0, entry_source)
    objects.insert(0, entry_object)
    exe = target / "driver.exe"
    link(port, "nvme", sources, objects, ["/entry:driver_start", "/nodefaultlib", "/fixed",
                   "/base:0x40000000", "/subsystem:native", "/timestamp:0",
                   "/stack:4096,4096", "/out:" + str(exe)])
    data = exe.read_bytes()
    check_pe(data, port.cpu, "driver")
    pe, = unpack_from("<I", data, 60)
    opt = pe + 24
    entry, = unpack_from("<I", data, opt + 16)
    section = opt + 240
    size, rva, raw, offset = unpack_from("<IIII", data, section + 8)
    if (unpack_from("<H", data, pe + 6)[0] != 1 or data[section:section+8] != b".text\0\0\0"
            or rva != 4096 or not 0 < size <= min(raw, 4096) or offset + raw > len(data)
            or entry != rva or any(data[opt+112:section])):
        raise ValueError("Driver must be one private static RX page")
    code = ",".join(map(str, data[offset:offset+size]))
    (work / "driver_image.h").write_text(
        f"enum {{ DRIVER_ENTRY = {entry-rva} }};\nstatic const uint8_t driver_code[] = {{{code}}};\n")


def arm_checkpoint(port, work, invalid):
    from hal.tools.arm_stack import arm_objects
    flags = port.cpu.flags()
    if invalid:
        flags.append("-DTEST_INVALID_HANDOFF")
    objects = arm_objects(port, work, port.sources(), flags)
    image = work / ("invalid.efi" if invalid else "checkpoint.efi")
    link(port, "efi", port.sources(), objects, ["/machine:arm64", "/subsystem:efi_application",
                   "/entry:efi_main", "/nodefaultlib", "/base:0x41000000",
                   "/timestamp:0", "/out:" + str(image)])
    publish(port, image)


def compile_image(port, work):
    sources = prepare_assembly(port, work, port.sources())
    build_driver(port, work)
    flags = port.cpu.flags()
    objects, final, frames = checked_objects(port.cpu, work, sources, flags, "-Os", ASM)
    check_kernel_stack(port.cpu.stack, final, frames)

    # The linker resolves references between our objects and writes a PE32+
    # image. Choose the EFI subsystem and our own entry instead of CRT startup.
    # Suppress the link timestamp so identical inputs can compare byte for byte.
    image = work / "monitor.efi"
    link(port, "efi", port.sources(), objects, ["/subsystem:efi_application", "/entry:efi_entry", "/nodefaultlib",
                              "/base:0x100000", "/timestamp:0", "/out:" + str(image)])
    # Only publish after a successful link. The temporary directory lives
    # under .build so a failed attempt leaves the previous EFI file intact.
    publish(port, image)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--negative", action="store_true", help="also build the invalid Arm handoff")
    args = parser.parse_args()
    port = selected()
    if args.negative and port.platform != "virt":
        parser.error("invalid handoff requires aarch64/virt")
    os.chdir(ROOT)
    port.output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=port.output) as directory:
        if port.platform == "virt":
            arm_checkpoint(port, Path(directory), False)
        else:
            compile_image(port, Path(directory))
    if args.negative:
        with tempfile.TemporaryDirectory(dir=port.output) as directory:
            arm_checkpoint(port, Path(directory), True)
