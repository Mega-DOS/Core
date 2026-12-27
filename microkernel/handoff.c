// microkernel/handoff.c  |  Validate and read the A4 boot directory.
//
// Decode explicitly sized little-endian fields from caller-owned bytes.
// Physical addresses are values. See microkernel/docs/handoff.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include <md/microkernel/handoff.h>

enum { HEADER_BYTES = 96, ENTRY_BYTES = 32, MAX_RECORD_BYTES = 65536 };

static uint16_t read16(const uint8_t *at) {
    return (uint16_t)at[0] | (uint16_t)at[1] << 8;
}

static uint32_t read32(const uint8_t *at) {
    return (uint32_t)read16(at) | (uint32_t)read16(at + 2) << 16;
}

static uint64_t read64(const uint8_t *at) {
    return (uint64_t)read32(at) | (uint64_t)read32(at + 4) << 32;
}

static bool header_valid(const uint8_t *record, size_t length, uint32_t magic, size_t header_bytes) {
    return record && length >= header_bytes && length <= MAX_RECORD_BYTES &&
           ((uintptr_t)record & 7) == 0 && read32(record) == magic && read16(record + 4) == 1 &&
           read16(record + 6) == header_bytes && read32(record + 8) == length && read32(record + 12) == 0;
}

bool md_boot_region_at(const struct md_boot_directory *directory, size_t index,
                       struct md_boot_region *region) {
    if (index >= directory->region_count)
        return false;
    const uint8_t *at = directory->record + HEADER_BYTES + index * ENTRY_BYTES;
    *region = (struct md_boot_region){
        .physical = read64(at), .bytes = read64(at + 8), .virtual_address = read64(at + 16),
        .owner = read32(at + 24), .kind = read16(at + 28), .rights = read16(at + 30),
    };
    return true;
}

bool md_boot_module_at(const struct md_boot_directory *directory, size_t index,
                       struct md_boot_module *module) {
    if (index >= directory->module_count)
        return false;
    const uint8_t *at = directory->record + HEADER_BYTES + (directory->region_count + index) * ENTRY_BYTES;
    *module = (struct md_boot_module){
        .id = read32(at), .role = read32(at + 4), .entry = read64(at + 8),
        .recipe = {read64(at + 16), read64(at + 24)},
    };
    return true;
}

static bool validate_path(const struct md_boot_directory *directory) {
    const unsigned known_flags = MD_BOOT_DEVELOPER_INSTALLATION | MD_BOOT_REDUCED_PROTECTION |
        MD_BOOT_WATCHDOG_ARMED | MD_BOOT_MONITOR_ARMED | MD_BOOT_MONITOR_ORIGIN;
    uint16_t path = directory->path;
    uint16_t flags = directory->flags;
    if (path < MD_BOOT_ACCEPTED || path > MD_BOOT_TEMPORARY_STARTUP ||
        (flags & ~known_flags) || directory->reason > 6 ||
        ((flags & MD_BOOT_WATCHDOG_ARMED) != 0) != (directory->watchdog_deadline != 0))
        return false;

    if (path >= MD_BOOT_TEMPORARY_KERNEL)
        return (flags & MD_BOOT_MONITOR_ARMED) && !(flags & MD_BOOT_DEVELOPER_INSTALLATION) &&
               !directory->reason && !directory->installation && !directory->policy_generation &&
               !directory->image && !directory->checkpoint && !directory->attempt;

    if (flags & MD_BOOT_MONITOR_ORIGIN)
        return false;
    if ((path == MD_BOOT_DEVELOPER || (flags & MD_BOOT_MONITOR_ARMED)) &&
        !(flags & MD_BOOT_DEVELOPER_INSTALLATION))
        return false;
    if (path == MD_BOOT_RECOVERY && (!directory->image || directory->checkpoint))
        return false;
    return (path == MD_BOOT_TRIAL) == (directory->attempt != 0);
}

