// hal/test/board/q35/test_binding.c  |  Check the Q35 NVMe grant without touching hardware.
//
// Fixture addresses stand for separate reserved RAM pages. QMP reads the
// programmed CPU and VT-d tables independently. See hal/docs/driver-dma.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include <assert.h>
#include "q35/nvme_binding.h"

int main(void) {
    const uintptr_t queues = 0x180000, report = 0x190000;
    struct nvme_binding binding;

    assert(q35_nvme_binding(queues, report, false, &binding));
    assert(binding.pages[NVME_ADMIN_SUBMISSION].frame == 0x180000);
    assert(binding.pages[NVME_ADMIN_SUBMISSION].cpu_write);
    assert(binding.pages[NVME_ADMIN_SUBMISSION].dma == NVME_DMA_READ);
    assert(binding.pages[NVME_ADMIN_COMPLETION].frame == 0x181000);
    assert(!binding.pages[NVME_ADMIN_COMPLETION].cpu_write);
    assert(binding.pages[NVME_ADMIN_COMPLETION].dma == NVME_DMA_WRITE);
    assert(!binding.pages[NVME_IO_SUBMISSION].frame);
    assert(!binding.pages[NVME_IO_COMPLETION].frame);
    assert(binding.pages[NVME_DATA].frame == 0x184000);
    assert(!binding.pages[NVME_DATA].cpu_write);
    assert(binding.pages[NVME_DATA].dma == NVME_DMA_WRITE);
    assert(binding.report == report && binding.report_pages == 1);

    assert(q35_nvme_binding(queues, report, true, &binding));
    assert(binding.pages[NVME_IO_SUBMISSION].frame == 0x182000);
    assert(binding.pages[NVME_IO_SUBMISSION].cpu_write);
    assert(binding.pages[NVME_IO_SUBMISSION].dma == NVME_DMA_READ);
    assert(binding.pages[NVME_IO_COMPLETION].frame == 0x183000);
    assert(!binding.pages[NVME_IO_COMPLETION].cpu_write);
    assert(binding.pages[NVME_IO_COMPLETION].dma == NVME_DMA_WRITE);
    assert(binding.report == report && binding.report_pages == 5);

    // An invalid extent must not overwrite the last valid binding.
    assert(!q35_nvme_binding(0, report, false, &binding));
    assert(!q35_nvme_binding(queues + 1, report, false, &binding));
    assert(!q35_nvme_binding(queues, report + 1, false, &binding));
    assert(!q35_nvme_binding(0x7ffc000, report, true, &binding));
    assert(!q35_nvme_binding(queues, 0x7ffc000, false, &binding));
    assert(!q35_nvme_binding(queues, UINTPTR_MAX, true, &binding));

    // Protect the whole report reservation, even when Identify only maps
    // the first page or an overlap hits only an inactive I/O queue.
    assert(!q35_nvme_binding(queues, 0x182000, false, &binding));
    assert(!q35_nvme_binding(queues, 0x17c000, false, &binding));
    assert(binding.pages[NVME_ADMIN_SUBMISSION].frame == 0x180000);
    assert(binding.report == report && binding.report_pages == 5);

    // The last report page can abut the queues or end at the RAM limit.
    assert(q35_nvme_binding(queues, 0x17b000, true, &binding));
    assert(q35_nvme_binding(queues, 0x7ffb000, true, &binding));
}
