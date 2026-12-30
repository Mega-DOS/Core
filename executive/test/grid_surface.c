// executive/test/grid_surface.c  |  Own the pixels while an application chooses a cell.
//
// Keep the same padded surface alive across the request and reply. Only
// this fixture sees its address. See executive/docs/README.md.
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

static bool exercise(unsigned width, unsigned height, bool enlarge) {
    // Three padding pixels per row and a guard word on each end.
    unsigned stride = width + 3, words = stride * height + 2;
    uint32_t *storage = malloc(words * sizeof *storage);
    if (!storage) return false;
    memset(storage, 0xff, words * sizeof *storage);
    struct surface s = {storage + 1, width, height, stride, false};
    struct bitmap_grid grid = bitmap_measure(&s, enlarge);
    struct bitmap_style style = {0x52f7cb, 0};
    unsigned w = 8 * grid.scale, h = 16 * grid.scale;
    unsigned right = 0, bottom = 0;
    bool ok = true;
    if (grid.scale) {
        send_word(grid.columns);
        send_word(grid.rows);
        uint32_t x, y;
        if (fflush(stdout) || ferror(stdout) || !receive_word(&x) || !receive_word(&y)
            || getchar() != EOF || ferror(stdin)
            || x != grid.columns - 1 || y != grid.rows - 1) {
            free(storage);
            return false;
        }
        // Use the actual reply for all three draws. The neighboring
        // coordinates immediately outside the grid must both fail.
        ok = bitmap_draw(&s, enlarge, x, y, 0x2588, style)
             && !bitmap_draw(&s, enlarge, x + 1, y, 'X', style)
             && !bitmap_draw(&s, enlarge, x, y + 1, 'Y', style);
        right = width - (width % w + 1) / 2;
        bottom = height - (height % h + 1) / 2;
    } else {
        // No grid means no report, no application and no painted pixel.
        ok = !grid.columns && !grid.rows && !bitmap_draw(&s, enlarge, 0, 0, 'X', style);
    }
    for (unsigned row = 0; row < height; ++row)
        for (unsigned col = 0; col < stride; ++col) {
            bool block = col >= right - w && col < right && row >= bottom - h && row < bottom;
            if (s.pixels[row * stride + col] != (block ? style.ink : UINT32_MAX)) ok = false;
        }
    ok = ok && storage[0] == UINT32_MAX && storage[words - 1] == UINT32_MAX;
    free(storage);
    // Report the observed scale to the host only after pixel verification.
    if (ok && grid.scale) putchar(grid.scale);
    return ok && !fflush(stdout) && !ferror(stdout);
}

int main(int argc, char **argv) {
    if (argc != 4) return 1;
    unsigned values[3];
    for (unsigned i = 0; i < 3; ++i) {
        char *end;
        unsigned long value = strtoul(argv[i + 1], &end, 10);
        // Bound this host fixture's allocation and index arithmetic.
        if (end == argv[i + 1] || *end || value > (i == 2 ? 1u : 4096u)) return 1;
        values[i] = value;
    }
    return exercise(values[0], values[1], values[2]) ? 0 : 1;
}
