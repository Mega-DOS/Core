// hal/include/public/md/hal/startup.h  |  Advance Q35 startup on the HAL-owned machine record.
//
// The kernel receives an opaque pointer and orders the one-time transitions.
// Only the HAL interprets the board state. See hal/docs/README.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#pragma once
#include <md/hal/stage0.h>

struct machine;
struct machine *boot_machine(void);
void serial_init(void);
void install_exceptions(void);
void account_board(const struct handoff *boot, struct machine *state);
void contain_devices(const struct handoff *boot, struct machine *state);
void prove_dma(struct machine *state);
void protect_image(const struct handoff *boot, struct machine *state);
struct frame_inventory;
const struct frame_inventory *retired_frames(const struct machine *state);
void route_console(const struct machine *state);
