// hal/include/private/cpu/x86_64/user.h  |  Integer-only x64 boundary for one Stage 0 process.
//
// Only the HAL may inspect or restore this live frame. Process receives
// events and a diagnostic copy through execution.h. See hal/docs/user.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#pragma once
#include "q35/machine.h"
#include <md/hal/execution.h>

enum { USER_TEXT = 0x40001000, USER_RECORD = 0x40003000,
       USER_STACK = 0x40005000, USER_TOP = USER_STACK + PAGE,
       USER_CS = 0x33, USER_SS = 0x2b, USER_EXIT = 0x80, USER_STREAM = 0x81, USER_TIMER = 0x50 };
// Match switch.S. IRETQ consumes the last five fields in this order.
struct cpu_frame {
    uint64_t rax, rbx, rcx, rdx, rbp, rsi, rdi, r8, r9, r10, r11, r12, r13, r14, r15;
    uint64_t vector, error, rip, cs, flags, rsp, ss;
    // These selectors are outside the frame pushed by the CPU.
    uint16_t ds, es, fs, gs;
};
static_assert(sizeof(struct cpu_frame) == 23 * 8 && offsetof(struct cpu_frame, rip) == 136);
static_assert(offsetof(struct cpu_frame, ds) == 176 && offsetof(struct cpu_frame, gs) == 182);
extern struct cpu_frame user_cpu;
void user_enter(void);
void user_slice(void);

// Build only while detached. Scratch is the idle fixed mapping's leaf.
// Retire under the original kernel root before returning any frames.
bool x64_build_user(const struct user_layout *p, uint64_t launch,
                    uint64_t *directory, uint64_t *scratch);
void x64_remove_user(uint64_t *directory);
bool x64_can_return(const struct user_layout *p, const struct cpu_frame *frame);
