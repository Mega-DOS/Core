// hal/include/public/md/hal/map.h  |  Decode the saved firmware map without calling firmware.
//
// Only the adapter interprets UEFI type numbers and runtime attributes.
// The monitor may also display the raw fields. See hal/docs/uefi.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#pragma once
#include <md/hal/stage0.h>

// Firmware type and attribute interpretation stays in the HAL. Unsafe
// labels preserve the descriptor class while denying frame eligibility.
enum backing {
    CONVENTIONAL, LOADER, RETAINED, RESERVED, DEVICE,
    BOOT_SERVICES, BOOT_SERVICES_UNSAFE, CONVENTIONAL_UNSAFE
};
size_t map_count(const struct handoff *boot);
struct span;
void map_entry(const struct handoff *boot, size_t index, struct region *out);
bool map_extent(const struct handoff *boot, size_t index, struct span *range, enum backing *owner);
