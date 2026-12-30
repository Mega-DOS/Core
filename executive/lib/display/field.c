// executive/lib/display/field.c  |  Load, inspect and edit a small UTF-8 field.
//
// Store original bytes once. Only complete scalars have display cells.
// See executive/docs/README.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include "field.h"

static const char hex[] = "0123456789ABCDEF";

static bool continuation(uint8_t byte) {
    return (byte & 0xc0) == 0x80;
}

// Start at a known byte within the span. Return the next boundary on
// success, the offending offset on error, or the lead offset if split.
static enum field_status decode(const uint8_t *bytes, size_t length, size_t *offset,
                                uint32_t *scalar) {
    size_t at = *offset;
    uint8_t lead = bytes[at++];
    if (lead < 0x80) {
        *scalar = lead;
        *offset = at;
        return FIELD_OK;
    }
    if (lead < 0xc2 || lead > 0xf4) return FIELD_INVALID;
    unsigned more = lead < 0xe0 ? 1 : lead < 0xf0 ? 2 : 3;
    uint32_t value = lead & (0x3f >> more);
    for (unsigned i = 0; i < more; ++i) {
        if (at == length) return FIELD_PENDING;
        uint8_t byte = bytes[at];
        // The second byte alone can prove an overlong form, a surrogate
        // or a value above U+10FFFF. Do not wait for another write then.
        if (!continuation(byte) || (i == 0 &&
            ((lead == 0xe0 && byte < 0xa0) || (lead == 0xed && byte >= 0xa0) ||
             (lead == 0xf0 && byte < 0x90) || (lead == 0xf4 && byte >= 0x90)))) {
            *offset = at;
            return FIELD_INVALID;
        }
        value = (value << 6) | (byte & 0x3f);
        ++at;
    }
    *scalar = value;
    *offset = at;
    return FIELD_OK;
}

void field_begin(struct text_field *f, uint8_t *storage, size_t capacity) {
    *f = (struct text_field){.bytes = storage, .capacity = storage ? capacity : 0,
                             .error = SIZE_MAX};
}

static bool fits(const struct text_field *f, const uint8_t *input, size_t count) {
    if (!count) return true;
    if (!input || count > f->capacity - f->length) return false;
    // Reject an overlapping paste before shifting its source. Compare
    // distances so neither span needs a potentially wrapping end address.
    uintptr_t from = (uintptr_t)input, to = (uintptr_t)f->bytes;
    return from < to ? to - from >= count : from - to >= f->capacity;
}

enum field_status field_write(struct text_field *f, const uint8_t *input, size_t count) {
    if (f->finished || !fits(f, input, count)) return FIELD_REFUSED;
    for (size_t i = 0; i < count; ++i) f->bytes[f->length++] = input[i];
    if (f->error != SIZE_MAX) return FIELD_INVALID;
    // Resume at the unfinished lead. At most three old bytes need another look.
    while (f->cursor < f->length) {
        size_t at = f->cursor;
        uint32_t scalar;
        enum field_status status = decode(f->bytes, f->length, &at, &scalar);
        if (status == FIELD_INVALID) f->error = at;
        if (status != FIELD_OK) return status;
        f->cursor = at;
    }
    return FIELD_OK;
}

bool field_finish(struct text_field *f) {
    if (!f->finished && f->error == SIZE_MAX && f->cursor < f->length)
        f->error = f->cursor; // input ended in a partial sequence
    f->finished = true;
    return f->error == SIZE_MAX;
}

bool field_hex(const struct text_field *f, size_t offset, char pair[2]) {
    if (offset >= f->length) return false;
    uint8_t byte = f->bytes[offset];
    pair[0] = hex[byte >> 4];
    pair[1] = hex[byte & 15];
    return true;
}

static bool editable(const struct text_field *f) {
    return f->finished && f->error == SIZE_MAX;
}

bool field_text(const struct text_field *f, const uint8_t **bytes, size_t *length) {
    if (!editable(f)) return false;
    *bytes = f->bytes;
    *length = f->length;
    return true;
}

bool field_insert(struct text_field *f, const uint8_t *input, size_t count) {
    if (!editable(f) || !fits(f, input, count)) return false;
    if (!count) return true;
    // Check the entire edit before moving the suffix. An oversized paste
    // or a bad final byte must also preserve the previous cursor.
    size_t at = 0;
    uint32_t scalar;
    while (at < count)
        if (decode(input, count, &at, &scalar) != FIELD_OK) return false;
    for (size_t i = f->length; i > f->cursor; --i)
        f->bytes[i - 1 + count] = f->bytes[i - 1];
    for (size_t i = 0; i < count; ++i) f->bytes[f->cursor + i] = input[i];
    f->length += count;
    f->cursor += count;
    return true;
}

bool field_edit(struct text_field *f, enum field_key key) {
    if (!editable(f)) return false;
    size_t start = f->cursor, end = start;
    // The buffer is valid. Crossing all adjacent continuation bytes
    // reaches exactly one boundary, even for a separate combining accent.
    if (key == FIELD_LEFT || key == FIELD_BACKSPACE) {
        if (!start) return false;
        do { --start; } while (continuation(f->bytes[start]));
    } else if (key == FIELD_RIGHT || key == FIELD_DELETE) {
        if (end == f->length) return false;
        do { ++end; } while (end < f->length && continuation(f->bytes[end]));
    } else return false;

    if (key == FIELD_DELETE || key == FIELD_BACKSPACE) {
        for (size_t i = end; i < f->length; ++i)
            f->bytes[i - (end - start)] = f->bytes[i];
        f->length -= end - start;
    }
    f->cursor = key == FIELD_RIGHT ? end : start;
    return true;
}

bool field_next(const struct text_field *f, size_t offset, struct field_unit *unit) {
    size_t limit = f->finished ? f->length : f->cursor;
    if (f->error != SIZE_MAX || offset >= limit) return false;
    uint32_t scalar;
    if (decode(f->bytes, limit, &offset, &scalar) != FIELD_OK) return false;
    unit->end = offset;
    // A field never executes control bytes. Show C0, DEL and C1 as
    // four ASCII cells while retaining one editing step per code point.
    if (scalar < 32 || (scalar >= 127 && scalar <= 159)) {
        unit->width = 4;
        unit->cells[0] = '\\';
        unit->cells[1] = 'x';
        unit->cells[2] = hex[scalar >> 4];
        unit->cells[3] = hex[scalar & 15];
    } else {
        unit->width = 1;
        unit->cells[0] = scalar;
    }
    return true;
}
