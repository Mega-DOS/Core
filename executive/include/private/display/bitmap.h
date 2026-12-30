// executive/include/private/display/bitmap.h  |  Workstation cells on a checked surface.
//
// Host-first interface, private to display. See executive/docs/README.md.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#pragma once
#include <md/hal/surface.h>

enum { BITMAP_WIDTH = 8, BITMAP_HEIGHT = 16 };

struct bitmap_glyph {
    uint16_t scalar;
    uint8_t rows[BITMAP_HEIGHT];
};

// Slot zero holds the missing glyph. Use the conversions below for bytes.
extern const struct bitmap_glyph bitmap_font[256];
uint32_t bitmap_screen_symbol(uint8_t slot);
uint32_t bitmap_cp437_text(uint8_t byte);

struct bitmap_grid {
    uint32_t columns, rows, scale;
};

struct bitmap_style {
    uint32_t ink, paper; // 0xRRGGBB
};

// Zero dimensions mean serial only. Request enlargement explicitly.
// Keep the checked surface and its mapping stable throughout a draw.
struct bitmap_grid bitmap_measure(const struct surface *s, bool enlarge);
bool bitmap_draw(const struct surface *s, bool enlarge, uint32_t x, uint32_t y,
                 uint32_t scalar, struct bitmap_style style);
