// tui/test/tui_client.c  |  Drive a station list through a modal edit.
//
// An ordinary C23 application. Its test output is a stream of native
// cells for a separate host presenter. See tui/docs/README.md.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include <md/executive/tui.h>
#include <assert.h>
#include <stdio.h>
#include <string.h>

#define TEXT(s) (struct tui_text){s, sizeof(s) - 1}
#define ITEMS(a) (struct tui_items){a, sizeof(a) / sizeof *(a)}

static const struct tui_text menu[] = {TEXT(" File"), TEXT(" View"), TEXT(" Tools"), TEXT(" Help")};
static const struct tui_text sites[] = {
    TEXT(" Alder Creek"), TEXT(" Ash Point"), TEXT(" Basin Lake"), TEXT(" Birch Island"),
    TEXT(" Blackwater"), TEXT(" Blue Mesa"), TEXT(" Boulder Pass"), TEXT(" Cedar Hill"),
    TEXT(" Copper Ridge"), TEXT(" Cottonwood"), TEXT(" Crow Valley"), TEXT(" Deep River"),
    TEXT(" Eagle Cove"), TEXT(" Echo Falls"), TEXT(" Fern Hollow"), TEXT(" Fire Lookout"),
    TEXT(" Granite Peak"), TEXT(" Green Fork"), TEXT(" Harbor Light"), TEXT(" Heron Bay"),
    TEXT(" Hidden Lake"), TEXT(" Juniper Rock"), TEXT(" Kestrel Bluff"), TEXT(" Long Meadow"),
    TEXT(" Maple Run"), TEXT(" Mill Creek"), TEXT(" Moon Valley"), TEXT(" North Shore"),
    TEXT(" Pine Ridge"), TEXT(" Quartz Lake"), TEXT(" Red Canyon"), TEXT(" Willow Bend"),
};

static const struct tui_style body = {0xd6e5ff, 0x101932}, rim = {0x6382b6, 0x101932},
    title = {0x0c1c34, 0x65efce}, bright = {0x65efce, 0x101932}, hint = {0xffd57d, 0x101932},
    footer = {0xe3ecff, 0x26365b}, paper = {0x152547, 0xc2d8fa}, field = {0xffffff, 0x18264b};

static void label(struct tui_screen *s, int x, int y, struct tui_text text, struct tui_style style) {
    assert(tui_label(s, (struct tui_rect){x, y, s->columns - x, 1}, text, style));
}

static void draw(struct tui_screen *s, const struct tui_controls *c, struct tui_text note) {
    int w = s->columns, h = s->rows;
    tui_clear(s, body);
    tui_fill(s, (struct tui_rect){0, 0, w, 1}, title);
    label(s, 2, 0, TEXT("♦ MEGA-DOS   /   FIELD NOTES"), title);
    label(s, w - 14, 0, TEXT("SURVEY  01"), title);
    tui_menu(s, (struct tui_rect){2, 1, 36, 1}, c, body, c->focus == TUI_MENU ? title : body);
    label(s, w - 14, 1, TEXT("F10  Menu"), hint);
    tui_border(s, (struct tui_rect){2, 3, 25, h - 7}, rim);
    label(s, 4, 3, TEXT(" Stations "), bright);
    tui_list(s, (struct tui_rect){3, 4, 23, h - 9}, c, body, c->focus == TUI_LIST ? title : footer);
    tui_border(s, (struct tui_rect){28, 3, w - 30, h - 7}, rim);
    label(s, 30, 3, TEXT(" Observation "), bright);
    label(s, 31, 5, TEXT("STATION"), rim);
    label(s, 30, 6, sites[c->selected], bright);
    label(s, 31, 7, note, hint);
    label(s, 31, 9, TEXT("Wind speed   /   km/h"), body);
    // A small read-only chart built from ordinary colored cells.
    int base = h - 8;
    for (int i = 0; i < w - 36; ++i) {
        int height = 1 + (i * 7 + i / 3 + (int)c->selected) % (base - 11);
        for (int j = 0; j < height; ++j)
            label(s, 31 + i, base - j, TEXT("█"), j == height - 1 ? bright : rim);
    }
    label(s, 31, base + 1, TEXT("06:00"), rim);
    label(s, w - 10, base + 1, TEXT("18:00"), rim);
    char status[64];
    int n = snprintf(status, sizeof status, "Station %02zu of %zu     ↑ ↓  Select    PgUp PgDn  Scroll",
                     c->selected + 1, c->list.count);
    assert(n > 0 && (size_t)n < sizeof status);
    label(s, 3, h - 3, (struct tui_text){status, (size_t)n}, hint);
    tui_fill(s, (struct tui_rect){0, h - 1, w, 1}, footer);
    label(s, 3, h - 1, TEXT("F2  Edit label      Tab  Switch focus      Home  First      End  Last"), footer);
    if (c->focus != TUI_FIELD) return;

    int x = (w - 42) / 2, y = (h - 9) / 2;
    tui_fill(s, (struct tui_rect){x + 2, y + 1, 42, 9}, (struct tui_style){0, 0x060e21});
    struct tui_rect box = {x, y, 42, 9};
    tui_fill(s, box, paper);
    tui_border(s, box, paper);
    label(s, x + 3, y, TEXT(" Edit label "), paper);
    label(s, x + 3, y + 2, TEXT("Station label"), paper);
    tui_entry(s, (struct tui_rect){x + 3, y + 3, 36, 1}, c, field);
    label(s, x + 3, y + 6, TEXT("Enter  Apply       Esc  Cancel"), paper);
}

