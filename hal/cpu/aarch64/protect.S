// hal/cpu/aarch64/protect.S  |  Take EL1 away from ArmVirt on the one A53.
//
// These leaf routines use only volatile registers. See ../../docs/arm.md
// and the independent instruction contracts in ../../tools/arm_stack.py.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

.text
.globl arm_prepare
arm_prepare:
    // C has already checked CurrentEL. Require EL1h with asynchronous
    // exceptions masked and the firmware MMU and both caches on. A fault
    // during takeover must never enter a handler owned by the old root.
    mrs x9, DAIF
    and x9, x9, #0x3c0
    cmp x9, #0x3c0
    b.ne refused
    mrs x9, SPSel
    cbz x9, refused
    mrs x9, SCTLR_EL1
    mov x10, #0x1005
    and x9, x9, x10
    cmp x9, x10
    b.ne refused
    mrs x9, ID_AA64MMFR0_EL1
    // PARange 2 is 40 bits. TGran4 must be zero for this profile.
    ubfx x10, x9, #28, #4
    cbnz x10, refused
    and x9, x9, #15
    cmp x9, #2
    b.ne refused
    adr x9, vectors
    msr VBAR_EL1, x9
    isb
    mov x0, #1
    ret
refused:
    mov x0, #0
    ret

.globl arm_install
arm_install:
    // X0 names the fresh physical L0, X1 the exception stack top.
    // Both maps place this code at its physical address. Drain the
    // table stores. With M clear use only registers and instructions
    // from this identity span, including during TLB invalidation.
    mrs x9, SCTLR_EL1
    bic x10, x9, #1
    dsb sy
    msr SCTLR_EL1, x10
    isb
    tlbi vmalle1
    dsb sy
    isb
    msr TTBR0_EL1, x0
    msr TTBR1_EL1, xzr
    // 40-bit VA and PA, 4 KiB granules, inner-shareable WB walks.
    // EPD1 forbids a second walk through the high half.
    mov x10, #0x3518
    movk x10, #0xb598, lsl #16
    movk x10, #2, lsl #32
    msr TCR_EL1, x10
    mov x10, #0xff00
    msr MAIR_EL1, x10
    isb
    orr x9, x9, #0x80000
    msr SCTLR_EL1, x9
    isb
    // Keep C's stack in SP_EL0 while remaining at EL1. A synchronous
    // exception now selects SP_EL1 in hardware. BL's X30 is still live.
    mov x9, sp
    msr SP_EL0, x9
    mov sp, x1
    msr SPSel, #0
    isb
    ret

.globl arm_probe
arm_probe:
    mov x0, #0
    svc #0x93
resumed:
    ret

// Each of the 16 vector entries has 128 bytes. Only a synchronous
// exception from EL1 using SP_EL0 can even reach the return checks.
// In particular a second fault on SP_EL1 parks without using the stack.
.balign 2048
vectors:
    b sync
.rept 15
    .balign 128
    b fatal
.endr
.balign 128
fatal:
    wfe
    b fatal

sync:
    stp x9, x10, [sp, #-32]!
    mrs x9, ESR_EL1
    mrs x10, ELR_EL1
    stp x9, x10, [sp, #16]
    // EC=0x15, IL=1 and only this SVC immediate and return PC.
    mov x10, #0x93
    movk x10, #0x5600, lsl #16
    cmp x9, x10
    b.ne fatal
    mrs x10, ELR_EL1
    adr x9, resumed
    cmp x10, x9
    b.ne fatal
    mrs x9, SPSR_EL1
    and x9, x9, #0x3ff
    cmp x9, #0x3c4
    b.ne fatal
    ldp x9, x10, [sp], #32
    mov x0, #0x93
    eret

// Complete ordered Device operations before the next phase of shutdown.
.globl arm_order
arm_order:
    dsb sy
    ret

// X0 selects an immutable TTBR0. All valid translations in common
// are identical, including this code, both stacks and the full image.
// Drain stores, switch, then evict even global entries from the old
// root on this sole CPU before allowing a reference under the new one.
.globl arm_switch
arm_switch:
    dsb sy
    msr TTBR0_EL1, x0
    isb
    tlbi vmalle1
    dsb sy
    isb
    ret

// X0 is the identity address. Return the actual root and save four
// PAR results to X1. X2 through X7 retain the caller's table evidence.
// AT asks about EL0 without entering it. Branch
// to a separate trace point with all five observations still live.
.globl arm_access
arm_access:
    mrs x9, TTBR0_EL1
    at s1e1r, x0
    isb
    mrs x10, PAR_EL1
    at s1e1w, x0
    isb
    mrs x11, PAR_EL1
    at s1e0r, x0
    isb
    mrs x12, PAR_EL1
    at s1e0w, x0
    isb
    mrs x13, PAR_EL1
    b sampled
sampled:
    stp x10, x11, [x1]
    stp x12, x13, [x1, #16]
    mov x0, x9
    ret

// X0 points to the charged address. C checks any initialized prefix
// (X2 bytes). Read all six leading words for the independent observer
// and compare each remaining byte to X1. A zero prefix checks all 4 KiB.
.globl arm_difference
arm_difference:
    cmp x2, #48
    b.hi bad_prefix
    ldr x9, [x0]
    ldp x3, x4, [x9]
    ldp x5, x6, [x9, #16]
    ldp x7, x8, [x9, #32]
    mov x10, x2
    mov x11, #0
check_byte:
    ldrb w12, [x9, x10]
    eor x12, x12, x1
    orr x11, x11, x12
    add x10, x10, #1
    cmp x10, #4096
    b.lo check_byte
    mov x0, x11
    ret
bad_prefix:
    mov x0, #1
    ret
