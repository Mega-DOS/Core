// executive/test/test_field.c  |  Exercise counted text and its bitmap view on the host.
//
// All offsets start at zero. Use real split writes and fixed buffers.
// See executive/docs/README.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "bitmap.h"
#include "field.h"

static void position(const struct text_field *f, size_t byte, size_t point, size_t column) {
    // A client can count editing steps and displayed cells independently.
    size_t at = 0, steps = 0, cells = 0;
    while (at < f->cursor) {
        struct field_unit u;
        assert(field_next(f, at, &u) && u.end > at);
        at = u.end;
        ++steps;
        cells += u.width;
    }
    assert(at == f->cursor && at == byte && steps == point && cells == column);
}

static void expect(const struct text_field *f, const uint8_t *expected, size_t count) {
    const uint8_t *bytes;
    size_t length;
    assert(field_text(f, &bytes, &length) && length == count);
    assert(!count || !memcmp(bytes, expected, count));
}

static void split_corner(void) {
    const uint8_t corner[] = {0xe2, 0x94, 0x8c};
    uint8_t storage[3];
    struct text_field f;
    struct field_unit u;
    field_begin(&f, storage, sizeof storage);
    for (size_t i = 0; i < 2; ++i) {
        assert(field_write(&f, corner + i, 1) == FIELD_PENDING);
        assert(field_write(&f, NULL, 0) == FIELD_PENDING);
        assert(!field_next(&f, 0, &u) && !field_edit(&f, FIELD_BACKSPACE));
        const uint8_t *saved = NULL;
        size_t count = 0;
        assert(!field_text(&f, &saved, &count) && !saved && !count);
        position(&f, 0, 0, 0);
    }
    assert(field_write(&f, corner + 2, 1) == FIELD_OK);
    assert(field_next(&f, 0, &u) && u.end == 3 && u.width == 1 && u.cells[0] == 0x250c);
    assert(!field_next(&f, 1, &u) && !field_next(&f, 2, &u) && !field_next(&f, 3, &u));
    assert(field_finish(&f));
    expect(&f, corner, 3);
    position(&f, 3, 1, 1);
    assert(field_edit(&f, FIELD_BACKSPACE));
    expect(&f, NULL, 0);
    position(&f, 0, 0, 0);
    assert(!field_edit(&f, FIELD_LEFT) && !field_edit(&f, FIELD_RIGHT));
    assert(!field_edit(&f, FIELD_DELETE) && !field_edit(&f, FIELD_BACKSPACE));
}

static void edits(void) {
    const uint8_t input[] = {'A', 0xc3, 0xa9, 'e', 0xcc, 0x81, 'B'};
    uint8_t storage[sizeof input];
    struct text_field f;
    field_begin(&f, storage, sizeof storage);
    assert(field_write(&f, input, sizeof input) == FIELD_OK && field_finish(&f));
    position(&f, 7, 5, 5);
    assert(!field_edit(&f, FIELD_DELETE) && !field_edit(&f, FIELD_RIGHT));
    assert(field_edit(&f, FIELD_LEFT) && field_edit(&f, FIELD_BACKSPACE));
    position(&f, 4, 3, 3);
    expect(&f, (const uint8_t[]){'A', 0xc3, 0xa9, 'e', 'B'}, 5);
    assert(field_edit(&f, FIELD_BACKSPACE));
    assert(field_edit(&f, FIELD_LEFT));
    position(&f, 1, 1, 1);
    assert(field_edit(&f, FIELD_RIGHT));
    position(&f, 3, 2, 2);
    assert(field_edit(&f, FIELD_BACKSPACE));
    expect(&f, (const uint8_t[]){'A', 'B'}, 2);
    assert(field_insert(&f, input + 1, 5));
    expect(&f, input, sizeof input);
    assert(field_edit(&f, FIELD_LEFT) && field_edit(&f, FIELD_DELETE));
    assert(field_edit(&f, FIELD_LEFT) && field_edit(&f, FIELD_LEFT));
    assert(field_edit(&f, FIELD_DELETE));
    position(&f, 1, 1, 1);
    expect(&f, (const uint8_t[]){'A', 'e', 'B'}, 3);
    assert(field_edit(&f, FIELD_LEFT) && field_edit(&f, FIELD_DELETE));
    position(&f, 0, 0, 0);
    expect(&f, (const uint8_t[]){'e', 'B'}, 2);
}

