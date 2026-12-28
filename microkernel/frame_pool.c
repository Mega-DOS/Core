// microkernel/frame_pool.c  |  Track physical frame ownership in the boot pool.
// Callers serialize this pure ledger and scrub each allocation before exposure.
// See docs/frames.md for the one-time import and pressure test.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include "frame_pool.h"

bool pool_begin(struct frame_pool *pool, const struct frame_inventory *inventory) {
    if (!pool || !inventory || pool->inventory || pool->before || pool->released
        || pool->free || pool->peak_owned || pool->cursor || pool->imported) return false;
    for (unsigned word = 0; word < FRAME_WORDS; ++word)
        if (inventory->conventional.words[word] & inventory->eligible.words[word]) return false;
    for (unsigned frame = 0; frame < FRAME_COUNT; ++frame)
        if (pool->owner[frame] != WITHHELD) return false;
    pool->inventory = inventory;
    for (unsigned frame = 0; frame < FRAME_COUNT; ++frame) {
        if (frame_present(&inventory->conventional, frame)) {
            pool->owner[frame] = AVAILABLE;
            ++pool->before;
            ++pool->free;
        }
    }
    return true;
}

bool pool_import(struct frame_pool *pool, bool retired, const struct frame_set *release) {
    if (!pool || !pool->inventory || !retired || !release || pool->imported) return false;
    for (unsigned word = 0; word < FRAME_WORDS; ++word)
        if (release->words[word] != pool->inventory->eligible.words[word]) return false;
    unsigned count = 0;
    for (unsigned frame = 0; frame < FRAME_COUNT; ++frame)
        if (frame_present(release, frame)) {
            if (pool->owner[frame] != WITHHELD) return false;
            ++count;
        }
    for (unsigned frame = 0; frame < FRAME_COUNT; ++frame)
        if (frame_present(release, frame)) pool->owner[frame] = AVAILABLE;
    pool->released = count;
    pool->free += count;
    pool->imported = true;
    return true;
}

static bool valid_owner(enum frame_owner owner) {
    return owner == BASELINE || owner == PRESSURE || owner == UPLOAD_STACK || owner == PROCESS_PAGE;
}

bool pool_take(struct frame_pool *pool, enum frame_owner owner, unsigned *frame) {
    if (!pool || !pool->inventory || !frame || !valid_owner(owner)) return false;
    unsigned found = FRAME_COUNT;
    // Exercise recovered backing on every upload when possible. The
    // ordinary cursor remains available when only conventional RAM is free.
    if (owner == UPLOAD_STACK && pool->imported) {
        for (unsigned index = 0; index < FRAME_COUNT; ++index)
            if (frame_present(&pool->inventory->eligible, index)
                && pool->owner[index] == AVAILABLE) { found = index; break; }
    }
    for (unsigned scanned = 0; found == FRAME_COUNT && scanned < FRAME_COUNT; ++scanned) {
        unsigned index = (pool->cursor + scanned) % FRAME_COUNT;
        if (pool->owner[index] != AVAILABLE) continue;
        if (owner == BASELINE && !frame_present(&pool->inventory->conventional, index)) continue;
        found = index;
    }
    if (found == FRAME_COUNT) return false;
    pool->owner[found] = (uint8_t)owner;
    --pool->free;
    pool->cursor = (found + 1) % FRAME_COUNT;
    unsigned owned = pool->before + pool->released - pool->free;
    if (owned > pool->peak_owned) pool->peak_owned = owned;
    *frame = found;
    return true;
}

bool pool_return(struct frame_pool *pool, enum frame_owner owner, unsigned frame) {
    if (!pool || !pool->inventory || !valid_owner(owner)
        || frame >= FRAME_COUNT || pool->owner[frame] != owner) return false;
    pool->owner[frame] = AVAILABLE;
    ++pool->free;
    return true;
}
