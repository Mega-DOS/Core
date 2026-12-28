// microkernel/include/public/md/microkernel/image.h | Describe a validated static image.
//
// File offsets address one pinned source. The CPU receives only native
// virtual bounds and a frame grant. See microkernel/docs/frames.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#pragma once
#include <stdint.h>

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