static void view(void) {
    const uint8_t input[] = {0xe2, 0x94, 0x8c, 0, 0xf0, 0x9f, 0x99, 0x82, '\r', '\n', 0x1a};
    uint8_t storage[sizeof input];
    struct text_field f;
    field_begin(&f, storage, sizeof storage);
    for (size_t i = 0; i < sizeof input; ++i) {
        enum field_status status = field_write(&f, input + i, 1);
        assert(status == FIELD_OK || status == FIELD_PENDING);
        if (i == 6) position(&f, 4, 2, 5);
    }
    assert(field_finish(&f));
    position(&f, 11, 6, 18);
    struct field_unit u;
    assert(field_next(&f, 3, &u) && u.width == 4 && u.end == 4);
    assert(u.cells[0] == '\\' && u.cells[1] == 'x' && u.cells[2] == '0' && u.cells[3] == '0');
    assert(field_next(&f, 4, &u) && u.width == 1 && u.cells[0] == 0x1f642);
    // Render the unsupported scalar. The pixels show the fallback while
    // export must still contain the original four bytes.
    static uint32_t pixels[640 * 400];
    struct surface s = {pixels, 640, 400, 640, false};
    struct bitmap_style style = {1, 0};
    assert(bitmap_draw(&s, false, 5, 0, u.cells[0], style));
    for (unsigned y = 0; y < 16; ++y)
        for (unsigned x = 0; x < 8; ++x)
            assert(pixels[y * 640 + 40 + x] == ((bitmap_font[0].rows[y] >> (7 - x)) & 1u));
    expect(&f, input, sizeof input);
    for (unsigned i = 0; i < 4; ++i) assert(field_edit(&f, FIELD_LEFT));
    position(&f, 4, 2, 5);
    assert(field_finish(&f) && field_edit(&f, FIELD_RIGHT));
    position(&f, 8, 3, 6);
    assert(field_edit(&f, FIELD_BACKSPACE));
    position(&f, 4, 2, 5);
    expect(&f, (const uint8_t[]){0xe2, 0x94, 0x8c, 0, '\r', '\n', 0x1a}, 7);
}

static void malformed(const uint8_t *input, size_t n, size_t error) {
    for (size_t split = 0; split <= n; ++split) {
        uint8_t storage[8];
        struct text_field f;
        field_begin(&f, storage, sizeof storage);
        assert(field_write(&f, input, split) != FIELD_REFUSED);
        assert(field_write(&f, input + split, n - split) != FIELD_REFUSED);
        assert(!field_finish(&f) && f.error == error && f.length == n);
        size_t before = f.cursor;
        const uint8_t *saved = input;
        size_t length = 100;
        assert(!field_text(&f, &saved, &length) && saved == input && length == 100);
        assert(!field_edit(&f, FIELD_BACKSPACE) && !field_insert(&f, input, 1));
        assert(field_write(&f, input, 1) == FIELD_REFUSED);
        struct field_unit u;
        assert(!field_next(&f, 0, &u));
        for (size_t i = 0; i < n; ++i) {
            char pair[2], expected[3];
            snprintf(expected, sizeof expected, "%02X", input[i]);
            assert(field_hex(&f, i, pair) && !memcmp(pair, expected, 2));
        }
        char pair[2];
        assert(!field_hex(&f, n, pair) && !field_hex(&f, SIZE_MAX, pair));
        assert(f.cursor == before && f.length == n && !memcmp(storage, input, n));
    }
}

static void invalid_input(void) {
    malformed((const uint8_t[]){'A', 0xff, 'B'}, 3, 1);
    malformed((const uint8_t[]){0x80}, 1, 0);
    malformed((const uint8_t[]){0xc0, 0x80}, 2, 0);
    malformed((const uint8_t[]){0xe0, 0x9f}, 2, 1);
    malformed((const uint8_t[]){0xed, 0xa0, 0x80}, 3, 1);
    malformed((const uint8_t[]){0xf0, 0x8f, 0xbf, 0xbf}, 4, 1);
    malformed((const uint8_t[]){0xf4, 0x90}, 2, 1);
    malformed((const uint8_t[]){0xf5}, 1, 0);
    malformed((const uint8_t[]){'A', 0xe2, 0x94, 'B'}, 4, 3);
    malformed((const uint8_t[]){'A', 0xe2, 0x94}, 3, 1);
    malformed((const uint8_t[]){'A', 0xf0, 0x90, 0x80}, 4, 1);
}

