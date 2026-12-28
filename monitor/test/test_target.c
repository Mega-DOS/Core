// monitor/test/test_target.c  |  Drive the real command loop on a synthetic board.
//
// Simulated Process uses real Stage 0 buffer reservations, including a
// refusal after reporting a safe snapshot. See monitor/docs/program.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <md/hal/console.h>
#include "buffers.h"
#include <md/monitor/monitor.h>
#include <md/microkernel/frames.h>
#include <md/monitor/target.h>

struct machine { const char *model; };
struct sample { uint8_t bank, accumulator; };

const struct program_target program_target = {
    .model = 1, .convention = 1, .enabled = true, .machine = 0x8664, .subsystem = 0x444d,
    .window_bytes = 0x40000000,
    .base = 0x40000000, .text_rva = 4096, .entry_alignment = 1
};

const struct surface *board_screen(const struct machine *state) {
    static const struct surface blank;
    (void)state;
    return &blank;
}
uint64_t board_free_pages(const struct machine *state) { (void)state; return 17; }
struct frame_counts frame_status(void) { return (struct frame_counts){}; }
unsigned frame_pressure(enum pressure_action action) { (void)action; abort(); }
void board_status(const struct machine *state) { text(state->model); text("\r\n"); }
void cpu_banner(void) { text("TinyCPU"); }

static struct process_result parked;
enum scenario {
    SHORT_DIAGNOSTICS, SHORT_OUTPUT, UNSAFE, RETRY, ABORT_AFTER_REFUSAL,
    REFUSED_LAUNCH, NONZERO, FAULT, NO_STREAMS
};

// One entry per launch that should reach Process in the console script.
// Refusals in the monitor (busy buffers or conflicting roles) consume none.
static const enum scenario script_runs[] = {
    SHORT_DIAGNOSTICS, SHORT_OUTPUT, UNSAFE, RETRY, ABORT_AFTER_REFUSAL,
    REFUSED_LAUNCH, NONZERO, FAULT, NO_STREAMS
};
enum { RUN_COUNT = sizeof script_runs / sizeof script_runs[0] };
static enum scenario current;
static unsigned launches, inspections, continuations, retired;
static struct program_streams grants;
static size_t input_cursor;

static void copy_input(void) {
    uint8_t byte;
    assert(stage0_stream_read(grants.input, input_cursor, &byte));
    assert(stage0_stream_append(grants.output, byte));
    ++input_cursor;
}

static void retire(void) {
    parked = (struct process_result){};
    grants = (struct program_streams){};
    ++retired;
}

void cpu_registers(const struct cpu_diagnostics *copy) {
    if (!copy) { text("Live bank\r\n"); return; }
    assert(copy != &parked.diagnostic);
    struct sample regs;
    memcpy(&regs, copy->bytes, sizeof regs);
    text("Bank "); number(regs.bank, 10);
    text(" accumulator "); number(regs.accumulator, 10); text("\r\n");
    ++inspections;
}

void cpu_result(const struct process_result *event) {
    if (current == FAULT) {
        assert(event->outcome == FAULTED);
        text("TinyCPU fault\r\n");
    } else if (current == NONZERO) {
        assert(event->outcome == EXITED && event->status == 42);
        text("TinyCPU exit 42\r\n");
    } else {
        assert(event->outcome == EXITED && !event->status);
        text("TinyCPU done\r\n");
    }
}

bool process_snapshot(const struct machine *state, struct process_result *out) {
    (void)state;
    if (parked.outcome != SUSPENDED) return false;
    *out = parked;
    return true;
}

struct process_result process_run_image(const struct machine *state, uint64_t source,
                                        const struct program_image *image, struct program_streams streams) {
    (void)state;
    assert(image->count == 4 && image->entry_rva == 8192 && image->stack_bytes == 262144);
    assert(source == buffer_find("BIG") && buffer_drop(source));
    assert(streams.input == buffer_find("IMG") && buffer_drop(streams.input));
    assert(streams.output == buffer_find("A") && buffer_drop(streams.output));
    assert(streams.diagnostics == buffer_find("B") && buffer_drop(streams.diagnostics));
    // On a late map failure drop BIG and reuse its input as the next
    // executable. Neither pin nor either writer may remain busy.
    return (struct process_result){.outcome = REFUSED};
}

