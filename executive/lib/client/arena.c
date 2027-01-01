// executive/lib/client/arena.c  |  Reserve aligned ranges in a caller's byte array.
//
// One owner, no per-allocation headers or fallback. See executive/docs/arena.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include "arena.h"
#include <stdint.h>

bool arena_take(struct client_arena *arena, size_t count, size_t width,
                size_t alignment, unsigned char **out) {
    if (!arena || !out || !arena->base || arena->used >= arena->capacity ||
        !count || !width || !alignment || (alignment & (alignment - 1)))
        return false;

    // A slice can begin at an odd address. Inspect the actual next byte
    // without rounding its address up through the end of the address space.
    unsigned char *next = arena->base + arena->used;
    size_t remainder = (uintptr_t)next & (alignment - 1);
    size_t padding = remainder ? alignment - remainder : 0;
    size_t available = arena->capacity - arena->used;
    if (padding > available || count > (available - padding) / width)
        return false;

    // The division proves both the product and the padded end fit.
    *out = next + padding;
    arena->used += padding + count * width;
    return true;
}

void arena_reset(struct client_arena *arena) {
    arena->used = 0;
}
