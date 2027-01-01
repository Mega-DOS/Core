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
