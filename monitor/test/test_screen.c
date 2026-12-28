// monitor/test/test_screen.c  |  Check screen and raw serial output from the real monitor.
//
// Supply a checked surface and a scripted console through the port interfaces.
// See monitor/docs/README.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <md/executive/display.h>
#include <md/monitor/monitor.h>
#include <md/microkernel/frames.h>
#include <md/monitor/target.h>
#include "stream.h"

// Exercise the actual command loop too. 80 columns fit the banner without
// wrapping. Six rows leave room for a second prompt without scrolling.
enum { LINE = 80 * CELL_W * CELL_H };
static uint32_t screen[6 * LINE];
static uint8_t wire[512];
static unsigned sent;

struct machine { int unused; };

const struct program_target program_target = {};
const struct surface *board_screen(const struct machine *state) {
    static const struct surface surface = {screen, 80 * CELL_W, 6 * CELL_H, 80 * CELL_W, false};
    (void)state;
    return &surface;
}
uint64_t board_free_pages(const struct machine *state) { (void)state; return 17; }
void cpu_banner(void) { text("x86-64"); }
struct frame_counts frame_status(void) { return (struct frame_counts){}; }
unsigned frame_pressure(enum pressure_action action) { (void)action; abort(); }
void board_status(const struct machine *state) { (void)state; abort(); }
uint16_t board_disk_requester(const struct machine *state) { (void)state; abort(); }
const struct nvme_identity *board_disk_controller(const struct machine *state) { (void)state; abort(); }
void cpu_registers(const struct cpu_diagnostics *regs) { (void)regs; abort(); }
void cpu_result(const struct process_result *event) { (void)event; abort(); }
void cpu_print_driver_result(const struct process_result *event) { (void)event; abort(); }

void serial_write(uint8_t byte) {
    assert(sent < sizeof wire);
    wire[sent++] = byte;
}

// This host test exercises display and command echo only. The live Q35
// checks own Process behavior, so these declarations keep its HAL absent.
struct process_result process_driver(const struct machine *s, enum nvme_operation mode, uint64_t lba) {
    (void)s; (void)mode; (void)lba; abort();
}
[[noreturn]] void stop(const char *reason) { (void)reason; abort(); }
bool process_snapshot(const struct machine *s, struct process_result *out) {
    (void)s; (void)out; return false;
}
[[noreturn]] void dma_takeover(const struct handoff *boot) {
    (void)boot; abort();
}
[[noreturn]] void raw_handoff(const struct machine *s, uintptr_t page, uintptr_t entry) {
    (void)s; (void)page; (void)entry; abort();
}
bool process_abort(void) { abort(); }
struct process_result process_continue(const struct machine *s) { (void)s; abort(); }
struct process_result process_run_image(const struct machine *state, uint64_t source,
                                        const struct program_image *image, struct program_streams streams) {
    (void)state; (void)source; (void)image; (void)streams; abort();
}
struct process_result process_run(const struct machine *s, const uint8_t *code,
                                  size_t length, unsigned entry, struct program_streams streams) {
    (void)s; (void)code; (void)length; (void)entry; (void)streams; abort();
}
struct process_result process_test(const struct machine *s, enum fixture test, uintptr_t scratch) {
    (void)s; (void)test; (void)scratch; abort();
}
int serial_read(void) { abort(); }
bool serial_write_data(uint8_t byte) { (void)byte; abort(); }
int serial_after_reset(void) { abort(); }

struct input console_read(void) {
    static uint32_t before[6 * LINE];
    static unsigned first;
    if (!first) {
        // The guest has presented its first prompt. Write every value
        // through the raw COM1 path, then submit an empty command. That
        // second prompt also flushes any wrongly buffered display text.
        assert(sent && wire[sent - 1] == '*');
        first = sent;
        memcpy(before, screen, sizeof screen);
        struct stream serial = {};
        for (unsigned i = 0; i < 256; ++i) assert(put_byte(&serial, i));
        return (struct input){COM1, '\r'};
    }
    assert(sent == first + 257 && wire[sent - 1] == '*');
    for (unsigned i = 0; i < 256; ++i) assert(wire[first + i] == i);
    // Only the cursor left the first prompt. The new prompt with its
    // underline must look exactly like the old one, one line lower.
    memcpy(before + 4*LINE, before + 3*LINE, LINE * sizeof *screen);
    unsigned underline = 3*LINE + 10*80*CELL_W + CELL_W;
    memset(before + underline, 0, CELL_W * sizeof *screen);
    assert(!memcmp(screen, before, sizeof screen));
    puts("Monitor screen prompts and raw serial streams passed");
    exit(0);
}

int main(void) {
    static const struct handoff boot;
    static const struct machine board;
    monitor(&boot, &board);
}
