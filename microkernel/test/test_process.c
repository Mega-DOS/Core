// microkernel/test/test_process.c  |  Exercise Process policy on the host.
//
// A scripted CPU supplies events instead of executing the staged bytes.
// Two reservations model the Stage 0 stream boundary. See microkernel/docs/README.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include <assert.h>
#include <stdlib.h>
#include "frame_pool.h"
#include <md/hal/console.h>
#include <stdio.h>
#include <string.h>
#include <md/microkernel/process.h>
#include <md/monitor/stage0_streams.h>

static struct machine { bool ready; } host = {true};
static const uint64_t wide_status = 1ull << 40;
alignas(PAGE) uint8_t user_code[PAGE];
static bool live, mapped, pending, safe = true;
static struct nvme_report *bound;
static bool retired;
static uint8_t *stack;
static alignas(PAGE) uint8_t frame_stack[PAGE];
static const uintptr_t frame_address = 0x12345000;
static bool frame_available = true, frame_owned;
static unsigned acquisitions, releases;
static uintptr_t mapped_address, released_address;
static struct cpu_event script[8];
static unsigned turns, next;
static bool awaiting_answer;
static uint64_t status, transferred;

static void queue(struct cpu_event event) {
    assert(turns < sizeof script / sizeof *script);
    script[turns++] = event;
}

bool user_ready(const struct machine *state) { return state->ready; }
bool cpu_safe(void) { return safe; }

void cpu_prepare(unsigned entry, uint32_t record_bytes, size_t code_bytes) {
    assert(code_bytes && code_bytes <= PAGE);
    assert(!live && (entry == 3 || entry == 0) && record_bytes >= 48);
    live = true;
}

void user_map(const struct machine *state, const void *record, uintptr_t address) {
    assert(user_ready(state) && live && !mapped && record && address);
    mapped_address = address;
    stack = address == frame_address ? frame_stack : (uint8_t *)address;
    mapped = true;
}

uintptr_t stack_acquire(void) {
    ++acquisitions;
    if (!frame_available || frame_owned) return 0;
    frame_owned = true;
    memset(frame_stack, 0, sizeof frame_stack);
    return frame_address;
}

uintptr_t stack_frame(void) {
    return frame_owned ? frame_address : 0;
}

void stack_release(uintptr_t address) {
    assert(frame_owned && !mapped && address == frame_address);
    frame_owned = false;
    released_address = address;
    ++releases;
}

struct cpu_event cpu_step(void) {
    assert(mapped && !awaiting_answer && next < turns);
    // Leave a trace in private memory so the next launch can detect a leak.
    assert(stack[0] == (next ? 0xa5 : 0));
    stack[0] = 0xa5;
    // Even a failed driver may have written plausible bytes before it stopped.
    if (bound) {
        bound->data[0] = 0x71;
        bound->entries[GPT_MAX_BYTES - 1] = 0xaa;
    }
    awaiting_answer = script[next].reason == CPU_CALL;
    return script[next++];
}

bool process_break(void) {
    assert(!awaiting_answer);
    bool requested = pending;
    pending = false;
    return requested;
}

void user_unmap(void) {
    assert(mapped && !awaiting_answer);
    mapped = false;
}

void cpu_snapshot(struct cpu_diagnostics *copy) {
    assert(live && !mapped);
    *copy = (struct cpu_diagnostics){.bytes = {next}};
}

void cpu_clear(void) {
    assert(!mapped);
    live = false;
}

void cpu_answer(uint64_t result, uint64_t count, uint64_t) {
    assert(awaiting_answer);
    status = result;
    transferred = count;
    awaiting_answer = false;
}

unsigned cpu_stage_driver(void) {
    user_code[3] = 0xd1;
    return 3;
}

uint32_t driver_namespace(const struct machine *state) {
    assert(user_ready(state));
    return 7;
}

void driver_bind(const struct machine *state, uintptr_t report, bool io) {
    assert(user_ready(state) && !bound && !mapped && io);
    bound = (struct nvme_report *)report;
    assert(bound->nsid == 7 && !bound->entries[GPT_MAX_BYTES - 1]);
    assert(bound->mode == NVME_READ_BLOCK && bound->lba == 1 && !bound->data[0]);
}

void driver_unbind(const struct machine *state) {
    assert(user_ready(state) && bound && !mapped);
    bound = NULL;
    retired = true;
}

