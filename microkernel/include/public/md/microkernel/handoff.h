// microkernel/include/public/md/microkernel/handoff.h  |  Inspect an A4 boot directory.
//
// Pass the adapter's RAM spans and target page size alongside the exact
// mapped record. See microkernel/docs/handoff.md for what decoding proves.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

enum md_boot_path {
    MD_BOOT_ACCEPTED = 1, MD_BOOT_TRIAL, MD_BOOT_RECOVERY, MD_BOOT_DEVELOPER,
    MD_BOOT_TEMPORARY_KERNEL, MD_BOOT_TEMPORARY_STARTUP,
};

enum md_boot_flag {
    MD_BOOT_DEVELOPER_INSTALLATION = 1 << 0,
    MD_BOOT_REDUCED_PROTECTION = 1 << 1,
    MD_BOOT_WATCHDOG_ARMED = 1 << 2,
    MD_BOOT_MONITOR_ARMED = 1 << 3,
    MD_BOOT_MONITOR_ORIGIN = 1 << 4,
};

enum md_boot_region_kind {
    MD_BOOT_FREE = 1, MD_BOOT_RESERVED, MD_BOOT_LOADER_WORKSPACE,
    MD_BOOT_BOOTSTRAP_STACK, MD_BOOT_HANDOFF_DATA, MD_BOOT_MODULE_SEGMENT,
};

enum md_boot_right {
    MD_BOOT_READ = 1 << 0, MD_BOOT_WRITE = 1 << 1, MD_BOOT_EXECUTE = 1 << 2,
};

enum md_boot_module_role {
    MD_BOOT_KERNEL = 1, MD_BOOT_INITIAL_PROCESS, MD_BOOT_DRIVER, MD_BOOT_SERVICE,
};

struct md_boot_span {
    uint64_t base, bytes;
};

// Independent selection, never derived from a possibly incomplete record.
struct md_boot_selection {
    uint32_t id, role;
};

struct md_boot_requirements {
    uint64_t page_bytes;
    const struct md_boot_span *banks;
    size_t bank_count;
    uint16_t path;
    const struct md_boot_selection *modules;
    size_t module_count;
};

struct md_boot_region {
    uint64_t physical, bytes, virtual_address;
    uint32_t owner;
    uint16_t kind, rights;
};

struct md_boot_module {
    uint32_t id, role;
    uint64_t entry;
    struct md_boot_span recipe;
};

struct md_boot_directory {
    const uint8_t *record;
    uint32_t region_count, module_count;
    uint16_t path, flags;
    uint32_t reason;
    uint64_t installation, policy_generation, image, checkpoint, attempt;
    struct md_boot_span platform;
    uint64_t watchdog_deadline;
};

// On failure leave *directory unchanged. On success it borrows record.
// Keep the bytes mapped and immutable while using the directory and its tables.
bool md_boot_decode(const void *record, size_t length, uint64_t physical,
                    const struct md_boot_requirements *memory, struct md_boot_directory *directory);

// Use a directory obtained from md_boot_decode. An out-of-range index
// returns false and leaves the output untouched.
bool md_boot_region_at(const struct md_boot_directory *directory, size_t index,
                       struct md_boot_region *region);
bool md_boot_module_at(const struct md_boot_directory *directory, size_t index,
                       struct md_boot_module *module);

// Check the A5 wire shape for the three standard stream roles, their
// proposed interface views and UTF-8 arguments. Job and grant authority
// are checked by the launch service against its live state.
bool md_launch_stream_record_valid(const void *record, size_t length);
