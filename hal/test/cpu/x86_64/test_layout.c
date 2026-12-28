// hal/test/cpu/x86_64/test_layout.c | Check a detached user directory.
//
// Host backing represents scattered pool pages. The real CR3 switch
// is checked separately through QMP. See hal/docs/user.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include <assert.h>
#include <string.h>
#include "cpu/x86_64/user.h"

static const struct user_layout plan = {
    .text = 0x40001000, .text_end = 0x40002007, .entry = 0x40002000,
    .writable = 0x40004000, .record = 0x40201000,
    .stack = 0x40203000, .top = 0x40206000
};

// Two code pages, a constant page, 509 writable pages, three stack
// pages, the record and two page tables. No two frames are adjacent.
static uint64_t tables[2][512], directory[512], work[512];
static unsigned available, copied, retired;

static uintptr_t backing(unsigned n) {
    return 0x1100000 + 2 * PAGE * n;
}

uintptr_t working_next(uint64_t launch, unsigned *cursor) {
    assert(launch == 7);
    return *cursor < available ? backing((*cursor)++) : 0;
}

void cpu_write_frame(uintptr_t frame, const void *data, size_t length) {
    assert(copied < 2 && frame == backing(516 + copied) && length == PAGE);
    memcpy(tables[copied++], data, length);
}

void cpu_prepare_frame(uintptr_t frame, bool stamp) {
    assert(!stamp && frame == backing(516 + retired) && retired < copied);
    memset(tables[retired++], 0, PAGE);
}

static void detached(void) {
    static const uint64_t empty[512];
    assert(!memcmp(work, empty, PAGE) && !memcmp(directory, empty, PAGE));
    for (unsigned i = 0; i < 2; ++i) assert(!memcmp(tables[i], empty, PAGE));
}

static void mapping(void) {
    const uint64_t nx = 1ULL << 63;
    available = 518;
    assert(x64_build_user(&plan, 7, directory, work));
    assert(copied == 2 && directory[0] == backing(516) + 7 && directory[1] == backing(517) + 7);
    assert(!tables[0][0] && tables[0][1] == backing(0) + 5 && tables[0][2] == backing(1) + 5);
    assert(tables[0][3] == (nx | backing(2) | 5));
    assert(tables[0][511] == (nx | backing(510) | 7) && tables[1][0] == (nx | backing(511) | 7));
    assert(tables[1][1] == (nx | backing(515) | 5) && !tables[1][2]);
    assert(tables[1][3] == (nx | backing(512) | 7) && tables[1][5] == (nx | backing(514) | 7));
    assert(!tables[1][6] && !directory[2]);
    // Hardware can set accessed on the non-leaf.
    directory[0] |= 32;
    x64_remove_user(directory);
    assert(retired == 2);
    detached();
    copied = retired = 0;
    --available;
    assert(!x64_build_user(&plan, 7, directory, work));
    assert(copied == 1 && retired == 1);
    detached();
    directory[1] = 0x12345007;
    assert(!x64_build_user(&plan, 7, directory, work));
    assert(directory[1] == 0x12345007 && !directory[0]);
}

static void returns(void) {
    struct cpu_frame frame = {.cs=USER_CS, .ss=USER_SS, .rip=plan.entry, .rsp=plan.top, .flags=0x202};
    assert(x64_can_return(&plan, &frame));
    frame.rsp = plan.stack;
    frame.rip = plan.text_end - 1;
    assert(x64_can_return(&plan, &frame));
    --frame.rsp;
    assert(!x64_can_return(&plan, &frame));
    frame.rsp = plan.top + 1;
    assert(!x64_can_return(&plan, &frame));
    frame.rsp = plan.top - 8192;
    ++frame.rip;
    assert(!x64_can_return(&plan, &frame));
    frame.rip = plan.text;
    frame.fs = USER_SS;
    assert(x64_can_return(&plan, &frame));
    frame.gs = 0x10;
    assert(!x64_can_return(&plan, &frame));
    frame.gs = 0;
    frame.cs = 8;
    assert(!x64_can_return(&plan, &frame));
    frame.cs = USER_CS;
    const unsigned bad[] = {2, 0x3202, 0x4202, 0x20202, 0x200};
    for (unsigned i = 0; i < sizeof bad / sizeof *bad; ++i) {
        frame.flags = bad[i];
        assert(!x64_can_return(&plan, &frame));
    }
}

int main(void) {
    returns();
    mapping();
    assert(cpu_user_tables(&plan) == 2);
    struct user_layout changed = plan;
    changed.top = 0x80000000;
    assert(cpu_user_tables(&changed) == 512);
    changed.top += PAGE;
    assert(!cpu_user_tables(&changed));
    changed = plan;
    changed.writable = 0x40002000;
    assert(!cpu_user_tables(&changed));
    changed = plan;
    changed.entry = plan.text_end;
    assert(!cpu_user_tables(&changed));
    changed = plan;
    changed.stack -= PAGE;
    assert(!cpu_user_tables(&changed));
    changed = plan;
    changed.record = 0x40003000;
    assert(!cpu_user_tables(&changed));
    changed = plan;
    changed.top--;
    assert(!cpu_user_tables(&changed));
}
