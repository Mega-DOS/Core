// executive/test/test_client_arena.c  |  Check refusal before committing any state.
//
// Keep guards on both sides of a deliberately misaligned slice. Compare the
// entire backing array after each attempt. See executive/docs/arena.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include "arena.h"
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

enum { BYTES = 18 };

static void refuse(struct client_arena *arena, unsigned char *storage,
                   size_t count, size_t width, size_t alignment) {
    struct client_arena before = *arena;
    unsigned char copy[BYTES];
    memcpy(copy, storage, sizeof copy);
    unsigned char *slot = storage;
    assert(!arena_take(arena, count, width, alignment, &slot));
    assert(slot == storage && arena->base == before.base);
    assert(arena->capacity == before.capacity && arena->used == before.used);
    assert(memcmp(storage, copy, sizeof copy) == 0);
}

static void check_slice(void) {
    alignas(16) unsigned char storage[BYTES];
    memset(storage, 0xa5, sizeof storage);
    struct client_arena arena = {storage + 1, BYTES - 2, 0};
    unsigned char *first, *last;
    assert(arena_take(&arena, 3, 1, 1, &first));
    assert(first == storage + 1 && arena.used == 3);
    memcpy(first, "old", 3);

    // Thirteen free bytes, four lost to alignment, nine available.
    refuse(&arena, storage, 10, 1, 8);
    refuse(&arena, storage, 1, 1, 0);
    refuse(&arena, storage, 1, 1, 3);
    refuse(&arena, storage, 0, 1, 1);
    refuse(&arena, storage, 1, 0, 1);
    refuse(&arena, storage, SIZE_MAX, 1, 8);
    refuse(&arena, storage, SIZE_MAX, 2, 8);
    refuse(&arena, storage, SIZE_MAX / 2 + 2, 2, 8);  // Would wrap to two.

    assert(arena_take(&arena, 3, 3, 8, &last));
    assert(last == storage + 8 && (uintptr_t)last % 8 == 0 && arena.used == 16);
    memset(last, 0x5a, 9);
    refuse(&arena, storage, 1, 1, 1);
    assert(memcmp(first, "old", 3) == 0);
    for (size_t i = 4; i < 8; ++i)
        assert(storage[i] == 0xa5);
    assert(storage[0] == 0xa5 && storage[BYTES - 1] == 0xa5);
}

int main(void) {
    check_slice();
    alignas(16) unsigned char storage[BYTES] = {};
    struct client_arena short_slice = {storage + 1, 3, 0};
    refuse(&short_slice, storage, 1, 1, 8);  // Padding alone exceeds capacity.
    refuse(&short_slice, storage, 1, 1, 4);  // Padding consumes all capacity.
    short_slice.used = SIZE_MAX;
    refuse(&short_slice, storage, 1, 1, 1);
    puts("Client arena: exact fit, exhaustion, invalid requests, overflow and guards passed");
}
