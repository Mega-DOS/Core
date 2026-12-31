// executive/test/cell_bitmap.c  |  Paint one client's recorded cells on the host.
//
// Each native record contains a scalar, ink and paper. No widget
// declarations or video device are needed. See executive/docs/README.md.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include <assert.h>
#include <stdio.h>
#include "bitmap.h"

int main(void) {
    static uint32_t pixels[803 * 600 + 2];
    int32_t info[5];
    while (fread(info, sizeof info, 1, stdin) == 1) {
        assert((info[0] == 80 && info[1] == 25) || (info[0] == 100 && info[1] == 37));
        unsigned width = info[0] * 8, height = width == 640 ? 400 : 600;
        struct surface s = {pixels + 1, width, height, width + 3, false};
        struct bitmap_grid grid = bitmap_measure(&s, false);
        assert(grid.columns == (unsigned)info[0] && grid.rows == (unsigned)info[1] && grid.scale == 1);
        unsigned top = (height - 16 * grid.rows) / 2;
        for (size_t i = 0; i < s.stride * height + 2; ++i) pixels[i] = UINT32_MAX;
        unsigned cursors = 0;
        for (int y = 0; y < info[1]; ++y)
            for (int x = 0; x < info[0]; ++x) {
                uint32_t cell[3];
                assert(fread(cell, sizeof cell, 1, stdin) == 1);
                uint32_t fg = cell[1], bg = cell[2];
                bool cursor = info[2] && x == info[3] && y == info[4];
                cursors += cursor;
                struct bitmap_style style = cursor ? (struct bitmap_style){bg, fg}
                                                   : (struct bitmap_style){fg, bg};
                assert(bitmap_draw(&s, false, x, y, cell[0], style));
                // The draft retains the unsupported scalar. Only these
                // pixels use the fallback artwork from slot zero.
                if (cell[0] == 0x1f642) {
                    for (unsigned row = 0; row < 16; ++row) {
                        unsigned at = (top + 16*y + row) * s.stride + 8*x;
                        for (unsigned bit = 0; bit < 8; ++bit) {
                            bool ink = bitmap_font[0].rows[row] & (128 >> bit);
                            assert(s.pixels[at + bit] == (ink ? style.ink : style.paper));
                        }
                    }
                }
            }
        assert(cursors == (unsigned)info[2]);
        assert(pixels[0] == UINT32_MAX && pixels[s.stride * height + 1] == UINT32_MAX);
        for (unsigned y = 0; y < height; ++y) {
            uint8_t row[800 * 3];
            for (unsigned x = 0; x < s.stride; ++x) {
                uint32_t p = s.pixels[y * s.stride + x];
                bool margin = y < top || y >= height - top || x >= width;
                assert((p == UINT32_MAX) == margin);
                if (x >= width) continue;
                if (margin) p = 0x101932;
                row[3*x] = p >> 16;
                row[3*x + 1] = p >> 8;
                row[3*x + 2] = p;
            }
            assert(fwrite(row, 3, width, stdout) == width);
        }
    }
    return ferror(stdin) || fflush(stdout) || ferror(stdout);
}
