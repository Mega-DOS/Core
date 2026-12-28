// hal/cpu/x86_64/layout.c | Plan the private 1 GiB branch of a user root.
//
// Work only on a detached directory. The caller supplies the cleared
// frames of one launch in ascending order. See hal/docs/user.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include "cpu/x86_64/user.h"

enum { PRESENT = 1, WRITE = 2, USER = 4 };
enum { ENTRIES = PAGE / sizeof(uint64_t), SPAN = ENTRIES * PAGE };

unsigned cpu_user_tables(const struct user_layout *p) {
    // One directory starts at 1 GiB. Prove all address bounds before
    // rounding to 2 MiB spans. The launch record and guard cost two VAs.
    if (!p || p->text != USER_TEXT || p->entry < p->text || p->entry >= p->text_end
        || p->text_end > p->writable || p->writable > p->record || p->record >= p->stack
        || p->stack - p->record != 2 * PAGE || p->stack >= p->top || p->top > 0x80000000
        || ((p->writable | p->record | p->stack | p->top) & (PAGE - 1))) return 0;
    return (unsigned)((p->top - 0x40000000 + SPAN - 1) / SPAN);
}

void x64_remove_user(uint64_t *directory) {
    // Only our own links can be present. The caller already withdrew
    // the user root. Disconnect each child before erasing its entries.
    for (unsigned i = 0; i < ENTRIES && directory[i]; ++i) {
        uintptr_t table = directory[i] & ~(uintptr_t)(PAGE - 1);
        directory[i] = 0;
        cpu_prepare_frame(table, false);
    }
}

static void erase(uint64_t *scratch) {
    for (unsigned i = 0; i < ENTRIES; ++i) ((volatile uint64_t *)scratch)[i] = 0;
}

bool x64_build_user(const struct user_layout *p, uint64_t launch,
                    uint64_t *directory, uint64_t *scratch) {
    unsigned count = cpu_user_tables(p);
    if (!count) return false;
    // A pre-existing link could be the driver's BAR and DMA aperture.
    // Never overwrite it or inherit even one unrelated user mapping.
    for (unsigned i = 0; i < ENTRIES; ++i)
        if (directory[i]) return false;

    // The pool gives us sections, stack, record, then leaf tables.
    // Walk ahead to the record once. A second cursor walks data in
    // order, skipping the guard and inserting MDLP before the stack.
    unsigned tables = 0, data = 0;
    size_t pages = (p->record - p->text + p->top - p->stack) / PAGE;
    uintptr_t record = 0;
    for (size_t i = 0; i <= pages; ++i) {
        uintptr_t frame = working_next(launch, &tables);
        if (frame <= record || frame >= RAM_BYTES || frame % PAGE) return false;
        record = frame;
    }

    const uint64_t nx = 1ULL << 63;
    uintptr_t previous = record;
    for (unsigned i = 0; i < count; ++i) {
        uintptr_t table = working_next(launch, &tables);
        if (table <= previous || table >= RAM_BYTES || table % PAGE) goto failed;
        previous = table;
        erase(scratch);
        for (unsigned j = 0; j < ENTRIES; ++j) {
            uintptr_t va = 0x40000000 + i * SPAN + j * PAGE;
            if (va >= p->top) break;
            if (va < p->text || va == p->record + PAGE) continue;
            uintptr_t frame = va == p->record ? record : working_next(launch, &data);
            if (!frame || (va != p->record && frame >= record)) goto failed;
            uint64_t flags = PRESENT | USER;
            if (va >= p->text_end) flags |= nx;
            if (va >= p->writable && va != p->record) flags |= WRITE;
            scratch[j] = frame | flags;
        }
        cpu_write_frame(table, scratch, PAGE);
        directory[i] = table | USER | WRITE | PRESENT;
    }
    if (working_next(launch, &tables) || working_next(launch, &data) != record) goto failed;
    erase(scratch);
    return true;
failed:
    erase(scratch);
    x64_remove_user(directory);
    return false;
}

static bool user_selector(uint16_t selector) {
    // These are the only GDT slots a user can load into DS/ES/FS/GS.
    // The low two bits are the requested privilege level. Never allow
    // an LDT selector or a system descriptor into the kernel restore.
    unsigned slot = selector & ~3u;
    return !slot || slot == (USER_SS & ~3u) || slot == (USER_CS & ~3u);
}

bool x64_can_return(const struct user_layout *p, const struct cpu_frame *f) {
    // Resume only inside the initialized text and the actual usable stack.
    // Require the fixed flags bit and IF. Keep arithmetic, DF, RF, AC and
    // ID, but reject privilege, task, VM, debug-step and reserved bits.
    const uint64_t allowed = 0x250ed7;
    return f->cs == USER_CS && f->ss == USER_SS
        && user_selector(f->ds) && user_selector(f->es)
        && user_selector(f->fs) && user_selector(f->gs)
        && f->rip >= p->text && f->rip < p->text_end
        && f->rsp >= p->stack && f->rsp <= p->top
        && (f->flags & 0x202) == 0x202 && !(f->flags & ~allowed);
}
