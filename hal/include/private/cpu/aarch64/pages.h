// hal/include/private/cpu/aarch64/pages.h  |  Identity map for the A53 checkpoint.
//
// Three TTBR0 choices share the image and PL011 mappings. Only the
// temporary root can write the inactive program L3. See hal/docs/arm.md.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#pragma once
#include <md/hal/stage0.h>
#include "cpu/aarch64/protection.h"

enum { ARM_ENTRIES = PAGE / 8 };

// No EL0 permissions. Even the instruction page stays PXN and UXN.
// The guard, the table's own identity address and all other slots
// must be absent. Only the sealed stack needs write permission.
static inline uint64_t arm_program_leaf(const struct user_layout *l, uintptr_t va, enum arm_view view) {
    if (view == ARM_EMPTY || (va != l->text && va != l->record && va != l->stack)) return 0;
    const uint64_t normal = 3 | (1 << 2) | (3 << 8) | (1 << 10) | (3ULL << 53);
    return va | normal | (view == ARM_SEALED && va != l->stack ? 1 << 7 : 0);
}

// The CPU has already withdrawn the program root and invalidated its
// translations. Compare every old entry before changing any of them.
static inline bool arm_program_table(volatile uint64_t *leaf, uintptr_t table,
                                     enum arm_view from, enum arm_view to) {
    struct user_layout l;
    if (!arm_program_layout(table, &l)
        || !((from == ARM_EMPTY && to == ARM_FILL)
             || (from == ARM_FILL && (to == ARM_EMPTY || to == ARM_SEALED))
             || (from == ARM_SEALED && to == ARM_SCRUB)
             || (from == ARM_SCRUB && to == ARM_EMPTY))) return false;
    uintptr_t base = table & ~(ARM_ENTRIES * (uintptr_t)PAGE - 1);
    for (unsigned i = 0; i < ARM_ENTRIES; ++i)
        if (leaf[i] != arm_program_leaf(&l, base + i * PAGE, from)) return false;
    for (unsigned i = 0; i < ARM_ENTRIES; ++i)
        leaf[i] = arm_program_leaf(&l, base + i * PAGE, to);
    for (unsigned i = 0; i < ARM_ENTRIES; ++i)
        if (leaf[i] != arm_program_leaf(&l, base + i * PAGE, to)) return false;
    return true;
}

struct arm_tables {
    alignas(PAGE) uint64_t root[ARM_ENTRIES], low[ARM_ENTRIES];
    uint64_t ram[ARM_ENTRIES], image[ARM_ENTRIES];
    uint64_t io[ARM_ENTRIES], uart[ARM_ENTRIES];
    uint64_t window_root[ARM_ENTRIES], window_low[ARM_ENTRIES];
    uint64_t window_ram[ARM_ENTRIES], window[ARM_ENTRIES];
    uint64_t program_root[ARM_ENTRIES], program_low[ARM_ENTRIES], program_ram[ARM_ENTRIES];
};
static_assert(sizeof(struct arm_tables) == 13 * PAGE);

struct arm_layout {
    uintptr_t base, text, ro, data, data_end, end;
    uintptr_t main_guard, trap_guard, tables, uart, frame;
};

// Decode the linked image's first page without trusting a handoff
// pointer or length. Only this port's three page-separated sections fit.
static inline uint16_t arm_u16(const uint8_t *p) {
    return p[0] | (uint16_t)p[1] << 8;
}

static inline uint32_t arm_u32(const uint8_t *p) {
    return arm_u16(p) | (uint32_t)arm_u16(p + 2) << 16;
}

static inline bool arm_sections(const uint8_t *pe, struct arm_layout *layout) {
    if (!pe || arm_u16(pe) != 0x5a4d) return false;
    size_t off = arm_u32(pe + 60);
    if (off > PAGE - 264 - 3 * 40) return false;
    const uint8_t *header = pe + off, *opt = header + 24;
    // ArmVirt boots this PE32+ file at its preferred address. ImageBase
    // and SizeOfImage are at offsets 24 and 56 of the optional header.
    uint64_t preferred = arm_u32(opt + 24) | (uint64_t)arm_u32(opt + 28) << 32;
    uint32_t bytes = arm_u32(opt + 56);
    if (arm_u32(header) != 0x4550 || arm_u16(header + 4) != 0xaa64
        || arm_u16(header + 6) != 3 || arm_u16(header + 20) != 240
        || arm_u16(opt) != 0x20b || arm_u16(opt + 68) != 10
        || arm_u32(opt + 32) != PAGE || !preferred || preferred != layout->base
        || preferred % PAGE || bytes < PAGE || bytes > 512 * PAGE || bytes % PAGE
        || layout->base > UINTPTR_MAX - bytes) return false;
    static const uint32_t flags[] = {0x60000020, 0x40000040, 0xc0000040};
    uint32_t next = PAGE, start[3], used = 0;
    for (unsigned i = 0; i < 3; ++i) {
        const uint8_t *s = opt + 240 + 40 * i;
        uint32_t size = arm_u32(s + 8);
        if (arm_u32(s + 36) != flags[i] || arm_u32(s + 12) != next
            || !size || size > bytes - next) return false;
        start[i] = next;
        used = next + size;
        next = (used + PAGE - 1) & ~(PAGE - 1);
    }
    if (next != bytes) return false;
    layout->text = layout->base + start[0];
    layout->ro = layout->base + start[1];
    layout->data = layout->base + start[2];
    layout->data_end = layout->base + used;
    layout->end = layout->base + bytes;
    return true;
}

