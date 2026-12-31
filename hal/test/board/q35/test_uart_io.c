// hal/test/board/q35/test_uart_io.c  |  Exercise the Q35 UART through port I/O.
//
// The fake supplies line status and models the UART's overlapping
// registers. The guest still needs to verify delivery on Q35.
// See hal/docs/README.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include <assert.h>
#include <setjmp.h>
#include <stdint.h>

static struct fake_uart {
    uint8_t line_status, line_control, interrupt_enable, modem_control;
    uint8_t divisor_low, divisor_high, scratch, fifo_control, fifo_capability;
    bool scratch_stuck, divisor_stuck, latch_stuck, receiving;
    unsigned reads, writes;
} device;

static uint8_t input_port(uint16_t port);
static void flush_input(uint16_t port, uint8_t byte);

static uint8_t in8(uint16_t port) {
    if (device.receiving) return input_port(port);
    ++device.reads;
    switch (port) {
        case 0x3f8:
            // Presence and configuration must leave DATA to the receiver.
            assert(device.line_control & 0x80);
            return device.divisor_low;
        case 0x3f9: return device.line_control & 0x80 ? device.divisor_high : device.interrupt_enable;
        case 0x3fa: return device.fifo_control & 1 ? 1 | device.fifo_capability : 1;
        case 0x3fb: return device.line_control;
        case 0x3fc: return device.modem_control;
        case 0x3fd: return device.line_status;
        case 0x3ff: return device.scratch;
    }
    assert(false);
    return 0;
}

static jmp_buf halted;
static unsigned reset_byte;

[[noreturn]] static void cpu_halt(void) { longjmp(halted, 1); }

static void out8(uint16_t port, uint8_t data) {
    if (device.receiving) {
        flush_input(port, data);
        return;
    }
    ++device.writes;
    switch (port) {
        case 0xcf9: reset_byte = data; return;
        case 0x3f8:
            assert(device.line_control & 0x80);
            if (!device.divisor_stuck) device.divisor_low = data;
            return;
        case 0x3f9:
            if (device.line_control & 0x80) device.divisor_high = data;
            else device.interrupt_enable = data;
            return;
        case 0x3fa: device.fifo_control = data; return;
        case 0x3fb: if (!device.latch_stuck) device.line_control = data; return;
        case 0x3fc: device.modem_control = data; return;
        case 0x3ff: if (!device.scratch_stuck) device.scratch = data; return;
    }
    assert(false);
}

#include "q35/uart_io.h"
#include "keyboard.h"

static void wait_for_transmitter(void) {
    volatile int condition = 0;
    device.line_status = 0x30; // Transmitter ready and BREAK in the same sample.
    assert(uart_wait(0x3f8, 0x20, &condition));
    assert(condition == SERIAL_BREAK);

    device.reads = 0;
    device.line_status = 0xff; // The idle bus must not look ready or report BREAK.
    condition = 0;
    assert(!uart_wait(0x3f8, 0x20, &condition));
    assert(!condition);
    assert(device.reads == 1);
    assert(uart_sample(COM1_PORT, &condition) == UINT8_MAX && !condition);

    device.reads = 0;
    device.line_status = 0x20; // Can accept data, but the shift register is busy.
    assert(!uart_wait(0x3f8, 0x40, &condition));
    assert(device.reads > 1 && device.reads <= 1000000);
    device.line_status = 0;
    device.reads = 0;
    assert(!uart_wait(COM1_PORT, 0x20, &condition));
    assert(device.reads == 1000000);
    device.line_status = 0x60;
    assert(uart_wait(0x3f8, 0x40, &condition));
    device.line_control = 0x83; // DATA and IER now alias the divisor.
    device.writes = 0;
    assert(!uart_wait(COM1_PORT, 0x20, &condition));
    assert(!uart_disable(COM1_PORT) && !device.writes);
    device.line_control = 3;
    assert(uart_disable(COM1_PORT) && device.writes == 1);
}

