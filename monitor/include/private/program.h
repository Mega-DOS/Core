// monitor/include/private/program.h  |  Describe the Stage 0 ordinary program subset.
//
// A complete buffer stays immutable through validation and copying.
// See monitor/docs/program.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#pragma once
#include "buffers.h"

enum program_access { PROGRAM_RX, PROGRAM_R, PROGRAM_RW };
struct program_section {
    uint32_t file_offset, initialized; // Copy exactly this many bytes.
    uint32_t rva, extent;             // Zero the rest through the last mapped page.
    enum program_access access;
};

enum { PROGRAM_SECTIONS = 4 };
struct program_image {
    uint64_t base, stack_bytes;
    uint32_t image_bytes, entry_rva;
    unsigned count;
    struct program_section sections[PROGRAM_SECTIONS];
};

// On refusal count is zero. Only the first count entries are defined.
// No pointer into the buffer escapes. Keep its reservation until copying ends.
const char *program_load(buffer_id id, struct program_image *out);
