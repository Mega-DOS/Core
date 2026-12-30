// executive/test/test_bitmap.c  |  Measure and paint the workstation grid on the host.
//
// Send two RGB frames to test_bitmap.py. See executive/docs/README.md.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <md/executive/display.h>
#include "bitmap.h"

static uint32_t pixels[800 * 1284];
static const struct bitmap_style normal = {0xdbe8fa, 0x0c1530};
static const struct bitmap_style accent = {0x52f7cb, 0x0c1530};

static void geometry(unsigned w, unsigned h, bool large, unsigned columns, unsigned rows,
                     unsigned scale, unsigned left, unsigned top) {
    memset(pixels, 0xff, sizeof pixels);
    struct surface s = {pixels, w, h, w + 3, true};
    assert(s.stride * h <= sizeof pixels / sizeof *pixels);
    struct bitmap_grid grid = bitmap_measure(&s, large);
    assert(grid.columns == columns && grid.rows == rows && grid.scale == scale);
    assert(!bitmap_draw(&s, large, columns, 0, 'A', accent));
    assert(!bitmap_draw(&s, large, 0, rows, 'A', accent));
    assert(!bitmap_draw(&s, large, UINT32_MAX, UINT32_MAX, 'A', accent));
    // A client using the returned dimensions must reach the final cell
    // and leave every other pixel, border and padding word untouched.
    if (scale) assert(bitmap_draw(&s, large, grid.columns - 1, grid.rows - 1, 0x2588, accent));
    unsigned right = left + columns * 8 * scale, bottom = top + rows * 16 * scale;
    for (unsigned y = 0; y < h; ++y)
        for (unsigned x = 0; x < s.stride; ++x) {
            bool lit = x >= right - 8 * scale && x < right && y >= bottom - 16 * scale && y < bottom;
            assert(pixels[y * s.stride + x] == (lit ? 0xcbf752 : UINT32_MAX));
        }
}

static void limits(void) {
    geometry(800, 600, false, 100, 37, 1, 0, 4);
    geometry(800, 600, true, 100, 37, 1, 0, 4);
    geometry(1280, 800, false, 160, 50, 1, 0, 0);
    geometry(1280, 800, true, 80, 25, 2, 0, 0);
    geometry(1279, 800, true, 159, 50, 1, 3, 0);
    geometry(1280, 799, true, 160, 49, 1, 0, 7);
    geometry(640, 400, true, 80, 25, 1, 0, 0);
    geometry(639, 400, false, 0, 0, 0, 0, 0);
    geometry(640, 399, true, 0, 0, 0, 0, 0);
    assert(!bitmap_draw(NULL, false, 0, 0, 'A', normal));
    struct surface bad[] = {
        {NULL, 640, 400, 640, false},
        {pixels, 640, 400, 639, false},
        {pixels, 640, UINT32_MAX, UINT32_MAX, false},
        {(uint32_t *)(UINTPTR_MAX - 3), 640, 400, 640, false},
    };
    for (unsigned i = 0; i < sizeof bad / sizeof *bad; ++i)
        assert(!bitmap_draw(&bad[i], false, 0, 0, 'A', normal));
}

// Independent transcription in screen order. IBMGRAPH's general PC
// column supplies 01..1F and 7F. CP437 supplies the high half.
static const uint16_t symbols[] =
    u" ☺☻♥♦♣♠•◘○◙♂♀♪♫☼►◄↕‼¶§▬↨↑↓→←∟↔▲▼"
    u" !\"#$%&'()*+,-./0123456789:;<=>?"
    u"@ABCDEFGHIJKLMNOPQRSTUVWXYZ[\\]^_"
    u"`abcdefghijklmnopqrstuvwxyz{|}~⌂"
    u"ÇüéâäàåçêëèïîìÄÅÉæÆôöòûùÿÖÜ¢£¥₧ƒ"
    u"áíóúñÑªº¿⌐¬½¼¡«»░▒▓│┤╡╢╖╕╣║╗╝╜╛┐"
    u"└┴┬├─┼╞╟╚╔╩╦╠═╬╧╨╤╥╙╘╒╓╫╪┘┌█▄▌▐▀"
    u"αßΓπΣσµτΦΘΩδ∞φε∩≡±≥≤⌠⌡÷≈°∙·√ⁿ²■\u00a0";

