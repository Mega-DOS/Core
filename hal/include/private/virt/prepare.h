// hal/include/private/virt/prepare.h  |  Charge the native table and program pages.
//
// The single CPU supplies stable references and owns the destination
// separately from all inputs. See hal/docs/arm.md.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#pragma once
#include "virt/retire.h"
#include "cpu/aarch64/protection.h"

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

// One cold checkpoint, one set of three native charges. The table's
// original slot and the final map remain unchanged across both attempts.
struct virt_program {
    volatile uint64_t pages[ARM_PARTS];
};

static inline bool virt_program_ready(const struct virt_inventory *source,
                                      const struct virt_references *refs,
                                      const struct virt_program *job) {
    struct user_layout l;
    if (!arm_program_layout(source->claims->candidate, &l)
        || job->pages[ARM_CODE] != l.text || job->pages[ARM_RECORD] != l.record
        || job->pages[ARM_STACK] != l.stack) return false;
    for (unsigned i = 0; i < ARM_PARTS; ++i)
        if (!virt_available(source, job->pages[i], refs)) return false;
    return true;
}

static inline bool virt_reserve_program(const struct virt_inventory *source,
                                        const struct virt_references *refs,
                                        const volatile struct span *native, struct virt_program *job) {
    struct user_layout l;
    if (native->base != source->claims->candidate || native->bytes != PAGE
        || !arm_program_layout(native->base, &l)) return false;
    struct virt_program plan = {{l.text, l.record, l.stack}};
    for (unsigned i = 0; i < ARM_PARTS; ++i)
        if (job->pages[i]) return false;
    if (!virt_program_ready(source, refs, &plan)) return false;
    for (unsigned i = 0; i < ARM_PARTS; ++i) job->pages[i] = plan.pages[i];
    return true;
}

// The no-grant A5 fixture has the same 48-byte MDLP header as Process.
// Its fixed minimum and maximum count only the three program pages.
static const uint64_t virt_record[] = {
    0x00300001504c444dULL, 48, ARM_PARTS * PAGE, ARM_PARTS * PAGE, 0, 0
};
static_assert(sizeof virt_record == 48 && sizeof arm_code == 8);

static inline bool virt_populate(const struct virt_inventory *source,
                                 const struct virt_references *refs, const struct virt_program *job,
                                 enum arm_part part, volatile uint8_t *dest) {
    if ((part != ARM_CODE && part != ARM_RECORD) || !dest || !virt_program_ready(source, refs, job))
        return false;
    const uint8_t *data = part == ARM_CODE ? (const uint8_t *)arm_code : (const uint8_t *)virt_record;
    size_t size = part == ARM_CODE ? sizeof arm_code : sizeof virt_record;
    for (size_t i = 0; i < size; ++i) dest[i] = data[i];
    return true;
}

// Called only after the three zero checks. A failed withdrawal keeps
// the charges intact, including on rollback before sealing.
static inline bool virt_finish_program(const struct virt_inventory *source,
                                       const struct virt_references *refs,
                                       struct virt_program *job, enum arm_view from) {
    if (!virt_program_ready(source, refs, job) || !arm_program(job->pages, from, ARM_EMPTY))
        return false;
    for (unsigned i = 0; i < ARM_PARTS; ++i) job->pages[i] = 0;
    return true;
}
