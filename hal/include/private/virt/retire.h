// hal/include/private/virt/retire.h  |  Keep inherited NVMe backing charged.
//
// These are physical observations on the pinned ArmVirt machine, never
// queue addresses for new submissions. See hal/docs/arm.md.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#pragma once
#include "virt/tree.h"
#include <md/hal/map.h>

struct virt_claims {
    uintptr_t submission, completion, candidate;
    struct span image;
    uint32_t conventional, boot;
    bool stopped;
};

// Check the command and Status.Capabilities List in the same word.
// Require disabled MSI-X at 0x40, PCIe at 0x80 and a terminating
// power management capability at 0x60 on this function.
static inline bool virt_pci_controls(const volatile uint32_t *pci, uint16_t command) {
    return (pci[1] & 0x10ffff) == ((1u << 20) | command)
        && (pci[13] & 255) == 0x40 && (pci[16] & 0x8000ffff) == 0x8011
        && (pci[32] & 0xffff) == 0x6010 && (pci[24] & 0xffff) == 1;
}

// Read back the last ordered queue writes. Recheck the capability
// chain before interpreting PCIe Device Status bit 5 (Transactions
// Pending). A clear sample cannot exclude earlier firmware transfers.
static inline bool virt_stop_readback(const volatile uint32_t *pci,
                                      const volatile uint32_t *nvme) {
    // AQA followed by both halves of ASQ and ACQ.
    for (unsigned i = 9; i <= 13; ++i) if (nvme[i]) return false;
    return !(nvme[5] & 1) && !(nvme[7] & 3) // CC.EN, CSTS.RDY and CFS
        && virt_pci_controls(pci, 0x402) // INTx masked, BAR enabled, no bus mastering
        && !(pci[34] & (1u << 21));
}

// This is a veto, never permission to allocate. Old queue references
// remain a reason to withhold even after stopping new submissions.
// Separate the device veto from the map and board ownership checks.
bool virt_queue_hold(const struct virt_claims *claims, uintptr_t page);

// After memory_account, reconcile the two observed queue bases with
// the map. The resulting claims still require actual controller stop.
bool virt_backing(const struct handoff *boot, uintptr_t submission, uintptr_t completion,
                  struct virt_claims *out);

// Query one physical page against the current map, queues and additional
// retained spans. Success returns only a bank-relative index. It never
// transfers ownership. A failed query leaves the previous index intact.
bool virt_page_index(const struct handoff *boot, uintptr_t record,
                     const struct memory_profile *profile, const struct virt_claims *claims,
                     uintptr_t page, const struct span *holds, size_t count, uint32_t *index);

bool virt_retire(const struct virt_resources *board, const struct handoff *boot,
                 struct virt_claims *claims);