static bool validate_inventory(const struct md_boot_directory *directory,
                               const struct md_boot_requirements *required) {
    if (!required->modules || required->path != directory->path ||
        required->module_count != directory->module_count)
        return false;
    size_t kernels = 0, initial = 0;
    for (size_t index = 0; index < directory->module_count; ++index) {
        struct md_boot_module module;
        md_boot_module_at(directory, index, &module);
        if (!module.id || module.role < MD_BOOT_KERNEL || module.role > MD_BOOT_SERVICE)
            return false;
        for (size_t prior = 0; prior < index; ++prior) {
            struct md_boot_module earlier;
            md_boot_module_at(directory, prior, &earlier);
            if (earlier.id == module.id)
                return false;
        }
        // Match an unordered set. Equality of counts and unique decoded
        // IDs also exclude duplicate or missing selections in the caller.
        bool selected = false;
        for (size_t i = 0; i < required->module_count; ++i)
            if (required->modules[i].id == module.id && required->modules[i].role == module.role)
                selected = true;
        if (!selected)
            return false;
        kernels += module.role == MD_BOOT_KERNEL;
        initial += module.role == MD_BOOT_INITIAL_PROCESS;
    }

    if (directory->path == MD_BOOT_TEMPORARY_KERNEL)
        return kernels == 1 && directory->module_count == 1;
    return kernels == 1 && initial == 1;
}

static bool page_range(uint64_t base, uint64_t bytes, uint64_t page_mask) {
    return bytes && !((base | bytes) & page_mask) && bytes <= UINT64_MAX - base;
}

static bool validate_ram(const struct md_boot_requirements *memory, const struct md_boot_directory *directory) {
    uint64_t page = memory->page_bytes;
    if (!page || (page & (page - 1)) || !memory->banks || !memory->bank_count)
        return false;

    const struct md_boot_span *banks = memory->banks;
    uint64_t end = 0;
    for (size_t index = 0; index < memory->bank_count; ++index) {
        if (banks[index].base < end || !page_range(banks[index].base, banks[index].bytes, page - 1))
            return false;
        end = banks[index].base + banks[index].bytes;
    }

    // Walk both inventories together. A region can cross touching banks
    // but must stop before any gap in the board's inventory.
    size_t bank = 0;
    uint64_t next = banks[0].base;
    for (size_t index = 0; index < directory->region_count; ++index) {
        struct md_boot_region region;
        md_boot_region_at(directory, index, &region);
        if (bank == memory->bank_count || region.physical != next ||
            !page_range(region.physical, region.bytes, page - 1))
            return false;

        uint64_t stop = region.physical + region.bytes;
        next = stop;
        while (bank < memory->bank_count) {
            uint64_t bank_end = banks[bank].base + banks[bank].bytes;
            if (stop < bank_end)
                break;
            ++bank;
            if (bank < memory->bank_count)
                next = banks[bank].base;
            if (stop == bank_end)
                break;
            if (bank == memory->bank_count || next != bank_end)
                return false;
            next = stop;
        }
    }
    return bank == memory->bank_count;
}

// Both ranges have already passed the wraparound check.
static bool overlap(struct md_boot_span a, struct md_boot_span b) {
    return a.base < b.base + b.bytes && b.base < a.base + a.bytes;
}

