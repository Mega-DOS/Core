// monitor/buffers/commands.c  |  Display buffers and restrict physical access to scratch RAM.
//
// The session supplies its aligned scratch page. Named buffers can be
// inspected through their IDs as they fill. See monitor/docs/README.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include "buffer_commands.h"
#include "buffers.h"
#include "format.h"
#include "hex.h"
#include <md/hal/stage0.h>

void buffer_pool_status(void) {
    // These pages are already included in the linked image. Creating a
    // buffer charges the pool, never the firmware's conventional count.
    text("Buffer RAM "); number(buffer_free_bytes(), 10);
    text(" / "); number(POOL_BYTES, 10);
    text(" bytes free in image (4 KiB pages)\r\n");
}

static bool scratch_offset(const uint8_t *scratch, uintptr_t pa, uintptr_t *offset) {
    // `peek`, `poke` and `exam` all use this gate. An address below scratch
    // wraps to a large unsigned index and fails the same bounds check.
    // No operator-supplied address is ever dereferenced directly.
    *offset = pa - (uintptr_t)scratch;
    if (*offset < PAGE) return true;
    text("Outside physical scratch. See status\r\n");
    return false;
}

void place_buffer(uint8_t *scratch, const char *name, const char *address) {
    uintptr_t origin = (uintptr_t)scratch;
    size_t length;
    if (address && !parse_hex(address, &origin)) {
        text("PLACE refused Expected hexadecimal address\r\n");
        return;
    }
    const char *error = buffer_place(buffer_find(name), scratch, origin, &length);
    if (error) {
        text("PLACE refused "); text(error); text("\r\n");
        return;
    }
    // A successful placement always contains at least one byte.
    text("Placed "); number(origin, 16); monitor_character('-'); number(origin + (length - 1), 16);
    text("  "); number(length, 10); text(" bytes\r\n");
}

void scratch_access(uint8_t *scratch, const char *address, const char *value) {
    uintptr_t pa, byte, offset;
    if (!parse_hex(address, &pa) || (value && (!parse_hex(value, &byte) || byte > 255))) {
        text("Expected hexadecimal address and byte\r\n");
        return;
    }
    if (!scratch_offset(scratch, pa, &offset)) return;
    if (value) scratch[offset] = byte;
    text("Physical "); number(pa, 16); text("  "); print_bytes(scratch + offset, 1);
}

static void column(size_t value) {
    // Right-align the decimal counts so unused capacity is easy to spot.
    unsigned digits = 1;
    for (size_t n = value; n >= 10; n /= 10) ++digits;
    for (; digits < 10; ++digits) monitor_character(' ');
    number(value, 10);
}

void buffer_inventory(void) {
    text("NAME                LENGTH  CAPACITY  STATE\r\n");
    for (unsigned i = 0; i < BUFFER_COUNT; ++i) {
        struct buffer_info b;
        if (!buffer_describe(i, &b)) continue;
        for (unsigned j = 0; j < NAME_LIMIT; ++j)
            monitor_character(b.name[j] ? b.name[j] : ' ');
        column(b.length);
        column(b.capacity);
        text("  ");
        if (b.state == EMPTY) text("EMPTY");
        else if (b.state == IN_USE) text("IN USE");
        else if (b.state == COMPLETE) text("COMPLETE");
        else text("INCOMPLETE");
        text("\r\n");
    }
    buffer_pool_status();
}

void buffer_peek(const char *name, const char *address) {
    buffer_id id = buffer_find(name);
    uintptr_t offset;
    uint8_t byte;
    if (!id) text("No such buffer\r\n");
    else if (!parse_hex(address, &offset)) text("Expected hexadecimal offset\r\n");
    else if (!buffer_read(id, offset, &byte)) text("Outside buffer length\r\n");
    else {
        text(name); text(" +"); number(offset, 16); text("  "); print_bytes(&byte, 1);
    }
}

enum { EXAM_COLUMNS = 16, EXAM_ROWS = 4 };

static void exam_row(uintptr_t start, const uint8_t *row, unsigned used) {
    // Pad addresses to eight hex digits. Leave an extra space at the
    // midpoint so the eye can find offsets 8 through F on every row.
    // Four bits per digit. Leave the units digit to number(), even for 0.
    for (unsigned shift = 28; shift && !(start >> shift); shift -= 4) monitor_character('0');
    number(start, 16);
    for (unsigned i = 0; i < EXAM_COLUMNS; ++i) {
        if (i == 0 || i == 8) monitor_character(' ');
        monitor_character(' ');
        if (i < used) print_hex_byte(row[i]);
        else text("  ");
    }
    // Never let a byte in RAM move the cursor or control the terminal.
    // A real zero displays as 00 and a dot. Missing bytes stay blank.
    text("  |");
    for (unsigned i = 0; i < EXAM_COLUMNS; ++i) {
        if (i >= used) monitor_character(' ');
        else monitor_character(row[i] >= 32 && row[i] <= 126 ? row[i] : '.');
    }
    text("|\r\n");
}

void buffer_examine(const uint8_t *scratch, const char *name, const char *address) {
    buffer_id id = name ? buffer_find(name) : 0;
    if (name && !id) { text("No such buffer\r\n"); return; }
    uintptr_t start;
    if (!parse_hex(address, &start)) {
        text(name ? "Expected hexadecimal offset\r\n" : "Expected hexadecimal address\r\n");
        return;
    }
    uintptr_t offset = start;
    if (!name && !scratch_offset(scratch, start, &offset)) return;

    // Fetch each byte once for both columns. Named pages need not be
    // adjacent in RAM. buffer_read follows the page list and stops at
    // the produced length, including the readable prefix after BREAK.
    for (unsigned line = 0; line < EXAM_ROWS; ++line) {
        uint8_t row[EXAM_COLUMNS];
        unsigned used = 0;
        while (used < EXAM_COLUMNS) {
            if (name) {
                if (!buffer_read(id, offset, &row[used])) break;
            } else {
                if (offset >= PAGE) break;
                row[used] = scratch[offset];
            }
            // Advance only after a bounded read. An invalid offset near
            // UINTPTR_MAX cannot wrap around to the start of the buffer.
            ++offset;
            ++used;
        }
        if (used) exam_row(start, row, used);
        else if (!line) text("Outside buffer length\r\n");
        if (used < EXAM_COLUMNS) break;
        start += EXAM_COLUMNS;
    }
}
