// hal/include/private/q35/apic.h  |  Match Q35 interrupt controllers to the running CPU.
//
// One bootstrap CPU in memory-mapped xAPIC mode. See hal/docs/README.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#pragma once
#include <stddef.h>
#include "q35/madt.h"
#include "q35/resources.h"
#include "q35/board.h"

static inline bool xapic_mode(const struct madt *m, uint8_t initial_id, uint64_t base_msr) {
    // IA32_APIC_BASE must name the same page, with just BSP and enable
    // set. Bit 10 would switch even the EOI register to the x2APIC ABI.
    return initial_id == m->cpu_id && base_msr == (m->local | 0x900);
}

static inline unsigned apic_pins(const struct madt *m, uint32_t cpu_id, uint32_t version,
                                 uint32_t io_id, uint32_t io_version) {
    // The integrated local APIC must expose all six LVT entries, including
    // its countdown timer. IOAPICVER encodes the last supported pin.
    if (cpu_id != (uint32_t)m->cpu_id << 24 || (version & 0xf0) != 0x10
        || ((version >> 16) & 255) != 5 || io_id != (uint32_t)m->io_id << 24
        || (io_version & 255) != 0x20) return 0;
    unsigned pins = ((io_version >> 16) & 255) + 1;
    return pins <= Q35_IO_PINS_MAX ? pins : 0;
}

enum console_input { UART_INPUT, KEY_INPUT, INPUT_COUNT };
enum { DELIVERY_PENDING = 1 << 12, REMOTE_IRR = 1 << 14,
       LEVEL = 1 << 15, MASKED = 1 << 16 };
struct binding { unsigned index; uint32_t entry, destination; };

static inline bool input_binding(const struct madt *m, unsigned pins, enum console_input input,
                                 const struct console_resources *console, struct binding *route) {
    unsigned pin, source = input == UART_INPUT ? console->irq : 1;
    unsigned vector = input == UART_INPUT ? SERIAL_VECTOR : KEYBOARD_VECTOR;
    if (!q35_pin(m, pins, source, &pin)) return false;
    if (input == UART_INPUT && console->check_gsi && m->isa[source].gsi != COM1_IRQ)
        return false;
    // Each pin uses two 32-bit registers from selector 0x10 onwards.
    route->index = 0x10 + 2 * pin;
    route->destination = (uint32_t)m->cpu_id << 24;
    route->entry = vector | m->isa[source].flags;
    return true;
}

static inline uint32_t wake_entry(uint32_t entry, bool waiting) {
    return !waiting && (entry & LEVEL) ? entry | MASKED : entry;
}

enum { APIC_BANK_COUNT = 8, APIC_NO_VECTOR = 256, APIC_NO_PIN = 255 };
enum apic_source {
    APIC_SOURCE_OTHER, APIC_SOURCE_KEYBOARD, APIC_SOURCE_SERIAL, APIC_SOURCE_TIMER
};
struct apic_event {
    uint8_t banks, bank;
    uint16_t vector;
    uint32_t bits;
};
struct apic_pending { struct apic_event isr, irr; };
struct apic_route_state { uint32_t expected, observed, destination; };
struct apic_stop_state {
    struct apic_pending pending;
    uint32_t timer_lvt, timer_initial, timer_current;
    struct apic_route_state routes[INPUT_COUNT];
    uint8_t delivery_pin;
    bool polling;
};

static inline void apic_event(volatile const uint32_t *registers, unsigned base,
                              struct apic_event *event) {
    *event = (struct apic_event){.bank = APIC_BANK_COUNT, .vector = APIC_NO_VECTOR};
    for (unsigned bank = 0; bank < APIC_BANK_COUNT; ++bank) {
        uint32_t bits = registers[(base + 16 * bank) / 4];
        if (!bits) continue;
        event->banks |= 1u << bank;
        if (event->bank != APIC_BANK_COUNT) continue;
        event->bank = bank;
        event->bits = bits;
        for (unsigned bit = 0; bit < 32; ++bit)
            if (bits & (1u << bit)) {
                event->vector = 32 * bank + bit;
                break;
            }
    }
}

static inline bool apic_pending(volatile const uint32_t *registers,
                                struct apic_pending *pending) {
    // Each 32-vector group has an in-service and a pending bitmap. Keep
    // every nonzero group plus the first complete word and vector from
    // each class so a terminal refusal can identify the live source.
    apic_event(registers, 0x100, &pending->isr);
    apic_event(registers, 0x200, &pending->irr);
    return pending->isr.banks || pending->irr.banks;
}

static inline bool apic_quiescent(const struct apic_stop_state *state) {
    return state->delivery_pin == APIC_NO_PIN
           && !state->pending.isr.banks && !state->pending.irr.banks;
}

// Only during an ordinary input wait, with both routes held masked.
// A pending vector asks for normal service before taking ANY data. At
// GO even an owned request is busy and apic_quiescent still refuses it.
enum input_order { INPUT_BLOCKED, INPUT_WAIT, INPUT_READY };
static inline uint32_t input_vectors(bool keyboard) {
    static_assert(SERIAL_VECTOR / 32 == KEYBOARD_VECTOR / 32);
    return (1u << (SERIAL_VECTOR % 32)) | (keyboard ? 1u << (KEYBOARD_VECTOR % 32) : 0);
}

