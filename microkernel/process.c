// microkernel/process.c  |  Give one unprivileged program a private lifetime.
//
// Keep one resident working set across CPU turns and suspension.
// The small profile still borrows only a stack. Process consumes CPU
// events without decoding a saved frame. See docs/frames.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include <md/microkernel/process.h>
#include <md/monitor/stage0_streams.h>
#include "frame_pool.h"
#include <md/hal/console.h>

static unsigned process_ticks;
static bool stopped;
static uint64_t resident;
static struct user_layout layout;
alignas(PAGE) static uint8_t stack[PAGE];
// The driver report is consumed immediately after a successful return.
// A new Process launch clears it before any new data can be published.
alignas(PAGE) static union {
    struct nvme_report value;
    uint8_t bytes[NVME_REPORT_PAGES * PAGE];
} report;
static_assert(sizeof report == NVME_REPORT_PAGES * PAGE);
static_assert(offsetof(struct nvme_report, entries) < PAGE);
// A5 places a 16-byte entry for each live grant after its 48-byte
// header. Keep the rest of this user-readable page free of kernel data.
struct stream_grant {
    uint32_t role, handle, rights, flags;
};
static_assert(sizeof(struct stream_grant) == 16);
struct launch {
    uint32_t magic;
    uint16_t version, header;
    uint32_t length, flags;
    uint64_t minimum, maximum;
    uint32_t grants, arguments;
    uint64_t reserved;
    struct stream_grant stream[3];
    uint8_t padding[PAGE - 48 - 3 * sizeof(struct stream_grant)];
};
static_assert(offsetof(struct launch, stream) == 48);
// The kernel fills this page before launch. HAL maps it read-only to
// ring 3. Reuse the same page across BREAK and `cont`, including its length.
alignas(PAGE) static struct launch record =
    {0x504c444d, 1, 48, 48, 0, 3 * PAGE, 3 * PAGE, 0, 0, 0, {}, {}};
// Both driver modes own the private report page. Identify adds three
// DMA pages. `read` adds two I/O queues and four private report pages
// for the GPT array. No report page is ever a DMA destination.
alignas(PAGE) static const struct launch admin_record =
    {0x504c444d, 1, 48, 48, 0, 7 * PAGE, 7 * PAGE, 0, 0, 0, {}, {}};
alignas(PAGE) static const struct launch read_record =
    {0x504c444d, 1, 48, 48, 0, (8 + NVME_REPORT_PAGES) * PAGE, (8 + NVME_REPORT_PAGES) * PAGE, 0, 0, 0, {}, {}};
static_assert(sizeof record == PAGE);

static void clear(void *p, size_t size) {
    volatile uint8_t *bytes = p;
    while (size--) *bytes++ = 0;
}

// Only these private bindings identify the reservations. The program
// selects a handle on every call and cannot redirect it by naming a role.
struct writer {
    stream_reservation id;
    bool failed;
};
static struct writer output, diagnostics;
static stream_reservation input;
static size_t cursor;
enum { STREAM_OK, STREAM_INVALID, STREAM_FULL, STREAM_END };
enum { INPUT_HANDLE = 10, OUTPUT_HANDLE = 11, DIAGNOSTIC_HANDLE = 12 };
enum { READABLE_VIEW = 0x00010100, WRITABLE_VIEW = 0x00080100 };

static bool bind_streams(struct program_streams streams, uint64_t users, unsigned tables) {
    // Stage 0 admits one fixed working set. Check the actual reservation
    // before granting anything. Count static user pages once and keep
    // the CPU's additional tables outside the MDLP job guarantee.
    struct working_counts charge = working_status();
    uint64_t admitted = (uint64_t)charge.user + charge.in_image;
    if (admitted != users || charge.system != tables) return false;
    record.minimum = record.maximum = admitted * PAGE;
    input = streams.input;
    cursor = 0;
    if (input)
        record.stream[record.grants++] = (struct stream_grant){1, INPUT_HANDLE, 1, READABLE_VIEW};
    output = (struct writer){.id = streams.output};
    diagnostics = (struct writer){.id = streams.diagnostics};
    if (streams.output)
        record.stream[record.grants++] = (struct stream_grant){2, OUTPUT_HANDLE, 2, WRITABLE_VIEW};
    if (streams.diagnostics)
        record.stream[record.grants++] = (struct stream_grant){3, DIAGNOSTIC_HANDLE, 2, WRITABLE_VIEW};
    record.length = record.header + record.grants * sizeof(struct stream_grant);
    return true;
}

