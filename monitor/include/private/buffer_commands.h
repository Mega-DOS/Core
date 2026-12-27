// monitor/include/private/buffer_commands.h  |  Present named buffers and scratch memory.
//
// The session passes the actual base of its aligned page for physical
// operations. Named operations resolve IDs. See monitor/docs/README.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#pragma once
#include <stdint.h>

void buffer_pool_status(void);
void buffer_inventory(void);
void place_buffer(uint8_t *scratch, const char *name, const char *address);
void scratch_access(uint8_t *scratch, const char *address, const char *value);
void buffer_peek(const char *name, const char *address);
void buffer_examine(const uint8_t *scratch, const char *name, const char *address);
