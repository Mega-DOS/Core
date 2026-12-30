// test/guest/probes/grid.c  |  Locate the last cell of a supplied grid.
//
// The input belongs to this probe alone. No display grant or privileged
// header is needed. See executive/docs/README.md and docs/test/guest-programs.md.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include "streams.h"

uint64_t program_main(const struct launch *record, size_t length) {
    struct streams s;
    if (!discover(record, length, &s) || !s.input || !s.output) return 1;

    // A Stage 0 buffer read fills the request up to the end of the
    // supplied bytes. Require exactly two little-endian 32-bit counts.
    struct transfer pair = raw(RAW_READ, s.input, 0, 8);
    if (pair.status != OK || pair.count != 8) return 2;
    struct transfer tail = raw(RAW_READ, s.input, 0, 1);
    if (tail.status != END || tail.count) return 2;
    uint32_t columns = pair.bytes, rows = pair.bytes >> 32;
    if (columns < 80 || rows < 25) return 2;

    // Return zero-based coordinates. Only the display owner knows how
    // a cell maps to pixels, which font to use or where memory starts.
    uint64_t last = ((uint64_t)(rows - 1) << 32) | (columns - 1);
    struct transfer out = raw(RAW_WRITE, s.output, last, 8);
    return out.status == OK && out.count == 8 ? 0 : 3;
}
