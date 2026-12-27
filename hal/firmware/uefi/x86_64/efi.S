// hal/firmware/uefi/x86_64/efi.S  |  The Microsoft x64 boundary of the native loader.
//
// OVMF calls with RCX/RDX and a home area. Every C routine on this side
// uses System V. See ../../../docs/uefi.md for the two stack layouts.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

.text
// A two-pointer EFI callback, including the image entry itself. System V
// already preserves RBX, RBP and R12-R15. Save the remaining Microsoft
// nonvolatiles. At entry RSP is 8 mod 16, so 184 bytes realign the call.
.globl efi_entry
efi_entry:
    push %rdi
    push %rsi
    sub $168, %rsp
    movaps %xmm6, 0(%rsp)
    movaps %xmm7, 16(%rsp)
    movaps %xmm8, 32(%rsp)
    movaps %xmm9, 48(%rsp)
    movaps %xmm10, 64(%rsp)
    movaps %xmm11, 80(%rsp)
    movaps %xmm12, 96(%rsp)
    movaps %xmm13, 112(%rsp)
    movaps %xmm14, 128(%rsp)
    movaps %xmm15, 144(%rsp)
    mov %rcx, %rdi                    // image handle
    mov %rdx, %rsi                    // system table
    cld
    call efi_main                     // native loader, may return an EFI error
    movaps 0(%rsp), %xmm6
    movaps 16(%rsp), %xmm7
    movaps 32(%rsp), %xmm8
    movaps 48(%rsp), %xmm9
    movaps 64(%rsp), %xmm10
    movaps 80(%rsp), %xmm11
    movaps 96(%rsp), %xmm12
    movaps 112(%rsp), %xmm13
    movaps 128(%rsp), %xmm14
    movaps 144(%rsp), %xmm15
    add $168, %rsp
    pop %rsi
    pop %rdi
    ret                               // RAX holds the status

// Each outgoing CALL needs 32 writable home bytes and an aligned RSP.
// Copy later arguments first, before reusing their source registers.
#define EFI_ARGS mov %rcx, %r9 ; mov %rdx, %r8 ; mov %rsi, %rdx ; mov %rdi, %rcx
#define EFI_SHORT sub $40, %rsp ; EFI_ARGS
#define EFI_FIVE sub $40, %rsp ; mov %r8, 32(%rsp) ; EFI_ARGS
#define EFI_RETURN add $40, %rsp ; ret

.globl firmware_locate
firmware_locate:
    EFI_SHORT
    mov boot_services(%rip), %rax
    call *184(%rax)                   // LocateDevicePath
    EFI_RETURN

.globl firmware_read
firmware_read:
    EFI_FIVE
    call *24(%rcx)                    // Block I/O ReadBlocks
    EFI_RETURN

.globl firmware_blt
firmware_blt:
    // GOP Blt has ten arguments. Old RSP+8 is the seventh. The return
    // address stays above the new home area, six slots and alignment pad.
    sub $88, %rsp
    mov %r8, 32(%rsp)
    mov %r9, 40(%rsp)
    mov 96(%rsp), %rax
    mov %rax, 48(%rsp)
    mov 104(%rsp), %rax
    mov %rax, 56(%rsp)
    mov 112(%rsp), %rax
    mov %rax, 64(%rsp)
    mov 120(%rsp), %rax
    mov %rax, 72(%rsp)
    EFI_ARGS
    call *16(%rcx)                    // GraphicsOutput.Blt
    add $88, %rsp
    ret

.globl firmware_protocol
firmware_protocol:
    EFI_SHORT
    mov boot_services(%rip), %rax
    call *152(%rax)                   // HandleProtocol
    EFI_RETURN

.globl firmware_locate_protocol
firmware_locate_protocol:
    EFI_SHORT
    mov boot_services(%rip), %rax
    call *320(%rax)                   // LocateProtocol
    EFI_RETURN

.globl firmware_variable
firmware_variable:
    EFI_FIVE
    mov runtime_services(%rip), %rax
    call *72(%rax)                    // GetVariable
    EFI_RETURN

.globl firmware_map
firmware_map:
    EFI_FIVE
    mov boot_services(%rip), %rax
    call *56(%rax)                    // GetMemoryMap, version in slot five
    EFI_RETURN

.globl firmware_exit
firmware_exit:
    EFI_SHORT
    mov boot_services(%rip), %rax
    call *232(%rax)                   // ExitBootServices
    EFI_RETURN
