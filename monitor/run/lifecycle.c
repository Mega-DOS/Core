// monitor/run/lifecycle.c  |  Own a program's monitor reservations from admission to retirement.
//
// Process owns grants, the stream cursor and the saved machine context.
// Monitor pins the buffers until Process retires. See monitor/docs/program.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include "run.h"
#include "program.h"
#include <md/hal/console.h>

static struct {
    buffer_id image;
    struct program_streams streams;
} active;

static void unpin(void) {
    if (active.streams.input && !buffer_pin(active.streams.input, false))
        stop("program input lifetime");
    if (!buffer_pin(active.image, false)) stop("program buffer lifetime");
    active.image = 0;
    active.streams = (struct program_streams){};
}

static void rollback_launch(void) {
    // REFUSED from process_run means Process never acquired the grants.
    if ((active.streams.output && !buffer_cancel_begin(active.streams.output)) ||
        (active.streams.diagnostics && !buffer_cancel_begin(active.streams.diagnostics)))
        stop("program output rollback");
    unpin();
}

static void finish_writer(buffer_id id, bool success, const char *diagnostic,
                          bool report_incomplete) {
    if (id && !buffer_finish(id, success) && report_incomplete) text(diagnostic);
}

static void finish_run(const struct process_result *event, bool report_incomplete) {
    // A failed command can leave a complete log. A short log can still
    // accompany a complete artifact. Judge the two destinations independently.
    bool exited = event->outcome == EXITED;
    finish_writer(active.streams.output, exited && !event->status && !event->output_failed,
                  "Output incomplete\r\n", report_incomplete);
    finish_writer(active.streams.diagnostics, exited && !event->diagnostics_failed,
                  "Diagnostics incomplete\r\n", report_incomplete);
    unpin();
}

static bool report_run(const struct process_result *event) {
    if (event->outcome == SUSPENDED) {
        text(event->resumable ? "BREAK  suspended\r\n" : "Unsafe context  suspended\r\n");
        return true;
    }
    finish_run(event, true);
    cpu_result(event);
    return false;
}

// Positional roles cannot repeat. Keep unknown names distinct from omitted roles.
static const char *reserve_streams(const char *input, const char *output, const char *diagnostics) {
    buffer_id source = input ? buffer_find(input) : 0;
    buffer_id target = output ? buffer_find(output) : 0;
    buffer_id log = diagnostics ? buffer_find(diagnostics) : 0;
    if ((input && !source) || (output && !target) || (diagnostics && !log)) return "No such buffer";
    // The image is already pinned. It cannot also be input or either writer.
    if (source && !buffer_pin(source, true)) return "Input requires a complete buffer";
    active.streams.input = source;
    const char *error = NULL;
    if (target && log) error = buffer_begin_pair(target, log);
    else if (target || log) error = buffer_begin(target ? target : log, 0);
    if (!error) {
        active.streams.output = target;
        active.streams.diagnostics = log;
    }
    return error;
}

// Only the original single-page execution path exists today. Larger
// layouts must never enter it with truncated code or a smaller stack.
// Process clears its private page and copies just the initialized bytes.
static uint8_t staged[PAGE];

static const char *stage_program(buffer_id id, struct program_image *image) {
    const char *error = program_load(id, image);
    if (error) return error;
    const struct program_section *code = &image->sections[0];
    if (image->count != 1 || code->extent > PAGE || image->stack_bytes != PAGE)
        return "Program needs multi-page execution";
    for (unsigned i = 0; i < code->initialized; ++i)
        if (!buffer_read(id, code->file_offset + i, &staged[i])) return "Truncated code";
    return NULL;
}

bool run_program(const struct machine *state, const char *name, const char *input,
                 const char *output, const char *diagnostics) {
    // Check occupancy before staging another image or reserving any buffers.
    struct process_result saved;
    if (active.image || process_snapshot(state, &saved)) {
        text("RUN refused Process suspended\r\n");
        return false;
    }
    buffer_id id = buffer_find(name);
    struct program_image image;
    const char *error = stage_program(id, &image);
    if (!error && !buffer_pin(id, true)) error = "Buffer unavailable";
    if (!error) {
        active.image = id;
        error = reserve_streams(input, output, diagnostics);
        if (error) unpin();
    }
    if (error) {
        text("RUN refused "); text(error); text("\r\n");
        return false;
    }

    monitor_show_running();
    const struct program_section *code = &image.sections[0];
    struct process_result event = process_run(state, staged, code->initialized,
                                              image.entry_rva - code->rva, active.streams);
    if (event.outcome == REFUSED) {
        rollback_launch();
        text("Launch refused\r\n");
        return false;
    }
    return report_run(&event);
}

bool continue_program(const struct machine *state) {
    struct process_result saved;
    if (!process_snapshot(state, &saved)) {
        text("No suspended process\r\n");
        return false;
    }
    if (!active.image || !saved.resumable) {
        text("CONT refused Unsafe context\r\n");
        return false;
    }

    monitor_show_running();
    struct process_result event = process_continue(state);
    if (event.outcome == REFUSED) {
        // The snapshot was advisory. Process kept its grants and cursor,
        // so the same pins and writers must survive until retry or abort.
        text("CONT refused\r\n");
        return false;
    }
    return report_run(&event);
}

bool abort_run(bool report_incomplete) {
    if (!process_abort()) return false;
    if (active.image)
        finish_run(&(struct process_result){.outcome = FAULTED}, report_incomplete);
    return true;
}
