# Build a text UI in an ordinary program

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

[Context map](../../docs/CONTEXT-MAP.md) · [Workstation renderer](../../executive/docs/README.md)

The TUI library edits counted fields and draws into caller-owned cells.
The application supplies key events, chooses when to redraw and decides
which edits to keep. No service runs in the background.

## Link the text UI from a C client

From the Core root, build a host archive and try the
[second client](../../executive/test/tui_second.c). It exits with zero on success.

```sh
make tui
clang -std=c23 -Wall -Wextra -Werror -I.build/include \
    executive/test/tui_second.c .build/libmdtui.a -o .build/second-client
.build/second-client
make test-tui
```

The [public C23 header](../../executive/include/public/md/executive/tui.h) is the
only project header the clients need. The archive contains the
[UI](../lib/tui.c) and [field](../lib/field.c) objects.
Both run in the caller with its own memory and authority. The library
has no editor dependency, keyboard driver or display grant. Focus
chooses which control receives a key inside one client. Routing input
between clients belongs to a future resident console.

The [installer](../tools/build.py) writes `.build/include/md/executive/tui.h`
and `.build/libmdtui.a`. The standalone source header and second client
stay at their original paths because Buildchain copies those two files
individually. The [client checks](../../test/host/test_tui.py) isolate
each source from the repository headers, verify its dependencies and
check its object imports. They attempt separate links with the archive
absent, truncated and built for the other CPU. The working program must
retain its bytes and still run after each failure. A fresh link must pass.

