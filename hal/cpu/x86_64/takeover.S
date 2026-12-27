// hal/cpu/x86_64/takeover.S  |  Enter the native kernel after UEFI exit.
//
// The x64 loader passes a handoff record, length and aligned stack top.
// No more firmware calls are safe. See ../../docs/uefi.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

.text
.globl enter
enter:
    // The old stack still holds our return address. Deliberately abandon it.
    cli                               // mask ordinary interrupts during takeover
    cld                               // string instructions advance as C expects
    mov %rdx, %rsp                    // third argument, aligned kernel stack
    // Pass only the record in RDI and its length in RSI. Writing a
    // 32-bit register also clears its upper half. No call or home slots.
    xor %eax, %eax
    xor %ebx, %ebx
    xor %ecx, %ecx
    xor %edx, %edx
    xor %ebp, %ebp
    xor %r8d, %r8d
    xor %r9d, %r9d
    xor %r10d, %r10d
    xor %r11d, %r11d
    xor %r12d, %r12d
    xor %r13d, %r13d
    xor %r14d, %r14d
    xor %r15d, %r15d
    jmp kernel_start                  // transfer ownership without a return
