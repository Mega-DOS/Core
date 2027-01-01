// hal/include/private/uefi/map_validation.h  |  Check the retained firmware allocations.
//
// HAL supplies the expected ownership before exposing a board aperture.
// See hal/docs/uefi.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#pragma once
#include <md/hal/map.h>

// Before exit, bound the tree by one firmware allocation. No access
// to the tree itself is allowed until the complete map has passed.
size_t map_tree_bytes(const struct handoff *boot);

// Query only after accounting has proved disjoint, non-wrapping extents.
// External apertures must match one full descriptor on these boards.
enum firmware_use { ACPI_TABLE, RESERVED_WINDOW, MMIO_WINDOW };
bool map_confirms(const struct handoff *boot, uint64_t base, uint64_t bytes, enum firmware_use use);

// ArmVirt's conventional memory advertises only EFI_MEMORY_WB. Require
// that exact capability set, including no runtime or protection bits.
// This says nothing about active translations or the right to reuse RAM.
// As above, require a complete, disjoint map before querying a page.
static inline bool map_conventional_wb_only(const struct handoff *boot, uintptr_t page) {
    for (size_t i = 0, n = map_count(boot); i < n; ++i) {
        struct region d;
        map_entry(boot, i, &d);
        if (page >= d.base && (page - d.base) / PAGE < d.pages)
            return d.type == 7 && d.attributes == 0x8;
    }
    return false;
}
