// hal/test/board/q35/test_apic.c  |  Reconcile APIC addresses and controller evidence.
//
// These host samples cannot deliver a timer tick. See hal/docs/README.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include <assert.h>
#include <string.h>
#include "q35/apic.h"
#include "q35/bar.h"

static void pending_interrupts(void) {
    uint32_t bank[1024] = {0};
    struct apic_pending pending;
    assert(!apic_pending(bank, &pending));
    assert(!pending.isr.banks && pending.isr.bank == APIC_BANK_COUNT
           && pending.isr.vector == APIC_NO_VECTOR);
    assert(!pending.irr.banks && pending.irr.bank == APIC_BANK_COUNT
           && pending.irr.vector == APIC_NO_VECTOR);

    bank[0x120 / 4] = 1u << 4; // ISR group 2, COM1 vector 44.
    assert(apic_pending(bank, &pending));
    assert(pending.isr.banks == 1u << 2 && pending.isr.bank == 2
           && pending.isr.bits == 1u << 4 && pending.isr.vector == SERIAL_VECTOR);
    assert(!pending.irr.banks);

    // Preserve the complete set of nonzero groups while selecting the
    // first vector in each class for a compact terminal diagnostic.
    bank[0x170 / 4] = 1u << 31;
    bank[0x220 / 4] = 1u << 16; // IRR group 2, timer vector 50.
    bank[0x250 / 4] = 1u;
    assert(apic_pending(bank, &pending));
    assert(pending.isr.banks == ((1u << 2) | (1u << 7))
           && pending.isr.bank == 2 && pending.isr.vector == SERIAL_VECTOR);
    assert(pending.irr.banks == ((1u << 2) | (1u << 5))
           && pending.irr.bank == 2 && pending.irr.bits == 1u << 16
           && pending.irr.vector == TIMER_VECTOR);

    assert(apic_vector_source(KEYBOARD_VECTOR) == APIC_SOURCE_KEYBOARD);
    assert(apic_vector_source(SERIAL_VECTOR) == APIC_SOURCE_SERIAL);
    assert(apic_vector_source(TIMER_VECTOR) == APIC_SOURCE_TIMER);
    assert(apic_vector_source(0x62) == APIC_SOURCE_OTHER);
}

static void interrupt_quiescence(void) {
    struct apic_stop_state state = {.delivery_pin = APIC_NO_PIN};
    assert(apic_quiescent(&state));
    state.delivery_pin = 3;
    assert(!apic_quiescent(&state));
    state.delivery_pin = APIC_NO_PIN;
    state.pending.isr.banks = 1;
    assert(!apic_quiescent(&state));
    state.pending.isr.banks = 0;
    state.pending.irr.banks = 1;
    assert(!apic_quiescent(&state));
}

static void masked_uart(void) {
    // Inject successive decision snapshots, not hardware events. With IF
    // clear the route can already be masked while a vector awaits service.
    uint32_t lapic[1024] = {0};
    struct apic_stop_state state = {
        .delivery_pin = 4, .polling = true, .timer_lvt = MASKED | TIMER_VECTOR,
        .routes = {[UART_INPUT] = {.expected = SERIAL_VECTOR, .observed = MASKED}},
    };
    assert(!apic_pending(lapic, &state.pending) && !apic_quiescent(&state));
    state.delivery_pin = APIC_NO_PIN;
    lapic[0x220 / 4] = 1u << 4;
    assert(apic_pending(lapic, &state.pending) && !apic_quiescent(&state));
    char reason[256];
    assert(apic_stop_reason(reason, sizeof reason, &state));
    assert(!strcmp(reason,
        "GO pending interrupt delivery none ISR none IRR 04:2:00000010:44:UART"
        " timer 00010050:00000000:00000000 UART 00000044:00010000:00000000"
        " KEY 00000000:00000000:00000000 polling 1"));
    // Neither a vector in service nor an outstanding delivery is idle.
    lapic[0x220 / 4] = 0;
    lapic[0x120 / 4] = 1u << 4;
    assert(apic_pending(lapic, &state.pending) && !apic_quiescent(&state));
    lapic[0x120 / 4] = 0;
    assert(!apic_pending(lapic, &state.pending) && apic_quiescent(&state));
}

