// executive/test/arena_client.c  |  Pack two counted words in one request.
//
// An ordinary C client links only the arena and the host C library.
// No pointer into request storage escapes pack(). See executive/docs/arena.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include "arena.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

enum { CAPACITY = 13, ALIGNMENT = 8 };

// Copy the finished record into the recipient's separate storage. A failed
// request can discard its whole arena after the local pointers go away.
static bool pack(struct client_arena *arena, unsigned char result[CAPACITY]) {
    unsigned char *count, *lengths, *text;
    if (!arena_take(arena, 1, 1, 1, &count) ||
        !arena_take(arena, 2, 2, 4, &lengths) ||
        !arena_take(arena, 5, 1, ALIGNMENT, &text))
        return false;

    if (count != arena->base || lengths != count + 4 || text != count + 8)
        return false;
    *count = 2;
    // The record includes the first gap. Never export old storage there.
    memset(arena->base + 1, 0, 3);
    lengths[0] = 2;
    lengths[1] = 0;
    lengths[2] = 3;
    lengths[3] = 0;
    memcpy(text, "GORUN", 5);

    memcpy(result, arena->base, CAPACITY);
    return true;
}

int main(void) {
    alignas(ALIGNMENT) unsigned char storage[CAPACITY];
    struct client_arena arena = {storage, sizeof storage, 0};
    const unsigned char expected[] = {2, 0, 0, 0, 2, 0, 3, 0, 'G', 'O', 'R', 'U', 'N'};
    unsigned char result[2][CAPACITY];
    static_assert(sizeof expected == CAPACITY);
    for (size_t pass = 0; pass < 2; ++pass) {
        memset(storage, pass ? 0x55 : 0xaa, sizeof storage);
        bool complete = pack(&arena, result[pass]);
        assert(complete && arena.used == CAPACITY);
        // A second request cannot even reserve its count. Preserve the
        // completed record and the recipient's previous output until reset.
        unsigned char refused[CAPACITY] = {};
        bool exhausted = !pack(&arena, refused);
        for (size_t i = 0; i < CAPACITY; ++i)
            assert(refused[i] == 0);
        assert(exhausted && memcmp(storage, expected, CAPACITY) == 0);
        size_t peak = arena.used;
        arena_reset(&arena);
        assert(peak == CAPACITY && arena.used == 0);
        assert(memcmp(result[pass], expected, CAPACITY) == 0);
        printf("pass %zu: high-water %zu, descriptor %zu, total %zu, reset %zu\n",
               pass + 1, peak, sizeof arena, peak + sizeof arena, arena.used);
    }
    assert(memcmp(result[0], result[1], CAPACITY) == 0);
    printf("Counted words:");
    for (size_t i = 0; i < CAPACITY; ++i)
        printf(" %02x", (unsigned)result[1][i]);
    putchar('\n');
}
