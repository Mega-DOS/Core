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
    uint32_t conventional, boot;
    bool stopped;
};

// This is a veto, never permission to allocate. Old queue references
// remain a reason to withhold even after stopping new submissions.
// Separate the device veto from the map and board ownership checks.
bool virt_queue_hold(const struct virt_claims *claims, uintptr_t page);

bool virt_retire(const struct virt_resources *board, const struct handoff *boot,
                 struct virt_claims *claims);
