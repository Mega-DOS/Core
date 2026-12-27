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

bool frames_start(const struct frame_inventory *retired) {
    // Only the HAL can supply this inventory after takeover.
    return retired && pool_begin(&pool, retired)
        && pool_import(&pool, retired != NULL, &retired->eligible);
}

struct frame_counts frame_status(void) {
    return (struct frame_counts){
        .before = pool.before, .released = pool.released, .free = pool.free,
        .owned = pool.before + pool.released - pool.free,
        .peak = pool.peak_owned, .stack = uploaded
    };
}

static uintptr_t acquire(enum frame_owner owner) {
    unsigned frame;
    if (!pool_take(&pool, owner, &frame)) return 0;
    uintptr_t address = frame * PAGE;
    cpu_prepare_frame(address, owner != UPLOAD_STACK);
    return address;
}

uintptr_t stack_acquire(void) {
    if (uploaded) return 0;
    uploaded = acquire(UPLOAD_STACK);
    return uploaded;
}

uintptr_t stack_frame(void) {
    return uploaded;
}

void stack_release(uintptr_t address) {
    if (!address || address != uploaded || !pool_return(&pool, UPLOAD_STACK, address / PAGE))
        stop("stack ownership");
    uploaded = 0;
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
        while (acquire(owner)) ++count;
    }
    return count;
}