static void prepare_designated_uart(void) {
    const struct fake_uart firmware = {
        .line_status = 0x61, .line_control = 0x1a, .interrupt_enable = 1,
        .divisor_low = 12, .divisor_high = 1, .scratch = 0x23, .fifo_capability = 0xc0,
    };
    device = firmware;
    assert(!uart_prepare(0x2f8, 1843200));
    assert(!uart_prepare(0x3f8, 3686400));
    assert(!device.reads && !device.writes);

    device.line_status = 0xff;
    assert(!uart_prepare(0x3f8, 1843200));
    assert(!device.writes);

    device = firmware;
    device.scratch_stuck = true;
    assert(!uart_prepare(0x3f8, 1843200));
    assert(device.interrupt_enable == 1 && !device.modem_control);

    device = firmware;
    device.latch_stuck = true;
    assert(!uart_prepare(0x3f8, 1843200));

    device = firmware;
    device.divisor_stuck = true;
    assert(!uart_prepare(0x3f8, 1843200));
    assert(device.line_control == 0x1a && device.divisor_high == 1);
    assert(device.interrupt_enable == 1 && !device.modem_control);

    device = firmware;
    device.fifo_capability = 0x80; // Original 16550 with unusable FIFOs.
    assert(!uart_prepare(0x3f8, 1843200));
    assert(device.line_control == 0x1a && !device.fifo_control);
    assert(device.divisor_low == 12 && device.divisor_high == 1);
    assert(device.interrupt_enable == 1 && !device.modem_control);

    device = firmware;
    assert(uart_prepare(0x3f8, 1843200));
    assert(device.line_control == 3); // Eight bits, no parity, one stop bit.
    assert(device.divisor_low == 1 && !device.divisor_high);
    assert(!device.interrupt_enable && (device.modem_control & 8));
    assert(device.fifo_control == 7); // FIFO enabled, stale queues cleared.
    assert(!device.scratch);
}

static void failed_diagnostic_stops_once(void) {
    // A returning reset write models hardware that failed to reset.
    // The only possible continuation must be the terminal CPU halt.
    struct console_resources r = {.port = COM1_PORT, .reset = 0x0f};
    device = (struct fake_uart){.line_control = 3};
    volatile int pending = 0;
    if (!setjmp(halted)) {
        uart_send(&r, 'S', &pending);
        assert(false);
    }
    assert(device.reads == 1000000 && device.writes == 1 && reset_byte == 0x0f);
    r.reset = 0; // Hardware disproved the assumed board identity.
    device.writes = 0;
    if (!setjmp(halted)) reset_board(&r);
    assert(device.writes == 0);
}

static void preserve_line_conditions(void) {
    // Inject bit 3 into a ready UART (61 hex). Preserve the indication
    // across a second, clean status read just like transmitter polling.
    int framing = uart_condition(0, 0x69);
    int interrupt = uart_condition(0, 0x71);
    assert(framing == SERIAL_ERROR && interrupt == SERIAL_BREAK);
    assert(!uart_condition(0, 0x61));
    assert(uart_condition(framing, 0x61) == SERIAL_ERROR);
    assert(uart_condition(interrupt, 0x69) == SERIAL_BREAK);
    assert(uart_condition(framing, 0x79) == SERIAL_BREAK);
    assert(uart_condition(0, 0x62) == SERIAL_ERROR);
    assert(uart_condition(0, 0x64) == SERIAL_ERROR);
}

// Model only the wake and the two ports here. test_apic.c checks the
// request banks separately. A read before service fails at the port.
static struct receiver_test {
    unsigned queued, taken, accepted, eois, waits, releases, scans;
    uint8_t bytes[16], line;
    int key;
    bool held, armed, edge, claimed, refill, inject, continuous, during_read;
} rx;

static void append(uint8_t byte) {
    if (rx.queued == sizeof rx.bytes) {
        rx.line |= 2; // Overrun. Never overwrite data or admit a partial line.
        return;
    }
    if (!rx.queued && !rx.held) rx.edge = true;
    rx.bytes[rx.queued++] = byte;
}

static uint8_t receive_byte(void) {
    assert(rx.held && rx.claimed && !rx.edge && rx.queued);
    uint8_t byte = rx.bytes[0];
    for (unsigned i = 1; i < rx.queued; ++i) rx.bytes[i-1] = rx.bytes[i];
    --rx.queued;
    ++rx.taken;
    if (rx.during_read) append('\r');
    rx.during_read = false;
    return byte;
}

static uint8_t input_port(uint16_t port) {
    if (port == COM1_PORT + LCR) return 3;
    if (port == COM1_PORT + DATA) return receive_byte();
    assert(port == COM1_PORT + LSR);
    uint8_t status = 0x60 | rx.line | !!rx.queued;
    rx.line = 0;
    return status;
}

static void flush_input(uint16_t port, uint8_t byte) {
    assert(port == COM1_PORT + IIR && byte == 3 && rx.claimed);
    rx.queued = 0;
}

