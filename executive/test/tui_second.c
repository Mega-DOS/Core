// executive/test/tui_second.c  |  A second client with no hosted headers.
//
// Return the failing source line. Only the installed C declarations,
// compiler headers and the TUI archive are needed. See executive/docs/README.md.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include <md/executive/tui.h>

#define CHECK(expr) do { if (!(expr)) return __LINE__; } while (0)
#define TEXT(s) (struct tui_text){s, sizeof(s) - 1}

static bool same(const void *a, const void *b, size_t count) {
    const unsigned char *p = a, *q = b;
    for (size_t i = 0; i < count; ++i)
        if (p[i] != q[i]) return false;
    return true;
}

static struct tui_cell guarded[2002], saved[2002];
static const struct tui_style normal = {0xaabbcc, 0x101020}, mark = {0x101020, 0xffe280};
// Borrow the constant tables in place, including on freestanding Arm.
static const struct tui_text actions[] = {TEXT("Go"), TEXT("Stop")};
static const struct tui_text list[] = {TEXT("A"), TEXT("B"), TEXT("C")};
static const struct tui_text bad[] = {TEXT("A\xff")};

int main(void) {
    struct tui_screen s;
    struct tui_cell *cells = guarded + 1;
    guarded[0].scalar = guarded[2001].scalar = 0xc0ffee;
    CHECK(tui_init(&s, 80, 25, cells, 2000));
    tui_clear(&s, normal);
    tui_border(&s, (struct tui_rect){-1, -1, 5, 5}, mark);
    CHECK(cells[0].scalar == ' ' && cells[3].scalar == 0x2502);
    CHECK(cells[3*80].scalar == 0x2500 && cells[3*80 + 3].scalar == 0x2518);
    tui_fill(&s, (struct tui_rect){79, 24, INT32_MAX, INT32_MAX}, mark);
    CHECK(cells[1999].style.ink == mark.ink && cells[1998].style.ink == normal.ink);
    CHECK(tui_label(&s, (struct tui_rect){-2, 2, 4, 1}, TEXT("12éKZ"), mark));
    CHECK(cells[160].scalar == 0xe9 && cells[161].scalar == 'K' && cells[162].scalar == ' ');
    CHECK(tui_label(&s, (struct tui_rect){79, 24, 10, 1}, TEXT("┌──"), mark));
    CHECK(cells[1999].scalar == 0x250c);
    tui_cursor(&s, 79, 24);
    struct tui_screen old = s;
    for (size_t i = 0; i < 2002; ++i) saved[i] = guarded[i];
    CHECK(!tui_init(&s, 80, 25, cells, 1999));
    CHECK(!tui_init(&s, 79, 25, cells, 2000));
    CHECK(!tui_init(&s, 80, 24, cells, 2000));
    CHECK(!tui_init(&s, INT32_MAX, INT32_MAX, cells, SIZE_MAX));
    CHECK(!tui_init(&s, 80, 25, NULL, 2000));
    CHECK(s.cells == old.cells && s.rows == 25 && s.columns == 80);
    CHECK(s.cursor_visible && s.cursor_x == 79 && s.cursor_y == 24);
    tui_border(&s, (struct tui_rect){0, 0, 1, 4}, mark);
    tui_fill(&s, (struct tui_rect){INT32_MIN, 0, INT32_MAX, 25}, mark);
    CHECK(!tui_label(&s, (struct tui_rect){1, 1, 1, 1}, TEXT("A\xff"), mark));
    CHECK(!tui_label(&s, (struct tui_rect){80, 0, 2, 1}, TEXT("\xe2\x94"), mark));
    CHECK(same(guarded, saved, sizeof guarded));
    tui_cursor(&s, -1, 0);
    CHECK(!s.cursor_visible);

    struct tui_controls c;
    struct tui_items menu = {actions, 2}, items = {list, 3};
    CHECK(tui_controls_init(&c, menu, items, 2));
    CHECK(tui_input(&c, (struct tui_event){.key=TUI_END}) == TUI_CHANGED);
    CHECK(!tui_controls_init(&c, menu, (struct tui_items){bad, 1}, 2));
    CHECK(!tui_controls_init(&c, menu, items, 0));
    CHECK(c.selected == 2 && c.first == 1 && c.focus == TUI_LIST);
    tui_menu(&s, (struct tui_rect){-2, 0, 8, 1}, &c, normal, mark);
    CHECK(cells[0].scalar == ' ' && cells[0].style.ink == mark.ink && cells[2].scalar == 'S');
    tui_list(&s, (struct tui_rect){79, -1, 3, 2}, &c, normal, mark);
    CHECK(cells[79].scalar == 'C' && cells[79].style.ink == mark.ink);
    CHECK(tui_input(&c, (struct tui_event){.key=TUI_F12}) == TUI_COMMAND);
    char draft[10] = "untouched";
    CHECK(!tui_open(&c, draft, 2, TEXT("┌")));
    CHECK(!tui_open(&c, draft, sizeof draft, TEXT("A\xff")));
    CHECK(!tui_open(&c, draft, sizeof draft, (struct tui_text){draft, 2}));
    CHECK(same(draft, "untouched", sizeof draft) && c.focus == TUI_LIST);
    CHECK(tui_open(&c, draft, sizeof draft, TEXT("e\xcc\x81")));
    CHECK(!tui_open(&c, draft, sizeof draft, TEXT("other")));
    CHECK(tui_input(&c, (struct tui_event){.key=TUI_BACKSPACE}) == TUI_CHANGED);
    CHECK(c.length == 1 && c.cursor == 1 && *draft == 'e');
    CHECK(tui_input(&c, (struct tui_event){TUI_TEXT, TEXT("é")}) == TUI_CHANGED);
    CHECK(tui_input(&c, (struct tui_event){.key=TUI_LEFT}) == TUI_CHANGED && c.cursor == 1);
    CHECK(tui_input(&c, (struct tui_event){.key=TUI_DELETE}) == TUI_CHANGED && c.length == 1);
    CHECK(tui_input(&c, (struct tui_event){TUI_TEXT, TEXT("\0🙂")}) == TUI_CHANGED);
    tui_entry(&s, (struct tui_rect){0, 0, 7, 1}, &c, mark);
    CHECK(s.cursor_visible && s.cursor_x == 6 && s.cursor_y == 0 && c.cursor == 6);
    CHECK(cells[0].scalar == 'e' && cells[1].scalar == '\\' && cells[2].scalar == 'x');
    CHECK(cells[3].scalar == '0' && cells[4].scalar == '0' && cells[5].scalar == 0x1f642);
    tui_entry(&s, (struct tui_rect){74, 24, 3, 1}, &c, mark);
    CHECK(s.cursor_x == 76 && s.cursor_y == 24 && cells[24*80 + 75].scalar == 0x1f642);
    tui_entry(&s, (struct tui_rect){79, 24, 3, 1}, &c, mark);
    CHECK(!s.cursor_visible);
    CHECK(tui_input(&c, (struct tui_event){.key=TUI_LEFT}) == TUI_CHANGED && c.cursor == 2);
    tui_entry(&s, (struct tui_rect){0, 0, 7, 1}, &c, mark);
    CHECK(s.cursor_visible && s.cursor_x == 5 && s.cursor_y == 0);
    char saved_draft[sizeof draft];
    for (size_t i = 0; i < sizeof draft; ++i) saved_draft[i] = draft[i];
    CHECK(tui_input(&c, (struct tui_event){TUI_TEXT, TEXT("12345")}) == TUI_REFUSED);
    CHECK(tui_input(&c, (struct tui_event){TUI_TEXT, TEXT("Z\xff")}) == TUI_REFUSED);
    CHECK(tui_input(&c, (struct tui_event){TUI_TEXT, TEXT("\xe2\x94")}) == TUI_REFUSED);
    CHECK(tui_input(&c, (struct tui_event){TUI_TEXT, {draft, 1}}) == TUI_REFUSED);
    CHECK(c.cursor == 2 && c.length == 6 && c.focus == TUI_FIELD);
    CHECK(same(saved_draft, draft, sizeof draft) && same(draft, "e\0🙂", 6));
    CHECK(tui_input(&c, (struct tui_event){.key=TUI_RIGHT}) == TUI_CHANGED && c.cursor == 6);
    CHECK(tui_input(&c, (struct tui_event){.key=TUI_ESCAPE}) == TUI_CANCEL);
    CHECK(c.focus == TUI_LIST && c.selected == 2 && c.first == 1);
    CHECK(guarded[0].scalar == 0xc0ffee && guarded[2001].scalar == 0xc0ffee);
    return 0;
}
