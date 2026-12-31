// monitor/monitor.c  |  Turn serial and keyboard input into monitor commands.
//
// The monitor runs with kernel privileges. Keep raw input separate from
// dispatch and limit byte edits to scratch RAM. The selected port
// describes snapshots. See docs/README.md and ../hal/docs/user.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include <md/monitor/monitor.h>
#include <md/hal/map.h>
#include <md/microkernel/process.h>
#include <md/microkernel/frames.h>
#include <md/monitor/target.h>
#include "buffers.h"
#include "hex.h"
#include "buffer_commands.h"
#include "format.h"
#include "run.h"
#include "storage_checks.h"
#include "transfer.h"
#include "stream.h"
#include <md/executive/display.h>

// Static storage starts zeroed. A null data pointer selects COM1.
// Physical `peek` and `poke` stay inside scratch. Named reads use buffer IDs.
static struct stream console;
static struct terminal display;
alignas(PAGE) static uint8_t scratch[PAGE];

// Fan out only human-readable output. Raw artifact frames bypass both
// this function and the terminal cursor.
void monitor_character(uint8_t byte) {
    terminal_put(&display, byte, false);
    put_byte(&console, byte);
}

void text(const char *s) {
    while (*s) monitor_character(*s++);
}

// Keep the two editors separate all the way down to CR/LF handling.
// Otherwise a Return or a Backspace from one console could submit or
// change a privileged command that somebody started on the other.
struct line {
    char data[80];
    unsigned used;
    bool invalid, cr;
};
static struct line lines[2];

static void preview(void) {
    terminal_present(&display, lines[KEYBOARD].data, lines[KEYBOARD].used);
}

void monitor_show_running(void) {
    text("Running\r\n");
    terminal_present(&display, "", 0);
}

static void discard_drafts(void) {
    // BREAK is global, even when a local command initiated the run.
    for (unsigned i = 0; i < 2; ++i) {
        lines[i].used = 0;
        lines[i].invalid = lines[i].cr = false;
    }
}

static void prompt(void) {
    terminal_put(&display, '*', true);
    // Publish the screen before COM1 signals readiness. A host that sees
    // the star can capture the completed reply without a timing guess.
    preview();
    put_byte(&console, '*');
}

static void report(const struct handoff *boot, const struct machine *state) {
    board_status(state);
    text("UEFI BootCurrent ");
    if (boot->have_current) number(boot->boot_current, 16);
    else text("absent");
    text("  image "); number(boot->image, 16);
    text("  map entries "); number(map_count(boot), 10);
    text("\r\nPhysical scratch "); number((uintptr_t)scratch, 16);
    text("-"); number((uintptr_t)scratch + sizeof scratch - 1, 16);
    text("\r\n");
    buffer_pool_status();
    struct frame_counts counts = frame_status();
    text("Frames before "); number(counts.before, 10);
    text("  released "); number(counts.released, 10);
    text("  free "); number(counts.free, 10);
    text("  owned "); number(counts.owned, 10);
    text("  peak "); number(counts.peak, 10);
    text("  stack "); number(counts.stack, 16);
    text("\r\nLast reservation peak "); number(counts.reservation_peak, 10);
    text("\r\n");
}

static void pressure(enum pressure_action action) {
    unsigned count = frame_pressure(action);
    text(action == RETURN_HELD ? "Returned " : "Held ");
    number(count, 10);
    text(" frames\r\n");
}

static void registers(const struct machine *state) {
    struct process_result saved;
    cpu_registers(process_snapshot(state, &saved) ? &saved.diagnostic : NULL);
}

