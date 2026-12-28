// microkernel/include/private/frame_pool.h  |  Track ownership on the bootstrap CPU.
//
// Serialize all calls. The pool borrows the immutable startup inventory.
// After allocation the kernel must scrub each frame before exposing it.
// See microkernel/docs/frames.md for the mapping and retirement rules.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#pragma once
#include <md/microkernel/frames.h>

enum frame_owner { WITHHELD, AVAILABLE, BASELINE, PRESSURE, UPLOAD_STACK, PROCESS_PAGE };

struct frame_pool {
    const struct frame_inventory *inventory;
    uint8_t owner[FRAME_COUNT];
    unsigned before, released, free, peak_owned, cursor;
    bool imported;
};

bool pool_begin(struct frame_pool *pool, const struct frame_inventory *inventory);
bool pool_import(struct frame_pool *pool, bool retired, const struct frame_set *release);
bool pool_take(struct frame_pool *pool, enum frame_owner owner, unsigned *frame);
bool pool_return(struct frame_pool *pool, enum frame_owner owner, unsigned frame);

bool frames_start(const struct frame_inventory *retired);

// All sizes are physical page counts. Include the arena in writable,
// counting a mixed data / zero-fill page only once. The launch record
// costs one more user page. The guard needs no frame.
struct working_pages {
    unsigned code, constants, writable, stack, tables;
};
struct working_counts {
    unsigned initial_free, user, system, peak, holds;
    unsigned in_image; // User pages already paid for by the boot image.
};

// A nonzero launch owns every page until release. Start each walk with
// cursor = 0. Consume pages in request order, launch record before tables.
// The physical order remains stable even if pressure claims all other RAM.
uint64_t working_reserve(struct working_pages pages);
uintptr_t working_next(uint64_t launch, unsigned *cursor);
// One hold per class. Take it before making the first reference live.
// Only retire it after HAL has withdrawn the last reference of that class.
enum working_hold { WORKING_CPU = 1, WORKING_DEVICE = 2 };
bool working_hold(uint64_t launch, enum working_hold hold);
bool working_retire(uint64_t launch, enum working_hold hold);
bool working_release(uint64_t launch);
struct working_counts working_status(void);

// One uploaded process slot. Zero means no frame was available.
uintptr_t stack_acquire(void);
void stack_release(uintptr_t address);
uintptr_t stack_frame(void);
