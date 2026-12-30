// executive/include/public/md/executive/tui.h  |  Caller-owned text UI for C23.
//
// One screen and control set per client. Keep initialized descriptors
// intact and all borrowed spans alive. See executive/docs/README.md.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#pragma once
#include <stddef.h>
#include <stdint.h>

struct tui_text { const char *bytes; size_t length; }; // Count UTF-8 bytes, including NUL.
struct tui_style { uint32_t ink, paper; };              // 0xRRGGBB
struct tui_cell { uint32_t scalar; struct tui_style style; };
struct tui_rect { int32_t x, y, width, height; };       // Zero-based, right and bottom excluded.

struct tui_screen {
    struct tui_cell *cells; // row * columns + column
    int32_t columns, rows;
    int32_t cursor_x, cursor_y;
    bool cursor_visible;
};

// Capacity counts cells. Supply separate storage, at least 80 by 25.
// Refusal leaves the old screen and storage unchanged. Clear before drawing.
bool tui_init(struct tui_screen *, int32_t columns, int32_t rows,
              struct tui_cell *storage, size_t capacity);
void tui_clear(struct tui_screen *, struct tui_style);
void tui_fill(struct tui_screen *, struct tui_rect, struct tui_style);
void tui_border(struct tui_screen *, struct tui_rect, struct tui_style);
// Draw the first row only. Reject malformed text even beyond the clip.
bool tui_label(struct tui_screen *, struct tui_rect, struct tui_text, struct tui_style);
void tui_cursor(struct tui_screen *, int32_t x, int32_t y); // Outside hides the cursor.

struct tui_items { const struct tui_text *labels; size_t count; };
enum tui_focus { TUI_LIST, TUI_MENU, TUI_FIELD };
struct tui_controls {
    struct tui_items menu, list; // Borrow immutable, nonempty label arrays.
    size_t choice, selected, first;
    int32_t page_rows;
    enum tui_focus focus, previous;
    char *draft;
    size_t capacity, length, cursor; // Bytes. Cursor is a code point boundary.
};

enum tui_key {
    TUI_TEXT, TUI_LEFT, TUI_RIGHT, TUI_UP, TUI_DOWN, TUI_HOME, TUI_END,
    TUI_PAGE_UP, TUI_PAGE_DOWN, TUI_BACKSPACE, TUI_DELETE, TUI_TAB,
    TUI_ENTER, TUI_ESCAPE, TUI_F1, TUI_F2, TUI_F3, TUI_F4, TUI_F5, TUI_F6,
    TUI_F7, TUI_F8, TUI_F9, TUI_F10, TUI_F11, TUI_F12
};
struct tui_event { enum tui_key key; struct tui_text text; }; // Only TUI_TEXT uses text.
enum tui_result {
    TUI_IGNORED, TUI_CHANGED, TUI_COMMAND, TUI_ACCEPT, TUI_CANCEL, TUI_REFUSED
};

// Keep labels, screen, controls and draft disjoint. Opening a dialog
// copies valid initial text to scratch. Only the client commits on ACCEPT.
bool tui_controls_init(struct tui_controls *, struct tui_items menu,
                       struct tui_items list, int32_t page_rows);
bool tui_open(struct tui_controls *, char *scratch, size_t capacity, struct tui_text initial);
enum tui_result tui_input(struct tui_controls *, struct tui_event);

// The menu divides one row into equal slots. Give the list page_rows
// rows. The single-line field scrolls to the insertion point. Redraws
// only change the screen. Use label and fill for status and dialog text.
void tui_menu(struct tui_screen *, struct tui_rect, const struct tui_controls *,
              struct tui_style normal, struct tui_style selected);
void tui_list(struct tui_screen *, struct tui_rect, const struct tui_controls *,
              struct tui_style normal, struct tui_style selected);
void tui_entry(struct tui_screen *, struct tui_rect, const struct tui_controls *,
               struct tui_style);
