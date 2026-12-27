// hal/test/board/q35/test_takeover.c  |  Refuse an unsafe VT-d transfer.
//
// A register page and two roots simulate observations at each boundary.
// Only the Q35 guest can prove a hardware switch. See hal/docs/dma.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include <assert.h>
#include "q35/vtd_root.h"

int main(void) {
    alignas(PAGE) static uint64_t prior[512], next[512];
    // Same offsets as the Q35 DMAR fixture. GSTS follows GCMD.
    alignas(PAGE) static uint64_t regs[512];
    struct dma_proof proof = {
        .unit = {.base = (uintptr_t)regs, .iotlb = 0xf8, .fault = 0x220},
        .requester = 8, .outside.info = 0x8000000500000008, .revoked.info = 0x8000000500000008,
    };
    regs[0x18/8] = 0xc000000000000000;
    regs[0x20/8] = (uintptr_t)prior;
    regs[0x38/8] = 0xc0000000;
    assert(vtd_idle(&proof, prior));
    prior[511] = 1;
    assert(!vtd_idle(&proof, prior));
    prior[511] = 0;
    proof.requester = 16;
    assert(!vtd_idle(&proof, prior));
    proof.requester = 8;

    // Previous address still latched, or selected with translation off.
    assert(!vtd_idle(&proof, next));
    regs[0x20/8] = (uintptr_t)next;
    regs[0x18/8] = 0x4000000000000000;
    assert(!vtd_idle(&proof, next));
    regs[0x18/8] = 0xc000000000000000;
    // Bit 63 means busy in the context and IOTLB commands, and valid
    // in the high word of a fault record. Any one prevents transfer.
    const unsigned busy[] = {0x28, 0xf8, 0x228};
    for (unsigned i = 0; i < 3; ++i) {
        regs[busy[i]/8] = 1ULL << 63;
        assert(!vtd_idle(&proof, next));
        regs[busy[i]/8] = 0;
    }
    // FECTL.IP (30) records pending delivery. Only IM (31) masks it.
    regs[0x38/8] = 0x40000000;
    assert(!vtd_idle(&proof, next));
    regs[0x38/8] = 0x80000000;
    assert(vtd_idle(&proof, next));
}
