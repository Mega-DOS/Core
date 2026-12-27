// hal/include/private/q35/nvme_binding.h  |  Describe the two grants for one Q35 NVMe launch.
//
// Roles are ordered as slots in the driver's fixed CPU and device windows.
// The report is a separate CPU-only grant. See hal/docs/driver-dma.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#pragma once
#include "q35/board.h"
#include <md/drivers/nvme.h>
#include <md/hal/stage0.h>

// Each slot has the same backing page in both views. Only the CPU view
// starts with the BAR pages and ends with the driver's private report.
enum nvme_slot {
    NVME_ADMIN_SUBMISSION = 0,
    NVME_ADMIN_COMPLETION = 1,
    NVME_IO_SUBMISSION = 2,
    NVME_IO_COMPLETION = 3,
    NVME_DATA = 4,
    NVME_DMA_PAGES
};
enum {
    NVME_CPU_DMA_SLOT = NVME_REGISTER_PAGES,
    NVME_CPU_REPORT_SLOT = NVME_CPU_DMA_SLOT + NVME_DMA_PAGES,
    NVME_DEVICE_BASE = 0x20000000,
};

enum nvme_dma_access { NVME_DMA_READ, NVME_DMA_WRITE };
struct nvme_grant_page {
    uintptr_t frame; // Zero leaves a hole in both views.
    bool cpu_write;
    enum nvme_dma_access dma;
};
struct nvme_binding {
    struct nvme_grant_page pages[NVME_DMA_PAGES];
    uintptr_t report;
    unsigned report_pages;
};

// Validate the complete physical reservations before publishing either view.
// On failure the binding remains unchanged.
bool q35_nvme_binding(uintptr_t queues, uintptr_t report, bool for_read, struct nvme_binding *binding);
