// executive/include/public/md/executive/font.h  |  Read the fixed-width Stage 0 bitmap font.
//
// Rows store the high bit at the left edge. The shipped lettering is
// shared by the emergency UEFI display and monitor. See executive/docs/README.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#pragma once
#include <stdint.h>

// A 5 by 9 bitmap fits in a 7 by 12 cell with room for descenders,
// separation between letters and an underline cursor.
enum { CELL_W = 7, CELL_H = 12 };
struct font { uint8_t rows[128][9]; };

// A cell leaves one blank dot above and to the left of the glyph.
// Within the bitmap, bit 4 is the leftmost dot and bit 0 the rightmost.
static inline bool glyph_dot(const uint8_t *glyph, unsigned row, unsigned col) {
    return row >= 1 && row <= 9 && col >= 1 && col <= 5
        && (glyph[row - 1] & (1u << (5 - col)));
}

extern const struct font stage0_font;
