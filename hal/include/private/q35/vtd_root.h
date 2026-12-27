// hal/include/private/q35/vtd_root.h  |  Observe a legacy VT-d root on Q35.
//
// Check live registers against the expected page at each transfer boundary.
// See hal/docs/dma.md for the separate drain and device proof.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#pragma once
#include "q35/machine.h"

// The caller identity maps the chipset window. These
// volatile loads and stores access hardware, not firmware services.
enum {
    VERSION = 0, CAP = 8, ECAP = 0x10, COMMAND = 0x18, STATUS = 0x1c,
    ROOT = 0x20, CONTEXT = 0x28, FAULTS = 0x34, FAULT_CONTROL = 0x38,
    READ = 1, WRITE = 2, BOTH = READ | WRITE
};
static const uint32_t SET_ROOT = 1u << 30, TRANSLATE = 1u << 31;
#define REG32(offset) (*(volatile uint32_t *)(unit->base + (offset)))
#define REG64(offset) (*(volatile uint64_t *)(unit->base + (offset)))

static bool empty_root(const uint64_t *table) {
    for (unsigned i = 0; i < 512; ++i)
        if (table[i]) return false;
    return true;
}

static inline bool vtd_active(const struct vtd_unit *unit, const uint64_t *root) {
    return REG32(STATUS) == (SET_ROOT | TRANSLATE) && REG64(ROOT) == (uintptr_t)root
        && !REG32(FAULTS) && !(REG64(unit->fault + 8) >> 63);
}

static inline bool vtd_idle(const struct dma_proof *proof, const uint64_t *expected) {
    const struct vtd_unit *unit = &proof->unit;
    // Match both previously observed fault SIDs to the live PCI binding.
    // QEMU latches IP (bit 30) after the deliberate faults even when both
    // records have been cleared. Delivery must still be masked.
    return (uint16_t)proof->outside.info == proof->requester
        && (uint16_t)proof->revoked.info == proof->requester
        && vtd_active(unit, expected) && empty_root(expected)
        && !(REG64(CONTEXT) >> 63) && !(REG64(unit->iotlb) >> 63)
        && (REG32(FAULT_CONTROL) & ~(1u << 30)) == (1u << 31);
}
