// hal/include/private/q35/dma.h  |  Private contract for the Q35 DMA bindings.
//
// Each buffer owns a whole page of the image. Their addresses are also
// physical addresses under both identity maps. See hal/docs/dma.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#pragma once
#include "q35/machine.h"
#include "q35/nvme_binding.h"

struct dma_pages {
    alignas(PAGE) volatile uint32_t submit[PAGE / 4];
    volatile uint32_t complete[PAGE / 4];
    volatile uint8_t answer[PAGE], guard[PAGE];
};
static_assert(sizeof(struct dma_pages) == 4 * PAGE);

void enable_probe_master(const struct machine *state);
uint16_t stop_nvme(const struct machine *state, bool mastering);
void vtd_check_retired(const struct dma_proof *proof);
void vtd_takeover(struct dma_proof *proof, const struct dma_pages *pages);
void prove_takeover(struct machine *state);
void check_takeover(const struct handoff *boot, const struct machine *state);
void report_takeover(const struct machine *state);
void vtd_start(struct dma_proof *proof, const struct dma_pages *pages);
bool vtd_clean(const struct vtd_unit *unit);
bool vtd_denied(const struct dma_proof *proof, struct dma_fault *fault, uintptr_t address);
bool vtd_revoke(const struct dma_proof *proof);
void vtd_retire(const struct dma_pages *pages, const struct dma_proof *proof);

// Single suspended caller on Q35. See docs/driver-dma.md. The HAL
// retains the pages through both CPU unmapping and controller reset.
void driver_dma_start(const struct machine *state, uintptr_t report, bool for_read,
                      struct nvme_binding *binding);
void driver_dma_stop(const struct machine *state);
void quiesce_devices(const struct machine *state);
void driver_grant(const struct dma_proof *proof, uintptr_t report, bool for_read,
                  struct nvme_binding *binding);
void driver_revoke(const struct dma_proof *proof);