struct process_result process_run(const struct machine *state, const uint8_t *code,
                                  size_t length, unsigned entry, struct program_streams streams) {
    (void)state;
    assert(code && entry < length && parked.outcome != SUSPENDED);
    assert(!grants.input && !grants.output && !grants.diagnostics);
    assert(launches < RUN_COUNT);
    current = script_runs[launches++];
    if (current == REFUSED_LAUNCH || current == NONZERO) {
        assert(streams.input && streams.output && streams.diagnostics);
        if (current == REFUSED_LAUNCH) return (struct process_result){.outcome = REFUSED};
        assert(stage0_stream_append(streams.output, 'N'));
        assert(stage0_stream_append(streams.diagnostics, 'L'));
        retire();
        return (struct process_result){.outcome = EXITED, .status = 42};
    }
    if (current == FAULT) {
        assert(!streams.input && !streams.output && streams.diagnostics);
        assert(stage0_stream_append(streams.diagnostics, 'F'));
        retire();
        return (struct process_result){.outcome = FAULTED};
    }
    if (current == NO_STREAMS) {
        assert(!streams.input && !streams.output && !streams.diagnostics);
        retire();
        return (struct process_result){.outcome = EXITED};
    }
    grants = streams;
    input_cursor = 0;
    if (current == SHORT_DIAGNOSTICS || current == SHORT_OUTPUT || current == UNSAFE) {
        assert(!grants.input);
        assert(stage0_stream_append(grants.output, 'O'));
        assert(stage0_stream_append(grants.diagnostics, 'D'));
    } else {
        assert(grants.input && grants.output && grants.diagnostics);
        copy_input();
        // The abort case also holds an acquired writer with zero bytes.
        if (current == RETRY) assert(stage0_stream_append(grants.diagnostics, 'L'));
    }
    continuations = inspections = 0;
    // Identical register bytes accompany opposite resume decisions.
    parked = (struct process_result){.outcome = SUSPENDED, .resumable = current != UNSAFE};
    const struct sample regs = {7, 91};
    memcpy(parked.diagnostic.bytes, &regs, sizeof regs);
    return parked;
}

struct process_result process_continue(const struct machine *state) {
    (void)state;
    assert(parked.outcome == SUSPENDED && parked.resumable);
    if (current == RETRY || current == ABORT_AFTER_REFUSAL) {
        // Observe a safe snapshot, then inject Process's late refusal.
        // No instruction, cursor advance or grant retirement occurred.
        assert(grants.input && input_cursor == 1);
        if (++continuations == 1) return (struct process_result){.outcome = REFUSED};
        assert(current == RETRY && continuations == 2);
        copy_input();
        assert(stage0_stream_append(grants.diagnostics, 'G'));
        retire();
        return (struct process_result){.outcome = EXITED};
    }
    assert(inspections == 2);
    stream_reservation full = current == SHORT_OUTPUT ? grants.output : grants.diagnostics;
    assert(!stage0_stream_append(full, '+'));
    retire();
    // Both exits carry the same opaque bytes. The portable loss flags
    // distinguish which destination the operator can save.
    struct process_result result = {
        .outcome = EXITED, .output_failed = current == SHORT_OUTPUT,
        .diagnostics_failed = current == SHORT_DIAGNOSTICS
    };
    memset(result.diagnostic.bytes, 0xff, sizeof result.diagnostic.bytes);
    return result;
}

bool process_abort(void) {
    if (parked.outcome != SUSPENDED) return false;
    if (current == ABORT_AFTER_REFUSAL) assert(grants.input && input_cursor == 1 && continuations == 1);
    else assert(current == UNSAFE && !parked.resumable && inspections == 2);
    retire();
    return true;
}

static char transcript[4096];
void serial_write(uint8_t byte) {
    static size_t used;
    assert(used + 1 < sizeof transcript);
    transcript[used++] = byte;
}

static void artifact(const char *name, bool incomplete, const char *expected) {
    size_t length;
    buffer_id id = buffer_find(name);
    assert(buffer_export(id, !incomplete, &length));
    assert(!buffer_export(id, incomplete, &length) && length == strlen(expected));
    for (size_t offset = 0; offset < length; ++offset) {
        uint8_t byte;
        assert(buffer_read(id, offset, &byte) && byte == expected[offset]);
    }
}

struct input console_read(void) {
    static const char *script =
        "help\rHELP\rHeLp\rtest FAIL\rtest fail\r"
        "create MiX 1K\rput MiX aBfF\rDrOp MiX\rpeek MiX 1\rpeek MIX 1\rdrop MiX\r"
        "load IMG FRAMES\rGO 0\rstatus\rregs\r"
        "run BIG IMG A B\rdrop BIG\rrun IMG - A B\rregs\rregs\rcont\r"
        "run IMG - C D\rregs\rregs\rcont\r"
        "run IMG - E F\rregs\rcont\rregs\rabort\rregs\r"
        "create In 2\rput In 5859\r"
        "run IMG In G H\rregs\rcont\rregs\rpeek G 0\rpeek G 1\rpeek H 0\r"
        "run IMG\rdrop IMG\rdrop In\rdrop G\rdrop H\rput G FF\rput H FF\r"
        "save G\rdump H\rcont\rcont\r"
        "run IMG In I J\rregs\rcont\rregs\rpeek I 0\rpeek J 0\r"
        "drop J\rput J FF\rabort\rabort\rregs\r"
        "run IMG In K K\rrun IMG In K A\r"
        "run IMG In K L\rsave K\rdump L\r"
        "run IMG In K L\rrun IMG - - M\rrun IMG\r";
    if (*script) return (struct input){COM1, *script++};