// Calling firmware again here would cross a boundary we left permanently
// in hal/firmware/uefi/loader.c. Decode the saved copy using the kernel-checked stride.
static void memory_map(const struct handoff *boot) {
    text("GPT disk GUID (raw) "); print_bytes(boot->disk_guid, sizeof boot->disk_guid);
    text("Device path "); print_bytes(boot->device, boot->device_bytes);
    text("File path "); print_bytes(boot->file, boot->file_bytes);
    text("UEFI type  physical base  pages  attributes (hex)\r\n");
    for (size_t i = 0, count = map_count(boot); i < count; ++i) {
        struct region d;
        map_entry(boot, i, &d);
        number(d.type, 16); text("  "); number(d.base, 16);
        text("  "); number(d.pages, 16); text("  "); number(d.attributes, 16);
        text("\r\n");
    }
}

static bool equal(const char *s, const char *command) {
    while (*s && *s == *command) { ++s; ++command; }
    return *s == *command;
}

static void buffer_result(const char *error) {
    text(error ? error : "OK");
    text("\r\n");
}

static void test_failure(void) {
    // Real short write, private to the test. Keep the guard byte intact.
    uint8_t storage[2] = {0, 0xaa};
    struct stream out = {.data = storage, .capacity = 1};
    if (put_byte(&out, 'A') && !put_byte(&out, 'B') && out.failed &&
        out.length == 1 && storage[0] == 'A' && storage[1] == 0xaa)
        text("FAIL  expected test failure\r\n");
    else
        text("FAIL  unexpected stream behavior\r\n");
}

static void transfer(struct line *editor, const char *op, const char *name, bool frames) {
    bool load = equal(op, "load"), diagnostic = equal(op, "dump");
    if (editor != &lines[COM1]) {
        text(load ? "LOAD" : diagnostic ? "DUMP" : "SAVE");
        text(" requires binary COM1\r\n");
        return;
    }
    buffer_id id = buffer_find(name);
    size_t length = 0;
    // Check state before sending a READY line or reserving the editors.
    // Every export uses the exact produced length, never the page charge.
    const char *error = load ? buffer_begin(id, 0) : buffer_export(id, diagnostic, &length);
    if (error) {
        buffer_result(error);
        return;
    }

    // Cancel the local draft so lost keystrokes cannot splice a command.
    lines[KEYBOARD].used = 0;
    lines[KEYBOARD].cr = lines[KEYBOARD].invalid = false;
    preview();
    bool ok = load ? receive_upload(id, editor->cr, frames)
                   : send_export(id, length, diagnostic, editor->cr, frames);
    editor->cr = false;

    // These summaries belong only on screen. `dump` never turns a failed
    // result into a complete artifact, even when the host acknowledged it.
    const char *result;
    if (load) result = ok ? "COMPLETE\r\n" : "INCOMPLETE\r\n";
    else if (!ok) result = "EXPORT FAILED\r\n";
    else result = diagnostic ? "DUMPED INCOMPLETE\r\n" : "SAVED\r\n";
    while (*result) terminal_put(&display, *result++, false);
}

static void result(struct process_result event) {
    if (event.outcome == REFUSED) {
        text("Launch refused\r\n");
        return;
    }
    cpu_result(&event);
}

