// test/guest/x86_64/start.S  |  Enter one freestanding Stage 0 tool from `run`.
//
// Process starts us with a page-aligned stack top, RDI pointing at MDLP
// and RSI holding its size. See docs/test/guest-programs.md for the register contract.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

.text
.globl start
start:
    call program_main                 // RSP is now 8 mod 16 in C
    int $0x80                         // exit with the full result in RAX
    ud2                               // never resume after exit