static bool validate_regions(const struct md_boot_directory *directory, uint64_t page_mask) {
    size_t stacks = 0, segments = 0;
    for (size_t index = 0; index < directory->region_count; ++index) {
        struct md_boot_region region;
        md_boot_region_at(directory, index, &region);
        if (region.kind < MD_BOOT_FREE || region.kind > MD_BOOT_MODULE_SEGMENT)
            return false;
        if (region.kind != MD_BOOT_MODULE_SEGMENT) {
            if (region.owner || region.virtual_address || region.rights)
                return false;
            stacks += region.kind == MD_BOOT_BOOTSTRAP_STACK;
            continue;
        }

        const unsigned known_rights = MD_BOOT_READ | MD_BOOT_WRITE | MD_BOOT_EXECUTE;
        const unsigned write_execute = MD_BOOT_WRITE | MD_BOOT_EXECUTE;
        if (!region.owner || !page_range(region.virtual_address, region.bytes, page_mask) ||
            (region.rights & ~known_rights) || (region.rights & write_execute) == write_execute)
            return false;
        // The same virtual page can appear in separate user address
        // spaces. Within one module each page needs one backing.
        for (size_t prior = 0; prior < index; ++prior) {
            struct md_boot_region other;
            md_boot_region_at(directory, prior, &other);
            if (other.owner == region.owner &&
                overlap((struct md_boot_span){region.virtual_address, region.bytes},
                        (struct md_boot_span){other.virtual_address, other.bytes}))
                return false;
        }
        ++segments;
    }

    // The module IDs are already unique. Count each matched segment once
    // and require all segments to match, even ones with no entry points.
    size_t owned_segments = 0;
    for (size_t index = 0; index < directory->module_count; ++index) {
        struct md_boot_module module;
        md_boot_module_at(directory, index, &module);
        bool executable_entry = false;
        for (size_t r = 0; r < directory->region_count; ++r) {
            struct md_boot_region region;
            md_boot_region_at(directory, r, &region);
            if (region.owner != module.id)
                continue;
            ++owned_segments;
            if (module.role == MD_BOOT_KERNEL && region.virtual_address != region.physical)
                return false;
            if ((region.rights & MD_BOOT_EXECUTE) && module.entry >= region.virtual_address &&
                module.entry - region.virtual_address < region.bytes)
                executable_entry = true;
        }
        if (!executable_entry)
            return false;
    }
    return stacks == 1 && segments == owned_segments;
}

static bool handoff_span(const struct md_boot_directory *directory, struct md_boot_span span) {
    if (!span.bytes || span.bytes > UINT64_MAX - span.base)
        return false;
    uint64_t start = span.base, end = span.base + span.bytes;
    for (size_t index = 0; index < directory->region_count; ++index) {
        struct md_boot_region region;
        md_boot_region_at(directory, index, &region);
        uint64_t limit = region.physical + region.bytes;
        if (limit <= start)
            continue;
        if (start < region.physical || region.kind != MD_BOOT_HANDOFF_DATA)
            return false;
        if (end <= limit)
            return true;
        start = limit;
    }
    return false;
}

static bool validate_payloads(const struct md_boot_directory *directory, struct md_boot_span record) {
    struct md_boot_span platform = directory->platform;
    if (!handoff_span(directory, record) || !handoff_span(directory, platform) || overlap(record, platform))
        return false;
    for (size_t index = 0; index < directory->module_count; ++index) {
        struct md_boot_module module;
        md_boot_module_at(directory, index, &module);
        struct md_boot_span recipe = module.recipe;
        if (module.role == MD_BOOT_KERNEL) {
            if (recipe.base || recipe.bytes)
                return false;
            continue;
        }
        if (!handoff_span(directory, recipe) || overlap(recipe, record) || overlap(recipe, platform))
            return false;
        for (size_t prior = 0; prior < index; ++prior) {
            struct md_boot_module earlier;
            md_boot_module_at(directory, prior, &earlier);
            if (earlier.recipe.bytes && overlap(recipe, earlier.recipe))
                return false;
        }
    }
    return true;
}

static void read_boot_header(const uint8_t *record, struct md_boot_directory *directory) {
    *directory = (struct md_boot_directory) {
        .record = record, .region_count = read32(record + 16), .module_count = read32(record + 20),
        .path = read16(record + 24), .flags = read16(record + 26), .reason = read32(record + 28),
        .installation = read64(record + 32), .policy_generation = read64(record + 40),
        .image = read64(record + 48), .checkpoint = read64(record + 56), .attempt = read64(record + 64),
        .platform = {read64(record + 72), read64(record + 80)}, .watchdog_deadline = read64(record + 88),
    };
}

bool md_boot_decode(const void *bytes, size_t length, uint64_t physical,
                    const struct md_boot_requirements *memory, struct md_boot_directory *directory) {
    const uint8_t *record = bytes;
    if (!directory || !memory || (physical & 7) ||
        !header_valid(record, length, UINT32_C(0x4842444d), HEADER_BYTES)) // MDBH
        return false;

    struct md_boot_directory decoded;
    read_boot_header(record, &decoded);

    size_t remaining = length - HEADER_BYTES;
    if (decoded.region_count > remaining / ENTRY_BYTES)
        return false;
    remaining -= decoded.region_count * ENTRY_BYTES;
    if (decoded.module_count != remaining / ENTRY_BYTES || remaining % ENTRY_BYTES)
        return false;

    if (!validate_path(&decoded) || !validate_inventory(&decoded, memory) || !validate_ram(memory, &decoded) ||
        !validate_regions(&decoded, memory->page_bytes - 1) ||
        !validate_payloads(&decoded, (struct md_boot_span){physical, length}))
        return false;
    // Decode into the caller's view after every check. A whole-structure
    // copy can introduce a runtime memcpy on the freestanding Arm target.
    read_boot_header(record, directory);
    return true;
}

