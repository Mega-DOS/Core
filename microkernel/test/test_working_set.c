// microkernel/test/test_working_set.c  |  Admit a single launch on scattered RAM.
//
// The production ledger and launch owner run here with a host substitute
// for the HAL's physical clearing window. See microkernel/docs/frames.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include <assert.h>
#include <stdlib.h>
#include <string.h>
#include <md/hal/console.h>
#include <md/hal/execution.h>
#include "frame_pool.h"

static struct frame_inventory inventory;
static uint8_t ram[FRAME_COUNT][PAGE];

[[noreturn]] void stop(const char *reason) {
    (void)reason;
    abort();
}

void cpu_prepare_frame(uintptr_t address, bool stamp) {
    assert(address && address % PAGE == 0 && address < RAM_BYTES);
    memset(ram[address / PAGE], stamp ? 0xa5 : 0, PAGE);
}

// Simulate 3 code pages, 2 constant pages, 2 pages of initialized data,
// a page-aligned 16 MiB zero tail, 256 KiB stack, and 10 new table pages.
// Including the launch record, this needs 4,168 user + 10 system pages.
static const struct working_pages program = {
    .code = 3, .constants = 2, .writable = 4098, .stack = 64, .tables = 10
};
enum { TOTAL = 4178 };

static void exact_fit(void) {
    static const uint8_t clean[PAGE];
    uint64_t launch = working_reserve(program);
    assert(launch && frame_status().free == 0);
    struct working_counts counts = working_status();
    assert(counts.initial_free == TOTAL && counts.user == 4168 && counts.system == 10);
    assert(counts.peak == TOTAL && !counts.holds && !counts.in_image);
    unsigned cursor = 0;
    for (unsigned i = 0; i < TOTAL; ++i) {
        uintptr_t address = working_next(launch, &cursor);
        assert(address == (256 + 2 * i) * PAGE);
        assert(!memcmp(ram[address / PAGE], clean, PAGE));
    }
    assert(!working_next(launch, &cursor));
    assert(working_release(launch));
    counts = working_status();
    assert(!counts.user && !counts.system && !counts.in_image && !counts.holds);
    assert(counts.peak == TOTAL && counts.initial_free == TOTAL);
    assert(frame_status().reservation_peak == TOTAL);
    assert(frame_status().free == TOTAL && !frame_status().owned);
}

static void refused_after(struct working_pages request, unsigned available) {
    assert(!working_reserve(request));
    struct working_counts counts = working_status();
    assert(counts.initial_free == available && counts.peak == available);
    assert(frame_status().reservation_peak == available && frame_status().peak == TOTAL);
    assert(!counts.user && !counts.system && !counts.holds);
    assert(frame_status().free == available && frame_status().owned == TOTAL - available);
}

static void rollback_without_touching_pressure(void) {
    struct working_pages large = program;
    ++large.stack;
    refused_after(large, TOTAL);  // Last allocation of the compiler-sized request.
    assert(frame_pressure(HOLD_CONVENTIONAL) == TOTAL - 3);
    refused_after((struct working_pages){.code = 4, .stack = 2}, 3); // Fourth of seven.
    refused_after((struct working_pages){.code = 2, .stack = 1}, 3); // Fourth of four.
    assert(frame_pressure(HOLD_REMAINING) == 3);
    refused_after(program, 0);  // First.
    for (unsigned i = 0; i < TOTAL; ++i)
        assert(ram[256 + 2 * i][0] == 0xa5);
    assert(frame_pressure(RETURN_HELD) == TOTAL);
    exact_fit();
}

static void last_reference_and_failed_launch(void) {
    uint64_t launch = working_reserve(program);
    assert(launch && working_hold(launch, WORKING_CPU));
    unsigned cursor = 0;
    uintptr_t first = working_next(launch, &cursor);
    memset(ram[first / PAGE], 0x71, PAGE);  // Loading fails after the first copy.
    assert(!working_hold(launch, WORKING_CPU));
    assert(!working_retire(launch, WORKING_DEVICE));
    assert(!working_release(launch));
    assert(working_hold(launch, WORKING_DEVICE));
    assert(!working_hold(launch, WORKING_CPU | WORKING_DEVICE));
    assert(working_status().holds == (WORKING_CPU | WORKING_DEVICE));
    assert(!working_release(launch + 1));
    assert(!working_hold(launch + 1, WORKING_CPU));
    assert(!working_retire(launch + 1, WORKING_CPU));
    assert(working_retire(launch, WORKING_CPU));
    assert(!working_release(launch));  // The device still has a translation.
    assert(!working_reserve(program) && !frame_pressure(HOLD_REMAINING));
    assert(working_status().holds == WORKING_DEVICE && frame_status().owned == TOTAL);
    assert(working_retire(launch, WORKING_DEVICE));
    // No active mapping. A suspended process still owns all of its pages.
    cursor = 0;
    assert(working_next(launch, &cursor) == first);
    assert(ram[first / PAGE][PAGE - 1] == 0x71 && !working_reserve(program));
    assert(working_release(launch));
    assert(!working_release(launch));
    uint64_t retry = working_reserve(program);
    assert(retry && retry != launch && !working_release(launch));
    cursor = 0;
    assert(!working_next(launch, &cursor));
    assert(working_next(retry, &cursor) == first);
    static const uint8_t clean[PAGE];
    assert(!memcmp(ram[first / PAGE], clean, PAGE));
    assert(working_hold(retry, WORKING_CPU));
    assert(!working_retire(launch, WORKING_CPU));
    assert(!working_release(retry));
    assert(working_retire(retry, WORKING_CPU) && working_release(retry));
    assert(frame_status().free == TOTAL);
}

