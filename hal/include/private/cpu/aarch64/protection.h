// hal/include/private/cpu/aarch64/protection.h  |  Single-CPU EL1 takeover.
//
// Keep the private QMD0 handoff and the loader-provided stack. These
// routines never call firmware. See hal/docs/arm.md.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#pragma once
#include <md/hal/stage0.h>

// Read-only. Must precede the first handoff load and any VBAR change.
bool arm_check_handoff(const struct handoff *boot, size_t bytes);
bool arm_prepare(void);
bool arm_protect(const struct handoff *boot, uintptr_t uart, uintptr_t bank);
uint64_t arm_probe(void);
void arm_order(void);