// One counted call carries up to eight bytes. Compare full-width arguments
// before narrowing. Commit only the confirmed prefix, low byte first.
static unsigned write_stream(uint64_t operation, uint64_t handle, uint64_t bytes,
                             uint64_t count, uint64_t *done) {
    struct writer *writer;
    if (handle == OUTPUT_HANDLE) writer = &output;
    else if (handle == DIAGNOSTIC_HANDLE) writer = &diagnostics;
    else {
        // Preserve the original single-byte call's bad-handle rule.
        // An absent counted role has no destination to mark incomplete.
        if (operation == WRITE_BYTE && output.id) output.failed = true;
        return STREAM_INVALID;
    }
    if (!writer->id) return STREAM_INVALID;
    if (count > 8 || (operation == WRITE_BYTE && bytes > 255)) {
        writer->failed = true;
        return STREAM_INVALID;
    }
    while (*done < count) {
        if (!stage0_stream_append(writer->id, (uint8_t)bytes)) {
            writer->failed = true;
            return STREAM_FULL;
        }
        ++*done;
        bytes >>= 8;
    }
    return STREAM_OK;
}

static unsigned read_stream(uint64_t handle, uint64_t count, uint64_t *bytes, uint64_t *done) {
    *bytes = 0;
    if (!input || handle != INPUT_HANDLE || count > 8) return STREAM_INVALID;
    // The Monitor pins this immutable reservation for our entire lifetime.
    // A short final read returns progress. Only the next positive request
    // sees EOF. A zero request never tests or advances the cursor.
    while (*done < count) {
        uint8_t byte;
        if (!stage0_stream_read(input, cursor, &byte)) return *done ? STREAM_OK : STREAM_END;
        *bytes |= (uint64_t)byte << (8 * *done);
        ++cursor;
        ++*done;
    }
    return STREAM_OK;
}

static void stream_call(const struct cpu_call *call) {
    uint64_t done = 0, bytes = 0;
    unsigned status = STREAM_INVALID;
    if (call->operation == RAW_READ) {
        status = read_stream(call->handle, call->count, &bytes, &done);
    } else if (call->operation == WRITE_BYTE || call->operation == RAW_WRITE) {
        uint64_t count = call->operation == WRITE_BYTE ? 1 : call->count;
        status = write_stream(call->operation, call->handle, call->bytes, count, &done);
    }
    // Commit the answer before checking BREAK. Resuming the caller must
    // never replay the transfer, even when the destination was short.
    cpu_answer(status, done, bytes);
}

static void prepare(unsigned entry, uint32_t length, size_t code_bytes) {
    clear(&report, sizeof report);
    process_ticks = 0;
    cpu_prepare(entry, length, code_bytes);
}

static bool can_resume(const struct machine *state) {
    return stopped && user_ready(state) && cpu_safe();
}

static struct process_result observation(const struct machine *state, enum outcome outcome) {
    // Only a parked process can be continued. Diagnostics are an output
    // copy and have no role in either eligibility or restoration.
    struct process_result result = {
        .outcome = outcome,
        .ticks = process_ticks,
        .output_failed = output.failed, .diagnostics_failed = diagnostics.failed,
        .resumable = can_resume(state)
    };
    cpu_snapshot(&result.diagnostic);
    return result;
}

bool process_snapshot(const struct machine *state, struct process_result *out) {
    if (!stopped) return false;
    *out = observation(state, SUSPENDED);
    return true;
}

static void reclaim(void) {
    // The caller already has its diagnostic copy. Erase the retained
    // context and all grants before this slot can be reused.
    stopped = false;
    input = 0;
    cursor = 0;
    output = diagnostics = (struct writer){};
    // Even a bare `run` can read all 4096 mapped bytes, including padding.
    clear(record.stream, sizeof record.stream);
    record.minimum = record.maximum = 3 * PAGE;
    record.grants = 0;
    record.length = record.header;
    clear(user_code, PAGE);
    uintptr_t released = stack_frame();
    if (!released) clear(stack, PAGE);
    cpu_clear();
    if (released) stack_release(released);
    if (resident) {
        if (!working_release(resident)) stop("resident release");
        resident = 0;
    }
    process_ticks = 0;
}

bool process_abort(void) {
    if (!stopped) return false;
    reclaim();
    clear(&report, sizeof report);
    return true;
}

// Both the normal and driver paths retire their hardware bindings first.
// A forced stop (for example a driver that overran its time budget) can
// never borrow a previous exit status or fault address.
static struct process_result complete(const struct machine *state, const struct cpu_event *event) {
    bool exited = event->reason == CPU_EXIT;
    struct process_result result = observation(state, exited ? EXITED : FAULTED);
    if (exited) result.status = event->status;
    if (event->reason == CPU_FAULT && event->has_fault_address) {
        result.has_fault_address = true;
        result.fault_address = event->fault_address;
    }
    reclaim();
    return result;
}

