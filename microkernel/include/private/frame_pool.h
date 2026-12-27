// microkernel/include/private/frame_pool.h  |  Track ownership on the bootstrap CPU.
//
// Serialize all calls. The pool borrows the immutable startup inventory.
// After allocation the kernel must scrub each frame before exposing it.
// See microkernel/docs/frames.md for the mapping and retirement rules.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#pragma once
#include <md/microkernel/frames.h>

enum frame_owner { WITHHELD, AVAILABLE, BASELINE, PRESSURE, UPLOAD_STACK };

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
// One uploaded process slot. Zero means no frame was available.
uintptr_t stack_acquire(void);
void stack_release(uintptr_t address);
uintptr_t stack_frame(void);