static void capture(struct tui_screen *s, const struct tui_controls *c, struct tui_text note) {
    draw(s, c, note);
    // Only the test records use this native format. Never export a pointer.
    static_assert(sizeof(struct tui_cell) == 3 * sizeof(uint32_t));
    int32_t info[] = {s->columns, s->rows, s->cursor_visible, s->cursor_x, s->cursor_y};
    assert(fwrite(info, sizeof info, 1, stdout) == 1);
    size_t count = (size_t)s->columns * s->rows;
    assert(fwrite(s->cells, sizeof *s->cells, count, stdout) == count);
}

static enum tui_result press(struct tui_controls *c, enum tui_key key) {
    return tui_input(c, (struct tui_event){.key = key});
}

static void run(int w, int h) {
    static struct tui_cell cells[100 * 37];
    struct tui_screen s;
    struct tui_controls c;
    char scratch[64] = {0}, committed[64] = {0};
    struct tui_text note = {committed, 0};
    assert(tui_init(&s, w, h, cells, sizeof cells / sizeof *cells));
    // At either size a clipped label must stop at the right edge,
    // even when the backing array has room for another screen row.
    tui_clear(&s, body);
    static struct tui_cell saved[100 * 37];
    memcpy(saved, cells, sizeof cells);
    struct tui_rect edge = {w - 1, h - 2, 3, 1};
    assert(tui_label(&s, edge, TEXT("éAB"), hint));
    size_t last = (size_t)(h - 1) * w;
    saved[last - 1] = (struct tui_cell){0xe9, hint};
    assert(!memcmp(cells, saved, sizeof cells));
    tui_border(&s, (struct tui_rect){w - 2, h - 1, 4, 3}, bright);
    saved[last + w - 2] = (struct tui_cell){0x250c, bright};
    saved[last + w - 1] = (struct tui_cell){0x2500, bright};
    assert(!memcmp(cells, saved, sizeof cells));
    tui_cursor(&s, w - 1, h - 1);
    // Compare all storage, including any unused tail, after each refusal.
    assert(!tui_init(&s, w, h, cells, (size_t)w * h - 1));
    assert(s.columns == w && s.rows == h && !memcmp(cells, saved, sizeof cells));
    assert(!tui_label(&s, edge, TEXT("X\xff"), body));
    assert(!memcmp(cells, saved, sizeof cells));
    assert(s.cursor_visible && s.cursor_x == w - 1 && s.cursor_y == h - 1);
    assert(s.cells == cells && cells[last + w - 1].scalar == 0x2500);
    assert(tui_controls_init(&c, ITEMS(menu), ITEMS(sites), h - 9));
    assert(press(&c, TUI_DOWN) == TUI_CHANGED && c.selected == 1);
    assert(press(&c, TUI_UP) == TUI_CHANGED && c.selected == 0);
    assert(press(&c, TUI_PAGE_DOWN) == TUI_CHANGED && c.first == 1);
    size_t index = h - 9;
    assert(c.selected == index && c.focus == TUI_LIST);
    capture(&s, &c, note);
    assert(!s.cursor_visible && cells[4*w + 4].scalar == 'A' && cells[4*w + 5].scalar == 's');
    assert(cells[(h-6)*w + 3].style.paper == title.paper);
    assert(press(&c, TUI_F10) == TUI_CHANGED && c.focus == TUI_MENU);
    assert(press(&c, TUI_RIGHT) == TUI_CHANGED && c.choice == 1);
    assert(press(&c, TUI_RIGHT) == TUI_CHANGED && c.choice == 2);
    assert(press(&c, TUI_LEFT) == TUI_CHANGED && c.choice == 1);
    capture(&s, &c, note);
    assert(cells[w + 11].style.paper == title.paper);
    assert(press(&c, TUI_ENTER) == TUI_COMMAND);
    assert(tui_open(&c, scratch, sizeof scratch, TEXT("temporary")));
    assert(tui_input(&c, (struct tui_event){TUI_TEXT, TEXT("🙂")}) == TUI_CHANGED);
    char prior[sizeof scratch];
    memcpy(prior, scratch, sizeof prior);
    assert(tui_input(&c, (struct tui_event){TUI_TEXT, TEXT("A\xff")}) == TUI_REFUSED);
    assert(c.focus == TUI_FIELD && c.length == 13 && c.cursor == 13);
    assert(!memcmp(prior, scratch, sizeof scratch));
    capture(&s, &c, note);
    assert(!memcmp(c.draft, "temporary🙂", c.length));
    assert(press(&c, TUI_ESCAPE) == TUI_CANCEL && c.focus == TUI_MENU && c.choice == 1);
    assert(c.selected == index && c.first == 1 && note.length == 0);
    capture(&s, &c, note);
    assert(press(&c, TUI_TAB) == TUI_CHANGED && c.focus == TUI_LIST);
    assert(press(&c, TUI_F2) == TUI_COMMAND);
    assert(tui_open(&c, scratch, sizeof scratch, TEXT("Café ")));
    assert(tui_input(&c, (struct tui_event){TUI_TEXT, TEXT("┌")}) == TUI_CHANGED);
    assert(press(&c, TUI_BACKSPACE) == TUI_CHANGED && c.length == 6 && c.cursor == 6);
    assert(tui_input(&c, (struct tui_event){TUI_TEXT, TEXT("del Sol")}) == TUI_CHANGED);
    assert(press(&c, TUI_HOME) == TUI_CHANGED && !c.cursor);
    assert(press(&c, TUI_END) == TUI_CHANGED && c.cursor == 13);
    assert(press(&c, TUI_F10) == TUI_IGNORED && press(&c, TUI_DOWN) == TUI_IGNORED);
    capture(&s, &c, note);
    assert(s.cursor_visible && s.cursor_x == (w-42)/2 + 15 && s.cursor_y == (h-9)/2 + 3);
    tui_clear(&s, rim);
    capture(&s, &c, note);
    assert(c.length == 13 && !memcmp(c.draft, "Café del Sol", c.length));
    assert(press(&c, TUI_ENTER) == TUI_ACCEPT);
    assert(c.focus == TUI_LIST && c.selected == index && c.first == 1 && c.choice == 1);
    // The client alone decides what to do with an accepted draft.
    memcpy(committed, c.draft, c.length);
    note.length = c.length;
    capture(&s, &c, note);
    assert(cells[7*w + 34].scalar == 0xe9);
    assert(!s.cursor_visible);
    assert(press(&c, TUI_END) == TUI_CHANGED && c.selected == c.list.count - 1);
    assert(press(&c, TUI_DOWN) == TUI_IGNORED);
    assert(press(&c, TUI_PAGE_UP) == TUI_CHANGED && c.selected == c.list.count - 1 - index);
    assert(press(&c, TUI_HOME) == TUI_CHANGED && !c.selected && !c.first);
    fprintf(stderr, "%dx%d cells %zu/%zu bytes, screen %zu, controls %zu, draft %zu, "
            "committed %zu, label spans %zu\n", w, h, (size_t)w * h * sizeof *cells,
            sizeof cells, sizeof s, sizeof c, sizeof scratch, sizeof committed,
            sizeof menu + sizeof sites + sizeof note);
}

int main(void) {
    run(80, 25);
    run(100, 37);
    return fflush(stdout) || ferror(stdout);
}