// Only uploaded `run` owns a buffer pin and can be suspended for `cont`.
// Built-in tests are bounded and return a terminal result to the prompt.
enum run_kind { UPLOADED, BUILTIN, TIMER_TEST };
static void retire_mapping(void) {
    // Drop the hold only after CR3 and the detached leaves have retired.
    if (resident && !working_retire(resident, WORKING_CPU)) stop("resident mapping");
}

static struct process_result execute(const struct machine *state, enum run_kind kind) {
    if (resident) {
        if (!working_hold(resident, WORKING_CPU)) stop("resident hold");
        if (!user_map_resident(state, &layout, resident)) {
            retire_mapping();
            // A refused resume still owns its backing and saved context.
            if (!stopped) reclaim();
            return (struct process_result){.outcome = REFUSED};
        }
    } else {
        uintptr_t address = kind == UPLOADED ? stack_frame() : (uintptr_t)stack;
        user_map(state, &record, address);
    }
    stopped = false;
    uint64_t last = 0;
    struct cpu_event event;
    for (;;) {
        event = cpu_step();
        if (kind == UPLOADED && event.reason == CPU_CALL) {
            stream_call(&event.call);
            // Each entry restarts the one-shot timer. A tight loop of
            // calls must still give BREAK a chance to stop the process.
        } else if (event.reason != CPU_PREEMPT) break;
        if (kind == BUILTIN) {
            if (!cpu_safe()) break;
        } else if (kind == TIMER_TEST) {
            if (!cpu_safe() || !cpu_timer_progress(stack, &last) || ++process_ticks > 4) break;
            if (process_ticks == 4) cpu_finish_timer(stack);
        } else {
            // Consume BREAK even if the saved state is unsafe. Otherwise
            // the monitor would immediately print a second prompt.
            if (!process_break() && cpu_safe()) continue;
            user_unmap();
            retire_mapping();
            stopped = true;
            return observation(state, SUSPENDED);
        }
    }
    user_unmap();
    retire_mapping();
    return complete(state, &event);
}

static bool distinct(struct program_streams streams) {
    return (!streams.input || (streams.input != streams.output && streams.input != streams.diagnostics))
        && (!streams.diagnostics || streams.output != streams.diagnostics);
}

struct process_result process_run(const struct machine *state, const uint8_t *code,
                                  size_t length, unsigned entry, struct program_streams streams) {
    if (stopped || !user_ready(state) || !code || !length || length > PAGE || entry >= length
        || !distinct(streams))
        return (struct process_result){.outcome = REFUSED};
    if (!stack_acquire()) return (struct process_result){.outcome = REFUSED};
    if (!bind_streams(streams, 3, 0)) {
        reclaim();
        return (struct process_result){.outcome = REFUSED};
    }
    // Only a validated image reaches this point. The Monitor's staging
    // page remains its own, while Process owns the executable copy.
    clear(user_code, PAGE);
    volatile uint8_t *page = user_code;
    for (size_t i = 0; i < length; ++i) page[i] = code[i];
    prepare(entry, record.length, length);
    return execute(state, UPLOADED);
}

// Collapse the validated sections into contiguous permission ranges.
// Recheck page ownership and ordering at this boundary. File offsets
// remain here. The CPU only receives the resulting virtual bounds.
static bool describe(const struct program_image *image, struct working_pages *pages) {
    if (!image || !image->count || image->count > PROGRAM_SECTIONS
        || image->stack_bytes > RAM_BYTES || !image->stack_bytes || image->stack_bytes % PAGE
        || image->base > UINTPTR_MAX - UINT32_MAX - 2 * PAGE - RAM_BYTES) return false;
    const struct program_section *code = image->sections;
    layout.text = image->base + code->rva;
    layout.entry = image->base + image->entry_rva;
    layout.record = image->base + image->image_bytes;
    layout.stack = layout.record + 2 * PAGE;
    layout.top = layout.stack + image->stack_bytes;
    layout.writable = layout.record;
    uintptr_t address = layout.text;
    for (unsigned i = 0; i < image->count; ++i) {
        const struct program_section *s = &image->sections[i];
        if (!s->extent || s->initialized > s->extent || s->file_offset > UINT32_MAX - s->initialized
            || address != image->base + s->rva || address > layout.record
            || s->extent > layout.record - address) return false;
        unsigned count = 1 + (s->extent - 1) / PAGE;
        if (!i) {
            if (s->access != PROGRAM_RX || s->initialized != s->extent) return false;
            layout.text_end = address + s->initialized;
            pages->code = count;
        } else if (s->access == PROGRAM_R && !pages->writable) {
            pages->constants += count;
        } else if (s->access == PROGRAM_RW) {
            if (!pages->writable) layout.writable = address;
            pages->writable += count;
        } else return false;
        address += (uintptr_t)count * PAGE;
    }
    pages->stack = image->stack_bytes / PAGE;
    pages->tables = cpu_user_tables(&layout);
    return address == layout.record && pages->tables;
}