static inline bool input_isr(const struct apic_event *event, bool keyboard) {
    // Both gates enter the same stub. Check the actual in-service
    // vector before acknowledging anything, including a stale wake.
    return event->banks == (1u << (SERIAL_VECTOR / 32))
        && event->bits && !(event->bits & (event->bits - 1))
        && (event->bits & input_vectors(keyboard));
}

static inline enum input_order input_order(const struct apic_pending *state,
                                           bool delivered, bool keyboard) {
    if (!delivered || state->isr.banks) return INPUT_BLOCKED;
    if (!state->irr.banks) return INPUT_READY;
    if (state->irr.banks != (1u << (SERIAL_VECTOR / 32))
        || !state->irr.bits || (state->irr.bits & ~input_vectors(keyboard))) return INPUT_BLOCKED;
    return INPUT_WAIT;
}

static inline enum apic_source apic_vector_source(unsigned vector) {
    if (vector == KEYBOARD_VECTOR) return APIC_SOURCE_KEYBOARD;
    if (vector == SERIAL_VECTOR) return APIC_SOURCE_SERIAL;
    if (vector == TIMER_VECTOR) return APIC_SOURCE_TIMER;
    return APIC_SOURCE_OTHER;
}

static inline const char *apic_source_name(enum apic_source source) {
    switch (source) {
        case APIC_SOURCE_KEYBOARD: return "KEY";
        case APIC_SOURCE_SERIAL: return "UART";
        case APIC_SOURCE_TIMER: return "TIMER";
        default: return "OTHER";
    }
}

struct apic_writer { char *at; size_t left; };

static inline bool apic_put(struct apic_writer *writer, char value) {
    if (writer->left <= 1) return false;
    *writer->at++ = value;
    --writer->left;
    *writer->at = 0;
    return true;
}

static inline bool apic_put_text(struct apic_writer *writer, const char *text) {
    while (*text)
        if (!apic_put(writer, *text++)) return false;
    return true;
}

static inline bool apic_put_hex(struct apic_writer *writer, uint32_t value, unsigned digits) {
    static const char hex[] = "0123456789ABCDEF";
    for (unsigned i = digits; i; --i)
        if (!apic_put(writer, hex[(value >> (4 * (i - 1))) & 15])) return false;
    return true;
}

static inline bool apic_put_event(struct apic_writer *writer, const char *name,
                                  const struct apic_event *event) {
    if (!apic_put_text(writer, name)) return false;
    if (!event->banks) return apic_put_text(writer, " none");
    return apic_put(writer, ' ') && apic_put_hex(writer, event->banks, 2)
           && apic_put(writer, ':') && apic_put_hex(writer, event->bank, 1)
           && apic_put(writer, ':') && apic_put_hex(writer, event->bits, 8)
           && apic_put(writer, ':') && apic_put_hex(writer, event->vector, 2)
           && apic_put(writer, ':')
           && apic_put_text(writer, apic_source_name(apic_vector_source(event->vector)));
}

static inline bool apic_put_route(struct apic_writer *writer, const char *name,
                                  const struct apic_route_state *route) {
    return apic_put_text(writer, name) && apic_put(writer, ' ')
           && apic_put_hex(writer, route->expected, 8) && apic_put(writer, ':')
           && apic_put_hex(writer, route->observed, 8) && apic_put(writer, ':')
           && apic_put_hex(writer, route->destination, 8);
}

static inline bool apic_stop_reason(char *reason, size_t capacity,
                                    const struct apic_stop_state *state) {
    if (!capacity) return false;
    reason[0] = 0;
    struct apic_writer writer = {.at = reason, .left = capacity};
    bool delivery = state->delivery_pin != APIC_NO_PIN;
    return apic_put_text(&writer, "GO pending interrupt delivery ")
           && (delivery ? apic_put_hex(&writer, state->delivery_pin, 2)
                        : apic_put_text(&writer, "none"))
           && apic_put(&writer, ' ')
           && apic_put_event(&writer, "ISR", &state->pending.isr)
           && apic_put(&writer, ' ')
           && apic_put_event(&writer, "IRR", &state->pending.irr)
           && apic_put_text(&writer, " timer ")
           && apic_put_hex(&writer, state->timer_lvt, 8) && apic_put(&writer, ':')
           && apic_put_hex(&writer, state->timer_initial, 8) && apic_put(&writer, ':')
           && apic_put_hex(&writer, state->timer_current, 8) && apic_put(&writer, ' ')
           && apic_put_route(&writer, "UART", &state->routes[UART_INPUT])
           && apic_put(&writer, ' ')
           && apic_put_route(&writer, "KEY", &state->routes[KEY_INPUT])
           && apic_put_text(&writer, " polling ")
           && apic_put(&writer, state->polling ? '1' : '0');
}

void start_interrupts(const struct madt *m, const struct console_resources *console);
bool keyboard_routable(void);
void enable_input(enum console_input input);
void arm_input(void);
void input_interrupt(void);
void claim_input(bool transfer);
void finish_input(bool transfer);
void stop_interrupts(void);
