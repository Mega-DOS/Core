// hal/include/private/virt/tree.h  |  Facts that survive the firmware device tree.
//
// Byte ranges only. No string, node or mapping in this result depends
// on the original blob. See hal/docs/uefi.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#pragma once
#include <md/microkernel/memory.h>

struct virt_resources {
    struct memory_profile memory;
    struct span uart;
    struct span ecam, high_mmio;  // Independently validated PCI host windows.
};

bool virt_tree(const uint8_t *tree, size_t available, struct virt_resources *out);