With a matching Buildchain checkout beside Core, run
`python3 -B ../Buildchain/compiler/test_charmap.py --core .` to check
the two-object CHARMAP reference against the same archive. These are
host programs. The [build checks](../../docs/tools/build.md#check-header-and-link-ownership)
also compile both members for AMD64 and AArch64 and exclude their symbols
from both EFI images. No TUI code or storage is resident in recovery.

Follow [Field Notes](../test/tui_client.c) from a key to a frame.

1. Give `tui_init` the grid dimensions and a row-major cell array.
   Capacity counts cells. A missing or short array, a grid below
   80 × 25 or an overflowing size leaves the previous screen and cells
   intact. Call `tui_controls_init` with nonempty menu and list arrays
   and the number of visible list rows. Keep the arrays and their
   UTF-8 labels alive and immutable. Keep descriptors, cells, labels
   and draft storage separate.
2. Send one `tui_event` to `tui_input`. The list starts with focus.
   Up, Down, Page Up and Page Down move the selection and scroll the
   first visible row as needed. Tab or F10 switches between list and
   menu. Left and Right move along the menu. Home and End move to the
   first and last items. Escape returns from the menu to the list.
   Enter and the remaining function keys return `TUI_COMMAND`. The
   client chooses the action. Here F2 calls `tui_open` with a separate
   scratch buffer and an initial label.
3. While the dialog is open, only the field receives input. Send
   complete counted UTF-8 spans with `TUI_TEXT`. Left, Right, Backspace
   and Delete cross one code point. Home and End move to the ends.
   A malformed, overlapping or oversized paste returns `TUI_REFUSED`
   without moving the cursor or changing the bytes. A successful edit
   returns `TUI_CHANGED`. Keys with no effect return `TUI_IGNORED`.
   Enter returns `TUI_ACCEPT` and Escape returns `TUI_CANCEL`. Both
   restore focus, selection and scroll position. Copy `draft[0..length)`
   on acceptance before reusing scratch. No terminator is implied.
4. Call `tui_clear` and draw the frame again. It hides the cursor
   and leaves the controls intact. Rectangles use zero-based cell
   coordinates with exclusive right and bottom edges. Clipping keeps
   offscreen border edges outside the screen. Use `tui_fill` and
   `tui_label` for a status row, `tui_menu` for equal-width slots and
   `tui_list` for the visible page. A label with invalid UTF-8 fails
   before drawing, even if the bad byte is clipped. `tui_entry` scrolls
   horizontally and places the cursor. C0, DEL and C1 occupy four cells
   each as `\xHH`. Other code points occupy one cell each. Missing
   glyphs leave the original bytes intact.

Open `.build/tui/80-dialog.png` and `.build/tui/100-restored.png`.
The [host presenter](../../executive/test/cell_bitmap.c) reads native test records,
draws each cell with the workstation font and swaps ink and paper at
the cursor. These records stay inside the test. The check compares
all cells and pixels in seven frames at each size. In `80-draft.png`
the fallback glyph stands for U+1F642. The draft keeps all four UTF-8
bytes. Escape restores the menu exactly. Redrawing the next dialog must
reproduce every pixel. Accepting “Café del Sol” changes only the label row. Its 13
bytes put the insertion point 12 columns from the start of the field.

On the 64-bit host a cell costs 12 bytes for a scalar and two
`0xRRGGBB` colors. Field Notes reserves 44,400 bytes once, using
24,000 at 80 × 25 and all 44,400 at 100 × 37. The screen descriptor
costs 32 bytes and the controls cost 104. The client supplies 592 bytes
of label spans plus the strings, 64 bytes each for draft and committed
text and a temporary 64-byte status buffer. The library allocates no
heap storage. The test alone saves another 44,400 bytes of cells and
64 draft bytes to compare after refusal. The separate presenter reserves
a 1,927,208-byte pixel array, including row padding and guards. The host
archive measured 7,944 bytes with Apple Clang 21 on Arm64. Run `make tui`
to measure the archive for your host.

## Edit counted UTF-8 on the host

Run `make test-field` for the [field fixture](../test/test_field.c).
`make test-display` and `make test-host` include it. The
[private interface](../include/private/field.h) works on a caller's
fixed byte buffer. The [implementation](../lib/field.c) compiles for
both CPUs and stays outside the guest images.

Start at `split_corner`. Write E2, 94 and 8C in three calls. After each of
the first two calls the field owns the bytes and has no complete character
to show. The third completes U+250C (┌). Finish input and press Backspace
once to erase all three bytes. A zero-byte write leaves the decoder where
it was. Only `field_finish` ends input.

### Where is the cursor?

Keep the cursor at a byte boundary. Starting at offset zero, call
`field_next` until you reach the cursor. Each successful step returns
the next byte offset and the cells for one code point. Count steps for
the editing position and add their widths for the screen column. The
`view` case begins with these three characters.

| Bytes consumed so far | Last code point | Byte offset | Editing steps | Column |
| --- | --- | --- | --- | --- |
| E2 94 8C | U+250C | 3 | 1 | 1 |
| … 00 | U+0000 | 4 | 2 | 5 |
| … F0 9F 99 82 | U+1F642 | 8 | 3 | 6 |

The field shows C0, DEL and C1 controls as four printable cells such
as `\x00`. Other scalars each occupy one cell in this prototype. The
bitmap renderer paints its fallback for U+1F642. Export still gives
F0 9F 99 82. A precomposed é takes one editing step. In the sequence
65 CC 81, Backspace removes the combining acute first and leaves 65.
This field performs no normalization, grapheme grouping or shaping.

### What survives refusal?

- Load with `field_write`. A refusal takes zero bytes. Every other status
  takes the whole span. After the first invalid sequence, continue loading
  for inspection. For 41 FF 42 the recorded offset is 1. For a bad
  continuation the offset identifies that byte. If input ends mid-sequence,
  it identifies the unfinished lead. Read any retained byte as two safe
  hex digits with `field_hex`. Failed validation blocks editing and text
  export, leaving the original bytes available.
- After a successful finish, `field_text` lends a counted span until the
  next mutation. Supply a separate input span to `field_insert`. It checks
  space, overlap and the entire encoding before moving the suffix. Refusal
  preserves the bytes and cursor. The field uses one buffer and no heap.
  A split write revisits at most three previous bytes. Cursor movement
  crosses at most four bytes, while edits can shift the whole suffix.
- [ADR 0010](https://github.com/Mega-DOS/Design/blob/main/docs/adr/0010-streams-and-presentation.md)
  and [Spec 12](https://github.com/Mega-DOS/Design/blob/main/docs/specs/12-streams-and-pipes.md#presentation)
  keep presentation at an explicit boundary. Raw streams bypass the field.
  The [monitor fixture](../../monitor/test/test_screen.c) sends all 256 byte
  values through raw COM1, checks their order and verifies the ASCII prompt.
  This field introduces no code page or line-ending conversion.
