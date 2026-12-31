// hal/include/private/q35/receiver.h  |  Transfer one Q35 input to its caller.
//
// One CPU, IF clear on entry and return. Include after the CPU primitives
// so the host can schedule port reads and waits. See hal/docs/README.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#pragma once
#include "q35/apic.h"
#include "q35/uart_io.h"
#include "keyboard.h"

static inline uint8_t input_status(const struct console_resources *r, volatile int *saved) {
    uint8_t sample = uart_sample(r->port, saved);
    if (sample == UINT8_MAX) reset_board(r);
    return sample;
}

static inline bool input_ready(const struct console_resources *r, volatile int *saved) {
    uint8_t sample = input_status(r, saved);
    return *saved || (sample & 1) || keyboard_ready();
}

// Only the receiver removes data. A BREAK can leave a synthetic NUL.
// Preserve the latched condition and discard the uncertain FIFO instead.
static inline int take_serial(uint16_t port, volatile int *saved) {
    if (!*saved) return in8(port + DATA);
    int event = *saved;
    *saved = 0;
    out8(port + IIR, 3);
    return event;
}

// One tagged slot. Never prefetch past a terminator into RUN, a frame,
// quarantine or GO. A filtered scan or a wake without data returns no
// event. The caller must check both sources again before sleeping.
static inline bool input_turn(const struct console_resources *r, volatile int *saved,
                              bool transfer, struct input *slot) {
    if (!input_ready(r, saved)) {
        arm_input();
        // A masked edge can disappear. Recheck after both routes are
        // enabled and before the CPU's adjacent STI and HLT.
        if (!input_ready(r, saved)) cpu_wait();
    }
    claim_input(transfer);
    uint8_t sample = input_status(r, saved);
    bool filled = false;
    if (*saved || (sample & 1)) {
        *slot = (struct input){COM1, take_serial(r->port, saved)};
        filled = true;
    } else if (keyboard_ready()) {
        int key = keyboard_poll();
        if (key != NO_KEY && !transfer) {
            *slot = (struct input){KEYBOARD, key};
            filled = true;
        }
    }
    // Reopening an edge even one port read earlier lets a fresh vector
    // overtake the data read. Finish before making the slot visible.
    finish_input(transfer);
    return filled;
}
