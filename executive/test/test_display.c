// executive/test/test_display.c  |  Exercise fixed-width text rendering on the host.
//
// The renderer receives a checked surface backed by a sentinel-filled array.
// See executive/docs/README.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <md/executive/display.h>

static void pixels(bool red_first) {
    // Two columns by two lines, with three sentinel pixels after each
    // scan line. These letters use opposite corners of the bitmap.
    static const struct font font = {.rows = {['A'] = {16}, ['B'] = {[8] = 1}}};
    enum { WIDTH = CELL_W * 2, STRIDE = WIDTH + 3, HEIGHT = CELL_H * 2 };
    uint32_t storage[2 + HEIGHT * STRIDE];
    memset(storage, 0xff, sizeof storage);
    uint32_t *p = storage + 1;
    struct surface screen = {p, WIDTH, HEIGHT, STRIDE, red_first};
    struct terminal t;
    terminal_init(&t, &screen, &font, 0x123456, 0xffaa00, 0x070707);
    uint32_t ink = red_first ? 0x563412 : 0x123456;
    uint32_t accent = red_first ? 0x00aaff : 0xffaa00;
    terminal_put(&t, 'A', false);
    terminal_present(&t, NULL, 0);
    assert(p[STRIDE + 1] == ink && p[10*STRIDE + CELL_W] == accent);

    terminal_put(&t, 'B', true);
    terminal_put(&t, '\r', false);
    terminal_put(&t, '\n', false);
    terminal_present(&t, NULL, 0);
    assert(p[STRIDE + 1] == ink && p[10*STRIDE + CELL_W] == 0x070707);
    assert(p[9*STRIDE + CELL_W + 5] == accent);
    // Fill the second line, then let the third letter force a scroll.
    terminal_put(&t, 'B', false);
    terminal_put(&t, 'A', true);
    terminal_put(&t, 'A', false);
    terminal_present(&t, NULL, 0);
    assert(p[9*STRIDE + 5] == ink && p[STRIDE + CELL_W + 1] == accent);
    assert(p[(CELL_H+1)*STRIDE + 1] == ink && p[STRIDE + 1] == 0x070707);
    terminal_clear(&t);
    assert(storage[0] == UINT32_MAX && p[HEIGHT*STRIDE] == UINT32_MAX);
    for (unsigned y = 0; y < HEIGHT; ++y)
        for (unsigned x = 0; x < STRIDE; ++x)
            assert(p[y*STRIDE + x] == (x < WIDTH ? 0x070707 : UINT32_MAX));

    // No complete cell fits. Even initialization must leave pixels alone.
    screen.width = CELL_W - 1;
    terminal_init(&t, &screen, &font, 1, 2, 3);
    terminal_put(&t, 'A', false);
    terminal_present(&t, NULL, 0);
    assert(p[0] == 0x070707);
}

int main(void) {
    pixels(false);
    pixels(true);
    puts("Display pixels, RGB/BGR, padding, cursor, wrap and scroll passed");
}
