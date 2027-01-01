// hal/include/private/cpu/aarch64/pages.h  |  Identity map for the A53 checkpoint.
//
// One 2 MiB image window and one PL011 page in distinct 1 GiB windows
// below 512 GiB. No block descriptors or second root. See hal/docs/arm.md.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#pragma once
#include <md/hal/stage0.h>

enum { ARM_ENTRIES = PAGE / 8 };
struct arm_tables {
    alignas(PAGE) uint64_t root[ARM_ENTRIES], low[ARM_ENTRIES];
    uint64_t ram[ARM_ENTRIES], image[ARM_ENTRIES];
    uint64_t io[ARM_ENTRIES], uart[ARM_ENTRIES];
};
static_assert(sizeof(struct arm_tables) == 6 * PAGE);

struct arm_layout {
    uintptr_t base, text, ro, data, data_end, end;
    uintptr_t main_guard, trap_guard, tables, uart;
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

static inline bool arm_pages(struct arm_tables *t, const struct arm_layout *l) {
    enum { MAIN = PAGE + STACK_BYTES, TRAP = 2 * PAGE };
    uintptr_t base = l->base, io = l->uart, main = l->main_guard;
    uintptr_t trap = l->trap_guard, root = l->tables;
    if (!base || !io || (base | io | main | trap | root | l->text | l->ro | l->data | l->end) % PAGE
        || base >= l->text || l->text >= l->ro || l->ro >= l->data || l->data >= l->end
        || (base >> 21) != ((l->end - 1) >> 21) || base >> 39 || io >> 39
        || (base >> 30) == (io >> 30)
        || !arm_inside(main, MAIN, l->data, l->end)
        || !arm_inside(trap, TRAP, l->data, l->end)
        || !arm_inside(root, sizeof *t, l->data, l->end)
        || !arm_separate(main, MAIN, trap, TRAP)
        || !arm_separate(main, MAIN, root, sizeof *t)
        || !arm_separate(trap, TRAP, root, sizeof *t)) return false;

    // Clear even unused entries. 11 means next table above level 3
    // and a page at level 3. Only the two stacks permit RAM writes.
    for (unsigned i = 0; i < sizeof *t; ++i) ((volatile uint8_t *)t)[i] = 0;
    t->root[0] = (root + PAGE) | 3;
    t->low[base >> 30] = (root + 2 * PAGE) | 3;
    t->ram[(base >> 21) & 511] = (root + 3 * PAGE) | 3;
    t->low[io >> 30] = (root + 4 * PAGE) | 3;
    t->io[(io >> 21) & 511] = (root + 5 * PAGE) | 3;
    // AF, UXN and EL1-only throughout. MAIR slot 0 is Device-nGnRnE.
    const uint64_t page = 3 | (1 << 10) | (1ULL << 54);
    const uint64_t pxn = 1ULL << 53;
    t->uart[(io >> 12) & 511] = io | page | pxn | (2 << 8);
    for (uintptr_t a = base; a < l->end; a += PAGE) {
        if (a == main || a == trap) continue;
        // Slot 1 is Normal WB, inner shareable. AP[2] marks read-only.
        uint64_t pte = a | page | (3 << 8) | (1 << 2);
        if (a < l->text || a >= l->ro) pte |= pxn;
        if (!arm_inside(a, PAGE, main + PAGE, main + MAIN) && a != trap + PAGE)
            pte |= 1 << 7;
        t->image[(a >> 12) & 511] = pte;
    }
    return true;
}
