// hal/board/q35/interrupt/apic.c  |  Bind one Q35 local APIC and its I/O controller.
//
// Only the bootstrap CPU runs. Keep IF clear during all selector/window
// operations. See ../../../docs/README.md#where-the-interrupt-routes-came-from.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include "q35/apic.h"
#include "q35/board.h"
#include "q35/machine.h"
#include "cpu/x86_64/cpu.h"

// These identity addresses stay mapped across user entry. switch.S can
// acknowledge a stale tick without borrowing another kernel register.
volatile uint32_t *lapic, *apic_eoi;
static volatile uint32_t *io;
static const struct madt *wiring;
static const struct console_resources *resources;
static unsigned pins;
enum { NMI = 4 << 8, REDIRECT = 0x10 };

static void check_pics(void) {
    if (in8(0x21) != 0xff || in8(0xa1) != 0xff) stop("legacy PIC mask");
}

// Byte 0 selects the register visible through the window at byte 16.
// No other instruction stream may change that selection mid-access.

static uint32_t read_io(unsigned index) {
    io[0] = index;
    return io[4];
}

static void write_io(unsigned index, uint32_t value) {
    io[0] = index;
    io[4] = value;
}

static void mask_inputs(void) {
    for (unsigned pin = 0; pin < pins; ++pin) {
        unsigned low = REDIRECT + 2 * pin;
        write_io(low, MASKED);
        if (!(read_io(low) & MASKED)) stop("I/O APIC mask");
    }
    // Integrated xAPIC with six local vector table entries. Mask both
    // external inputs, performance, thermal and error events.
    disarm_slice_timer();
    for (unsigned reg = 0x330; reg <= 0x370; reg += 16) {
        lapic[reg / 4] = MASKED;
        if (!(lapic[reg / 4] & MASKED)) stop("local APIC mask");
    }
}

static unsigned pending_delivery(void) {
    for (unsigned pin = 0; pin < pins; ++pin)
        if (read_io(REDIRECT + 2 * pin) & DELIVERY_PENDING) return pin;
    return APIC_NO_PIN;
}

void start_interrupts(const struct madt *m, const struct console_resources *console) {
    resources = console;
    wiring = m;
    lapic = (volatile uint32_t *)m->local;
    apic_eoi = lapic + 0xb0 / 4;
    io = (volatile uint32_t *)m->io;
    uint32_t id = read_io(0), version = read_io(1);
    pins = apic_pins(m, lapic[0x20/4], lapic[0x30/4], id, version);
    struct binding serial;
    if (!pins || !input_binding(m, pins, UART_INPUT, console, &serial)) stop("APIC topology");
    // Firmware confirmed the PC/AT pair. Keep both legacy PICs masked.
    out8(0x21, 0xff);
    out8(0xa1, 0xff);
    check_pics();
    mask_inputs();
    unsigned lint = (0x350 + 16 * m->lint) / 4;
    lapic[lint] = NMI | m->nmi_flags;
    // SPIV bit 8 enables delivery. Zero task priority admits every vector.
    lapic[0xf0/4] = (1 << 8) | SPURIOUS_VECTOR;
    lapic[0x80/4] = 0;
    if (lapic[lint] != (NMI | m->nmi_flags) || lapic[0xf0/4] != (0x100 | SPURIOUS_VECTOR)
        || lapic[0x80/4]) stop("local APIC setup");
}

static struct binding routes[INPUT_COUNT];
// The editor sees ordinary edge routing. Hold both pins only while
// switching to the receiver. A binary transfer can keep that ownership
// across bytes. No other consumer can run while it owns the stream.
enum phase { EDITOR, SLEEP, HELD, RECEIVER };
static volatile enum phase phase;
static volatile unsigned entries, requested, serviced;
static volatile bool timed;
// One CPU reaches this terminal path. Static storage keeps the diagnostic
// off the handoff stack and remains valid until stop() resets the board.
static char pending_reason[256];

bool keyboard_routable(void) {
    struct binding route;
    return input_binding(wiring, pins, KEY_INPUT, resources, &route);
}

static uint32_t route_word(const struct binding *r, enum phase mode) {
    if (mode == HELD || mode == RECEIVER) return r->entry | MASKED;
    return wake_entry(r->entry, mode == SLEEP);
}

static void verify(const struct binding *r, enum phase mode) {
    // Delivery status belongs to the controller. Only a level-triggered
    // pin can legitimately be waiting for a remote EOI.
    uint32_t low = read_io(r->index) & ~DELIVERY_PENDING;
    if (r->entry & LEVEL) low &= ~REMOTE_IRR;
    if (low != route_word(r, mode) || read_io(r->index + 1) != r->destination)
        stop("console IRQ binding");
}

void enable_input(enum console_input input) {
    struct binding *r = &routes[input];
    if (!input_binding(wiring, pins, input, resources, r)) stop("console IRQ");
    // Set the destination while masked, then arm before the first
    // prompt. An immediate reply must still raise its first IRQ.
    phase = SLEEP;
    write_io(r->index + 1, r->destination);
    write_io(r->index, r->entry);
    verify(r, SLEEP);
}

static void route_inputs(enum phase next) {
    // IF is clear for every selector/window pair, including in the
    // interrupt gate. Never repair a changed binding by writing over it.
    enum phase prior = phase;
    for (unsigned i = 0; i < INPUT_COUNT; ++i) {
        const struct binding *r = &routes[i];
        if (!r->index) continue;
        verify(r, prior);
        if (route_word(r, prior) != route_word(r, next)) {
            write_io(r->index, route_word(r, next));
            verify(r, next);
        }
    }
    phase = next;
}