static void retirement_boundary(void) {
    // A masked edge route and polling say nothing about which byte raised
    // the request. Sample the real decision again after a late arrival.
    uint32_t lapic[1024] = {0};
    struct apic_stop_state state = {
        .delivery_pin = APIC_NO_PIN, .polling = true, .timer_lvt = MASKED | TIMER_VECTOR,
        .routes = {
            [UART_INPUT] = {.expected = SERIAL_VECTOR, .observed = MASKED},
            [KEY_INPUT] = {.expected = KEYBOARD_VECTOR, .observed = MASKED},
        },
    };
    assert(wake_entry(SERIAL_VECTOR, false) == SERIAL_VECTOR);
    assert(!apic_pending(lapic, &state.pending) && apic_quiescent(&state));
    for (unsigned pin = 0; pin < 24; ++pin) {
        state.delivery_pin = pin;
        assert(!apic_quiescent(&state));
    }
    state.delivery_pin = APIC_NO_PIN;

    // Repeated assertion of the same bit has no count or timestamp.
    // A second vector may be in the same word or outside the first bank
    // printed in the stop reason. No mixture permits a handoff.
    const unsigned uart = 0x220 / 4;
    lapic[uart] = 1u << 4;
    for (unsigned vector = 0; vector < 256; ++vector) {
        unsigned bank = vector / 32;
        uint32_t bit = 1u << (vector % 32);
        unsigned irr = (0x200 + 16 * bank) / 4, isr = (0x100 + 16 * bank) / 4;
        lapic[irr] |= bit;
        assert(apic_pending(lapic, &state.pending) && !apic_quiescent(&state));
        assert(state.pending.irr.banks == ((1u << 2) | (1u << bank)));
        if (bank == 2) assert(state.pending.irr.bits == ((1u << 4) | bit));
        lapic[irr] = 0;
        lapic[uart] = 1u << 4;
        lapic[isr] = bit;
        assert(apic_pending(lapic, &state.pending) && !apic_quiescent(&state));
        assert(state.pending.isr.vector == vector && state.pending.irr.vector == SERIAL_VECTOR);
        lapic[isr] = 0;
    }
    assert(apic_pending(lapic, &state.pending) && !apic_quiescent(&state));
    char reason[256];
    assert(apic_stop_reason(reason, sizeof reason, &state));
    assert(strstr(reason, "delivery none ISR none IRR 04:2:00000010:44:UART"));
    assert(strstr(reason, "KEY 00000041:00010000:00000000 polling 1"));
}

static void service_boundary(void) {
    // Successive *injected* bank samples. The first handler can still be
    // running when the next UART edge arrives. Its EOI ends only that
    // service. No guest register is written by this host test.
    enum { UART = 1u << (SERIAL_VECTOR % 32), KEY = 1u << (KEYBOARD_VECTOR % 32) };
    static_assert(SERIAL_VECTOR / 32 == 2 && KEYBOARD_VECTOR / 32 == 2);
    const struct { uint32_t isr, irr; unsigned pin; bool idle; } samples[] = {
        {UART, 0, APIC_NO_PIN, false},
        {UART, UART, APIC_NO_PIN, false},
        {0, UART, APIC_NO_PIN, false}, // First handler returned.
        {UART, 0, APIC_NO_PIN, false}, // Second request accepted.
        {0, 0, APIC_NO_PIN, true},
        // An earlier idle reading cannot stand in for the final scan.
        {0, 0, 4, false},
        {KEY, UART, APIC_NO_PIN, false},
        {0, UART, APIC_NO_PIN, false},
    };
    uint32_t lapic[1024] = {0};
    struct apic_stop_state state = {0};
    for (size_t i = 0; i < sizeof samples / sizeof samples[0]; ++i) {
        lapic[0x120 / 4] = samples[i].isr;
        lapic[0x220 / 4] = samples[i].irr;
        state.delivery_pin = samples[i].pin;
        // Reuse the snapshot to catch stale service or request bits.
        apic_pending(lapic, &state.pending);
        assert(state.pending.isr.bits == samples[i].isr);
        assert(state.pending.irr.bits == samples[i].irr);
        assert(apic_quiescent(&state) == samples[i].idle);
    }
}

static void input_before_polling(void) {
    // The old loop could poll CR between an edge and CPU acceptance.
    // Inject a delivery in progress, then a latched bit, then ISR and
    // finally the EOI. Only the last state permits a data read.
    uint32_t registers[1024] = {0};
    struct apic_pending state;
    const unsigned uart = 0x220 / 4, key = 1u << (KEYBOARD_VECTOR % 32);
    const unsigned bit = 1u << (SERIAL_VECTOR % 32);
    apic_pending(registers, &state);
    assert(input_order(&state, false, true) == INPUT_BLOCKED);
    registers[uart] = bit;
    apic_pending(registers, &state);
    assert(input_order(&state, true, false) == INPUT_WAIT);
    assert(input_order(&state, false, false) == INPUT_BLOCKED);
    registers[uart] = 0;
    registers[0x120 / 4] = bit;
    apic_pending(registers, &state);
    assert(input_order(&state, true, true) == INPUT_BLOCKED);
    assert(input_isr(&state.isr, false));
    registers[0x120 / 4] = bit | key;
    apic_pending(registers, &state);
    assert(!input_isr(&state.isr, true));
    registers[0x120 / 4] = 0;
    apic_pending(registers, &state);
    assert(input_order(&state, true, true) == INPUT_READY);
    assert(!input_isr(&state.isr, true));

    // Both sources belong to the ordinary receiver only while bound.
    // Never authorize a handoff from this classification.
    registers[uart] = bit | key;
    for (unsigned vector = 0; vector < 256; ++vector) {
        unsigned word = 4 * (vector / 32), mask = 1u << (vector % 32);
        registers[0x200 / 4 + word] |= mask;
        apic_pending(registers, &state);
        bool known = vector == SERIAL_VECTOR || vector == KEYBOARD_VECTOR;
        assert(input_order(&state, true, true) == (known ? INPUT_WAIT : INPUT_BLOCKED));
        assert(input_order(&state, true, false) == INPUT_BLOCKED);
        registers[0x200 / 4 + word] = 0;
        registers[uart] = bit | key;
        registers[0x100 / 4 + word] = mask;
        apic_pending(registers, &state);
        assert(input_isr(&state.isr, true) == known);
        assert(input_isr(&state.isr, false) == (vector == SERIAL_VECTOR));
        assert(input_order(&state, true, true) == INPUT_BLOCKED);
        registers[0x100 / 4 + word] = 0;
    }
}

