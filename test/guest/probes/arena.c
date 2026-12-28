// test/guest/probes/arena.c  |  Reverse binary input and print uppercase hex.
//
// One fresh process, three granted streams and a fixed writable arena.
// No allocator or runtime helpers. See docs/test/guest-programs.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include "streams.h"

#ifndef ARENA_PAGES
#define ARENA_PAGES 4096
#endif

enum { PAGE = 4096, CHUNK = 512, BLOCK = 16 * CHUNK };
alignas(PAGE) static uint8_t arena[ARENA_PAGES * PAGE];
static uint32_t remaining = sizeof arena;
static const uint8_t hex[] = "0123456789ABCDEF";

// Only fixed messages go to the log. A lost diagnostic must never
// override a transfer error or invalidate a complete result.
static uint64_t report(uint32_t log, unsigned status, const char *message) {
    while (log && *message) {
        struct transfer t = raw(RAW_WRITE, log, *message++, 1);
        if (t.status != OK || t.count != 1) break;
    }
    return status;
}

// Put actual instructions on a later page. Each invocation keeps up
// to 512 input bytes on its own stack while it processes the suffix.
// On return the deepest chunk goes first, in reverse byte order.
[[gnu::aligned(4096), gnu::noinline]]
static bool reverse(const uint8_t *input, unsigned length, uint32_t output) {
    uint8_t saved[CHUNK];
    unsigned n = length < CHUNK ? length : CHUNK;
    for (unsigned i = 0; i < n; ++i) saved[i] = input[i];
    if (length > n && !reverse(input + n, length - n, output)) return false;

    while (n) {
        uint64_t bytes = 0;
        unsigned count = 0;
        while (n && count < 8) {
            uint8_t c = saved[--n];
            bytes |= (uint64_t)hex[c >> 4] << (8 * count++);
            bytes |= (uint64_t)hex[c & 15] << (8 * count++);
        }
        struct transfer t = raw(RAW_WRITE, output, bytes, count);
        if (t.status != OK || t.count != count) return false;
    }
    return true;
}

uint64_t program_main(const struct launch *record, size_t length) {
    struct streams s;
    if (!discover(record, length, &s)) return 1;
    if (!s.input || !s.output) return report(s.diagnostics, 1, "missing stream\r\n");

    // Read every byte before marking each page. A short input still
    // checks the full zero tail. The first store on each page records
    // progress through a CPU-only phase with no stream calls.
    if (remaining != sizeof arena) return report(s.diagnostics, 2, "bad counter\r\n");
    for (unsigned i = 0; i < sizeof arena; i += PAGE) {
        volatile uint8_t *first = arena + i;
        for (unsigned j = 0; j < PAGE; ++j)
            if (first[j]) return report(s.diagnostics, 2, "dirty arena\r\n");
        *first = 0xa5;
    }
    for (;;) {
        struct transfer t = raw(RAW_READ, s.input, 0, 8);
        if (t.status == END && !t.count) break;
        if (t.status != OK || !t.count || t.count > 8)
            return report(s.diagnostics, 3, "read failed\r\n");
        if (t.count > remaining) return report(s.diagnostics, 4, "arena full\r\n");
        for (unsigned i = 0; i < t.count; ++i) {
            arena[sizeof arena - remaining] = (uint8_t)(t.bytes >> (8 * i));
            --remaining;
        }
    }

    // Bound recursion at sixteen active chunks for any input length.
    // Visit blocks from the end so the whole stream reverses as one.
    unsigned used = sizeof arena - remaining;
    while (used) {
        unsigned n = used < BLOCK ? used : BLOCK;
        used -= n;
        if (!reverse(arena + used, n, s.output))
            return report(s.diagnostics, 5, "write failed\r\n");
    }
    return report(s.diagnostics, 0, "done\r\n");
}
