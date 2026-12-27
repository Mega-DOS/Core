// hal/test/firmware/uefi/test_exit.c  |  Drive the final firmware transaction.
//
// Substitute firmware tables and both terminal paths on the host. Nothing
// here uses live boot services. See ../../../docs/uefi.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include <assert.h>
#include <setjmp.h>
#include <md/hal/stage0.h>

static struct handoff record;
static jmp_buf outcome;
static unsigned maps, exits, stale, bad_map, bad_board, drawings;
static bool fatal;
static int image, stack;

static uint64_t firmware_map(uint64_t *bytes, void *map, uint64_t *key,
                             uint64_t *stride, uint32_t *version) {
    assert(*bytes == MAP_BYTES && map == record.map && maps == exits);
    *key = 100 + ++maps;
    *bytes = *stride = 48;
    *version = maps;
    return maps == bad_map;
}

static bool platform_prepare(struct handoff *boot, bool retry) {
    assert(boot == &record && boot->map_version == maps && retry == (maps > 1));
    return maps != bad_board;
}

static void show_failure(const char *message) {
    assert(message && !exits);
    ++drawings;
}

static uint64_t firmware_exit(void *handle, uint64_t key) {
    assert(handle == &image && key == 100 + maps);
    ++exits;
    if (fatal) return 0x8000000000000001;
    return exits <= stale ? 0x8000000000000002 : 0;
}

enum { HALTED = 1, ENTERED = 2 };

[[noreturn]] static void enter(const struct handoff *boot, size_t length, void *top) {
    assert(boot == &record && length == sizeof record && top == &stack);
    longjmp(outcome, ENTERED);
}

[[noreturn]] static void cpu_halt(void) { longjmp(outcome, HALTED); }

#include "uefi/exit.h"

static void check(int expected, unsigned snapshots, unsigned attempts, unsigned messages) {
    maps = exits = drawings = 0;
    switch (setjmp(outcome)) {
        case 0: finish_boot(&image, &record, &stack);
        case HALTED: assert(expected == HALTED); break;
        case ENTERED: assert(expected == ENTERED); break;
        default: assert(false);
    }
    assert(maps == snapshots && exits == attempts && drawings == messages);
}

int main(void) {
    check(ENTERED, 1, 1, 0);
    stale = 2;
    check(ENTERED, 3, 3, 0);
    stale = 3;
    check(HALTED, 3, 3, 0);
    bad_map = 2;
    check(HALTED, 2, 1, 0);
    bad_map = 0;
    bad_board = 2;
    check(HALTED, 2, 1, 0);
    bad_board = 1;
    check(HALTED, 1, 0, 1);
    bad_board = 0;
    fatal = true;
    check(HALTED, 1, 1, 0);
}
