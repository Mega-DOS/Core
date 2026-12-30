// executive/test/grid_surface.c  |  Own the pixels while an application chooses a cell.
//
// Keep the same padded allocation across requests, resizes and retries.
// Only this fixture sees its address. See executive/docs/README.md.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "bitmap.h"

// These eight bytes are input to GRID alone. Never copy a native struct.
static void send_word(uint32_t value) {
    for (unsigned i = 0; i < 4; ++i) putchar((value >> (8 * i)) & 255);
}

static bool receive_word(uint32_t *value) {
    *value = 0;
    for (unsigned i = 0; i < 4; ++i) {
        int byte = getchar();
        if (byte == EOF) return false;
        *value |= (uint32_t)byte << (8 * i);
    }
    return true;
}

struct cell { uint32_t x, y; };

static bool exercise(uint32_t *storage, unsigned allocated_rows, struct surface s,
                     bool enlarge, struct cell *last) {
    // Fill the entire backing store with a sentinel before measuring,
    // including the newly hidden strip. Check it before the next view.
    unsigned words = s.stride * allocated_rows + 2;
    memset(storage, 0xff, words * sizeof *storage);
    struct bitmap_grid grid = bitmap_measure(&s, enlarge);
    struct bitmap_style style = {0x52f7cb, 0};
    unsigned w = 8 * grid.scale, h = 16 * grid.scale;
    unsigned right = 0, bottom = 0;
    bool ok = true;
    if (grid.scale) {
        // The size byte belongs to the host test harness alone. Only
        // the two counts go to GRID. Bound replies independently too.
        putchar(8);
        send_word(grid.columns);
        send_word(grid.rows);
        uint32_t x, y;
        if (fflush(stdout) || ferror(stdout) || getchar() != 8
            || !receive_word(&x) || !receive_word(&y)
            || x != grid.columns - 1 || y != grid.rows - 1) return false;
        *last = (struct cell){x, y};
        // Use the actual reply for all three draws. The neighboring
        // coordinates immediately outside the grid must both fail.
        ok = bitmap_draw(&s, enlarge, x, y, 0x2588, style)
             && !bitmap_draw(&s, enlarge, x + 1, y, 'X', style)
             && !bitmap_draw(&s, enlarge, x, y + 1, 'Y', style);
        right = s.width - (s.width % w + 1) / 2;
        bottom = s.height - (s.height % h + 1) / 2;
    } else {
        // A stale last cell and even the origin must both fail.
        ok = !grid.columns && !grid.rows
             && !bitmap_draw(&s, enlarge, last->x, last->y, 0x2588, style)
             && !bitmap_draw(&s, enlarge, 0, 0, 'X', style);
    }
    for (unsigned row = 0; row < allocated_rows; ++row)
        for (unsigned col = 0; col < s.stride; ++col) {
            bool block = col >= right - w && col < right && row >= bottom - h && row < bottom;
            if (s.pixels[row * s.stride + col] != (block ? style.ink : UINT32_MAX)) ok = false;
        }
    if (!ok || storage[0] != UINT32_MAX || storage[words - 1] != UINT32_MAX) return false;
    if (!grid.scale) {
        // Announce an empty report only after the refusal and pixel checks.
        // Keep this view alive until the caller finishes serial recovery.
        putchar(0);
        if (fflush(stdout) || ferror(stdout) || getchar() != 0) return false;
    }
    putchar(grid.scale);
    return !fflush(stdout) && !ferror(stdout);
}

static bool dimension(const char *text, unsigned limit, unsigned *result) {
    char *end;
    unsigned long value = strtoul(text, &end, 10);
    if (end == text || *end || value > limit) return false;
    *result = value;
    return true;
}

int main(int argc, char **argv) {
    // The first view bounds every later view. Retain the stride, three
    // padding words per full row, both guards and the last accepted cell.
    unsigned width, height, enlarge;
    if (argc < 4 || argc % 2 || !dimension(argv[1], 4096, &width)
        || !dimension(argv[2], 4096, &height) || !dimension(argv[3], 1, &enlarge)) return 1;
    unsigned stride = width + 3;
    uint32_t *storage = malloc((stride * height + 2) * sizeof *storage);
    if (!storage) return 1;
    struct surface s = {storage + 1, width, height, stride, false};
    struct cell last = {};
    bool ok = exercise(storage, height, s, enlarge, &last);
    for (int i = 4; ok && i < argc; i += 2) {
        ok = dimension(argv[i], width, &s.width) && dimension(argv[i + 1], height, &s.height)
             && exercise(storage, height, s, enlarge, &last);
    }
    free(storage);
    return ok && getchar() == EOF && !ferror(stdin) ? 0 : 1;
}