static void command(struct line *editor, const struct handoff *boot, const struct machine *state) {
    char *line = editor->data;
    // Only objects accepts a destination plus four sources. Keep run
    // limited to one program and its three existing stream roles.
    // Reject extra input before dispatch so a malformed write has no effect.
    char *word[2 + OBJECT_INPUTS];
    unsigned count = 0, limit = 3;
    while (*line) {
        if (*line == ' ') { ++line; continue; }
        // `put` consumes the whole remaining value. Preserve spaces so
        // the byte parser can distinguish "48 31" from "4 831".
        if (count == 2 && equal(word[0], "put")) {
            buffer_result(put_hex(buffer_find(word[1]), line));
            return;
        }
        // Even surplus arguments commit a recognized `go`. Never route
        // this command through a recoverable syntax error or `run`.
        if (count == 2 && equal(word[0], "go")) stop("GO entry");
        if (count == 3) {
            if (equal(word[0], "run")) limit = 5;
            else if (equal(word[0], "objects")) limit = 2 + OBJECT_INPUTS;
        }
        if (count == limit) {
            text("Too many arguments\r\n");
            return;
        }
        word[count++] = line;
        while (*line && *line != ' ') ++line;
        if (*line) *line++ = 0;
    }
    if (!count) return;
    const char *op = word[0];
    if (equal(op, "go")) {
        if (count == 2 && equal(word[1], "takeover")) {
            abort_run(false);
            dma_takeover(boot);
        }
        uintptr_t entry;
        if (count != 2 || !parse_hex(word[1], &entry)) stop("GO entry");
        // A suspended process has already lost its CPU and device views.
        // Discard the parked frame without scheduling it again.
        abort_run(false);
        raw_handoff(state, (uintptr_t)scratch, entry);
    }
    if (count == 1 && equal(op, "help")) {
        text("help  test fail  test user  test fault  test timer  status  regs  map\r\n"
             "peek address  poke address byte  (hex, physical scratch in status)\r\n"
             "exam address  exam name offset  (hex, up to 64 bytes)  place name [address]\r\n"
             "go address (hex scratch) | go takeover (DMA)  privileged, no return or BREAK\r\n"
             "create name size  buffers  drop name  (decimal bytes, K or M)\r\n"
             "put name 48 31 C0  (or 4831C0, - for zero bytes)  peek name offset\r\n"
             "test conventional  test frames  test release  (physical RAM pressure)\r\n"
             "test nvme  test driverfault  read block  (decimal, 512 bytes)\r\n"
             "run name [input [output [log]]]  (- omits a stream)  regs  cont  abort  BREAK suspends\r\n"
             "load / save / dump name [frames]  (binary COM1)  objects dest a b [c [d]]\r\n");
    } else if (count == 2 && equal(op, "test") && equal(word[1], "fail")) test_failure();
    else if (count == 2 && equal(op, "test") && equal(word[1], "conventional")) pressure(HOLD_CONVENTIONAL);
    else if (count == 2 && equal(op, "test") && equal(word[1], "frames")) pressure(HOLD_REMAINING);
    else if (count == 2 && equal(op, "test") && equal(word[1], "release")) pressure(RETURN_HELD);
    else if (count == 2 && equal(op, "test") && equal(word[1], "user"))
        result(process_test(state, SIMPLE, (uintptr_t)scratch));
    else if (count == 2 && equal(op, "test") && equal(word[1], "fault"))
        result(process_test(state, DENIED, (uintptr_t)scratch));
    else if (count == 2 && equal(op, "test") && equal(word[1], "timer"))
        result(process_test(state, SPINNER, (uintptr_t)scratch));
    else if (count == 2 && equal(op, "test") && equal(word[1], "nvme"))
        storage_check(state, boot, NVME_IDENTIFY, NULL);
    else if (count == 2 && equal(op, "test") && equal(word[1], "driverfault"))
        storage_check(state, boot, NVME_FAULT_PROBE, NULL);
    else if (count == 2 && equal(op, "read")) storage_check(state, boot, NVME_READ_BLOCK, word[1]);
    else if (count == 1 && equal(op, "status")) report(boot, state);
    else if (count == 1 && equal(op, "regs")) registers(state);
    else if (count == 1 && equal(op, "map")) memory_map(boot);
    else if (count == 3 && equal(op, "create")) buffer_result(buffer_create(word[1], word[2]));
    else if (count == 1 && equal(op, "buffers")) buffer_inventory();
    else if (count >= 4 && equal(op, "objects")) {
        buffer_id inputs[OBJECT_INPUTS];
        for (unsigned i = 2; i < count; ++i) inputs[i-2] = buffer_find(word[i]);
        unsigned bad;
        const char *error = buffer_objects(buffer_find(word[1]), inputs, count-2, &bad);
        if (error) {
            text("OBJECTS refused ");
            if (bad) { text("input "); number(bad, 10); text(" "); }
        }
        buffer_result(error);
    }
    else if (count == 2 && equal(op, "drop")) buffer_result(buffer_drop(buffer_find(word[1])));
    else if ((count == 2 || (count == 3 && equal(word[2], "frames"))) &&
             (equal(op, "load") || equal(op, "save") || equal(op, "dump")))
        transfer(editor, op, word[1], count == 3);
    else if ((count == 2 || count == 3) && equal(op, "place"))
        place_buffer(scratch, word[1], count == 3 ? word[2] : NULL);
    else if (count == 2 && equal(op, "exam")) buffer_examine(scratch, NULL, word[1]);
    else if (count == 3 && equal(op, "exam")) buffer_examine(scratch, word[1], word[2]);
    else if (count == 3 && equal(op, "peek")) buffer_peek(word[1], word[2]);
    else if (count == 2 && equal(op, "peek")) scratch_access(scratch, word[1], NULL);
    else if (count == 3 && equal(op, "poke")) scratch_access(scratch, word[1], word[2]);
    else if (count >= 2 && equal(op, "run")) {
        for (unsigned i = 2; i < 5; ++i)
            if (i >= count || equal(word[i], "-")) word[i] = NULL;
        if (run_program(state, word[1], word[2], word[3], word[4])) discard_drafts();
    } else if (count == 1 && equal(op, "cont")) {
        if (continue_program(state)) discard_drafts();
    } else if (count == 1 && equal(op, "abort"))
        text(abort_run(true) ? "Aborted\r\n" : "No suspended process\r\n");
    else text("Unknown command or arguments. Try help\r\n");
}

