// hal/cpu/x86_64/entry.S  |  Enter C from a processor interrupt and install our descriptors.
//
// An interrupt can arrive with live values in any scratch register.
// Preserve them across the call into C. See ../../docs/README.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

.text
.globl load_descriptors
load_descriptors:
    // RDI and RSI point to the two packed {limit, base} records built in
    // protection.c. LGDT changes the table but leaves the old code selector
    // cached. A far return loads both a new instruction address and CS.
    lgdt (%rdi)
    pushq $8                          // GDT slot 1, kernel code
    lea .Lreload(%rip), %rax
    push %rax
    lretq                             // pop .Lreload into RIP and 8 into CS
.Lreload:
    mov $16, %eax                     // GDT slot 2, kernel data
    mov %ax, %ss
    mov %ax, %ds
    mov %ax, %es
    mov $24, %eax                     // GDT slots 3 and 4 describe the TSS
    ltr %ax                           // make the emergency stack pointers live
    lidt (%rsi)                       // install the interrupt descriptor table
    ret

.globl fault_entry
fault_entry:
    // The CPU has already selected a fresh stack. Some exceptions push an
    // error code and some do not. We never resume here, so round down for
    // a C call instead of trying to unwind either kind of processor frame.
    cld
    and $-16, %rsp
    lea .Lfault(%rip), %rdi
    call stop
    ud2
.Lfault:
    .asciz "processor exception"

.globl irq_entry
irq_entry:
    // The interrupt gate clears IF. Hardware aligned the stack and pushed
    // SS, RSP, RFLAGS, CS and RIP (40 bytes). Save the nine System V volatile
    // integer registers too. 40 + 72 = 112, aligned for the C call.
    // The build forbids vector registers.
    push %rax
    push %rcx
    push %rdx
    push %rsi
    push %rdi
    push %r8
    push %r9
    push %r10
    push %r11
    cld
    call console_interrupt            // IRQ1 or IRQ4 woke the idle loop
    pop %r11
    pop %r10
    pop %r9
    pop %r8
    pop %rdi
    pop %rsi
    pop %rdx
    pop %rcx
    pop %rax
    // An ordinary RET only pops RIP. IRETQ also restores the saved flags,
    // segment selectors and stack, resuming the interrupted idle wait.
    iretq

.globl spurious_entry
spurious_entry:
    // The local APIC's spurious vector has no interrupt to acknowledge.
    iretq
