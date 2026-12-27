// hal/board/q35/dma/nvme_binding.c  |  Assign the backing pages and rights for a Q35 NVMe launch.
//
// CPU and VT-d page-table writers consume the same role description.
// The native driver only knows its fixed window. See hal/docs/driver-dma.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include "q35/nvme_binding.h"

static const struct role {
    bool needs_io;
    bool cpu_write;
    enum nvme_dma_access dma;
} roles[NVME_DMA_PAGES] = {
    [NVME_ADMIN_SUBMISSION] = {.cpu_write = true, .dma = NVME_DMA_READ},
    [NVME_ADMIN_COMPLETION] = {.dma = NVME_DMA_WRITE},
    [NVME_IO_SUBMISSION] = {.needs_io = true, .cpu_write = true, .dma = NVME_DMA_READ},
    [NVME_IO_COMPLETION] = {.needs_io = true, .dma = NVME_DMA_WRITE},
    [NVME_DATA] = {.dma = NVME_DMA_WRITE},
};

static bool ram_extent(uintptr_t base, unsigned bytes) {
    return base >= PAGE && !(base & (PAGE - 1)) && base <= RAM_BYTES - bytes;
}

bool q35_nvme_binding(uintptr_t queues, uintptr_t report, bool for_read, struct nvme_binding *binding) {
    // Both reservations live in the identity-mapped image. Validate the
    // whole report reservation even when only its first page is visible.
    const unsigned queue_bytes = NVME_DMA_PAGES * PAGE, report_bytes = NVME_REPORT_PAGES * PAGE;
    if (!ram_extent(queues, queue_bytes) || !ram_extent(report, report_bytes)
        || (queues < report + report_bytes && report < queues + queue_bytes))
        return false;
    binding->report = report;
    binding->report_pages = for_read ? NVME_REPORT_PAGES : 1;
    for (unsigned i = 0; i < NVME_DMA_PAGES; ++i) {
        const struct role *role = &roles[i];
        binding->pages[i] = (struct nvme_grant_page){
            .frame = !for_read && role->needs_io ? 0 : queues + i * PAGE,
            .cpu_write = role->cpu_write,
            .dma = role->dma,
        };
    }
    return true;
}
