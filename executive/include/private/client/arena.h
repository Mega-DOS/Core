// executive/include/private/client/arena.h  |  One ordinary client's request storage.
//
// The owner supplies a live byte array and starts used at zero.
// See executive/docs/arena.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#ifndef MD_CLIENT_ARENA_H
#define MD_CLIENT_ARENA_H

#include <stddef.h>

struct client_arena {
    unsigned char *base;
    size_t capacity;
    size_t used;  // Monotone within one request, including alignment gaps.
};

// Reserve count elements of width bytes at a power-of-two byte alignment.
// Empty requests fail. The descriptor, storage and output slot are separate.
// Failure changes none of them. Success lends uninitialized bytes until reset.
bool arena_take(struct client_arena *arena, size_t count, size_t width,
                size_t alignment, unsigned char **out);

// End every borrow first. Reset releases all ranges without erasing storage.
void arena_reset(struct client_arena *arena);

#endif