    const char *sample = "Bank 7 accumulator 91";
    const char *unknown = "Unknown command or arguments. Try help\r\n*";
    const char *expected[] = {
        "TinyCPU", "68 KiB", "help  test fail", "load / save / dump name [frames]",
        unknown, unknown, unknown, "FAIL  expected test failure",
        "OK\r\n*OK\r\n*", unknown, "MiX +1  FF", "No such buffer", "OK\r\n*",
        unknown, unknown, "TinyBoard", "Live bank",
        "Launch refused", "OK",
        "BREAK  suspended", sample, sample, "Diagnostics incomplete", "TinyCPU done",
        "BREAK  suspended", sample, sample, "Output incomplete", "TinyCPU done",
        "Unsafe context  suspended", sample, "CONT refused Unsafe context", sample,
        "Aborted", "Live bank",
        "BREAK  suspended", sample, "CONT refused\r\n", sample, "G +0  58",
        "Outside buffer length", "H +0  4C", "RUN refused Process suspended",
        "*Buffer in use\r\n*Buffer in use\r\n*Buffer in use\r\n*Buffer in use",
        "*Buffer is not empty\r\n*Buffer is not empty",
        // Match whole replies from the last busy check through retirement.
        // Finishing a writer twice would emit an extra incomplete result.
        "*Buffer in use\r\n*Buffer in use\r\n*Running\r\nTinyCPU done\r\n*No suspended process\r\n*",
        "BREAK  suspended", sample, "CONT refused\r\n", sample, "I +0  58",
        "Outside buffer length", "Buffer in use",
        "*Buffer is not empty\r\n*Output incomplete\r\nDiagnostics incomplete\r\nAborted\r\n"
        "*No suspended process\r\n*Live bank\r\n*",
        "RUN refused Output and diagnostics must differ", "RUN refused Buffer is not empty",
        "Running\r\nLaunch refused", "*Buffer is empty\r\n*Buffer is empty",
        "Running\r\nOutput incomplete\r\nTinyCPU exit 42",
        "Running\r\nDiagnostics incomplete\r\nTinyCPU fault", "Running\r\nTinyCPU done",
        NULL
    };
    const char *cursor = transcript;
    for (unsigned i = 0; expected[i]; ++i) {
        cursor = strstr(cursor, expected[i]);
        if (!cursor) fprintf(stderr, "Missing %s in:\n%s", expected[i], transcript);
        assert(cursor);
        cursor += strlen(expected[i]);
    }
    assert(launches == RUN_COUNT && retired == RUN_COUNT - 1 && parked.outcome != SUSPENDED);
    artifact("A", false, "O"); artifact("B", true, "D");
    artifact("C", true, "O");  artifact("D", false, "D");
    artifact("E", true, "O");  artifact("F", true, "D");
    artifact("G", false, "XY"); artifact("H", false, "LG");
    artifact("I", true, "X");   artifact("J", true, "");
    artifact("K", true, "N");   artifact("L", false, "L"); artifact("M", true, "F");
    artifact("In", false, "XY");
    assert(!buffer_drop(buffer_find("IMG")) && !buffer_drop(buffer_find("In")));
    puts("Monitor command loop preserved reservations on refused continuation and retired each run");
    exit(0);
}

// No device transfer or handoff should occur during this script.
const struct nvme_identity *board_disk_controller(const struct machine *state) { (void)state; abort(); }
uint16_t board_disk_requester(const struct machine *state) { (void)state; abort(); }
void cpu_print_driver_result(const struct process_result *event) { (void)event; abort(); }
struct process_result process_driver(const struct machine *s, enum nvme_operation mode, uint64_t lba) {
    (void)s; (void)mode; (void)lba; abort();
}
struct process_result process_test(const struct machine *s, enum fixture test, uintptr_t scratch) {
    (void)s; (void)test; (void)scratch; abort();
}
[[noreturn]] void stop(const char *reason) {
    fprintf(stderr, "Unexpected monitor stop: %s\n", reason);
    exit(1);
}
[[noreturn]] void dma_takeover(const struct handoff *boot) {
    (void)boot; abort();
}
[[noreturn]] void raw_handoff(const struct machine *s, uintptr_t page, uintptr_t entry) {
    (void)s; (void)page; (void)entry; abort();
}
int serial_read(void) { abort(); }
bool serial_write_data(uint8_t byte) { (void)byte; abort(); }
int serial_after_reset(void) { abort(); }

static void load(const char *path, const char *name) {
    FILE *file = fopen(path, "rb");
    assert(file && !buffer_create(name, "8K"));
    buffer_id id = buffer_find(name);
    assert(!buffer_begin(id, 1));
    for (int c; (c = fgetc(file)) != EOF;) assert(buffer_append(id, c));
    assert(!ferror(file) && !fclose(file) && buffer_finish(id, true));
}

int main(int argc, char **argv) {
    assert(argc == 3);
    load(argv[1], "IMG");
    load(argv[2], "BIG");
    for (char name[] = "A"; name[0] <= 'M'; ++name[0]) assert(!buffer_create(name, name[0] < 'G' ? "1" : "2"));
    static const struct handoff boot = {.stride = 1};
    static const struct machine board = {"TinyBoard"};
    monitor(&boot, &board);
}
