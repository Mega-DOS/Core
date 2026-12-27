// monitor/include/public/md/monitor/stage0_streams.h  |  Transfer bytes to and from existing Stage 0 reservations.
//
// The monitor owns and pins the reservation through suspension. Process
// passes its identity back for each byte. See monitor/docs/program.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#pragma once
#include <stddef.h>
#include <stdint.h>

typedef uint64_t stream_reservation; // Zero means absent.

bool stage0_stream_append(stream_reservation id, uint8_t byte);
bool stage0_stream_read(stream_reservation id, size_t offset, uint8_t *out);
