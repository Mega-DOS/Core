// hal/include/private/uefi/exit.h  |  Complete the last boot transaction.
//
// Include after the firmware and platform operations. Inline the transaction
// so both ports can prove the loader stack at enter. See hal/docs/uefi.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#pragma once

[[noreturn, gnu::always_inline]]
static inline void finish_boot(void *image, struct handoff *record, void *top) {
    // GetMemoryMap returns a snapshot and a key identifying that snapshot.
    // ExitBootServices accepts only the current key. Even a convenience
    // call that allocates memory between these two calls can invalidate it.
    // Use preallocated storage and restore its full capacity on each retry.
    for (int attempt = 0; attempt < 3; ++attempt) {
        uint64_t key;
        record->map_bytes = sizeof record->map;
        if (firmware_map(&record->map_bytes, record->map, &key, &record->stride, &record->map_version))
            break;
        // This check only reads memory and writes preallocated storage.
        // On a stale key, recheck the new map without touching the tree.
        if (!platform_prepare(record, attempt != 0)) {
            // Abandon this key permanently. After even one failed exit
            // firmware may be partly shut down and drawing is forbidden.
            if (!attempt) show_failure("STOP  Cannot verify board or serial console");
            break;
        }
        uint64_t result = firmware_exit(image, key);
        // Success ends boot services for good. A downward-growing stack
        // starts one byte past the backing array. The first push moves down.
        if (!result) enter(record, sizeof *record, top);
        if (result != 0x8000000000000002) break; // only EFI_INVALID_PARAMETER can retry
    }
    // Firmware might already be partly shut down. Never return or enter.
    cpu_halt();
}
