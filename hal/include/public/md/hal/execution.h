// hal/include/public/md/hal/execution.h  |  Report one user turn without exposing the saved frame.
//
// Process owns one Stage 0 slot. The CPU implementation owns the state
// needed to enter and restore it. See hal/docs/user.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#pragma once
#include <md/hal/stage0.h>

struct machine;
// Clear an owned frame. For pressure tests, then stamp each word with
// its physical address. Restore the supervisor window before returning.
void cpu_prepare_frame(uintptr_t address, bool stamp);
// Copy at most one page to owned RAM and withdraw the temporary alias.
void cpu_write_frame(uintptr_t address, const void *data, size_t length);
enum fixture { SIMPLE, DENIED, SPINNER };
enum cpu_reason { CPU_EXIT, CPU_CALL, CPU_PREEMPT, CPU_FAULT };
enum stream_operation { WRITE_BYTE = 1, RAW_WRITE = 2, RAW_READ = 3 };

// Preserve full argument widths until Process has checked the operation,
// handle and count. A short transfer commits only its confirmed prefix.
struct cpu_call {
    uint64_t operation, handle, bytes, count;
};
struct cpu_event {
    enum cpu_reason reason;
    uint64_t status; // CPU_EXIT only.
    bool has_fault_address;
    uintptr_t fault_address;
    struct cpu_call call; // CPU_CALL only.
};

// Only the monitor's target-specific presentation understands this copy.
// It is never an input to entry or resume.
struct cpu_diagnostics { uint8_t bytes[80]; };

// Linked addresses, independent of the file format and physical placement.
// Code ends at the first uninitialized byte. Read-only pages follow it,
// then writable pages, the record, one guard page and a downward stack.
struct user_layout {
    uintptr_t text, text_end, entry, writable, record, stack, top;
};
// Zero means that the layout cannot be mapped on this target.
unsigned cpu_user_tables(const struct user_layout *layout);

extern uint8_t user_code[PAGE];
bool user_ready(const struct machine *state);
void user_map(const struct machine *state, const void *record, uintptr_t stack);
void user_unmap(void);
uint32_t driver_namespace(const struct machine *state);
void driver_bind(const struct machine *state, uintptr_t report, bool io);
void driver_unbind(const struct machine *state);
// Consume any pending console BREAK once, after completing the current call.
bool process_break(void);

void cpu_prepare(unsigned entry, uint32_t record_bytes, size_t code_bytes);
void cpu_prepare_layout(const struct user_layout *layout, uint32_t record_bytes);
bool user_map_resident(const struct machine *state, const struct user_layout *layout, uint64_t launch);
struct cpu_event cpu_step(void);
void cpu_answer(uint64_t status, uint64_t transferred, uint64_t bytes);
bool cpu_safe(void);
void cpu_snapshot(struct cpu_diagnostics *copy);
void cpu_clear(void);

// The selected port supplies actual target code. Common policy decides
// which image may receive a driver binding and how many turns to grant.
unsigned cpu_stage_driver(void);
void cpu_fixture(enum fixture test, uintptr_t scratch);
bool cpu_timer_progress(const uint8_t *stack, uint64_t *last);
void cpu_finish_timer(uint8_t *stack);
