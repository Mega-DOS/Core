// test/guest/x86_64/abi/probe.S  |  Check native calls and firmware bridges on Q35.
//
// GO passes control on a private aligned stack. Use only local service
// doubles after exit. A successful run deliberately returns to UD2.
// See ../../../../docs/test/regression.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

.text
.globl probe
probe:
    // Require all six System V nonvolatile registers through both calls.
    mov $21, %ebx
    mov $22, %ebp
    mov $23, %r12d
    mov $24, %r13d
    mov $25, %r14d
    mov $26, %r15d
    sub $32, %rsp                     // three trailing longs plus alignment
    movq $7, (%rsp)
    movq $8, 8(%rsp)
    movabs $0x100000009, %rax
    mov %rax, 16(%rsp)
    mov $1, %edi
    mov $2, %esi
    mov $3, %edx
    mov $4, %ecx
    mov $5, %r8d
    mov $6, %r9d
    call from_c
    cmp 16(%rsp), %rax
    jne failed

    // Reuse the four slots as firmware home space. Ring 3 left TS
    // set. Only this disposable supervisor payload re-enables SIMD.
    clts
    mov $31, %edi
    mov $32, %esi
    pcmpeqd %xmm6, %xmm6
    pcmpeqd %xmm15, %xmm15
    mov $11, %ecx
    lea graphics(%rip), %rdx
    call efi_entry
    add $32, %rsp
    cmp $10, %rax
    jne failed
    pmovmskb %xmm6, %eax
    cmp $65535, %eax
    jne failed
    pmovmskb %xmm15, %eax
    cmp $65535, %eax
    jne failed
    cmp $31, %rdi
    jne failed
    cmp $32, %rsi
    jne failed
    cmp $21, %rbx
    jne failed
    cmp $22, %rbp
    jne failed
    cmp $23, %r12
    jne failed
    cmp $24, %r13
    jne failed
    cmp $25, %r14
    jne failed
    cmp $26, %r15
    jne failed

    // Use a different page of the retained stack for this test transfer.
    // Poison every spare register and DF before the real HAL jump.
    lea -4096(%rsp), %rdx
    mov $33, %eax
    mov $34, %ecx
    mov $35, %r8d
    mov $36, %r9d
    mov $37, %r10d
    mov $38, %r11d
    std
    jmp enter

// System V may destroy these even though firmware expects them intact.
.globl clobber_vectors
clobber_vectors:
    pxor %xmm6, %xmm6
    pxor %xmm15, %xmm15
    ret

.globl from_assembly
from_assembly:
    // C reversed the nine arguments. CALL shifted the stack ones by eight.
    movabs $0x100000009, %rax
    cmp %rax, %rdi
    jne failed
    cmp $8, %rsi
    jne failed
    cmp $7, %rdx
    jne failed
    cmp $6, %rcx
    jne failed
    cmp $5, %r8
    jne failed
    cmp $4, %r9
    jne failed
    cmpq $3, 8(%rsp)
    jne failed
    cmpq $2, 16(%rsp)
    jne failed
    cmpq $1, 24(%rsp)
    jne failed
    mov %rsp, %rcx
    and $15, %ecx
    cmp $8, %ecx
    jne failed
    ret

// Independent table layouts. LLD fixes the three addresses at the
// scratch address reported by this particular guest.
.globl boot_services
.globl runtime_services
runtime_services:
boot_services:
    .quad services
services:
    .zero 56
    .quad get_map
graphics:
    .zero 16
    .quad blt

get_map:
    cmp $1, %rcx
    jne failed
    movabs $0x100000005, %rax
    cmp %rax, 40(%rsp)
    jne failed
    mov $5, %eax
    jmp service
blt:
    lea graphics(%rip), %rax
    cmp %rax, %rcx
    jne failed
    cmpq $5, 40(%rsp)
    jne failed
    cmpq $6, 48(%rsp)
    jne failed
    cmpq $7, 56(%rsp)
    jne failed
    cmpq $8, 64(%rsp)
    jne failed
    cmpq $9, 72(%rsp)
    jne failed
    cmpq $10, 80(%rsp)
    jne failed
    mov $10, %eax
service:
    // Firmware can overwrite all four home slots.
    cmp $2, %rdx
    jne failed
    cmp $3, %r8
    jne failed
    cmp $4, %r9
    jne failed
    mov %rsp, %rcx
    and $15, %ecx
    cmp $8, %ecx
    jne failed
    mov %rax, 8(%rsp)
    mov %rax, 16(%rsp)
    mov %rax, 24(%rsp)
    mov %rax, 32(%rsp)
    ret

.globl kernel_entry
kernel_entry:
    // Arrived via the real kernel-owned CALL. Verify even the registers
    // which are normally caller-saved before using them as temporaries.
    test %rax, %rax
    jne failed
    test %rbx, %rbx
    jne failed
    test %rcx, %rcx
    jne failed
    test %rdx, %rdx
    jne failed
    test %rbp, %rbp
    jne failed
    test %r8, %r8
    jne failed
    test %r9, %r9
    jne failed
    test %r10, %r10
    jne failed
    test %r11, %r11
    jne failed
    test %r12, %r12
    jne failed
    test %r13, %r13
    jne failed
    test %r14, %r14
    jne failed
    test %r15, %r15
    jne failed
    pushfq
    pop %rax
    test $0x600, %eax                 // IF and DF
    jne failed
    cmp $31, %rdi
    jne failed
    cmp $32, %rsi
    jne failed
    lea 8(%rsp), %rax
    test $4095, %eax
    jne failed
    lea kernel_start+5(%rip), %rax
    cmp (%rsp), %rax
    jne failed
    mov $0x3f8, %dx
    mov $65, %al                      // A precedes the expected exception
    out %al, %dx
    ret                               // must land on the kernel's UD2
failed:
    mov $0x3f8, %dx
    mov $70, %al                      // F distinguishes a failed assertion
    out %al, %dx
    ud2