void cpu_fixture(enum fixture test, uintptr_t) {
    assert(test == SPINNER);
    user_code[0] = 0x5a;
}

bool cpu_timer_progress(const uint8_t *page, uint64_t *last) {
    if (page != stack || next <= *last) return false;
    *last = next;
    return true;
}

void cpu_finish_timer(uint8_t *page) {
    // The synthetic loop reaches its deliberate fault only when released.
    assert(page == stack && next == 4);
    queue((struct cpu_event){.reason = CPU_FAULT});
}

static struct process_result run(struct program_streams streams) {
    const uint8_t image[] = {0x53};
    return process_run(&host, image, sizeof image, 0, streams);
}

static void released(void) {
    static const uint8_t blank[PAGE];
    struct process_result snapshot;
    assert(!live && !mapped && !frame_owned && next == turns && !pending && !awaiting_answer);
    if (mapped_address != frame_address) assert(!memcmp(stack, blank, PAGE));
    assert(!memcmp(user_code, blank, PAGE));
    assert(!process_snapshot(&host, &snapshot) && !process_abort());
    assert(process_continue(&host).outcome == REFUSED);
    next = turns = 0;
}

static void uploaded_frame_is_retained_until_terminal_unmap(void) {
    unsigned acquisitions_before = acquisitions, releases_before = releases;
    queue((struct cpu_event){.reason = CPU_PREEMPT});
    queue((struct cpu_event){.reason = CPU_EXIT});
    pending = true;
    struct process_result result = run((struct program_streams){});
    assert(result.outcome == SUSPENDED && result.resumable);
    assert(mapped_address == frame_address && frame_owned);
    assert(acquisitions == acquisitions_before + 1 && releases == releases_before);

    host.ready = false;
    assert(process_continue(&host).outcome == REFUSED);
    assert(frame_owned && releases == releases_before);
    host.ready = true;
    result = process_continue(&host);
    assert(result.outcome == EXITED && mapped_address == frame_address);
    assert(!frame_owned && releases == releases_before + 1 && released_address == frame_address);
    released();
}

static void depletion_refuses_before_staging_or_mapping(void) {
    unsigned acquisitions_before = acquisitions, releases_before = releases;
    frame_available = false;
    user_code[0] = 0x7c;
    queue((struct cpu_event){.reason = CPU_EXIT});
    assert(run((struct program_streams){}).outcome == REFUSED);
    assert(!live && !mapped && !frame_owned && acquisitions == acquisitions_before + 1);
    assert(releases == releases_before);
    assert(user_code[0] == 0x7c);
    user_code[0] = 0;
    frame_available = true;
    turns = next = 0;
}

static void exits_and_faults(void) {
    queue((struct cpu_event){.reason = CPU_EXIT});
    struct process_result result = run((struct program_streams){});
    assert(result.outcome == EXITED && result.status == 0);
    assert(!result.output_failed && !result.diagnostics_failed);
    released();

    queue((struct cpu_event){.reason = CPU_PREEMPT});
    queue((struct cpu_event){.reason = CPU_EXIT, .status = wide_status});
    result = run((struct program_streams){});
    assert(result.outcome == EXITED && result.status == wide_status && !result.has_fault_address);
    released();

    queue((struct cpu_event){.reason = CPU_FAULT, .has_fault_address = true, .fault_address = 37});
    result = run((struct program_streams){});
    assert(result.outcome == FAULTED && result.has_fault_address && result.fault_address == 37);
    assert(!result.status && !result.data && !result.resumable);
    released();

    queue((struct cpu_event){.reason = CPU_FAULT, .has_fault_address = true});
    result = run((struct program_streams){});
    assert(result.outcome == FAULTED && result.has_fault_address && !result.fault_address);
    released();

    queue((struct cpu_event){.reason = CPU_FAULT});
    result = run((struct program_streams){});
    assert(result.outcome == FAULTED && !result.has_fault_address && !result.fault_address);
    released();
}

static void timer_probe(void) {
    for (unsigned i = 0; i < 4; ++i) queue((struct cpu_event){.reason = CPU_PREEMPT});
    struct process_result result = process_test(&host, SPINNER, 0);
    assert(result.outcome == FAULTED && result.ticks == 4 && next == 5);
    released();
}

