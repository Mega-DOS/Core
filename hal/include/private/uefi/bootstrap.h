// hal/include/private/uefi/bootstrap.h  |  Reserve the native bootstrap stack.
//
// The loader passes its aligned stack top to the assembly entry. Native
// code retains the reservation across the handoff. See hal/docs/uefi.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#pragma once
#include <md/hal/stage0.h>

// Both stacks grow downward. The x64 HAL skips the low page when
// building its mappings, so a small overrun faults instead of corrupting
// a neighbor. The reserved frame still counts against the image footprint.
struct stack {
    alignas(PAGE) uint8_t guard[PAGE], data[STACK_BYTES];
};

extern struct stack bootstrap;
