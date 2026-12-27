// monitor/io/format.c  |  Format numbers and raw bytes for human-readable replies.
//
// The session sends these characters to both COM1 and the display.
// Artifact transfers bypass this path. See monitor/docs/README.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include "format.h"

static const char hex[] = "0123456789ABCDEF";

void number(uint64_t value, unsigned base) {
    // Only base 10 and 16 reach here. A 64-bit unsigned value needs at
    // most 20 decimal digits. Division yields the least significant first.
    char digits[20];
    unsigned n = 0;
    do {
        digits[n++] = hex[value % base];
        value /= base;
    } while (value);
    while (n) monitor_character(digits[--n]);
}

void print_hex_byte(uint8_t byte) {
    monitor_character(hex[byte >> 4]);
    monitor_character(hex[byte & 15]);
}

void print_bytes(const uint8_t *p, size_t count) {
    for (size_t i = 0; i < count; ++i) print_hex_byte(p[i]);
    text("\r\n");
}