static void boundaries(void) {
    const uint8_t input[] = {
        0x7f, 0xc2, 0x80, 0xdf, 0xbf, 0xe0, 0xa0, 0x80,
        0xed, 0x9f, 0xbf, 0xee, 0x80, 0x80, 0xef, 0xbf, 0xbf,
        0xf0, 0x90, 0x80, 0x80, 0xf4, 0x8f, 0xbf, 0xbf,
    };
    const uint32_t scalars[] = {0x7ff, 0x800, 0xd7ff, 0xe000, 0xffff, 0x10000, 0x10ffff};
    uint8_t storage[sizeof input];
    struct text_field f;
    for (size_t split = 0; split <= sizeof input; ++split) {
        field_begin(&f, storage, sizeof storage);
        assert(field_write(&f, input, split) != FIELD_REFUSED);
        assert(field_write(&f, input + split, sizeof input - split) == FIELD_OK);
        assert(field_finish(&f));
        expect(&f, input, sizeof input);
        position(&f, sizeof input, 9, 15);
        struct field_unit u;
        assert(field_next(&f, 0, &u) && u.width == 4 && u.end == 1);
        assert(field_next(&f, 1, &u) && u.width == 4 && u.end == 3);
        for (size_t i = 0; i < sizeof scalars / sizeof *scalars; ++i)
            assert(field_next(&f, u.end, &u) && u.width == 1 && u.cells[0] == scalars[i]);
        assert(u.end == sizeof input);
    }
}

static void refusal(void) {
    struct text_field f;
    uint8_t storage[6] = {0};
    const uint8_t input[] = {'A', 0xc3, 0xa9, 'B'};
    field_begin(&f, storage, sizeof storage);
    assert(field_write(&f, input, 2) == FIELD_PENDING);
    assert(field_write(&f, input, SIZE_MAX) == FIELD_REFUSED);
    assert(f.cursor == 1 && f.length == 2 && !memcmp(storage, input, 2));
    assert(field_write(&f, input + 2, 2) == FIELD_OK && field_finish(&f));
    assert(field_edit(&f, FIELD_LEFT));
    assert(!field_insert(&f, input, 3)); // valid, one byte too large
    assert(!field_insert(&f, input, SIZE_MAX));
    assert(!field_insert(&f, input, 2)); // fits, ends halfway through é
    assert(!field_insert(&f, (const uint8_t[]){'A', 0xff}, 2));
    assert(!field_insert(&f, NULL, 1));
    assert(!field_insert(&f, storage + 1, 2));
    assert(field_insert(&f, NULL, 0));
    expect(&f, input, sizeof input);
    position(&f, 3, 2, 2);
    assert(field_insert(&f, input + 1, 2)); // exact fit before the B
    assert(!field_insert(&f, input, 1));
    position(&f, 5, 3, 3);
    expect(&f, (const uint8_t[]){'A', 0xc3, 0xa9, 0xc3, 0xa9, 'B'}, 6);
    field_begin(&f, NULL, 0);
    assert(field_write(&f, NULL, 0) == FIELD_OK && field_finish(&f));
    assert(!field_insert(&f, input, 1));
    expect(&f, NULL, 0);
}

static void adjacent_spans(void) {
    // Storage is the middle four bytes of one array. Crossing its start
    // by one byte must fail, while touching either end is safe.
    uint8_t span[] = "ab....cd";
    struct text_field f;
    field_begin(&f, span + 2, 4);
    assert(field_write(&f, span + 1, 2) == FIELD_REFUSED);
    assert(!f.length && !f.cursor && !memcmp(span, "ab....cd", 8));
    assert(field_write(&f, span, 2) == FIELD_OK);
    assert(field_write(&f, span + 6, 2) == FIELD_OK && field_finish(&f));
    expect(&f, (const uint8_t *)"abcd", 4);

    field_begin(&f, span + 2, 4);
    assert(field_finish(&f));
    assert(field_insert(&f, span + 6, 2));
    assert(field_edit(&f, FIELD_LEFT) && field_edit(&f, FIELD_LEFT));
    assert(!field_insert(&f, span + 1, 2));
    expect(&f, (const uint8_t *)"cd", 2);
    position(&f, 0, 0, 0);
    assert(field_insert(&f, span, 2));
    expect(&f, (const uint8_t *)"abcd", 4);
    position(&f, 2, 2, 2);
    assert(!memcmp(span, "ababcdcd", 8));
}

int main(void) {
    split_corner();
    edits();
    view();
    invalid_input();
    boundaries();
    refusal();
    adjacent_spans();
    puts("Counted UTF-8, editing, bitmap fallback, inspection and refusal passed");
}