static void unsafe_stop(void) {
    safe = false;
    queue((struct cpu_event){.reason = CPU_PREEMPT});
    struct process_result result = run((struct program_streams){});
    assert(result.outcome == SUSPENDED && !result.resumable && !mapped && live);
    assert(result.diagnostic.bytes[0] == 1);
    result.diagnostic.bytes[0] = 0;
    assert(process_continue(&host).outcome == REFUSED);
    assert(run((struct program_streams){}).outcome == REFUSED);
    assert(process_driver(&host, NVME_READ_BLOCK, 1).outcome == REFUSED);
    assert(process_test(&host, SIMPLE, 0).outcome == REFUSED);
    assert(process_snapshot(&host, &result) && result.outcome == SUSPENDED);
    assert(!result.resumable && result.diagnostic.bytes[0] == 1);
    assert(process_abort());
    released();
    safe = true;
}

static struct {
    uint8_t bytes[4];
    unsigned capacity, length;
} sink[2];

bool stage0_stream_append(stream_reservation id, uint8_t byte) {
    assert(id && id <= 2);
    if (sink[id - 1].length == sink[id - 1].capacity) return false;
    sink[id - 1].bytes[sink[id - 1].length++] = byte;
    return true;
}

bool stage0_stream_read(stream_reservation id, size_t offset, uint8_t *out) {
    assert(id && id <= 2);
    if (offset >= sink[id - 1].length) return false;
    *out = sink[id - 1].bytes[offset];
    return true;
}

static void interrupted_write(bool short_output) {
    // Stage 0 grants handles 11 and 12 for output and diagnostics.
    // Reverse the capacities to make each writer fail in isolation.
    const stream_reservation out = 1, log = 2;
    sink[0].capacity = short_output ? 1 : 4;
    sink[1].capacity = short_output ? 4 : 1;
    sink[0].length = sink[1].length = 0;
    queue((struct cpu_event){.reason = CPU_CALL, .call = {RAW_WRITE, 11, 0x4241, 2}});
    queue((struct cpu_event){.reason = CPU_CALL, .call = {RAW_WRITE, 12, 0x4443, 2}});
    queue((struct cpu_event){.reason = CPU_EXIT});
    pending = true;
    struct process_result result = run((struct program_streams){.output = out, .diagnostics = log});
    assert(result.outcome == SUSPENDED && result.resumable && next == 1 && !pending);
    assert(status == (short_output ? 2 : 0) && transferred == (short_output ? 1 : 2));
    assert(result.output_failed == short_output && !result.diagnostics_failed);
    uint8_t byte;
    assert(stage0_stream_read(out, 0, &byte) && byte == 'A' && !stage0_stream_read(log, 0, &byte));

    // CONT must recheck readiness. Refusal leaves the answered call parked.
    host.ready = false;
    assert(process_continue(&host).outcome == REFUSED);
    assert(process_snapshot(&host, &result) && !result.resumable && next == 1);
    host.ready = true;
    result = process_continue(&host);
    assert(result.outcome == EXITED && result.status == 0);
    assert(status == (short_output ? 0 : 2) && transferred == (short_output ? 2 : 1));
    assert(result.output_failed == short_output && result.diagnostics_failed == !short_output);
    assert(stage0_stream_read(log, 0, &byte) && byte == 'C');
    assert(stage0_stream_read(short_output ? log : out, 1, &byte) && byte == (short_output ? 'D' : 'B'));
    assert(!stage0_stream_read(out, 2, &byte) && !stage0_stream_read(log, 2, &byte));
    released();
}

static void driver_return(struct cpu_event event, enum outcome expected) {
    retired = false;
    queue(event);
    struct process_result result = process_driver(&host, NVME_READ_BLOCK, 1);
    assert(retired && !bound && result.outcome == expected && !result.resumable);
    assert(result.status == event.status);
    if (expected == EXITED && !event.status)
        assert(result.data && result.data->data[0] == 0x71);
    else
        assert(!result.data);
    released();
}

static bool large, held, refuse_map, missing_table;

struct working_counts working_status(void) {
    if (large) return (struct working_counts){.user = 4, .system = !missing_table};
    assert(frame_owned);
    return (struct working_counts){.user = 1, .in_image = 2};
}
static unsigned copied;

[[noreturn]] void stop(const char *reason) { puts(reason); abort(); }

