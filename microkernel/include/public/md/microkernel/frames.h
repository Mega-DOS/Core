// microkernel/include/public/md/microkernel/frames.h  |  Describe candidate physical frames.
//
// This Stage 0 inventory is indexed by physical frame number on one
// zero-based bank. See microkernel/docs/frames.md for its lifetime.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#pragma once
#include <md/microkernel/memory.h>

enum { FRAME_COUNT = RAM_BYTES / PAGE, FRAME_WORDS = FRAME_COUNT / 64 };
struct frame_set { uint64_t words[FRAME_WORDS]; };

static inline bool frame_present(const struct frame_set *set, unsigned frame) {
    return frame < FRAME_COUNT && (set->words[frame / 64] & (1ULL << (frame % 64)));
}

// These sets are disjoint and immutable once startup succeeds. Each
// withheld boot frame is counted under just one reason.
struct frame_inventory {
    struct frame_set conventional, eligible;
    uint32_t candidates, low, unsafe, held, conventional_held;
};

bool frame_inventory(const struct handoff *boot, uint64_t record_address,
                     const struct memory_profile *profile, uint64_t floor,
                     const struct span *holds, size_t hold_count,
                     struct frame_inventory *out);

// A kernel-owned launch can lend its ordered backing to the CPU mapper.
// Start at cursor zero. Frames are distinct, in ascending physical order.
// Zero means no more backing or an expired launch. No ownership changes.
uintptr_t working_next(uint64_t launch, unsigned *cursor);

struct frame_counts {
    unsigned before, released, free, owned, peak;
    // The latest attempt to reserve a working set, including rollback.
    unsigned reservation_peak;
    uintptr_t stack;
};
enum pressure_action { HOLD_CONVENTIONAL, HOLD_REMAINING, RETURN_HELD };
struct frame_counts frame_status(void);
unsigned frame_pressure(enum pressure_action action);