static void edit(struct line *line, int byte) {
    if (byte == 8 || byte == 127) {
        if (line->used) --line->used;
    } else if (byte < 32 || byte > 126 || line->used == sizeof line->data - 1) {
        // A lost scan byte, invalid character or overflow spoils the entire
        // command. Backspace must never make a plausible suffix runnable.
        line->invalid = true;
    } else {
        line->data[line->used++] = byte;
    }
}

static void submit(struct line *line, const struct handoff *boot, const struct machine *state) {
    if (line->invalid) {
        text("Invalid command line\r\n");
        return;
    }
    // Commit the edited command to the screen before command splits it
    // in place. Neither input path adds typing to the serial reply.
    line->data[line->used] = 0;
    for (unsigned i = 0; i < line->used; ++i) terminal_put(&display, line->data[i], true);
    terminal_put(&display, '\r', false);
    terminal_put(&display, '\n', false);
    command(line, boot, state);
}

[[noreturn]] void monitor(const struct handoff *boot, const struct machine *state) {
    terminal_init(&display, board_screen(state), &stage0_font, 0xe0efff, 0x52f7cb, 0x000000);
    text("\r\nMEGA-DOS MACHINE MONITOR 0.1  "); cpu_banner(); text("  ");
    number(board_free_pages(state) * 4, 10);
    text(" KiB conventional\r\n4 KiB scratch  COM1  BREAK armed\r\n");
    prompt();
    for (;;) {
        struct input input = console_read();
        struct line *line = &lines[input.source];
        int byte = input.byte;
        // Only the next byte from THIS device can complete a CR LF pair.
        bool skip = line->cr && byte == '\n';
        line->cr = byte == '\r';
        if (skip) continue;
        if (input.source == COM1 && byte < 0) {
            // Physical BREAK is a global request for a fresh prompt.
            // An ordinary UART error affects only the serial editor.
            if (byte == SERIAL_BREAK) {
                lines[KEYBOARD].used = 0;
                lines[KEYBOARD].cr = lines[KEYBOARD].invalid = false;
            }
            text(byte == SERIAL_BREAK ? "BREAK\r\n" : "Serial error\r\n");
        } else if (line->cr || byte == '\n') {
            submit(line, boot, state);
        } else {
            edit(line, byte);
            if (input.source == KEYBOARD) preview();
            continue;
        }
        line->used = 0;
        line->invalid = false;
        prompt();
    }
}