static bool nul_free_utf8(const uint8_t *at, size_t bytes) {
    while (bytes) {
        unsigned first = *at++;
        --bytes;
        if (!first)
            return false;
        if (first < 0x80)
            continue;
        if (first < 0xc2 || first > 0xf4)
            return false;

        size_t tail = first < 0xe0 ? 1 : first < 0xf0 ? 2 : 3;
        if (tail > bytes)
            return false;
        // The first continuation byte excludes overlong encodings, surrogate
        // code points and scalars above U+10FFFF.
        unsigned low = 0x80, high = 0xbf;
        if (first == 0xe0) low = 0xa0;
        if (first == 0xf0) low = 0x90;
        if (first == 0xed) high = 0x9f;
        if (first == 0xf4) high = 0x8f;
        if (*at < low || *at > high)
            return false;
        for (size_t index = 1; index < tail; ++index)
            if ((at[index] & 0xc0) != 0x80)
                return false;
        at += tail;
        bytes -= tail;
    }
    return true;
}

static bool stream_view_valid(uint32_t flags) {
    // A5 allows delegation in bit 0 and reserves bits 1..7. The next
    // byte names a descriptor. Its high half-word selects interfaces.
    // Descriptor 1 offers Readable v1/v2, Seekable v1 and Writable v1.
    uint32_t descriptor = (flags >> 8) & 0xff, optional = flags >> 16;
    if (flags & 0xfe)
        return false;
    if (descriptor == 0)
        return optional == 0;
    return descriptor == 1 && optional <= 0xf;
}

bool md_launch_stream_record_valid(const void *bytes, size_t length) {
    enum { LAUNCH_HEADER_BYTES = 48, GRANT_BYTES = 16 };
    const uint8_t *record = bytes;
    if (!header_valid(record, length, UINT32_C(0x504c444d), LAUNCH_HEADER_BYTES) || // MDLP
        read64(record + 16) > read64(record + 24) || read64(record + 40))
        return false;

    size_t remaining = length - LAUNCH_HEADER_BYTES;
    uint32_t grants = read32(record + 32), arguments = read32(record + 36);
    if (grants > remaining / GRANT_BYTES || grants > 3)
        return false;

    const uint8_t *at = record + LAUNCH_HEADER_BYTES;
    unsigned roles = 0;
    for (size_t index = 0; index < grants; ++index, at += GRANT_BYTES) {
        uint32_t role = read32(at), handle = read32(at + 4), rights = read32(at + 8);
        if (role < 1 || role > 3 || !handle || (rights & ~3u) || !stream_view_valid(read32(at + 12)))
            return false;
        // Role 1 is input. Roles 2 and 3 are output and diagnostics.
        enum { INPUT = 1, READ_RIGHT = 1, WRITE_RIGHT = 2 };
        unsigned required = role == INPUT ? READ_RIGHT : WRITE_RIGHT;
        if ((roles & (1u << role)) || !(rights & required))
            return false;
        roles |= 1u << role;
    }
    remaining -= grants * GRANT_BYTES;
    if (arguments > remaining / 4)
        return false;

    for (size_t index = 0; index < arguments; ++index) {
        if (remaining < 4)
            return false;
        size_t argument_bytes = read32(at);
        at += 4;
        remaining -= 4;
        if (argument_bytes > remaining || !nul_free_utf8(at, argument_bytes))
            return false;
        size_t padded = (argument_bytes + 3) & ~(size_t)3;
        if (padded > remaining)
            return false;
        for (size_t padding = argument_bytes; padding < padded; ++padding)
            if (at[padding])
                return false;
        at += padded;
        remaining -= padded;
    }
    return remaining == 0;
}
