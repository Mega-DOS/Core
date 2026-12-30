"""test/q35/coverage.py  |  Declare the names required for each Q35 run.

Keep this inventory independent of scenario execution so an omitted boot
cannot silently shrink the suite. See docs/test/regression.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

BILLY = (
    "billy-place", "billy-patch", "go", "go-suspended", "go-uart-refusal",
    "go-page-end", "go-overflow", "go-missing-address", "go-extra-words",
    "go-malformed-address", "billy-auto", "billy-patched",
)
DMA = (
    "dma-takeover", "dma-isolation", "iommu-missing", "iommu-no-dma-drain", "iommu-no-dma-translation",
    "iommu-device-iotlb", "iommu-scalable-mode",
)
NATIVE = (
    "frames-serial", "frames-vga", "native-abi", "program-streams", "arena-serial", "arena-vga",
    "cpu-no-nx", "cpu-no-clflush", "cpu-no-sep", "cpu-no-syscall",
    "cpu-no-sse2", "cpu-westmere", "native-execution", "storage-changed-entry-crc",
)
REQUIRED = (
    *BILLY,
    "serial-startup",
    "pci-extra-xhci", "pci-second-nvme", "pci-unsupported-bridge", "pci-nvme-extra-decoder",
    "spcr-com1", "spcr-com2-refusal", "no-com1-vga", "no-com1-headless",
    "vga-startup", "vga-unsupported-window", "keyboard-manual", "named-buffers",
    "no-keyboard", "com1-recovery", "com1-artifacts",
    *DMA, *NATIVE,
    "moved-3-2", "moved-1-4", "moved-3-4", "moved-1-2", "alternate-storage",
)


def inventory_for(profile, required=REQUIRED):
    # QEMU 11 has no dma-drain property. Its caching-mode refusal is
    # separately named and must never count as evidence for the old case.
    if profile == "qemu11":
        return tuple("iommu-caching-mode" if name == "iommu-no-dma-drain" else name
                     for name in required)
    return required


def validate_completed(completed, required=REQUIRED):
    missing = set(required) - set(completed)
    unexpected = set(completed) - set(required)
    if missing or unexpected or len(completed) != len(required):
        raise RuntimeError(f"Q35 scenario coverage incomplete, missing {sorted(missing)}, "
                           f"unexpected {sorted(unexpected)}, completed {len(completed)}/{len(required)}")
