// test/host/arena_io.c  |  Exercise the arena program through host streams.
//
// Replace the ring 3 call with counted stdio. The actual record reader,
// guest transformation and stream loops run unchanged. See
// docs/test/guest-programs.md for the separate guest checks.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include "streams.h"

enum { SOURCE = 47, RESULT = 23, LOG = 90 };

struct transfer raw(uint64_t op, uint32_t handle, uint64_t bytes, uint64_t count) {
    assert(count && count <= 8);
    if (op == RAW_READ) {
        assert(handle == SOURCE && !bytes);
        unsigned i = 0;
        for (; i < count; ++i) {
            int c = getchar();
            if (c == EOF) break;
            bytes |= (uint64_t)c << (8 * i);
        }
        assert(!ferror(stdin));
        return (struct transfer){i ? OK : END, i, bytes};
    }
    assert(op == RAW_WRITE && (handle == RESULT || handle == LOG));
    FILE *stream = handle == RESULT ? stdout : stderr;
    for (unsigned i = 0; i < count; ++i)
        assert(fputc((uint8_t)(bytes >> (8 * i)), stream) != EOF);
    return (struct transfer){OK, count, bytes};
}

uint64_t program_main(const struct launch *, size_t);

int main(void) {
    size_t length = sizeof(struct launch) + 3 * sizeof(struct grant);
    struct launch *record = calloc(1, length);
    assert(record);
    record->magic = 0x504c444d;
    record->version = 1;
    record->header = sizeof *record;
    record->length = length;
    record->grants = 3;
    record->stream[0] = (struct grant){3, LOG, 2, 0x00080100};
    record->stream[1] = (struct grant){1, SOURCE, 1, 0x00010100};
    record->stream[2] = (struct grant){2, RESULT, 2, 0x00080100};
    int status = (int)program_main(record, length);
    free(record);
    return status;
}
