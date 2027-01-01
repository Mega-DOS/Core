// hal/include/private/virt/prepare.h  |  Prepare an owned copy of one Arm page.
//
// Caller owns the copy separately from all inputs and supplies stable,
// complete references for that storage. No guest caller or physical
// mapping. See hal/docs/arm.md.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#pragma once
#include "virt/retire.h"

struct virt_page_copy {
    uint8_t bytes[PAGE];
    uintptr_t page;  // Physical label, never a pointer to the destination.
};

struct virt_references {
    const struct span *holds;      // Page ranges, including retained CPU aliases.
    size_t count;
    const struct span *transfers;  // Possible RAM targets in bytes, after translation.
    size_t pending;
};

// A missing inventory vetoes the copy. Cover the entire bank for an
// unresolved transfer. A stopped controller cannot supply this inventory.
static inline bool virt_prepare_copy(const struct handoff *boot, uintptr_t record,
                                     const struct memory_profile *profile,
                                     const struct virt_claims *claims, uintptr_t page,
                                     const struct virt_references *refs,
                                     struct virt_page_copy *copy) {
    uint32_t index;
    if (!copy || !refs || (refs->pending && !refs->transfers) || refs->pending > RAM_BYTES / PAGE
        || !virt_page_index(boot, record, profile, claims, page, refs->holds, refs->count, &index))
        return false;
    struct span bank = profile->banks[0];
    if (copy->page != bank.base + (uintptr_t)index * PAGE) return false;
    for (size_t i = 0; i < refs->pending; ++i) {
        // A transfer can straddle either edge by one byte. Subtract
        // only the smaller base to avoid wrapping either end address.
        struct span s = refs->transfers[i];
        if (!s.bytes || s.bytes > bank.bytes || s.base < bank.base
            || s.base - bank.base > bank.bytes - s.bytes
            || (s.base < page ? page - s.base < s.bytes : s.base - page < PAGE)) return false;
    }
    // Finish all checks before the first store. Never follow the label.
    volatile uint8_t *bytes = copy->bytes;
    for (size_t i = 0; i < PAGE; ++i) bytes[i] = 0;
    return true;
}
