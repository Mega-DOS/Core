// hal/include/private/q35/machine.h  |  Keep the Q35 machine record inside the HAL.
//
// This interface separates the order of startup from the x86 instructions
// that implement it. See hal/docs/README.md for the machine state at each step.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#pragma once
#include <md/hal/console.h>
#include <md/hal/startup.h>
#include <md/drivers/nvme.h>
#include "q35/msix.h"
#include "q35/madt.h"
#include "q35/resources.h"
#include "q35/vtd_layout.h"
#include <md/microkernel/frames.h>
#include <md/hal/surface.h>

// One record per denied device write. Save both halves of the VT-d
// fault before acknowledging it. The monitor cannot read device registers.
struct dma_fault {
    uint64_t address, info;
};

struct dma_proof {
    struct vtd_unit unit;
    uint64_t root, answer;
    struct dma_fault outside, revoked;
    uint8_t requester; // One segment, bus zero. The low byte selects a context.
    uint16_t pci_vendor;
    uint32_t nsid;
    struct nvme_identity controller;
};

// Numeric extents only. Parse their contents before replacing the
// firmware identity map. A zero length means the table was absent.
struct acpi_tables { struct span dmar, madt, fadt, spcr; };

// Startup writes this evidence in stages. CR3 identifies our page-table
// root. nvme_bar is a historical register address, no longer mapped when
// `status` runs. The monitor reads the saved numbers without touching NVMe.
struct machine {
    uint64_t cr3, nvme_bar, nvme_bytes, nvme_cap;
    struct msix_layout msix;
    struct ledger memory;
    struct frame_inventory inventory;
    bool boot_dma_retired;
    struct madt apics;
    struct acpi_tables acpi;
    struct span ecam; // Numeric PCI configuration extent, never a live pointer.
    uint32_t tables, nvme_cc;
    uint16_t pci_before, pci_after;
    struct dma_proof dma;
    uint32_t video_bar;
    uint8_t video_requester; // Zero means no VGA endpoint on this root bus.
    struct surface screen; // Null pixels keep the monitor on serial alone.
};

void bind_console(const struct console_resources *resources);
uint64_t serial_interrupts(void);
// Only the standard 16 MiB QEMU VGA window is eligible on this fixture.
enum { VGA_BYTES = 16 * 1024 * 1024 };
size_t video_span(const struct video_mode *mode, const struct machine *state);
// `regs` samples the running monitor. There is no interrupted user process.
struct registers {
    uintptr_t cr0, cr3, cr4, rsp;
    uint32_t features, extended, physical_bits, line_bytes;
    uint16_t cs;
};
void read_registers(struct registers *regs);
