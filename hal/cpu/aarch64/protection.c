// hal/cpu/aarch64/protection.c  |  Install and exercise the EL1 identity map.
//
// The A53 retains the whole image and lends no stack or table pages.
// Program data and the writable table window are never mapped together.
// See ../../docs/arm.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include "cpu/aarch64/pages.h"
#include "cpu/aarch64/protection.h"
#include "cpu/aarch64/cpu.h"
#include "uefi/bootstrap.h"

extern const uint8_t __ImageBase[];
static struct arm_tables tables;
static struct arm_layout layout;
static alignas(PAGE) uint8_t exception_stack[2 * PAGE];

void arm_install(uintptr_t root, uintptr_t top);
void arm_switch(uintptr_t root);
uintptr_t arm_access(uintptr_t page, uint64_t results[4], const volatile uint64_t *charges,
                     uint64_t self, uint64_t code, uint64_t record, uint64_t guard, uint64_t stack);

static uint64_t arm_read(uintptr_t a) {
    uint64_t result;
    __asm__ volatile("at s1e1r, %1\nisb\nmrs %0, par_el1" : "=r"(result) : "r"(a) : "memory");
    return result;
}

static bool arm_ram(uintptr_t address, uint64_t result) {
    return !(result & 1) && (result >> 56) == 0xff
        && (result & 0x0000fffffffff000ULL) == address;
}

static bool checked_layout(const struct handoff *boot, size_t bytes, struct arm_layout *l) {
    l->base = (uintptr_t)__ImageBase;
    l->tables = (uintptr_t)&tables;
    l->main_guard = (uintptr_t)&bootstrap;
    l->trap_guard = (uintptr_t)exception_stack;
    return arm_handoff(__ImageBase, l, boot, bytes);
}

bool arm_check_handoff(const struct handoff *boot, size_t bytes) {
    struct arm_layout l;
    return checked_layout(boot, bytes, &l);
}

bool arm_protect(const struct handoff *boot, uintptr_t uart, uintptr_t bank, uintptr_t frame) {
    // Recheck after the controller has stopped, before using the layout
    // to overwrite the tables and withdraw the inherited mappings.
    if (frame < bank || frame - bank >= RAM_BYTES
        || !checked_layout(boot, sizeof *boot, &layout)) return false;
    // Keep this layout in read-only image data alongside all three roots.
    // No walk can reach the candidate through the first root.
    layout.uart = uart;
    layout.frame = frame;
    const struct arm_layout *l = &layout;
    // In particular, no change of physical PC or cacheability while
    // crossing the short translation-off span in arm_install.
    for (uintptr_t a = l->base; a < l->end; a += PAGE)
        if (!arm_ram(a, arm_read(a))) return false;
    if (!arm_pages(&tables, l)) return false;
    arm_install(l->tables, l->trap_guard + sizeof exception_stack);
    // Probe every physical frame at its old identity address. AT does
    // not issue a data access. The host independently walks every entry,
    // including unused addresses that might otherwise provide aliases.
    for (uintptr_t a = bank; a < bank + RAM_BYTES; a += PAGE) {
        uint64_t read = arm_read(a), write, user;
        __asm__ volatile("at s1e1w, %1\nisb\nmrs %0, par_el1" : "=r"(write) : "r"(a) : "memory");
        __asm__ volatile("at s1e0r, %1\nisb\nmrs %0, par_el1" : "=r"(user) : "r"(a) : "memory");
        bool mapped = a >= l->base && a < l->end && a != l->main_guard && a != l->trap_guard;
        bool stack = arm_inside(a, PAGE, l->main_guard + PAGE, l->main_guard + sizeof bootstrap)
                  || a == l->trap_guard + PAGE;
        if (!(user & 1) || (mapped ? !arm_ram(a, read) : !(read & 1))
            || (stack ? !arm_ram(a, write) : !(write & 1))) return false;
    }
    return cpu_device_page(uart);
}