unsigned cpu_user_tables(const struct user_layout *p) {
    assert(p->entry == 0x40001000 && p->text_end == p->text + 2);
    assert(p->record == 0x40002000 && p->stack == p->record + 2*PAGE && p->top == p->stack + 2*PAGE);
    return 1;
}
uint64_t working_reserve(struct working_pages pages) {
    assert(!large && !held && !frame_owned);
    assert(pages.code == 1 && pages.stack == 2 && pages.tables == 1);
    copied = 0;
    large = true;
    return 7;
}
uintptr_t working_next(uint64_t launch, unsigned *cursor) {
    assert(launch == 7 && large && *cursor < 5);
    return (10 + 2 * (*cursor)++) * PAGE;
}
bool working_hold(uint64_t launch, enum working_hold hold) {
    assert(launch == 7 && large && !held && hold == WORKING_CPU);
    held = true;
    return true;
}
bool working_retire(uint64_t launch, enum working_hold hold) {
    assert(launch == 7 && large && held && hold == WORKING_CPU && !mapped);
    held = false;
    return true;
}
bool working_release(uint64_t launch) {
    assert(launch == 7 && large && !held && !mapped);
    large = false;
    return true;
}
void cpu_write_frame(uintptr_t frame, const void *data, size_t n) {
    assert(large && !mapped);
    if (!copied++) {
        assert(frame == 10*PAGE && n == 2 && !memcmp(data, "AB", 2));
    } else {
        assert(frame == 16*PAGE && n == 48);
        uint64_t limits[2];
        memcpy(limits, (const uint8_t *)data + 16, sizeof limits);
        assert(limits[0] == 4*PAGE && limits[1] == 4*PAGE);
    }
}
void cpu_prepare_layout(const struct user_layout *p, uint32_t bytes) {
    assert(large && !live && bytes == 48 && p->record == 0x40002000);
    live = true;
}
bool user_map_resident(const struct machine *state, const struct user_layout *p, uint64_t launch) {
    assert(user_ready(state) && p->record == 0x40002000 && live && !mapped && held);
    assert(large && launch == 7 && copied == 2);
    if (refuse_map) return false;
    stack = frame_stack;
    mapped = true;
    return true;
}

static void multi_page(void) {
    const struct program_streams none = {};
    struct program_image image = {
        .base = 0x40000000, .image_bytes = 8192, .entry_rva = PAGE, .stack_bytes = 8192,
        .count = 1, .sections = {{0, 2, PAGE, 2, PROGRAM_RX}}
    };
    sink[0].bytes[0] = 'A';
    sink[0].bytes[1] = 'B';
    sink[0].length = 1;
    assert(process_run_image(&host, 1, &image, none).outcome == REFUSED);
    assert(!large && !live && !mapped && !held);
    sink[0].length = 2;
    // Admission must agree with the declared layout before loading a
    // byte or publishing grants. The final table is a system charge.
    missing_table = true;
    assert(process_run_image(&host, 1, &image, (struct program_streams){.output=2}).outcome == REFUSED);
    assert(!large && !live && !mapped && !held && !copied);
    missing_table = false;
    refuse_map = true;
    assert(process_run_image(&host, 1, &image, none).outcome == REFUSED);
    assert(!large && !live && !mapped && !held);
    refuse_map = false;
    memset(frame_stack, 0, PAGE);
    queue((struct cpu_event){.reason = CPU_PREEMPT});
    queue((struct cpu_event){.reason = CPU_EXIT, .status = 42});
    pending = true;
    assert(process_run_image(&host, 1, &image, none).outcome == SUSPENDED);
    assert(large && live && !mapped && !held);
    refuse_map = true;
    assert(process_continue(&host).outcome == REFUSED && large && live && !held);
    refuse_map = false;
    assert(process_continue(&host).status == 42 && !large && !live && !held);
    next = turns = 0;
}

int main(void) {
    multi_page();
    uploaded_frame_is_retained_until_terminal_unmap();
    depletion_refuses_before_staging_or_mapping();
    timer_probe();
    unsafe_stop();
    interrupted_write(true);
    interrupted_write(false);
    exits_and_faults();
    driver_return((struct cpu_event){.reason = CPU_EXIT}, EXITED);
    driver_return((struct cpu_event){.reason = CPU_EXIT, .status = wide_status}, EXITED);
    driver_return((struct cpu_event){.reason = CPU_FAULT}, FAULTED);
    pending = true;
    driver_return((struct cpu_event){.reason = CPU_PREEMPT}, FAULTED);
    puts("Process host tests passed");
}
