// hal/include/private/virt/prepare.h  |  Charge and prepare one Arm page.
//
// The single CPU supplies stable references and owns the destination
// separately from all inputs. See hal/docs/arm.md.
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

struct virt_inventory {
    const struct handoff *boot;
    uintptr_t record;
    const struct memory_profile *profile;
    const struct virt_claims *claims;
};

// A live transfer with an unknown destination vetoes the whole bank.
// No native requests are issued on the cold Arm checkpoint.
static inline bool virt_available(const struct virt_inventory *source, uintptr_t page,
                                  const struct virt_references *refs) {
    uint32_t index;
    if (!refs || (refs->pending && !refs->transfers) || refs->pending > RAM_BYTES / PAGE
        || !virt_page_index(source->boot, source->record, source->profile, source->claims,
                            page, refs->holds, refs->count, &index))
        return false;
    struct span bank = source->profile->banks[0];
    if (page != bank.base + (uintptr_t)index * PAGE) return false;
    for (size_t i = 0; i < refs->pending; ++i) {
        // A transfer can straddle either edge by one byte. Subtract
        // only the smaller base to avoid wrapping either end address.
        struct span s = refs->transfers[i];
        if (!s.bytes || s.bytes > bank.bytes || s.base < bank.base
            || s.base - bank.base > bank.bytes - s.bytes
            || (s.base < page ? page - s.base < s.bytes : s.base - page < PAGE)) return false;
    }
    return true;
}

// The sole native slot lasts until halt. Never decrement the immutable
// map total or let a second claim replace the first, even after unmap.
static inline bool virt_charge(const struct virt_inventory *source,
                               const struct virt_references *refs, volatile struct span *slot) {
    uintptr_t page = source->claims->candidate;
    if (slot->base || slot->bytes || !virt_available(source, page, refs)) return false;
    slot->base = page;
    slot->bytes = PAGE;
    return true;
}

// Only the board supplies a live mapping, from the checked EL1 window.
// The host fixture uses its own buffer and never dereferences a label.
static inline bool virt_clear(const struct virt_inventory *source, const struct virt_references *refs,
                              const volatile struct span *slot, volatile uint8_t *bytes) {
    uintptr_t page = slot->base;
    if (!bytes || slot->bytes != PAGE || page != source->claims->candidate
        || !virt_available(source, page, refs)) return false;
    for (size_t i = 0; i < PAGE; ++i) bytes[i] = 0;
    return true;
}

static inline bool virt_prepare_copy(const struct handoff *boot, uintptr_t record,
                                     const struct memory_profile *profile,
                                     const struct virt_claims *claims, uintptr_t page,
                                     const struct virt_references *refs,
                                     struct virt_page_copy *copy) {
    struct virt_inventory source = {boot, record, profile, claims};
    if (!copy || copy->page != page || !virt_available(&source, page, refs)) return false;
    for (size_t i = 0; i < PAGE; ++i) ((volatile uint8_t *)copy->bytes)[i] = 0;
    return true;
}