static void cpu_wait(void) {
    ++rx.waits;
    if (rx.armed && !rx.edge) {
        // A quiet receiver must reach the wait. Only inject on demand.
        assert(!rx.queued && !rx.key);
        append('1');
    }
    assert(rx.edge);
    rx.edge = false;
    ++rx.accepted;
    rx.held = true;
    if (rx.inject) append('\r'); // Inside service, before the first EOI.
    ++rx.eois;
}

void arm_input(void) {
    if (rx.refill) { // Edge lost while masked. Bytes survive the rearm.
        assert(rx.held);
        append('\r');
        rx.refill = false;
    }
    rx.held = false;
    rx.armed = true;
}

void claim_input(bool transfer) {
    (void)transfer;
    rx.armed = false;
    rx.held = true;
    if (rx.edge) cpu_wait();
    rx.claimed = true;
}

void finish_input(bool transfer) {
    assert(rx.claimed && rx.held && !rx.edge && rx.accepted == rx.eois);
    rx.claimed = false;
    if (transfer) return;
    ++rx.releases;
    rx.held = false;
    if (rx.refill || rx.continuous) append('\r');
    rx.refill = false;
}

bool keyboard_ready(void) { return rx.key != 0; }

int keyboard_poll(void) {
    assert(rx.held && rx.claimed);
    ++rx.scans;
    int key = rx.key;
    rx.key = 0;
    return key;
}

#include "q35/receiver.h"

static void receive_turns(void) {
    const struct console_resources r = {.port = COM1_PORT};
    struct fake_uart original = device;
    struct input slot;
    volatile int saved = 0;
    device.line_control = 3;
    device.receiving = true;
    // Identical '1' and CR before or after EOI. A refill after the first
    // destructive read raises a second edge while the CPU has IF clear.
    for (unsigned split = 0; split < 2; ++split) {
        rx = (struct receiver_test){.inject = !split};
        if (split) {
            append('1');
            rx.refill = true;
        }
        assert(input_turn(&r, &saved, false, &slot));
        assert(slot.source == COM1 && slot.byte == '1' && rx.taken == 1);
        assert(rx.eois == 1 && rx.releases == 1 && rx.edge == !!split);
        assert(input_turn(&r, &saved, false, &slot));
        assert(slot.source == COM1 && slot.byte == '\r');
        assert(rx.eois == 1 + split && rx.releases == 2 && !rx.edge);
    }

    // The next byte can become ready during the previous DATA read.
    // It still belongs to the next poll, even if it raised no interrupt.
    rx = (struct receiver_test){.during_read = true};
    append('1');
    assert(input_turn(&r, &saved, false, &slot) && slot.byte == '1');
    assert(rx.queued == 1 && !rx.edge);
    assert(input_turn(&r, &saved, false, &slot) && slot.byte == '\r' && rx.eois == 1);
    rx = (struct receiver_test){.held = true, .refill = true};
    assert(input_turn(&r, &saved, false, &slot) && slot.byte == '\r');
    assert(!rx.waits && !rx.eois);
    rx.key = '\r';
    append('\n');
    assert(input_turn(&r, &saved, false, &slot) && slot.source == COM1 && slot.byte == '\n');
    assert(input_turn(&r, &saved, false, &slot) && slot.source == KEYBOARD && slot.byte == '\r');
    rx.key = NO_KEY;
    assert(!input_turn(&r, &saved, false, &slot) && rx.scans == 2);
    rx.key = '\r';
    assert(!input_turn(&r, &saved, true, &slot) && rx.scans == 3);
    append(0);
    append(255);
    assert(input_turn(&r, &saved, true, &slot) && slot.byte == 0);
    assert(input_turn(&r, &saved, true, &slot) && slot.byte == 255);

    rx = (struct receiver_test){.continuous = true};
    append('x');
    for (unsigned i = 1; i <= 1024; ++i) {
        assert(input_turn(&r, &saved, false, &slot));
        assert(rx.taken == i && rx.queued == 1 && rx.eois == i);
    }
    rx.continuous = false;
    for (unsigned i = 0; i < 16; ++i) append('x');
    assert(input_turn(&r, &saved, false, &slot) && slot.byte == SERIAL_ERROR);
    assert(!rx.queued && rx.taken == 1024);
    append(0);
    rx.line = 0x18;
    assert(input_turn(&r, &saved, false, &slot) && slot.byte == SERIAL_BREAK);
    assert(!saved && !rx.queued && rx.taken == 1024);
    device = original;
}

int main(void) {
    preserve_line_conditions();
    failed_diagnostic_stops_once();
    receive_turns();
    wait_for_transmitter();
    prepare_designated_uart();
}