// Count down on the idle, masked, one-shot local timer. This generates
// no tick. A user slice owns the timer whenever the editor runs a program.
// The first interrupt or ready poll starts a single budget. Sequential
// entries cannot restart it. Waiting for a human has no deadline.
enum { INPUT_TICKS = 1u << 24 };
static void begin_service(void) {
    if (timed) return;
    if (lapic[0x320 / 4] != (MASKED | TIMER_VECTOR)
        || lapic[0x380 / 4] || lapic[0x390 / 4]) stop("input timer busy");
    lapic[0x3e0 / 4] = 3; // Divide by sixteen, like the user timer.
    lapic[0x380 / 4] = INPUT_TICKS;
    if (lapic[0x3e0 / 4] != 3 || lapic[0x380 / 4] != INPUT_TICKS)
        stop("input timer start");
    timed = true;
}

void arm_input(void) {
    serviced = 0;
    entries = 0;
    route_inputs(SLEEP);
}

void input_interrupt(void) {
    // The first IRQ can race one more request per pin before the two
    // masks take effect. Interrupt gates keep these entries sequential.
    // An interrupt during ring 3 must leave the user countdown alone.
    if (phase == SLEEP) begin_service();
    bool keyboard = routes[KEY_INPUT].index != 0;
    if (phase == RECEIVER || ++entries > (keyboard ? 3u : 2u)) stop("input IRQ limit");
    if (phase != HELD) route_inputs(HELD);
    struct apic_event active;
    apic_event(lapic, 0x100, &active);
    if (!input_isr(&active, keyboard)) stop("input ISR");
    // When the wait began with closed pins and a known set of requests,
    // neither a new source nor a second assertion can belong to it.
    if (requested && (!(requested & active.bits) || (serviced & active.bits)))
        stop("input IRQ mismatch");
    serviced |= active.bits;
}

static enum input_order outstanding(struct apic_pending *pending) {
    // Check delivery before the local banks. An edge delivered during
    // masking can still be pending even when the device now looks idle.
    bool delivered = pending_delivery() == APIC_NO_PIN;
    apic_pending(lapic, pending);
    return input_order(pending, delivered, routes[KEY_INPUT].index != 0);
}

void claim_input(bool transfer) {
    if (transfer && phase == RECEIVER) return;
    begin_service();
    route_inputs(HELD);
    struct apic_pending pending;
    enum input_order order = outstanding(&pending);
    if (order == INPUT_WAIT && !entries) {
        // A request won the race against the empty check. This is the
        // ordinary wait, before any data read. Only enter it for a
        // latched, CPU-eligible request on a bound input. No other CPU
        // can take this IRR bit. Never sleep on an in-flight message.
        if (lapic[0xf0 / 4] != (0x100 | SPURIOUS_VECTOR)
            || lapic[0x80 / 4] || lapic[0xa0 / 4]) stop("input priority");
        requested = pending.irr.bits;
        cpu_wait();
        if (serviced != requested) stop("input IRQ mismatch");
        requested = 0;
        order = outstanding(&pending);
    }
    if (order != INPUT_READY) stop("input IRQ busy");
    phase = RECEIVER;
}

void finish_input(bool transfer) {
    // A frame can take another byte under the same masks. The first
    // turn after a wait and every editor turn pay for a fresh check.
    if (transfer && !timed) return;
    struct apic_pending pending;
    if (phase != RECEIVER || !timed || outstanding(&pending) != INPUT_READY)
        stop("input late IRQ");
    uint32_t remaining = lapic[0x390 / 4];
    if (!remaining || remaining >= INPUT_TICKS || lapic[0x3e0 / 4] != 3
        || lapic[0x380 / 4] != INPUT_TICKS || lapic[0x320 / 4] != (MASKED | TIMER_VECTOR))
        stop("input deadline");
    disarm_slice_timer();
    timed = false;
    if (transfer) return;
    // Restore edges before giving control to the editor. Any subsequent
    // request must remain visible to GO. A level waits for an empty poll.
    serviced = 0;
    entries = 0;
    route_inputs(EDITOR);
}

static void refuse_pending(void) {
    // Once every pin is masked, delivery status can only retire. Read it
    // before the local APIC: a clear result means any earlier message was
    // already accepted and must be visible in the later ISR/IRR snapshot.
    struct apic_stop_state state = {
        .delivery_pin = pending_delivery(),
        .polling = phase == EDITOR,
    };
    state.timer_lvt = lapic[0x320 / 4];
    state.timer_initial = lapic[0x380 / 4];
    state.timer_current = lapic[0x390 / 4];
    for (unsigned i = 0; i < INPUT_COUNT; ++i) {
        const struct binding *route = &routes[i];
        if (!route->index) continue;
        state.routes[i] = (struct apic_route_state){
            .expected = route->entry,
            .observed = read_io(route->index),
            .destination = read_io(route->index + 1),
        };
    }
    apic_pending(lapic, &state.pending);
    if (apic_quiescent(&state)) return;
    if (!apic_stop_reason(pending_reason, sizeof pending_reason, &state))
        stop("GO pending diagnostic");
    stop(pending_reason);
}

void stop_interrupts(void) {
    if (phase != EDITOR || timed || requested || entries) stop("GO input busy");
    for (unsigned i = 0; i < INPUT_COUNT; ++i)
        if (routes[i].index) verify(&routes[i], EDITOR);
    mask_inputs();
    check_pics();
    // Masking cannot recall a delivery already in flight or a vector
    // already accepted by the local APIC.
    refuse_pending();
}