static void inventory(void) {
    static_assert(sizeof symbols / sizeof *symbols == 257);
    static_assert(sizeof bitmap_font == 4608);
    static_assert(sizeof(struct bitmap_grid) == 12 && sizeof(struct bitmap_style) == 8);
    assert(bitmap_font[0].scalar == 0xfffd);
    for (unsigned i = 0; i < 256; ++i) {
        assert(bitmap_screen_symbol(i) == symbols[i]);
        assert(bitmap_cp437_text(i) == (i < 128 ? i : symbols[i]));
        const uint8_t blank[16] = {0};
        bool space = i == 32 || i == 255;
        assert((memcmp(blank, bitmap_font[i].rows, 16) == 0) == space);
        for (unsigned j = 0; j < i; ++j) {
            assert(bitmap_font[i].scalar != bitmap_font[j].scalar);
            if (!space) assert(memcmp(bitmap_font[i].rows, bitmap_font[j].rows, 16));
        }
    }

    struct surface s = {pixels, 640, 400, 640, false};
    struct terminal t;
    terminal_init(&t, &s, &stage0_font, 1, 2, 3);
    terminal_put(&t, 'A', false);
    assert(t.x == 1);
    terminal_put(&t, 0x0d, false);
    assert(t.x == 0 && t.y == 0 && t.cells[0][0] == 'A');
    assert(bitmap_cp437_text(0x0d) == '\r' && bitmap_screen_symbol(0x0d) == 0x266a);

    // Changing style must preserve the note's silhouette. Unknown
    // scalars, even one with the same low 16 bits, use the missing glyph.
    assert(bitmap_draw(&s, false, 0, 0, 0x266a, normal));
    assert(bitmap_draw(&s, false, 1, 0, bitmap_screen_symbol(13), accent));
    assert(bitmap_draw(&s, false, 2, 0, 0x1266a, normal));
    for (unsigned y = 0; y < 16; ++y)
        for (unsigned x = 0; x < 8; ++x) {
            uint32_t *p = pixels + y * 640 + x;
            bool note = bitmap_font[13].rows[y] & (128 >> x);
            bool missing = bitmap_font[0].rows[y] & (128 >> x);
            assert(p[0] == (note ? normal.ink : normal.paper));
            assert(p[8] == (note ? accent.ink : accent.paper));
            assert(p[16] == (missing ? normal.ink : normal.paper));
        }
}

// Read every painted boundary against the expected strokes in clockwise
// order from north. A shared track position makes adjacent cells join.
static void edges(const struct surface *s, unsigned scale) {
    static const char tracks[40][5] = {
        "1010","1011","1012","2021","0021","0012","2022","2020","0022","2002",
        "2001","1002","0011","1100","1101","0111","1110","0101","1111","1210",
        "2120","2200","0220","2202","0222","2220","0202","2222","1202","2101",
        "0212","0121","2100","1200","0210","0120","2121","1212","1001","0110"
    };
    for (unsigned i = 0; i < 40; ++i) {
        assert(bitmap_draw(s, scale == 2, i, 0, symbols[179 + i], normal));
        for (unsigned side = 0; side < 4; ++side) {
            unsigned mid = side % 2 ? 7 : 3;
            unsigned gap = side % 2 ? 2 : 1;
            unsigned length = side % 2 ? 16 : 8;
            for (unsigned j = 0; j < length * scale; ++j) {
                unsigned x = side == 1 ? 8 * scale - 1 : side == 3 ? 0 : j;
                unsigned y = side == 0 ? 0 : side == 2 ? 16 * scale - 1 : j;
                unsigned pos = j / scale;
                char kind = tracks[i][side];
                bool hit = (kind == '1' && pos == mid) ||
                           (kind == '2' && (pos == mid - gap || pos == mid + gap));
                assert(pixels[y * s->stride + i * 8 * scale + x] == (hit ? normal.ink : normal.paper));
            }
        }
    }
}

static void line(const struct surface *s, unsigned row, unsigned col, const uint16_t *text,
                 struct bitmap_style style) {
    for (; *text; ++col, ++text)
        assert(bitmap_draw(s, true, col, row, *text, style));
}

static void frame(unsigned scale) {
    struct surface s = {pixels, 640 * scale, 400 * scale, 640 * scale, false};
    struct bitmap_grid grid = bitmap_measure(&s, true);
    assert(grid.columns == 80 && grid.rows == 25 && grid.scale == scale);
    edges(&s, scale);
    for (unsigned y = 0; y < grid.rows; ++y)
        for (unsigned x = 0; x < grid.columns; ++x)
            assert(bitmap_draw(&s, true, x, y, ' ', normal));

    line(&s, 1, 3, u"Mega-DOS   /   Workstation bitmap   /   80 x 25", accent);
    line(&s, 3, 3, u"O0o   1Il|i   2Zz   5Ss   B8   6G   9gq   rn m   []{}()<>   \\ /", normal);
    line(&s, 5, 3, u"┌────┬────┐   ╔════╦════╗   ╒════╤════╕   ╓────╥────╖       ░▒▓█▄▀▌▐", accent);
    line(&s, 6, 3, u"│    │    │   ║    ║    ║   │    │    │   ║    ║    ║", accent);
    line(&s, 7, 3, u"├────┼────┤   ╠════╬════╣   ╞════╪════╡   ╟────╫────╢       ☺☻ ♥♦♣♠", accent);
    line(&s, 8, 3, u"│    │    │   ║    ║    ║   │    │    │   ║    ║    ║", accent);
    line(&s, 9, 3, u"└────┴────┘   ╚════╩════╝   ╘════╧════╛   ╙────╨────╜       ↑↓→← ♪♫", accent);
    line(&s, 12, 3, u"Screen slots   /   00-FF", accent);
    for (unsigned i = 0; i < 256; ++i)
        assert(bitmap_draw(&s, true, 3 + (i % 32) * 2, 14 + i / 32, symbols[i], normal));
    line(&s, 23, 3, u"0D    Screen  ♪     Text  CR", accent);

    // The host PNG writer expects RGB, independent of native word order.
    for (unsigned i = 0; i < s.width * s.height; ++i) {
        putchar((pixels[i] >> 16) & 255);
        putchar((pixels[i] >> 8) & 255);
        putchar(pixels[i] & 255);
    }
}

int main(void) {
    limits();
    inventory();
    frame(1);
    frame(2);
    return fflush(stdout) || ferror(stdout);
}
