// hal/include/private/cpu/aarch64/protection.h  |  Single-CPU EL1 takeover.
//
// Keep the private QMD0 handoff and the loader-provided stack. These
// routines never call firmware. See hal/docs/arm.md.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#pragma once
#include <md/hal/execution.h>

enum arm_part { ARM_CODE, ARM_RECORD, ARM_STACK, ARM_PARTS };
enum arm_view { ARM_EMPTY, ARM_FILL, ARM_SEALED, ARM_SCRUB };

// A private AAPCS64 leaf reads the MDLP byte count from X0+8 and
// returns it in W0. These instructions stay data in this checkpoint.
static const uint32_t arm_code[] = {0xb9400800, 0xd65f03c0}; // LDR W0,[X0,#8], RET

// The retained frame is the L3 table, never a program page. Fit all
// four following VAs, including the guard, in its 2 MiB window. Check
// the low index and the VA limit before adding even one page.
static inline bool arm_program_layout(uintptr_t table, struct user_layout *out) {
    if (!table || table % PAGE || table >> 39 || ((table >> 12) & 511) > 507) return false;
    out->text = out->entry = table + PAGE;
    out->text_end = out->text + sizeof arm_code;
    out->writable = out->record = table + 2 * PAGE;
    out->stack = table + 4 * PAGE;
    out->top = table + 5 * PAGE;
    return true;
}

// Read-only. Must precede the first handoff load and any VBAR change.
bool arm_check_handoff(const struct handoff *boot, size_t bytes);
bool arm_prepare(void);
bool arm_protect(const struct handoff *boot, uintptr_t uart, uintptr_t bank, uintptr_t frame);
uint64_t arm_probe(void);
void arm_order(void);

// One charged frame on the sole CPU. Close after every successful open,
// including a failed byte comparison. No owner change on either path.
volatile uint8_t *arm_open(uintptr_t frame);
uint64_t arm_difference(const volatile uint64_t *base, uint64_t expected, size_t prefix);
bool arm_close(void);
bool arm_program(const volatile uint64_t *pages, enum arm_view from, enum arm_view to);
