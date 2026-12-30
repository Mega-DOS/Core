// executive/lib/display/tui.c  |  Compose text cells and route one client's keys.
//
// The screen is ordinary client memory. Presentation and delivery of
// events belong to the caller. See executive/docs/README.md.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include <md/executive/tui.h>
#include "field.h"

static bool separate(const void *a, size_t n, const void *b, size_t m) {
    uintptr_t x = (uintptr_t)a, y = (uintptr_t)b;
    return a && b && n <= UINTPTR_MAX - x && m <= UINTPTR_MAX - y
           && (x < y ? y - x >= n : x - y >= m);
}

bool tui_init(struct tui_screen *s, int32_t columns, int32_t rows,
              struct tui_cell *storage, size_t capacity) {
    if (columns < 80 || rows < 25 || (size_t)rows > SIZE_MAX / sizeof *storage / columns)
        return false;
    size_t cells = (size_t)rows * columns;
    if (capacity < cells || !separate(s, sizeof *s, storage, cells * sizeof *storage)) return false;
    *s = (struct tui_screen){.cells = storage, .columns = columns, .rows = rows};
    return true;
}

void tui_cursor(struct tui_screen *s, int32_t x, int32_t y) {
    s->cursor_visible = x >= 0 && y >= 0 && x < s->columns && y < s->rows;
    s->cursor_x = s->cursor_visible ? x : 0;
    s->cursor_y = s->cursor_visible ? y : 0;
}

static void put(struct tui_screen *s, int32_t x, int32_t y, uint32_t value, struct tui_style style) {
    s->cells[(size_t)y * s->columns + x] = (struct tui_cell){value, style};
}

// Clip the loop, not the shape. A border outside the screen stays
// outside. Widen before adding signed coordinates and extents.
static void rectangle(struct tui_screen *s, struct tui_rect r, struct tui_style style, bool border) {
    int64_t right = (int64_t)r.x + r.width, bottom = (int64_t)r.y + r.height;
    for (int32_t y = r.y < 0 ? 0 : r.y; y < s->rows && y < bottom; ++y) {
        for (int32_t x = r.x < 0 ? 0 : r.x; x < s->columns && x < right; ++x) {
            uint32_t glyph = ' ';
            if (border) {
                bool left = x == r.x, last = x == right - 1;
                if (y == r.y) glyph = left ? 0x250c : last ? 0x2510 : 0x2500;
                else if (y == bottom - 1) glyph = left ? 0x2514 : last ? 0x2518 : 0x2500;
                else if (left || last) glyph = 0x2502;
                else continue;
            }
            put(s, x, y, glyph, style);
        }
    }
}

void tui_fill(struct tui_screen *s, struct tui_rect r, struct tui_style style) {
    rectangle(s, r, style, false);
}

void tui_border(struct tui_screen *s, struct tui_rect r, struct tui_style style) {
    if (r.width >= 2 && r.height >= 2) rectangle(s, r, style, true);
}

void tui_clear(struct tui_screen *s, struct tui_style style) {
    tui_cursor(s, -1, -1);
    tui_fill(s, (struct tui_rect){0, 0, s->columns, s->rows}, style);
}

// Only field_next reads this borrowed span. It accepts the same descriptor
// as the mutable field, but never writes through its byte pointer.
static struct text_field reader(struct tui_text text) {
    return (struct text_field){.bytes = (uint8_t *)text.bytes, .length = text.length,
                               .error = SIZE_MAX, .finished = true};
}

static bool measure(struct tui_text text, size_t *columns) {
    // Controls can consume four screen columns apiece.
    if ((text.length && !text.bytes) || text.length > SIZE_MAX / 4) return false;
    struct text_field f = reader(text);
    struct field_unit u;
    *columns = 0;
    for (size_t i = 0; i < f.length; i = u.end) {
        if (!field_next(&f, i, &u)) return false;
        *columns += u.width;
    }
    return true;
}

static void line(struct tui_screen *s, struct tui_rect r, struct tui_text text,
                 size_t skip, struct tui_style style) {
    if (r.width <= 0 || r.height <= 0 || r.y < 0 || r.y >= s->rows) return;
    struct text_field f = reader(text);
    struct field_unit u;
    int64_t x = r.x, end = x + r.width;
    for (size_t i = 0; x < end && x < s->columns && field_next(&f, i, &u); i = u.end) {
        for (unsigned j = 0; j < u.width && x < end && x < s->columns; ++j) {
            if (skip) { --skip; continue; }
            if (x >= 0) put(s, x, r.y, u.cells[j], style);
            ++x;
        }
    }
}

bool tui_label(struct tui_screen *s, struct tui_rect r, struct tui_text text, struct tui_style style) {
    size_t width;
    if (!measure(text, &width)) return false;
    line(s, r, text, 0, style);
    return true;
}

static bool valid(struct tui_items items) {
    size_t width;
    if (!items.labels || !items.count || items.count > SIZE_MAX / sizeof *items.labels) return false;
    for (size_t i = 0; i < items.count; ++i)
        if (!measure(items.labels[i], &width)) return false;
    return true;
}

bool tui_controls_init(struct tui_controls *c, struct tui_items menu,
                       struct tui_items list, int32_t page_rows) {
    if (!c || page_rows < 1 || !valid(menu) || !valid(list)) return false;
    *c = (struct tui_controls){.menu = menu, .list = list, .page_rows = page_rows,
                               .focus = TUI_LIST};
    return true;
}

