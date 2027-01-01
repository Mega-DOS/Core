"""tools/build/guest_sources.py | Classify guest translation units for the two CPU builds.

Paths are repository-relative. Portable C may use common declarations but
must work without native instructions or knowledge of target state. Include
dependencies count too. See ../../docs/tools/README.md for the build checks.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

# Check these on both CPUs and exercise them on the host before wiring
# them into a live startup path or a workstation console.
UNLINKED_PORTABLE = (
    "microkernel/handoff.c", "microkernel/placement.c",
    "microkernel/kernel_image.c",
    "executive/lib/client/arena.c",
    "executive/lib/display/bitmap.c", "executive/lib/display/workstation.c",
    "tui/lib/field.c", "tui/lib/tui.c",
)

PORTABLE = (
    "hal/firmware/uefi/map.c", "hal/firmware/uefi/route.c",
    "microkernel/memory.c", "microkernel/frame_pool.c", "microkernel/frames.c", *UNLINKED_PORTABLE,
    "executive/lib/display/text.c", "executive/lib/display/font.c",
    "drivers/nvme/nvme.c", "drivers/gpt/gpt.c",
    "microkernel/process.c",
    "hal/input/keys.c",
    "monitor/buffers/buffers.c",
    "monitor/buffers/hex.c",
    "monitor/io/format.c",
    "monitor/run/lifecycle.c",
    "monitor/buffers/commands.c",
    "monitor/storage/checks.c",
    "monitor/monitor.c",
    "monitor/run/program.c",
    "monitor/io/stream.c",
    "monitor/io/transfer.c",
)

# Each exception names the owner, the dependency and the change that removes
# it. Native implementations stay with their port even after common code moves.
_STREAM_CALL = (
    "Unprivileged CPU support",
    "test/guest/x86_64/streams.h binds r8 and uses x86 int 0x81 for stream calls.",
    "Move raw call entry into native support and compile the caller for both CPUs.",
)

EXCEPTIONS = {
    "test/guest/x86_64/abi/probe.S": (
        "Q35 ABI fixture", "Implements the independent caller and mock firmware tables.",
        "Keep the raw GO test specific to the selected CPU.",
    ),
    "test/guest/x86_64/abi/exchange.c": (
        "Q35 ABI fixture", "Exchanges LP64 arguments with x64 assembly.",
        "Keep the witness separate from the images it measures.",
    ),
    "microkernel/cpu/x86_64/kernel_start.S": (
        "Microkernel", "Receives QMD0 after the x64 stack switch.",
        "Keep the first instruction with its kernel port.",
    ),
    "drivers/nvme/cpu/x86_64/driver_start.S": (
        "x64 user ABI", "Enters native driver C with an aligned stack.",
        "Keep startup with the driver's CPU support.",
    ),
    "hal/firmware/uefi/x86_64/efi.S": (
        "UEFI adapter and x64 CPU",
        "Bridges System V and Microsoft x64 calls.",
        "Keep firmware calls native to each target.",
    ),
    "hal/firmware/uefi/loader.c": (
        "UEFI adapter",
        "Uses 64-bit UEFI layouts and the selected board table and CPU halt path.",
        "Keep the selected firmware entry contracts on both CPUs.",
    ),
    "hal/firmware/uefi/aarch64/efi.S": (
        "AArch64 UEFI adapter", "Uses X16 for table dispatch and preserves X30.",
        "Keep the native dispatch stubs with their firmware calling convention.",
    ),
    "hal/cpu/aarch64/takeover.S": (
        "AArch64 CPU", "Masks exceptions, installs SP from X2 and enters native C.",
        "Keep the stack switch with its Arm assembly proof.",
    ),
    "hal/cpu/aarch64/protect.S": (
        "AArch64 CPU", "Installs an EL1 root, exception stack and checked SVC return.",
        "Keep vectors, barriers and banked registers with the Arm CPU.",
    ),
    "hal/cpu/aarch64/protection.c": (
        "AArch64 CPU", "Builds the 4 KiB A53 walk and probes EL1 and EL0 access.",
        "Keep page formats and translation instructions with this CPU.",
    ),
    "hal/board/virt/retire.c": (
        "Arm virt board", "Stops the pinned PCI NVMe function through inherited MMIO.",
        "Keep the ECAM route and containment checks with this board.",
    ),
    "hal/board/virt/binding.c": (
        "Arm virt board", "Requires a UEFI-backed tree and an unclaimed PL011 page.",
        "Keep selection and ownership of the inherited console with this board.",
    ),
    "hal/board/virt/tree.c": (
        "Arm virt board", "Decodes virt device tree bindings, PL011, flash and clock resources.",
        "Keep compatible device selection with the board using those resources.",
    ),
    "hal/board/virt/start.c": (
        "Arm virt board", "Checks the NVMe fixture and discovered memory, then polls PL011.",
        "Keep board-specific discovery and serial evidence with the board.",
    ),
    "drivers/nvme/cpu/x86_64/support.c": (
        "x64 user ABI", "Uses MFENCE, PAUSE and the INT 80h exit gate.",
        "Keep the instructions in the separately linked user library.",
    ),
    "drivers/nvme/cpu/aarch64/support.c": (
        "AArch64 user ABI probe", "Uses DMB SY, YIELD and a provisional SVC 0 binding.",
        "Keep support native. Verify the exit binding before any Arm user launch.",
    ),
    "hal/cpu/x86_64/execution.c": (
        "x64 CPU",
        "Owns the native frame, selector checks, diagnostics, driver entry and probe instructions.",
        "The native adapter and embedded driver image must match the selected CPU.",
    ),
    "hal/cpu/x86_64/takeover.S": (
        "x64 CPU",
        "Enters the kernel with a clean stack from RDX and no return slot.",
        "Keep the x64 stack switch and its proof together.",
    ),
    "hal/board/q35/interrupt/timer.c": (
        "Q35 board",
        "Arms and cancels the local APIC one-shot timer.",
        "Timer register programming stays on the board.",
    ),
    "hal/cpu/x86_64/entry.S": (
        "x64 CPU",
        "Installs x86 descriptors and saves the interrupt frame.",
        "Descriptor loads and interrupt entry remain native CPU operations.",
    ),
    "hal/cpu/x86_64/handoff.S": (
        "x64 CPU",
        "GO disables interrupts, replaces RSP and jumps via RDI.",
        "The final stack switch and branch belong to the native CPU.",
    ),
    "hal/board/q35/console/keyboard.c": (
        "Q35 board",
        "Drives the i8042 through x86 I/O ports 0x60 and 0x64.",
        "Keep port access on this board. The scan decoder is already separate.",
    ),
    "hal/board/q35/dma/nvme_binding.c": (
        "Q35 board",
        "Checks the Q35 identity-mapped reservations and assigns NVMe slot rights.",
        "Keep the physical grant private to the Q35 CPU and VT-d writers.",
    ),
    "hal/board/q35/dma/nvme_probe.c": (
        "Q35 board",
        "Tests NVMe DMA with x86 fences under firmware mappings or the live Q35 device window.",
        "Keep this DMA proof specific to the Q35 requester and remapper.",
    ),
    "hal/cpu/x86_64/protection.c": (
        "x64 CPU and Q35 board",
        "Installs x86 descriptors and maps Q35 windows for driver calls and terminal takeover.",
        "Keep page table and descriptor formats with the CPU.",
    ),
    "hal/cpu/x86_64/cpu.c": (
        "x64 CPU", "Validates CPUID, MSRs and four-level paging before flushing tables.",
        "Native register encodings and cache maintenance stay with the CPU.",
    ),
    "hal/cpu/x86_64/layout.c": (
        "x64 CPU",
        "Builds the 4 KiB user leaves and checks the saved x64 return frame.",
        "Keep paging geometry and IRETQ validation with the CPU port.",
    ),
    "hal/cpu/x86_64/window.c": (
        "x64 CPU", "Walks four-level x86 page tables and sets MMIO access bits.",
        "Keep descriptors and transient page ownership in the CPU adapter.",
    ),
    "hal/board/q35/dma/dmar.c": (
        "Q35 board", "Matches the single root bus and QEMU's synthetic I/O APIC scope.",
        "Keep the supported PCI hierarchy and reservation policy with the board.",
    ),
    "hal/board/q35/dma/vtd_layout.c": (
        "Q35 board", "Restricts legacy VT-d registers to the noncoherent QEMU profile.",
        "Keep remapping capabilities with the board that owns the DMA contract.",
    ),
    "hal/board/q35/pci/msix.c": (
        "Q35 board", "The QEMU capability policy excludes MSI-X from two register pages.",
        "Keep the allowlist and grant geometry with the Q35 board.",
    ),
    "hal/board/q35/interrupt/apic.c": (
        "Q35 board", "Owns the live xAPIC, I/O APIC and PIC registers.",
        "Keep the physical interrupt routes with the board that masks them.",
    ),
    "hal/board/q35/interrupt/madt.c": (
        "Q35 board", "Checks the MADT for the single CPU and legacy IRQ wiring.",
        "Keep topology restrictions with the Q35 interrupt controller.",
    ),
    "hal/board/q35/pci/bar.c": (
        "Q35 board", "Checks PCI BAR sizing and conflicts with Q35 address ranges.",
        "Keep board apertures on Q35 when sharing PCI field decoding.",
    ),
    "hal/board/q35/console/resources.c": (
        "Q35 board", "Matches FADT reset and optional SPCR fields to the designated ISA devices.",
        "Keep console authorization and reset allowlists with the board.",
    ),
    "hal/board/q35/discovery.c": (
        "Q35 board",
        "Reconciles Q35 PCIEXBAR and the PC memory layout with ACPI and UEFI.",
        "Keep decoder and firmware agreement checks with the board.",
    ),
    "hal/board/q35/devices.c": (
        "Q35 board",
        "Uses PCI configuration ports and checks the Q35 host bridge.",
        "Discovery and device takeover remain board operations.",
    ),
    "hal/board/q35/console/serial.c": (
        "Q35 board and x64 CPU",
        "Checks 16550A register semantics and binds console routes and reset on Q35.",
        "UART and reset ports stay on the board.",
    ),
    "hal/cpu/x86_64/switch.S": (
        "x64 CPU",
        "Exchanges x64 frames and writes the Q35 xAPIC EOI pointer on stale ticks.",
        "The CPU owns native frames. Q35 supplies the mapped 32-bit EOI register.",
    ),
    "hal/board/q35/console/video.c": (
        "Q35 board",
        "Checks the measured VGA BAR against Q35 ECAM, chipset limits and NVMe.",
        "Keep aperture checks on the board when sharing surface geometry checks.",
    ),
    "hal/board/q35/dma/vtd.c": (
        "Q35 board",
        "Programs Intel VT-d tables and requests CPU cache maintenance.",
        "Remapping stays with the board.",
    ),
    "microkernel/start.c": (
        "Q35 bootstrap",
        "Requires the armed monitor, board console, x64 protection and Q35 DMA proof.",
        "Keep the Q35 startup sequence separate from shared physical accounting.",
    ),
    "monitor/storage/disk.c": (
        "Monitor boot identity and Q35/OVMF route",
        "Matches the observed PCI requester to the Q35 boot route.",
        "Keep the board-specific path binding out of the common GPT validator.",
    ),
    "hal/cpu/x86_64/presentation.c": (
        "x64 CPU",
        "Defines the native PE entry ABI and renders x64 register copies and faults.",
        "Keep the image profile and diagnostics with the selected CPU.",
    ),
    "hal/board/q35/evidence.c": (
        "Q35 board",
        "Displays Q35 RAM, controller and VT-d evidence recorded at startup.",
        "Board-specific evidence stays with the board.",
    ),
    "test/guest/examples/copy.c": _STREAM_CALL,
    "test/guest/examples/count.c": _STREAM_CALL,
    "test/guest/x86_64/start.S": (
        "Unprivileged x64 CPU support",
        "Receives RDI/RSI, calls native C and exits via int 0x80.",
        "Program entry and exit stubs remain native to each CPU ABI.",
    ),
    "test/guest/probes/arena.c": _STREAM_CALL,
    "test/guest/probes/grid.c": _STREAM_CALL,
    "test/guest/probes/pause.c": _STREAM_CALL,
    "test/guest/probes/probe.c": _STREAM_CALL,
    "test/guest/probes/producer.c": _STREAM_CALL,
}