static bool populate(uint64_t source, const struct program_image *image, unsigned stack_pages) {
    // The small program's private page is idle. Reuse it for one chunk
    // at a time. Each CPU write closes the temporary supervisor alias.
    unsigned walk = 0;
    for (unsigned i = 0; i < image->count; ++i) {
        const struct program_section *s = &image->sections[i];
        for (size_t offset = 0; offset < s->extent; offset += PAGE) {
            uintptr_t frame = working_next(resident, &walk);
            if (!frame) return false;
            if (offset >= s->initialized) continue;
            size_t n = s->initialized - offset;
            if (n > PAGE) n = PAGE;
            for (size_t j = 0; j < n; ++j)
                if (!stage0_stream_read(source, s->file_offset + offset + j, &user_code[j])) return false;
            cpu_write_frame(frame, user_code, n);
        }
    }
    clear(user_code, PAGE);
    for (unsigned i = 0; i < stack_pages; ++i)
        if (!working_next(resident, &walk)) return false;
    uintptr_t frame = working_next(resident, &walk);
    if (!frame) return false;
    cpu_write_frame(frame, &record, record.length);
    return true;
}

struct process_result process_run_image(const struct machine *state, uint64_t source,
                                        const struct program_image *image, struct program_streams streams) {
    struct working_pages pages = {};
    if (stopped || !source || !user_ready(state) || !distinct(streams)
        || source == streams.input || source == streams.output || source == streams.diagnostics
        || !describe(image, &pages)) return (struct process_result){.outcome = REFUSED};
    resident = working_reserve(pages);
    if (!resident) return (struct process_result){.outcome = REFUSED};
    // The record follows the sections. The lower guard has no backing.
    uint64_t users = (layout.record - layout.text) / PAGE + 1 + pages.stack;
    if (!bind_streams(streams, users, pages.tables) || !populate(source, image, pages.stack)) {
        reclaim();
        return (struct process_result){.outcome = REFUSED};
    }
    clear(&report, sizeof report);
    process_ticks = 0;
    cpu_prepare_layout(&layout, record.length);
    return execute(state, UPLOADED);
}

struct process_result process_continue(const struct machine *state) {
    if (!can_resume(state))
        return (struct process_result){.outcome = REFUSED};
    return execute(state, UPLOADED);
}

struct process_result process_test(const struct machine *state, enum fixture test, uintptr_t scratch) {
    if (stopped || !user_ready(state)) return (struct process_result){.outcome = REFUSED};
    prepare(0, record.length, PAGE);
    cpu_fixture(test, scratch);
    return execute(state, test == SPINNER ? TIMER_TEST : BUILTIN);
}

// Only the selected built-in driver can receive this device window.
// The common code never includes its target-specific executable bytes.
struct process_result process_driver(const struct machine *state, enum nvme_operation mode, uint64_t lba) {
    if (stopped || !user_ready(state)) return (struct process_result){.outcome = REFUSED};
    bool io = mode == NVME_READ_BLOCK;
    const struct launch *launch = io ? &read_record : &admin_record;
    prepare(cpu_stage_driver(), launch->length, PAGE);
    report.value.mode = mode;
    report.value.nsid = driver_namespace(state);
    report.value.lba = lba;
    driver_bind(state, (uintptr_t)&report, io);
    user_map(state, launch, (uintptr_t)stack);
    struct cpu_event event;
    for (;;) {
        event = cpu_step();
        if (event.reason != CPU_PREEMPT) break;
        // A driver may have DMA in flight. On BREAK or a stalled driver,
        // reclaim the binding instead of offering an unsafe continuation.
        if (process_break() || !cpu_safe() || ++process_ticks == 128) break;
    }
    user_unmap();
    driver_unbind(state);
    struct process_result result = complete(state, &event);
    // HAL retirement above must complete before a caller receives data.
    if (result.outcome == EXITED && !result.status && mode != NVME_FAULT_PROBE)
        result.data = &report.value;
    return result;
}
