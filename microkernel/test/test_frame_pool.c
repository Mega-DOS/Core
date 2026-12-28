// microkernel/test/test_frame_pool.c  |  Specify ownership transitions for the boot frame pool.
// The host exercises ownership without touching physical RAM. See microkernel/docs/frames.md.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include <assert.h>
#include <string.h>
#include "frame_pool.h"

static struct frame_inventory inventory;
static struct frame_pool pool;
static struct frame_pool saved_pool;
static unsigned issued[FRAME_COUNT];

static void add(struct frame_set *set, unsigned frame) {
    set->words[frame / 64] |= 1ULL << (frame % 64);
}

static void reset_fixture(void) {
    inventory = (struct frame_inventory){0};
    pool = (struct frame_pool){0};
    add(&inventory.conventional, 1);
    add(&inventory.conventional, 8);
    add(&inventory.eligible, 3);
    add(&inventory.eligible, 9);
    assert(pool_begin(&pool, &inventory));
}

static void conventional_frames_are_allocated_by_pressure(void) {
    reset_fixture();
    unsigned frame = FRAME_COUNT;
    assert(pool.before == 2 && pool.free == 2 && pool.released == 0);
    assert(pool_take(&pool, PRESSURE, &frame) && frame == 1);
    assert(pool_take(&pool, PRESSURE, &frame) && frame == 8);
    assert(!pool_take(&pool, PRESSURE, &frame));
    assert(pool.free == 0 && pool.peak_owned == 2);
    assert(pool_return(&pool, PRESSURE, 1));
    assert(pool.free == 1 && pool.owner[1] == AVAILABLE);
}

static void suspended_upload_owns_its_frame_and_reclaims_first(void) {
    reset_fixture();
    unsigned upload = FRAME_COUNT, pressure = FRAME_COUNT;
    assert(pool_import(&pool, true, &inventory.eligible));
    assert(pool_take(&pool, UPLOAD_STACK, &upload) && upload == 3);
    assert(pool_take(&pool, PRESSURE, &pressure) && pressure != upload);
    assert(pool.owner[upload] == UPLOAD_STACK);
    assert(pool_return(&pool, PRESSURE, pressure));
    assert(pool_return(&pool, UPLOAD_STACK, upload));
    assert(pool_take(&pool, UPLOAD_STACK, &upload) && upload == 3);
    assert(pool.released == 2 && pool.free == 3 && pool.peak_owned == 2);
}

static void invalid_transitions_leave_the_ledger_unchanged(void) {
    reset_fixture();
    struct frame_set partial = inventory.eligible;
    partial.words[0] &= ~(1ULL << 9);
    saved_pool = pool;
    assert(!pool_import(&pool, false, &inventory.eligible));
    assert(memcmp(&pool, &saved_pool, sizeof pool) == 0);
    assert(!pool_import(&pool, true, &partial));
    assert(memcmp(&pool, &saved_pool, sizeof pool) == 0);
    assert(pool_import(&pool, true, &inventory.eligible));
    saved_pool = pool;
    assert(!pool_import(&pool, true, &inventory.eligible));
    assert(memcmp(&pool, &saved_pool, sizeof pool) == 0);

    unsigned frame = 77;
    assert(!pool_take(&pool, WITHHELD, &frame) && frame == 77);
    assert(!pool_take(&pool, AVAILABLE, &frame) && frame == 77);
    assert(!pool_return(&pool, PRESSURE, 3));
    assert(!pool_return(&pool, PRESSURE, FRAME_COUNT));
    assert(!pool_return(&pool, WITHHELD, 1));
    assert(pool_take(&pool, UPLOAD_STACK, &frame) && frame == 3);
    assert(!pool_return(&pool, PRESSURE, frame));
    assert(pool_return(&pool, UPLOAD_STACK, frame));
    assert(!pool_return(&pool, UPLOAD_STACK, frame));
    assert(pool_take(&pool, PROCESS_PAGE, &frame));
    assert(!pool_return(&pool, UPLOAD_STACK, frame));
    assert(!pool_return(&pool, BASELINE, frame));
    assert(!pool_return(&pool, PRESSURE, frame));
    assert(pool_return(&pool, PROCESS_PAGE, frame));
    assert(!pool_return(&pool, PROCESS_PAGE, frame));
    assert(pool.free == 4);
}

static void exhausted_pool_restores_every_frame(void) {
    reset_fixture();
    assert(pool_import(&pool, true, &inventory.eligible));
    unsigned count = 0, frame;
    while (pool_take(&pool, BASELINE, &frame)) {
        assert(frame_present(&inventory.conventional, frame) && !issued[frame]);
        issued[frame] = 1;
        ++count;
    }
    assert(count == pool.before && pool.free == pool.released);
    while (pool_take(&pool, PRESSURE, &frame)) {
        assert(frame < FRAME_COUNT && !issued[frame]);
        assert(frame_present(&inventory.eligible, frame));
        issued[frame] = 1;
        assert(pool.owner[frame] == PRESSURE);
        ++count;
    }
    assert(count == 4 && pool.free == 0 && pool.peak_owned == 4);
    for (unsigned i = 0; i < FRAME_COUNT; ++i) {
        if (!issued[i]) continue;
        enum frame_owner owner = frame_present(&inventory.conventional, i) ? BASELINE : PRESSURE;
        assert(pool_return(&pool, owner, i));
        issued[i] = 0;
    }
    assert(pool.free == pool.before + pool.released && pool.free == 4);
}

static void begin_rejects_overlap_and_reinitialization(void) {
    reset_fixture();
    assert(!pool_begin(&pool, &inventory));
    pool = (struct frame_pool){0};
    inventory.eligible.words[0] |= 1ULL << 1;
    saved_pool = pool;
    assert(!pool_begin(&pool, &inventory));
    assert(memcmp(&pool, &saved_pool, sizeof pool) == 0);
}

int main(void) {
    conventional_frames_are_allocated_by_pressure();
    suspended_upload_owns_its_frame_and_reclaims_first();
    invalid_transitions_leave_the_ledger_unchanged();
    exhausted_pool_restores_every_frame();
    begin_rejects_overlap_and_reinitialization();
    return 0;
}
