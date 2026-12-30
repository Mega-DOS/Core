// executive/include/private/display/field.h  |  Counted UTF-8 in a caller-owned field.
//
// Use field_begin before access. Keep storage private to the field and
// supply separate input spans. See executive/docs/README.md.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#pragma once
#include <stddef.h>
#include <stdint.h>

struct text_field {
    uint8_t *bytes;
    size_t capacity, length;
    size_t cursor; // byte boundary, also the validated prefix while loading
    size_t error;  // first offending byte, SIZE_MAX while well formed
    bool finished;
};

enum field_status { FIELD_OK, FIELD_PENDING, FIELD_INVALID, FIELD_REFUSED };
enum field_key { FIELD_LEFT, FIELD_RIGHT, FIELD_BACKSPACE, FIELD_DELETE };

void field_begin(struct text_field *f, uint8_t *storage, size_t capacity);
// REFUSED consumes nothing. Every other result retains the full count,
// even after a fault, so the caller can inspect the rest of the input.
enum field_status field_write(struct text_field *f, const uint8_t *input, size_t count);
bool field_finish(struct text_field *f);
bool field_hex(const struct text_field *f, size_t offset, char pair[2]);

// Only finished, valid text permits edits or export. The returned span
// borrows storage until the next write. A refusal leaves outputs alone.
bool field_text(const struct text_field *f, const uint8_t **bytes, size_t *length);
bool field_insert(struct text_field *f, const uint8_t *input, size_t count);
bool field_edit(struct text_field *f, enum field_key key);

// A scalar normally occupies one cell. Controls expand to visible ASCII.
// Pass the returned scalars to the bitmap renderer without writing them back.
struct field_unit {
    size_t end;
    unsigned width;
    uint32_t cells[4];
};

bool field_next(const struct text_field *f, size_t offset, struct field_unit *unit);
