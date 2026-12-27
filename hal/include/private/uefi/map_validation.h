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
