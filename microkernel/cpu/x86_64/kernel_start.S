// microkernel/cpu/x86_64/kernel_start.S  |  First kernel instruction.
//
// The HAL has installed an aligned stack. RDI and RSI describe QMD0.
// See ../../../hal/docs/uefi.md for the one-way transfer.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

.text
.globl kernel_start
kernel_start:
    call kernel_entry                 // first eight bytes on the new stack
    ud2                               // a returning kernel is a fatal error
