# Follow the star from a byte to a pixel

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

[Context map](../../docs/CONTEXT-MAP.md) · [Previous · The command loop](../../monitor/docs/README.md)

Run `make display` at the repository root. Open `.build/live.png`, type
`help` at the serial prompt and look again. QEMU captured those pixels
from the guest's video memory. The host supplies no font.

The Executive will group services in [one job with separate processes](https://github.com/Mega-DOS/Design/blob/f95f8f6f67480f793eb14a4ecf22a69bf688efb8/research/executive-boundaries.md).
Its first reusable component is the freestanding renderer and font in
`executive/lib/display/`. The build checks privileged copies as part
of their EFI link. Each caller supplies its own memory and authority.
Stage 0 links the small recovery renderer and font directly. The
workstation grid and text UI below run on the host.

## Who owns the screen?

1. The [loader](../../hal/docs/uefi.md#where-the-screen-description-comes-from)
   asks firmware about the current graphics mode. It copies numbers while
   the firmware's tables still exist.
2. The [HAL](../../hal/docs/README.md#which-video-pages-are-safe) checks the
   device and maps the [linear framebuffer](../../hal/docs/GLOSSARY.md#linear-framebuffer). It
   supplies a [surface](../../hal/include/public/md/hal/surface.h) with a pixel pointer and geometry.
3. The [monitor](../../monitor/monitor.c) uses the [Stage 0 font](../lib/display/font.c)
   with its own colors and [terminal](../include/public/md/executive/display.h).
   A future console service can supply its own under a separate grant.
   The [renderer](../lib/display/text.c) has no firmware, PCI or serial calls.

If COM1 is absent, [firmware draws the error](../../hal/docs/uefi.md#when-the-serial-console-is-missing)
before the monitor exists. Its ink and background differ so the stop
cannot be mistaken for a command line.

## How do you draw a star?

Find `['*']` in the font. Each byte describes one row of five dots.
Read the low five bits from left to right. A one selects ink. A zero
selects the background. Omitted rows are zero.

```text
00   00000   .....
04   00100   ..#..
15   10101   #.#.#
0E   01110   .###.
15   10101   #.#.#
04   00100   ..#..
```

Each cell has space for a 5 × 9 bitmap, borders and a cursor. At 1280 × 800
the renderer doubles the 7 × 12 cell to 14 × 24 pixels. An 88 × 32 grid
then leaves 24 pixels on each side and 16 above and below.

Follow the **first** prompt in [`prompt`](../../monitor/monitor.c).
A blank line and two banner lines put the star in column 0, row 3,
counting from zero. Its cell begins at (24, 88). The top lit dot sits
three units across and two down, including the one-unit border. Doubling
both distances puts its upper-left pixel at **(30, 92)**.

In [`draw`](../lib/display/text.c), the index is `y * stride + x`. With 1280 pixels
per scan line that gives 117,790. A pointer to a 32-bit pixel advances
four bytes per step. The CPU therefore writes 471,160 bytes past the
framebuffer base. The `volatile` qualifier tells the compiler that each
store has an observable effect. The HAL sets the page permissions and
cache flags separately.

With UTM 5.0.9's OVMF the same star appears in an 800 × 600 mode.
The cell stays 7 × 12. The 88 × 32 grid occupies 616 × 384 pixels,
so its origin is (92, 108). Row 3 starts at y = 144. The dot at
**(95, 146)** is pixel 116,895 at byte offset 467,580.

| OVMF pair | PCI BAR0 | Mode and stride | Scale | Grid origin | Mapped pages |
| --- | --- | --- | --- | --- | --- |
| Reference | `80000000` | 1280 × 800, 1280 | 2 | (24, 16) | 1,000 |
| UTM | `C0000000` | 800 × 600, 800 | 1 | (92, 108) | 469 |

These are measured results. Both PCI windows are 16 MiB. The
[guest test](../../test/q35/monitor/check_screen.py) reads the active VGA registers
and PCI BARs through QMP, checks them against the screen dump and
`status`, and reads the first dot directly from video RAM. In both
captures its BGRx word was `0052F7CB`. The [page walk](../../test/q35/startup/check_guest.py)
independently counts the mapped pages through the last visible byte.

## What moves when the screen fills?

`terminal_put` records one character in ordinary RAM. Carriage return
moves to column zero. Line feed advances one row. When you fill the
last column, the renderer waits for another printable character before
wrapping. A following carriage return and line feed can then end the
line without inserting a blank row.

Try `map`. Every time a line scrolls off the top, `advance` clears
that line and reuses it at the bottom. The index `first` tells us
which stored line belongs at the top now. Two arrays of 88 × 32 bytes
cost 5,632 bytes together. One records the current text and accent
bit. The other remembers the last screen in display order.

At each prompt and local keystroke `terminal_present` overlays any
[unfinished line](../../monitor/docs/README.md#two-inputs-at-one-prompt)
without changing the saved text. It compares this view with the previous
screen and paints changed cells. It marks the cursor cell for repaint so the underline can move
without leaving a trail. When a command completes, the monitor sends the final star over COM1.
This ordering gives the [host tests](../../test/q35/monitor/check_screen.py) a
reliable point to capture the display.

## Try the boundary cases

- `make test-display` runs seven host checks. The [renderer test](../test/test_display.c)
  uses an array for video memory. Extra pixels after every row must
  survive clearing, drawing and scrolling. The [HAL test](../../hal/test/board/q35/test_video.c)
  checks surface and aperture bounds. The [monitor test](../../monitor/test/test_screen.c)
  sends every byte value through the simulated UART while the real monitor
  loop is active. The [workstation fixture](../test/test_bitmap.c)
  checks the bitmap grid at both scales. The [field fixture](../test/test_field.c)
  edits counted UTF-8 and checks the pixels for a missing glyph. The
  [grid test](../../test/host/test_grid.py) lets an application choose the last cell.
  The [TUI check](../test/test_tui.py) links two clients and compares rendered frames.
- `make test` also checks the [running guest](../../docs/test/regression.md#how-to-check-the-display).
  In the printed Q35 evidence directory, open `scenarios/vga-startup/first-prompt.png` to see the star. Compare `scenarios/vga-startup/monitor.png`,
  `scenarios/vga-startup/scroll.png` and `scenarios/vga-startup/after-scroll.png` to see a command before
  and after scrolling.

## Inspect the workstation grid on the host

Run `make test-display` from the Core root. The routine `make test-host`
suite also includes this check. To run just the workstation fixture, use

```sh
python3 -B -m executive.test.test_bitmap
```

Compare `.build/bitmap-1x.png`
and `.build/bitmap-2x.png`. Look for the slash in zero, the flag on one,
the foot on lowercase L and the two bars on uppercase I. Follow each of
the four sample frames through its corners and intersections. The
[comparison](../test/test_bitmap.py) checks the RGB bytes of the first
image against a fixed digest and every 2 × 2 square against its original
pixel. PNG compression can vary without changing the test.

### Which glyph does a byte select?

The [inventory](../lib/display/workstation.c) pairs each Unicode value
with sixteen bytes of original Mega-DOS artwork. Read bit 7 first.
The drawings use no firmware or host font data. Two Unicode Consortium
tables supply the character assignments.

| Screen slots (hex) | Inventory | Source |
| --- | --- | --- |
| 00 | Empty screen slot paints a space. The unused font index holds U+FFFD for unknown scalars. | Local choice |
| 01–1F, 7F | Faces, suits, arrows, musical notes, geometric shapes, signs and house | Ken Whistler, [IBMGRAPH 1.0](https://www.unicode.org/Public/MAPPINGS/VENDORS/MISC/IBMGRAPH.TXT), general PC column |
| 20–7E | All 95 printable ASCII characters | [CP437 2.00](https://www.unicode.org/Public/MAPPINGS/VENDORS/MICSFT/PC/CP437.TXT) |
| 80–AF | Accented letters, currency, fractions and punctuation | CP437 |
| B0–B2, B3–DA, DB–DF | Three shades, 40 box joins and five solid or half blocks | CP437 |
| E0–FF | Greek letters, mathematics, square and nonbreaking space | CP437 |

The [renderer](../lib/display/bitmap.c) takes a Unicode scalar and a
separate pair of colors. Given legacy screen slot 0D, `bitmap_screen_symbol`
returns U+266A (♪). Given text byte 0D, `bitmap_cp437_text` returns U+000D.
The stream consumer handles controls before drawing. In the fixture the
real Stage 0 terminal returns to column zero and preserves the letter
already there. Both conversions are explicit. [Native text and raw
streams](https://github.com/Mega-DOS/Design/blob/main/docs/specs/12-streams-and-pipes.md#presentation)
keep their own rules.

Box strokes reach the outer pixels. Counting from zero, single verticals
use column 3 and doubles use 2 and 4. Horizontal strokes use row 7 or
rows 5 and 9. The fixture reads all four painted edges of every join at
both scales, including edges expected to stay empty.

### What fits?

The [private display interface](../include/private/display/bitmap.h)
lets a caller use `bitmap_measure(surface, false)` to get the actual
columns, rows and scale. Count whole 8 × 16 cells, center the grid and
leave spare pixels untouched. Requesting enlargement selects 16 × 32
only when at least 80 × 25 cells still fit. Otherwise the caller gets
1× if possible. Below 640 × 400, or without a usable surface, the result
is all zeroes and drawing refuses every cell. Continue on serial.

| Surface | Default | Enlargement requested | Visible pixel storage |
| --- | --- | --- | --- |
| 640 × 400 | 80 × 25 | 80 × 25 at 1× | 1,024,000 bytes |
| 800 × 600 | 100 × 37 | 100 × 37 at 1× | 1,920,000 bytes |
| 1280 × 800 | 160 × 50 | 80 × 25 at 2× | 4,096,000 bytes |

Each pixel occupies four bytes. With padding, the span through the last
visible byte is `4 × ((height − 1) × stride + width)` bytes. The HAL
still owns the mapping. The font costs 4 KiB for the bitmaps and 512
bytes for the scalar index. A grid result takes 12 bytes and the color
pair takes eight. Drawing stores pixels directly and retains no cell
array or second frame. The host fixture alone reserves 4,108,800 bytes
for a padded surface.

`make portable` checks both workstation files on both CPUs. Neither
guest links them yet. The emergency display and monitor keep the
1,152-byte Stage 0 font, and the monitor keeps its original grid.

## Send a measured grid to an application

Run `make test-grid` to follow the exchange on the host. The
[surface owner](../test/grid_surface.c) measures a padded pixel array and
keeps it alive while [GRID](../../test/guest/probes/grid.c) runs as a separate
program. GRID reads two little-endian 32-bit counts and returns two
zero-based coordinates. Only this probe uses that format. A normal
stream has no prefix, and the launch record carries no display grant.

On an 800 × 600 surface the owner sends `64 00 00 00 25 00 00 00`
for 100 columns and 37 rows. GRID returns `63 00 00 00 24 00 00 00`
for column 99, row 36. The owner paints a solid block at that cell,
tries both coordinates just beyond the grid and checks every pixel.
Three extra words per row and two guard words bring this allocation to
1,927,208 bytes. At 1280 × 800 it uses 4,105,608 bytes at either scale.
At 639 × 400 or 640 × 399 the owner has no counts to send. Drawing
leaves every word untouched.

### Try the ring 3 client and serial recovery

With the [Q35 firmware pairs](../../tools/qemu/ovmf.json), UTM 5.0.9
and QEMU 11 installed, run this separate check from the Core root.

```sh
q11=/opt/homebrew/Cellar/qemu/11.2.0/bin
roms=/Applications/UTM.app/Contents/Resources/qemu
make test-grid-live GRID_ARGS="--q35-qemu11 $q11/qemu-system-x86_64 --resources $roms"
```

The [live check](../../test/q35/execution/check_grid.py) verifies the
88 × 32 recovery screen and uses the observed pixel dimensions to
allocate a separate workstation surface on the host. It uploads the
1,024-byte GRID image to Q35 and runs `run GRID SIZE CELL`. The
program receives only the measured counts through SIZE. The host
draws using CELL from that run. At 1280 × 800 compare (159, 49) at
1× with (79, 24) at 2×. The 640 × 400 minimum is a separate host
surface. GRID cannot query or paint the monitor's own screen.

Open `application/` under each engine and firmware pair in the printed
evidence directory. Compare `default.input` and `default.output` with
`passed.json`. Missing, malformed or undersized input produces no
coordinates. A seven-byte destination leaves an incomplete prefix in
`full.output.incomplete`. A fresh eight-byte destination must reproduce
that prefix and finish the pair.

### Follow a one-pixel refusal through COM1

Stay in `application/`. The [host test](../../test/host/test_grid.py)
keeps one 1,028,808-byte allocation alive through five views. The live
check uses the same sequence with one Q35 boot and one uploaded GRID.
The stride stays at 643 pixels. Before measuring each view the fixture
fills the entire array with a known value, including any hidden strip.

| View | Input to GRID | Result |
| --- | --- | --- |
| `0-640x400` | 80 × 25 | Paint (79, 24) at 1× |
| `1-639x400` | Empty | Refuse and recover over COM1 |
| `2-640x400` | Fresh 80 × 25 | Paint (79, 24) again |
| `3-640x399` | Empty | Refuse and recover over COM1 |
| `4-640x400` | Fresh 80 × 25 | Paint (79, 24) again |

On each short edge, `bitmap_measure` returns zero columns, rows and
scale. The owner tries both the previous reply and the origin. Both
draws must fail and every pixel, padding word and guard must survive.
Only then does the owner signal an empty report. The host keeps its
length and scale checks private. A lost connection to the owner fails
the test.

GRID reads a complete zero-byte SIZE and exits 2. The monitor refuses
to save CELL or use it as input. Keep both reservations, send BREAK
at the prompt and start a framed LOAD into CUT using the previous
eight valid bytes. After the guest acknowledges the record, send BREAK
before the file trailer. [Replace the COM1 connection](../../monitor/docs/serial-protocol.md)
and check that CUT also fails both operations. Compare
`cut.bin.incomplete` with the preceding view's `grid.input`. The bytes
survived for inspection. CELL is still empty and incomplete.

Check `raw.bin` for all bytes from 00 to FF. GRID, SIZE, CELL and one
transfer buffer reserve four 4 KiB pages at most. Each view returns to
GRID alone and releases the stack frame. Dropping GRID returns the full
2 MiB buffer pool. See `boundary` in `passed.json` for the measurements.

These are bounded host views. On both pinned engines, requesting the
three sizes through VGA `xres` and `yres`, with and without matching
`xmax` and `ymax`, left the guest at 1280 × 800 or 800 × 600. The VGA
registers, QMP capture and monitor agreed. A genuinely undersized guest
mode remains unobserved. Two separate boots per pair cover no VGA card
and a rejected 8 MiB aperture. Both have zero mapped video pages.
Compare `absent/raw.bin` and `unsupported/raw.bin` for those controls.

## Edit counted UTF-8 on the host

Run `make test-field` for the [field fixture](../test/test_field.c).
`make test-display` and `make test-host` include it. The
[private interface](../include/private/display/field.h) works on a caller's
fixed byte buffer. The [implementation](../lib/display/field.c) compiles for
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

## Link the text UI from a C client

From the Core root, build a host archive and try the
[second client](../test/tui_second.c). It exits with zero on success.

```sh
make tui
clang -std=c23 -Wall -Wextra -Werror -Iexecutive/include/public \
    executive/test/tui_second.c .build/libmdtui.a -o .build/second-client
.build/second-client
make test-tui
```

The [public C23 header](../include/public/md/executive/tui.h) is the
only project header the clients need. The archive contains the
[UI](../lib/display/tui.c) and [field](../lib/display/field.c) objects.
Both run in the caller with its own memory and authority. The library
has no editor dependency, keyboard driver or display grant. Focus
chooses which control receives a key inside one client. Routing input
between clients belongs to a future resident console.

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
The [host presenter](../test/tui_bitmap.c) reads native test records,
draws each cell with the workstation font and swaps ink and paper at
the cursor. These records stay inside the test. The check compares
five frames at each size. Redrawing the dialog must reproduce every
pixel. Accepting “Café del Sol” changes only the label row. Its 13
bytes put the insertion point 12 columns from the start of the field.

On the 64-bit host a cell costs 12 bytes for a scalar and two
`0xRRGGBB` colors. Field Notes reserves 44,400 bytes once, using
24,000 at 80 × 25 and all 44,400 at 100 × 37. The screen descriptor
costs 32 bytes and the controls cost 104. The client supplies 592 bytes
of label spans plus the strings, 64 bytes each for draft and committed
text and a temporary 64-byte status buffer. The library allocates no
heap storage. Only the separate presenter reserves the 1,927,208-byte
pixel array, including row padding and guards.
