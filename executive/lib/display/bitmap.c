// executive/lib/display/bitmap.c  |  Paint one Unicode cell on a workstation grid.
//
// HAL owns the mapping. The caller handles text controls before drawing.
// See executive/docs/README.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include "bitmap.h"
#include "raster.h"

uint32_t bitmap_screen_symbol(uint8_t slot) {
    // IBMGRAPH supplies no picture at 00. Treat an empty slot as a space.
    return slot ? bitmap_font[slot].scalar : ' ';
}

uint32_t bitmap_cp437_text(uint8_t byte) {
    // CP437 shares printable slots with the screen. Preserve C0 and DEL
    // for the stream consumer, including carriage return at 0D.
    if (byte < 128) return byte;
    return bitmap_font[byte].scalar;
}

static const uint8_t *glyph_rows(uint32_t scalar) {
    if (scalar >= ' ' && scalar <= '~') return bitmap_font[scalar].rows;
    for (unsigned slot = 1; slot < 256; ++slot)
        if (bitmap_font[slot].scalar == scalar) return bitmap_font[slot].rows;
    return bitmap_font[0].rows;
}

struct bitmap_grid bitmap_measure(const struct surface *s, bool enlarge) {
    if (!s || !s->pixels || s->width < 80 * BITMAP_WIDTH || s->height < 25 * BITMAP_HEIGHT
        || s->width > s->stride) return (struct bitmap_grid){0};
    // Widen before multiplying. Even a valid pixel index must fit as a
    // byte address through the last byte of the last visible pixel.
    uint64_t count = (uint64_t)(s->height - 1) * s->stride + s->width;
    if (count > UINTPTR_MAX / sizeof *s->pixels ||
        (uintptr_t)s->pixels > UINTPTR_MAX - (count * sizeof *s->pixels - 1))
        return (struct bitmap_grid){0};

    uint32_t columns = s->width / BITMAP_WIDTH, rows = s->height / BITMAP_HEIGHT;
    uint32_t scale = enlarge && columns >= 160 && rows >= 50 ? 2 : 1;
    return (struct bitmap_grid){columns / scale, rows / scale, scale};
}

bool bitmap_draw(const struct surface *s, bool enlarge, uint32_t x, uint32_t y,
                 uint32_t scalar, struct bitmap_style style) {
    struct bitmap_grid grid = bitmap_measure(s, enlarge);
    if (x >= grid.columns || y >= grid.rows) return false;

    // Whole cells bound both products. Center the grid and leave the
    // leftover pixels, scan line padding and neighboring cells untouched.
    uint32_t w = grid.scale * BITMAP_WIDTH, h = grid.scale * BITMAP_HEIGHT;
    uint32_t left = (s->width % w) / 2 + x * w;
    uint32_t top = (s->height % h) / 2 + y * h;
    uint32_t ink = pack_color(style.ink, s->red_first);
    uint32_t paper = pack_color(style.paper, s->red_first);
    const uint8_t *rows = glyph_rows(scalar);
    for (uint32_t dy = 0; dy < h; ++dy) {
        volatile uint32_t *out = s->pixels + (uintptr_t)(top + dy) * s->stride + left;
        uint8_t row = rows[dy / grid.scale];
        for (uint32_t dx = 0; dx < w; ++dx)
            out[dx] = row & (0x80u >> (dx / grid.scale)) ? ink : paper;
    }
    return true;
}
