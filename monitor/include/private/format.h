// monitor/include/private/format.h  |  Share monitor reply formatting.
//
// Characters here go to the display and COM1. Binary transfers write
// to COM1 separately. See monitor/docs/README.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#pragma once
#include <md/monitor/target.h>

void monitor_character(uint8_t byte);
void print_hex_byte(uint8_t byte);
void print_bytes(const uint8_t *data, size_t length);
