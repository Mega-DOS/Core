// microkernel/test/handoff_examples.S  |  Assemble the two A4/A5 byte examples.
//
// These read-only symbols are host fixture data. They have no entry
// point or calling convention. See microkernel/docs/handoff.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#ifdef __APPLE__
#define C_SYMBOL(name) _##name
.section __TEXT,__const
#else
#define C_SYMBOL(name) name
.section .rodata
#endif

.balign 8
.globl C_SYMBOL(assembly_boot_example)
C_SYMBOL(assembly_boot_example):
// Fixed header. Path 2 is synthetic, with a numbered attempt and no watchdog.
.ascii "MDBH"
.short 1, 96
.long 480, 0
.long 8, 4
.short 2, 0
.long 0
.quad 1, 3, 2, 8, 41
.quad 0x40001200, 128, 0

// Physical regions in order. Keep the handoff payloads outside these table bytes.
.quad 0x40000000, 4096, 0
.long 0
.short 2, 0
.quad 0x40001000, 4096, 0
.long 0
.short 5, 0
.quad 0x40002000, 4096, 0
.long 0
.short 4, 0
.quad 0x40003000, 4096, 0x40003000
.long 1
.short 6, 5
.quad 0x40004000, 4096, 0x10000
.long 2
.short 6, 5
.quad 0x40005000, 4096, 0x10000
.long 3
.short 6, 5
.quad 0x40006000, 4096, 0x10000
.long 4
.short 6, 5
.quad 0x40007000, 0x07ff9000, 0
.long 0
.short 1, 0

// Module ID, role, entry, recipe address and recipe length.
.long 1, 1
.quad 0x40003000, 0, 0
.long 2, 2
.quad 0x10000, 0x40001300, 16
.long 3, 3
.quad 0x10000, 0x40001310, 16
.long 4, 4
.quad 0x10000, 0x40001320, 16
.if (. - C_SYMBOL(assembly_boot_example)) != 480
.error "A4 directory example must be 480 bytes"
.endif

.balign 8
.globl C_SYMBOL(assembly_launch_example)
C_SYMBOL(assembly_launch_example):
// Assembler launch. The grants describe handles within the launched process.
.ascii "MDLP"
.short 1, 48
.long 80, 0
.quad 0x400000, 0x700000
.long 2, 0
.quad 0
.long 1, 11, 1, 0x00010100
.long 2, 12, 2, 0x00080100
.if (. - C_SYMBOL(assembly_launch_example)) != 80
.error "A5 launch example must be 80 bytes"
.endif

#ifndef __APPLE__
.section .note.GNU-stack,"",%progbits
#endif
