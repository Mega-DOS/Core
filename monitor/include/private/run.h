// monitor/include/private/run.h  |  Admit and retire a Stage 0 program's reservations.
//
// Process alone controls grants and the saved execution state.
// See monitor/docs/program.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#pragma once
#include <md/monitor/target.h>

void monitor_show_running(void);

// The session discards both command drafts when a program suspends.
bool run_program(const struct machine *state, const char *name, const char *input,
                 const char *output, const char *diagnostics);
bool continue_program(const struct machine *state);

// Privileged GO also retires a parked program before its silent handoff.
bool abort_run(bool report_incomplete);