static inline bool arm_inside(uintptr_t base, size_t bytes, uintptr_t start, uintptr_t end) {
    return start <= base && base < end && bytes <= end - base;
}

static inline bool arm_separate(uintptr_t a, size_t size, uintptr_t b, size_t other) {
    return a < b ? size <= b - a : other <= a - b;
}

// QMD0 must fit in actual data, outside both guarded stacks and all
// translation tables. Only then is it safe to read its image claim.
static inline bool arm_handoff(const uint8_t *pe, struct arm_layout *l,
                               const struct handoff *boot, size_t bytes) {
    uintptr_t at = (uintptr_t)boot;
    return boot && bytes == sizeof *boot && !(at % alignof(struct handoff))
        && arm_sections(pe, l) && arm_inside(at, bytes, l->data, l->data_end)
        && arm_separate(at, bytes, l->main_guard, PAGE + STACK_BYTES)
        && arm_separate(at, bytes, l->trap_guard, 2 * PAGE)
        && arm_separate(at, bytes, l->tables, sizeof(struct arm_tables))
        && boot->image == l->base && boot->image_bytes == l->end - l->base;
}

static inline bool arm_entry(volatile uint64_t *slot, uint64_t value, bool build) {
    if (build) *slot = value;
    return *slot == value;
}

// Write and read back each entry before takeover. Afterwards compare
// in place, including all unused slots, without following any pointer
// from a descriptor. Only three tables occur in more than one walk.
static inline bool arm_describe(struct arm_tables *t, const struct arm_layout *l, bool build) {
    enum { MAIN = PAGE + STACK_BYTES, TRAP = 2 * PAGE };
    uintptr_t base = l->base, io = l->uart, main = l->main_guard;
    uintptr_t trap = l->trap_guard, root = l->tables;
    uintptr_t frame = l->frame;
    if (!base || !io || !frame || frame % PAGE || (frame >> 30) != (base >> 30)
        || (frame >> 21) == (base >> 21)
        || (base | io | main | trap | root | l->text | l->ro | l->data | l->end) % PAGE
        || base >= l->text || l->text >= l->ro || l->ro >= l->data || l->data >= l->end
        || (base >> 21) != ((l->end - 1) >> 21) || base >> 39 || io >> 39
        || (base >> 30) == (io >> 30)
        || !arm_inside(main, MAIN, l->data, l->end)
        || !arm_inside(trap, TRAP, l->data, l->end)
        || !arm_inside(root, sizeof *t, l->data, l->end)
        || !arm_separate(main, MAIN, trap, TRAP)
        || !arm_separate(main, MAIN, root, sizeof *t)
        || !arm_separate(trap, TRAP, root, sizeof *t)) return false;

    // 11 selects a table above L3 and a page at L3. AF, UXN and
    // EL1-only throughout. Slot 0 is Device, slot 1 inner-shareable WB.
    const uint64_t page = 3 | (1 << 10) | (1ULL << 54);
    const uint64_t pxn = 1ULL << 53;
    const uint64_t normal = page | (3 << 8) | (1 << 2);
    const uintptr_t table = root | 3;
    for (unsigned i = 0; i < ARM_ENTRIES; ++i) {
        uintptr_t a = (base & ~(512ULL * PAGE - 1)) + i * PAGE;
        uint64_t pte = 0;
        if (base <= a && a < l->end && a != main && a != trap) {
            pte = a | normal;
            if (a < l->text || a >= l->ro) pte |= pxn;
            if (!arm_inside(a, PAGE, main + PAGE, main + MAIN) && a != trap + PAGE)
                pte |= 1 << 7;  // AP[2] makes every non-stack image page read-only.
        }
        uint64_t device = i == (io >> 30) ? table + 4 * PAGE : 0;
        uint64_t image = i == ((base >> 21) & 511) ? table + 3 * PAGE : 0;
        bool ram = i == (base >> 30), extra = i == ((frame >> 21) & 511);
        uint64_t uart = i == ((io >> 12) & 511) ? io | page | pxn | (2 << 8) : 0;
        uint64_t leaf = i == ((frame >> 12) & 511) ? frame | normal | pxn : 0;
        if (!arm_entry(&t->root[i], i ? 0 : table + PAGE, build)
            || !arm_entry(&t->low[i], ram ? table + 2 * PAGE : device, build)
            || !arm_entry(&t->ram[i], image, build)
            || !arm_entry(&t->image[i], pte, build)
            || !arm_entry(&t->io[i], i == ((io >> 21) & 511) ? table + 5 * PAGE : 0, build)
            || !arm_entry(&t->uart[i], uart, build)
            || !arm_entry(&t->window_root[i], i ? 0 : table + 7 * PAGE, build)
            || !arm_entry(&t->window_low[i], ram ? table + 8 * PAGE : device, build)
            || !arm_entry(&t->window_ram[i], extra ? table + 9 * PAGE : image, build)
            || !arm_entry(&t->window[i], leaf, build)
            || !arm_entry(&t->program_root[i], i ? 0 : table + 11 * PAGE, build)
            || !arm_entry(&t->program_low[i], ram ? table + 12 * PAGE : device, build)
            || !arm_entry(&t->program_ram[i], extra ? frame | 3 : image, build)) return false;
    }
    return true;
}

static inline bool arm_pages(struct arm_tables *t, const struct arm_layout *l) {
    return arm_describe(t, l, true);
}

static inline bool arm_tables_match(struct arm_tables *t, const struct arm_layout *l) {
    return arm_describe(t, l, false);
}
