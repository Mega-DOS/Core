// test/guest/x86_64/start.S  |  Enter one freestanding Stage 0 tool from `run`.
//
// Process starts us with a page-aligned stack top, RCX pointing at MDLP
// and RDX holding its size. See docs/test/guest-programs.md for the register contract.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

.text
.globl start
start:
    // Reserve four x64 argument slots. CALL pushes another eight bytes,
    // giving the C function normal entry alignment. Pass RCX and RDX on.
    sub $32, %rsp
    call program_main
    // RAX now holds the exit status. There is no caller above start.
    int $0x80
    ud2