bool tui_open(struct tui_controls *c, char *scratch, size_t capacity, struct tui_text initial) {
    if (!c || c->focus == TUI_FIELD || !capacity || capacity > SIZE_MAX / 4
        || !separate(c, sizeof *c, scratch, capacity)) return false;
    struct text_field f;
    field_begin(&f, (uint8_t *)scratch, capacity);
    field_finish(&f);
    // field_insert checks the full UTF-8 input, capacity and overlap
    // before touching the draft. Change focus only after success.
    if (!field_insert(&f, (const uint8_t *)initial.bytes, initial.length)) return false;
    c->draft = scratch;
    c->capacity = capacity;
    c->length = f.length;
    c->cursor = f.cursor;
    c->previous = c->focus;
    c->focus = TUI_FIELD;
    return true;
}

static enum tui_result edit(struct tui_controls *c, struct tui_event e) {
    struct text_field f = {.bytes = (uint8_t *)c->draft, .length = c->length,
                           .capacity = c->capacity, .cursor = c->cursor,
                           .error = SIZE_MAX, .finished = true};
    switch (e.key) {
    case TUI_ESCAPE:
    case TUI_ENTER:
        c->focus = c->previous;
        return e.key == TUI_ESCAPE ? TUI_CANCEL : TUI_ACCEPT;
    case TUI_TEXT:
        if (!e.text.length) return TUI_IGNORED;
        if (!field_insert(&f, (const uint8_t *)e.text.bytes, e.text.length)) return TUI_REFUSED;
        break;
    case TUI_HOME: f.cursor = 0; break;
    case TUI_END: f.cursor = f.length; break;
    case TUI_LEFT: field_edit(&f, FIELD_LEFT); break;
    case TUI_RIGHT: field_edit(&f, FIELD_RIGHT); break;
    case TUI_BACKSPACE: field_edit(&f, FIELD_BACKSPACE); break;
    case TUI_DELETE: field_edit(&f, FIELD_DELETE); break;
    default: return TUI_IGNORED;
    }
    if (f.cursor == c->cursor && f.length == c->length) return TUI_IGNORED;
    c->length = f.length;
    c->cursor = f.cursor;
    return TUI_CHANGED;
}

enum tui_result tui_input(struct tui_controls *c, struct tui_event e) {
    if (c->focus == TUI_FIELD) return edit(c, e);
    if (e.key == TUI_TAB || e.key == TUI_F10) {
        c->focus = c->focus == TUI_LIST ? TUI_MENU : TUI_LIST;
        return TUI_CHANGED;
    }
    if (e.key == TUI_ENTER || (e.key >= TUI_F1 && e.key <= TUI_F12)) return TUI_COMMAND;
    bool menu = c->focus == TUI_MENU;
    if (menu && e.key == TUI_ESCAPE) {
        c->focus = TUI_LIST;
        return TUI_CHANGED;
    }
    size_t *index = menu ? &c->choice : &c->selected;
    size_t last = (menu ? c->menu.count : c->list.count) - 1;
    size_t old = *index, page = c->page_rows;
    if (e.key == TUI_HOME) *index = 0;
    else if (e.key == TUI_END) *index = last;
    else if (e.key == (menu ? TUI_LEFT : TUI_UP)) *index = old ? old - 1 : 0;
    else if (e.key == (menu ? TUI_RIGHT : TUI_DOWN)) *index = old < last ? old + 1 : last;
    else if (!menu && e.key == TUI_PAGE_UP) *index = old > page ? old - page : 0;
    else if (!menu && e.key == TUI_PAGE_DOWN) *index = last - old > page ? old + page : last;
    if (old == *index) return TUI_IGNORED;
    if (!menu) {
        if (c->selected < c->first) c->first = c->selected;
        else if (c->selected - c->first >= page) c->first = c->selected - page + 1;
    }
    return TUI_CHANGED;
}

void tui_menu(struct tui_screen *s, struct tui_rect r, const struct tui_controls *c,
              struct tui_style normal, struct tui_style selected) {
    if (r.width < 1 || r.height < 1 || c->menu.count > (size_t)r.width) return;
    r.height = 1;
    tui_fill(s, r, normal);
    r.width /= c->menu.count;
    for (size_t i = 0; i < c->menu.count; ++i) {
        int64_t x = (int64_t)r.x + (int64_t)i * r.width;
        if (x >= s->columns) break;
        struct tui_rect slot = {x, r.y, r.width, 1};
        struct tui_style color = i == c->choice ? selected : normal;
        tui_fill(s, slot, color);
        line(s, slot, c->menu.labels[i], 0, color);
    }
}

void tui_list(struct tui_screen *s, struct tui_rect r, const struct tui_controls *c,
              struct tui_style normal, struct tui_style selected) {
    if (r.height > c->page_rows) r.height = c->page_rows;
    tui_fill(s, r, normal);
    for (int32_t i = 0; i < r.height && (size_t)i < c->list.count - c->first; ++i) {
        int64_t y = (int64_t)r.y + i;
        if (y >= s->rows) break;
        if (y < 0) continue;
        size_t index = c->first + i;
        struct tui_rect row = {r.x, y, r.width, 1};
        struct tui_style color = index == c->selected ? selected : normal;
        if (index == c->selected) tui_fill(s, row, color);
        line(s, row, c->list.labels[index], 0, color);
    }
}

void tui_entry(struct tui_screen *s, struct tui_rect r, const struct tui_controls *c,
               struct tui_style style) {
    tui_cursor(s, -1, -1);
    if (c->focus != TUI_FIELD || r.width < 1 || r.height < 1) return;
    size_t caret;
    if (!measure((struct tui_text){c->draft, c->cursor}, &caret)) return;
    size_t skip = caret < (size_t)r.width ? 0 : caret - r.width + 1;
    r.height = 1;
    tui_fill(s, r, style);
    line(s, r, (struct tui_text){c->draft, c->length}, skip, style);
    int64_t x = (int64_t)r.x + (int64_t)(caret - skip);
    if (x < s->columns) tui_cursor(s, x, r.y);
}