static bool window_access(bool open) {
    uint64_t p[4];
    uintptr_t root = arm_access(layout.frame, p, NULL, 0, 0, 0, 0, 0);
    // PAR_EL1 bits 6:1 give the fault status when bit zero is set.
    // The closed L2 slot must be absent. With a live leaf, EL0 must
    // receive the L3 permission fault for both a read and a write.
    if (open)
        return root == (uintptr_t)tables.window_root
            && arm_ram(layout.frame, p[0]) && arm_ram(layout.frame, p[1])
            && (p[2] & 127) == 31 && (p[3] & 127) == 31;
    if (root != (uintptr_t)tables.root) return false;
    for (unsigned i = 0; i < 4; ++i)
        if ((p[i] & 127) != 13) return false;
    return true;
}

bool arm_close(void) {
    arm_switch((uintptr_t)tables.root);
    return window_access(false) && arm_tables_match(&tables, &layout);
}

volatile uint8_t *arm_open(uintptr_t frame) {
    if (frame != layout.frame || !window_access(false) || !arm_tables_match(&tables, &layout))
        return NULL;
    arm_switch((uintptr_t)tables.window_root);
    if (window_access(true)) return (volatile uint8_t *)frame;
    arm_close();
    return NULL;
}

// Under the program root the table and guard must both fault at L3.
// The ordinary root has no L2 entry for this entire 2 MiB window.
static bool program_access(const volatile uint64_t *pages, enum arm_view view) {
    bool empty = view == ARM_EMPTY;
    uintptr_t root = empty ? (uintptr_t)tables.root : (uintptr_t)tables.program_root;
    for (unsigned i = 0; i < 5; ++i) {
        uintptr_t a = layout.frame + i * PAGE;
        uint64_t p[4];
        if (arm_access(a, p, pages, 0, 0, 0, 0, 0) != root) return false;
        if (empty || i == 0 || i == 3) {
            for (unsigned j = 0; j < 4; ++j)
                if ((p[j] & 127) != (empty ? 13 : 15)) return false;
        } else {
            bool ro = view == ARM_SEALED && i != 4;
            if (!arm_ram(a, p[0]) || (ro ? (p[1] & 127) != 31 : !arm_ram(a, p[1]))
                || (p[2] & 127) != 31 || (p[3] & 127) != 31) return false;
        }
    }
    return true;
}

bool arm_program(const volatile uint64_t *pages, enum arm_view from, enum arm_view to) {
    struct user_layout l;
    if (!arm_program_layout(layout.frame, &l) || pages[ARM_CODE] != l.text
        || pages[ARM_RECORD] != l.record || pages[ARM_STACK] != l.stack
        || !arm_tables_match(&tables, &layout)) return false;

    // Withdraw and invalidate the old walk before writing its L3.
    // The inactive window descriptor still names the native frame.
    // That frame remains charged and never backs any program bytes.
    arm_switch((uintptr_t)tables.root);
    arm_switch((uintptr_t)tables.window_root);
    volatile uint64_t *leaf = (volatile uint64_t *)layout.frame;
    bool ok = window_access(true) && arm_program_table(leaf, layout.frame, from, to);
    if (ok) {
        // Expose actual descriptor readbacks in X3..X7 at the AT probe.
        unsigned i = (layout.frame >> 12) & 511;
        uint64_t p[4];
        ok = arm_access(layout.frame, p, pages, leaf[i], leaf[i+1], leaf[i+2], leaf[i+3], leaf[i+4])
                 == (uintptr_t)tables.window_root
            && arm_ram(layout.frame, p[0]) && arm_ram(layout.frame, p[1])
            && (p[2] & 127) == 31 && (p[3] & 127) == 31;
    }
    arm_switch((uintptr_t)tables.root);
    if (!ok) return false;
    if (to != ARM_EMPTY) arm_switch((uintptr_t)tables.program_root);
    if (program_access(pages, to)) return true;
    arm_switch((uintptr_t)tables.root);
    return false;
}