static void pending_reason(void) {
    const struct apic_stop_state state = {
        .pending = {
            .isr = {.banks = 1u << 2, .bank = 2, .vector = SERIAL_VECTOR,
                    .bits = 1u << 4},
            .irr = {.banks = (1u << 2) | (1u << 5), .bank = 2,
                    .vector = TIMER_VECTOR, .bits = 1u << 16},
        },
        .timer_lvt = MASKED | TIMER_VECTOR,
        .routes = {
            [UART_INPUT] = {.expected = SERIAL_VECTOR, .observed = MASKED, .destination = 0},
            [KEY_INPUT] = {.expected = KEYBOARD_VECTOR, .observed = MASKED, .destination = 0},
        },
        .delivery_pin = APIC_NO_PIN,
        .polling = true,
    };
    char reason[256];
    assert(apic_stop_reason(reason, sizeof reason, &state));
    assert(!strcmp(reason,
        "GO pending interrupt delivery none ISR 04:2:00000010:44:UART"
        " IRR 24:2:00010000:50:TIMER timer 00010050:00000000:00000000"
        " UART 00000044:00010000:00000000 KEY 00000041:00010000:00000000 polling 1"));
    assert(!apic_stop_reason(reason, 32, &state));
    const struct apic_stop_state delivery = {.delivery_pin = 3};
    assert(apic_stop_reason(reason, sizeof reason, &delivery));
    assert(strstr(reason, "delivery 03 ISR none IRR none"));
}

int main(void) {
    pending_interrupts();
    interrupt_quiescence();
    masked_uart();
    retirement_boundary();
    service_boundary();
    input_before_polling();
    pending_reason();
    assert(wake_entry(0xa044, false) == 0x1a044); // active-low level
    assert(wake_entry(0xa044, true) == 0xa044);
    assert(wake_entry(0x2041, false) == 0x2041); // edge stays enabled
    struct madt m = {.local = 0xda110000, .io = 0xda220000, .cpu_id = 3, .io_id = 2};
    assert(xapic_mode(&m, 3, 0xda110900));
    assert(!xapic_mode(&m, 3, 0xda110d00)); // x2APIC uses MSRs.
    assert(!xapic_mode(&m, 3, 0xda110100)); // disabled
    assert(!xapic_mode(&m, 3, 0xfee00900)); // firmware disagrees
    assert(!xapic_mode(&m, 2, 0xda110900));
    struct bar_limits limits = {.ecam = {0xb0000000, 1ULL << 28}};
    assert(q35_apic_pages(&limits, &m));
    assert(!q35_remapper(m.io, &limits, (struct span){0}));
    struct span bar;
    limits.address_bits = 39;
    assert(!q35_bar(m.local | 4, 0xffffffffffffc004ULL, &limits, &bar));
    m.io = m.local;
    assert(!q35_apic_pages(&limits, &m));
    m.io = 0xb0100000;
    assert(!q35_apic_pages(&limits, &m));
    m.io = 0x200000;
    assert(!q35_apic_pages(&limits, &m));
    m.io = 0xfed00000; // HPET
    assert(!q35_apic_pages(&limits, &m));
    m.io = 0xfec00000;
    m.local = 0xfee00000;
    assert(q35_apic_pages(&limits, &m));
    assert(apic_pins(&m, 3u << 24, 0x50014, 2u << 24, 0x170020) == 24);
    assert(!apic_pins(&m, 0, 0x50014, 2u << 24, 0x170020));
    assert(!apic_pins(&m, 3u << 24, 0x10014, 2u << 24, 0x170020));
    assert(!apic_pins(&m, 3u << 24, 0x50014, 0, 0x170020));
    assert(!apic_pins(&m, 3u << 24, 0x50014, 2u << 24, 0xff0020));
}
