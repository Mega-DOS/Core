// monitor/include/private/program.h  |  Describe the Stage 0 ordinary program subset.
//
// A complete buffer stays immutable through validation and copying.
// See monitor/docs/program.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#pragma once
#include "buffers.h"
#include <md/microkernel/image.h>

// On refusal count is zero. Only the first count entries are defined.
// No pointer into the buffer escapes. Keep its reservation until copying ends.
const char *program_load(buffer_id id, struct program_image *out);