static void old_stack_uses_the_same_slot(void) {
    uintptr_t stack = stack_acquire();
    assert(stack == 256 * PAGE && stack_frame() == stack && !stack_acquire());
    struct working_counts counts = working_status();
    assert(counts.user == 1 && counts.system == 0 && counts.peak == 1);
    assert(frame_status().reservation_peak == 1 && frame_status().peak == TOTAL);
    assert(counts.holds == WORKING_CPU && counts.in_image == 2);
    assert(!working_reserve((struct working_pages){.code = 1, .stack = 1}));
    assert(frame_status().free == TOTAL - 1);
    stack_release(stack);
    assert(!working_status().user && !working_status().holds);
    uint64_t launch = working_reserve((struct working_pages){.code = 1, .stack = 1});
    assert(launch && !stack_acquire());
    assert(frame_status().free == TOTAL - 3);
    assert(working_release(launch));
}

static void invalid_requests_never_start_claiming_pages(void) {
    assert(!working_reserve((struct working_pages){.code = 1}));
    assert(!working_reserve((struct working_pages){.stack = 1}));
    assert(!working_reserve((struct working_pages){.code = UINT32_MAX, .stack = 2}));
    assert(!working_reserve((struct working_pages){.code = 1, .stack = 2, .tables = UINT32_MAX}));
    assert(!working_reserve((struct working_pages){.code = 1, .stack = FRAME_COUNT}));
    assert(!frame_status().peak && frame_status().free == TOTAL);
}

static void suspended_pages_survive_pressure(void) {
    uint64_t launch = working_reserve((struct working_pages){.code = 1, .stack = 2});
    assert(launch && working_hold(launch, WORKING_CPU));
    unsigned cursor = 0;
    uintptr_t frames[4];
    for (unsigned i = 0; i < 4; ++i) {
        frames[i] = working_next(launch, &cursor);
        assert(frames[i]);
        ram[frames[i] / PAGE][9] = (uint8_t)(i + 1);
    }
    assert(working_retire(launch, WORKING_CPU));
    assert(frame_pressure(HOLD_REMAINING) == TOTAL - 4);
    assert(!frame_status().free && working_status().user == 4 && working_status().peak == 4);
    assert(working_hold(launch, WORKING_CPU));
    cursor = 0;
    for (unsigned i = 0; i < 4; ++i) {
        assert(working_next(launch, &cursor) == frames[i]);
        assert(ram[frames[i] / PAGE][9] == i + 1);
    }
    assert(frame_pressure(RETURN_HELD) == TOTAL - 4 && frame_status().owned == 4);
    assert(working_retire(launch, WORKING_CPU) && working_release(launch));
    assert(frame_status().free == TOTAL);
}

int main(void) {
    assert(!working_reserve(program));
    inventory.eligible.words[0] = 1;
    assert(!frames_start(&inventory));
    inventory.eligible.words[0] = 0;
    for (unsigned i = 0; i < TOTAL; ++i) {
        unsigned frame = 256 + 2 * i;
        struct frame_set *set = i < 3 ? &inventory.eligible : &inventory.conventional;
        set->words[frame / 64] |= 1ULL << (frame % 64);
        memset(ram[frame], 0xff, PAGE);
    }
    const struct frame_inventory before = inventory;
    // A withheld frame between every pair stands for live boot state,
    // including monitor buffers, driver resources and reserved memory.
    for (unsigned i = 0; i < TOTAL; ++i) ram[257 + 2 * i][0] = 0x55;
    assert(frames_start(&inventory));
    invalid_requests_never_start_claiming_pages();
    exact_fit();
    rollback_without_touching_pressure();
    last_reference_and_failed_launch();
    old_stack_uses_the_same_slot();
    suspended_pages_survive_pressure();
    for (unsigned i = 0; i < TOTAL; ++i) assert(ram[257 + 2 * i][0] == 0x55);
    assert(!memcmp(&inventory, &before, sizeof before));
    return 0;
}
