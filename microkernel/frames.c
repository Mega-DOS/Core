// microkernel/frames.c  |  Issue physical backing after cold takeover.
//
// One CPU, one process slot. No interrupt handler enters the pool.
// See docs/frames.md for the pressure test and the last-user rule.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include "frame_pool.h"
#include <md/hal/console.h>
#include <md/hal/execution.h>

static struct frame_pool pool;
static uintptr_t uploaded;
static uint64_t generation;
static struct working_counts working;

bool frames_start(const struct frame_inventory *retired) {
    // Only the HAL can supply this inventory after takeover. Never issue
    // physical zero, the end marker for an address walk.
    return retired && !frame_present(&retired->conventional, 0)
        && !frame_present(&retired->eligible, 0) && pool_begin(&pool, retired)
        && pool_import(&pool, retired != NULL, &retired->eligible);
}

struct frame_counts frame_status(void) {
    return (struct frame_counts){
        .before = pool.before, .released = pool.released, .free = pool.free,
        .owned = pool.before + pool.released - pool.free,
        .peak = pool.peak_owned, .reservation_peak = working.peak, .stack = uploaded
    };
}

struct working_counts working_status(void) {
    return working;
}

// The existing owner byte doubles as a membership list for the only
// running launch. A walk visits each installed frame at most once.
static void return_pages(enum frame_owner owner, unsigned count) {
    for (unsigned frame = 0; frame < FRAME_COUNT && count; ++frame) {
        if (pool.owner[frame] != owner) continue;
        if (!pool_return(&pool, owner, frame)) stop("working set ownership");
        --count;
    }
    if (count) stop("working set count");
}

static uint64_t reserve(enum frame_owner owner, unsigned user, unsigned tables) {
    if (!pool.imported || working.user || generation == UINT64_MAX) return 0;
    working.initial_free = pool.free;
    working.peak = 0;
    unsigned previous = pool.cursor;
    // Claim before clearing. A shortage can cost a ledger walk, never a
    // partial image copy or a scrub of every free byte in the machine.
    while (working.peak < user + tables) {
        unsigned frame;
        if (!pool_take(&pool, owner, &frame)) {
            return_pages(owner, working.peak);
            pool.cursor = previous;
            return 0;
        }
        ++working.peak;
    }
    working.user = user;
    working.system = tables;
    working.in_image = owner == UPLOAD_STACK ? 2 : 0;
    ++generation;
    unsigned cursor = 0;
    for (unsigned i = 0; i < working.peak; ++i) {
        uintptr_t address = working_next(generation, &cursor);
        if (!address) stop("working set count");
        cpu_prepare_frame(address, false);
        if (owner == UPLOAD_STACK) uploaded = address;
    }
    return generation;
}

uint64_t working_reserve(struct working_pages pages) {
    uint64_t user = 1ULL + pages.code + pages.constants + pages.writable + pages.stack;
    if (!pages.code || !pages.stack || user + pages.tables > FRAME_COUNT) return 0;
    return reserve(PROCESS_PAGE, (unsigned)user, pages.tables);
}

uintptr_t working_next(uint64_t launch, unsigned *cursor) {
    if (launch != generation || !working.user || !cursor) return 0;
    enum frame_owner owner = working.in_image ? UPLOAD_STACK : PROCESS_PAGE;
    while (*cursor < FRAME_COUNT) {
        unsigned frame = (*cursor)++;
        if (pool.owner[frame] == owner) return frame * PAGE;
    }
    return 0;
}

static bool valid_hold(uint64_t launch, enum working_hold hold) {
    return working.user && launch == generation && (hold == WORKING_CPU || hold == WORKING_DEVICE);
}

bool working_hold(uint64_t launch, enum working_hold hold) {
    if (!valid_hold(launch, hold) || (working.holds & hold)) return false;
    working.holds |= hold;
    return true;
}

bool working_retire(uint64_t launch, enum working_hold hold) {
    if (!valid_hold(launch, hold) || !(working.holds & hold)) return false;
    working.holds &= ~hold;
    return true;
}

bool working_release(uint64_t launch) {
    if (launch != generation || !working.user || working.holds) return false;
    return_pages(working.in_image ? UPLOAD_STACK : PROCESS_PAGE, working.user + working.system);
    working.user = working.system = working.in_image = 0;
    uploaded = 0;
    return true;
}

uintptr_t stack_acquire(void) {
    // The existing one-page upload still has its code and launch record
    // in the image. Keep the CPU hold through any resumable saved context.
    uint64_t launch = reserve(UPLOAD_STACK, 1, 0);
    if (!launch) return 0;
    if (!working_hold(launch, WORKING_CPU)) stop("stack hold");
    return uploaded;
}

uintptr_t stack_frame(void) {
    return uploaded;
}

void stack_release(uintptr_t address) {
    if (!address || address != uploaded || !working_retire(generation, WORKING_CPU)
        || !working_release(generation))
        stop("stack ownership");
}

unsigned frame_pressure(enum pressure_action action) {
    unsigned count = 0;
    if (action == RETURN_HELD) {
        for (unsigned i = 0; i < FRAME_COUNT; ++i) {
            enum frame_owner owner = pool.owner[i];
            if (owner != BASELINE && owner != PRESSURE) continue;
            if (!pool_return(&pool, owner, i)) stop("test frame ownership");
            ++count;
        }
    } else {
        enum frame_owner owner = action == HOLD_CONVENTIONAL ? BASELINE : PRESSURE;
        unsigned frame;
        while (pool_take(&pool, owner, &frame)) {
            cpu_prepare_frame(frame * PAGE, true);
            ++count;
        }
    }
    return count;
}
