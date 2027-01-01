"""tools/build/ports.py  |  Select one CPU and board before building or booting.

CPU support for an object file does not imply firmware or board support.
Keep the supported boots explicit. See ../../docs/tools/README.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from dataclasses import dataclass
import os
from pathlib import Path
from struct import unpack_from

ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT / ".build"


@dataclass(frozen=True)
class CPU:
    arch: str
    machine: int
    sources: tuple
    stack: int

    def compiler(self):
        if self.arch == "x86_64":
            return [os.getenv("CLANG", "clang"), "--target=x86_64-unknown-none-elf"]
        return [os.getenv("CLANG", "clang"), f"--target={self.arch}-pc-windows-msvc"]

    def flags(self, *, standalone_header=False):
        native = ["-fpie", "-fdirect-access-external-data", "-fno-addrsig", "-fno-ident",
                  "-fomit-frame-pointer", "-fsigned-char"] if self.arch == "x86_64" else []
        if self.arch == "x86_64" and not standalone_header:
            from tools.build.x86_native import MODEL
            native.extend(["-include", str(MODEL)])
        return [*native, "-std=c23", f"-DMD_STACK_BYTES={self.stack}", "-ffreestanding",
                "-mno-red-zone", "-mgeneral-regs-only", "-fno-stack-protector",
                "-fno-asynchronous-unwind-tables", "-fno-unwind-tables",
                "-fno-jump-tables", "-fno-optimize-sibling-calls", "-Wall", "-Wextra", "-Werror"]


CPUS = {
    "x86_64": CPU("x86_64", 0x8664, (
        "hal/firmware/uefi/x86_64/efi.S", "hal/cpu/x86_64/takeover.S", "hal/cpu/x86_64/entry.S",
        "hal/cpu/x86_64/switch.S", "hal/cpu/x86_64/handoff.S", "hal/cpu/x86_64/cpu.c",
        "hal/cpu/x86_64/window.c", "hal/cpu/x86_64/layout.c", "hal/cpu/x86_64/execution.c", "hal/cpu/x86_64/presentation.c",
        "hal/cpu/x86_64/protection.c", "microkernel/cpu/x86_64/kernel_start.S",
    ), 16384),
    "aarch64": CPU("aarch64", 0xaa64, (
        "hal/firmware/uefi/aarch64/efi.S", "hal/cpu/aarch64/takeover.S",
        "hal/cpu/aarch64/protect.S", "hal/cpu/aarch64/protection.c",
    ), 16384),
}
PLATFORMS = {"x86_64": "q35", "aarch64": "virt"}
BOARDS = {
    "q35": (
        "hal/firmware/uefi/route.c", "hal/board/q35/devices.c", "hal/board/q35/pci/bar.c",
        "hal/board/q35/interrupt/apic.c", "hal/board/q35/interrupt/madt.c",
        "hal/board/q35/pci/msix.c", "hal/board/q35/dma/dmar.c", "hal/board/q35/dma/vtd_layout.c",
        "hal/board/q35/discovery.c", "hal/board/q35/console/resources.c",
        "hal/board/q35/interrupt/timer.c", "hal/board/q35/evidence.c",
        "hal/board/q35/console/video.c", "hal/board/q35/console/serial.c",
        "hal/board/q35/console/keyboard.c", "hal/board/q35/dma/nvme_probe.c",
        "hal/board/q35/dma/nvme_binding.c",
        "hal/board/q35/dma/vtd.c",
    ),
    "virt": (
        "hal/board/virt/start.c", "hal/board/virt/binding.c", "hal/board/virt/tree.c",
        "hal/board/virt/retire.c",
    ),
}
UEFI = ("hal/firmware/uefi/loader.c", "hal/firmware/uefi/map.c")
# Selected for both CPU and board independently of their native entry
# points. The inventory tracks remaining Stage 0 dependencies in these units.
CORE = ("microkernel/memory.c", "microkernel/frame_pool.c", "microkernel/frames.c",
        "executive/lib/display/text.c", "executive/lib/display/font.c", "hal/input/keys.c", "microkernel/start.c", "microkernel/process.c",
        "monitor/io/format.c", "monitor/run/lifecycle.c", "monitor/buffers/commands.c", "monitor/storage/checks.c",
        "monitor/monitor.c", "monitor/io/stream.c", "monitor/io/transfer.c", "monitor/buffers/buffers.c",
        "monitor/buffers/hex.c", "monitor/storage/disk.c", "drivers/gpt/gpt.c", "monitor/run/program.c")


@dataclass(frozen=True)
class Port:
    cpu: CPU
    platform: str

    @property
    def output(self):
        return BUILD / f"{self.cpu.arch}-{self.platform}"

    def sources(self):
        # Arm stops after controller shutdown and protected EL1 return.
        shared = CORE if self.platform == "q35" else ("microkernel/memory.c", "executive/lib/display/font.c")
        return sorted(Path(p) for p in shared + UEFI + self.cpu.sources + BOARDS[self.platform])

    def assembly_flags(self, source):
        from tools.build.headers import checked_flags
        return checked_flags(source, self.cpu.arch, self.cpu.compiler())


def selected(*, q35_only=False):
    arch = os.getenv("ARCH", "x86_64")
    board = os.getenv("PLATFORM", "q35")
    if PLATFORMS.get(arch) != board:
        raise SystemExit(f"Unsupported CPU/board pair {arch}/{board}")
    if q35_only and board != "q35":
        raise SystemExit(f"{arch}/{board}: monitor and user programs are Q35 only")
    return Port(CPUS[arch], board)


def check_object(source, cpu, obj):
    # A regular COFF file starts with a 20-byte header. Read the machine
    # word from the output independently of the command that produced it.
    with obj.open("rb") as stream:
        header = stream.read(20)
    actual = int.from_bytes(header[:2], "little")
    if len(header) != 20 or actual != cpu.machine:
        raise ValueError(f"{source} for {cpu.arch}: COFF machine {actual:#06x}, expected {cpu.machine:#06x}")
    if cpu.arch == "x86_64":
        from tools.build.x86_native import check_native
        check_native(obj.read_bytes(), source)


def pe_header(data, cpu, unit):
    # Verify the machine in the linked bytes before any image is embedded,
    # published or offered to firmware. The DOS header locates the PE header.
    if data[:2] == b"MZ" and len(data) >= 64:
        pe, = unpack_from("<I", data, 60)
        if (pe + 24 <= len(data) and data[pe:pe+4] == b"PE\0\0"
                and unpack_from("<H", data, pe + 4)[0] == cpu.machine):
            return pe
    raise ValueError(f"{unit}: expected {cpu.arch} PE image")


def check_pe(data, cpu, unit):
    # Internal link products, including firmware, still carry the build marker.
    from tools.build.x86_native import ABI
    pe_header(data, cpu, unit)
    if cpu.arch == "x86_64" and data[0x24:0x34] != ABI:
        raise ValueError(f"{unit}: incompatible native ABI")


def check_program(data, cpu, unit):
    # Only the final monitor upload uses the ordinary program record.
    from tools.build.program import PE_OFFSET, PROGRAM_RECORD, SUBSYSTEM
    pe = pe_header(data, cpu, unit)
    if (cpu.arch != "x86_64" or pe != PE_OFFSET or len(data) < pe + 24 + 240
            or unpack_from("<4H", data, 2) != (pe-32, 1, 0, 4)
            or data[0x24:0x34] != bytes(16) or data[pe-64:pe-56] == b"Mega-DOS"
            or data[pe-32:pe] != PROGRAM_RECORD
            or unpack_from("<H", data, pe + 24 + 68)[0] != SUBSYSTEM):
        raise ValueError(f"{unit}: incompatible program ABI")


def check_efi(data, cpu, unit):
    check_pe(data, cpu, unit)
    pe, = unpack_from("<I", data, 60)
    sections, = unpack_from("<H", data, pe + 6)
    size, = unpack_from("<H", data, pe + 20)
    opt = pe + 24
    table = opt + size
    if (size < 112 or table + 40 * sections > len(data)
            or unpack_from("<H", data, opt)[0] != 0x20b
            or unpack_from("<H", data, opt + 68)[0] != 10):
        raise ValueError(f"{unit}: expected {cpu.arch} PE32+ EFI application")
    # The entry must name initialized executable bytes of the selected
    # file, never alignment padding or a writable data page.
    entry, = unpack_from("<I", data, opt + 16)
    width = 4 if cpu.arch == "aarch64" else 1
    for sh in range(table, table + 40 * sections, 40):
        length, rva, raw, offset = unpack_from("<IIII", data, sh + 8)
        flags, = unpack_from("<I", data, sh + 36)
        if (rva and rva <= entry and entry + width <= rva + min(length, raw)
                and table + 40 * sections <= offset and offset + raw <= len(data)
                and flags & 0xa0000000 == 0x20000000
                and entry % width == 0):
            return
    raise ValueError(f"{unit}: invalid {cpu.arch} EFI entry")


def publish(port, image):
    verify = check_efi if image.suffix == ".efi" else check_program
    verify(image.read_bytes(), port.cpu, image.name)
    path = port.output / image.name
    image.replace(path)
    # Keep traditional terminal paths for the original Q35 port only.
    # Replace the link atomically. A runner reads the selected path directly.
    if (port.cpu.arch, port.platform) == ("x86_64", "q35"):
        alias = image.parent / (image.name + ".link")
        alias.symlink_to(path.relative_to(BUILD))
        alias.replace(BUILD / image.name)
    print(f"Built {path.relative_to(ROOT)}")
