// microkernel/test/test_handoff.c  |  Exercise A4 and A5 wire checks on the host.
//
// Fixture physical addresses are data independent of host addresses.
// See microkernel/docs/handoff.md for the encoding and test scope.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <md/microkernel/handoff.h>

enum { HEADER_BYTES = 96, ENTRY_BYTES = 32, PAGE = 4096 };
enum { TEMPORARY_REGIONS = 5, TEMPORARY_BYTES = HEADER_BYTES + (TEMPORARY_REGIONS + 1) * ENTRY_BYTES };
static const uint64_t RAM = 0x70000000, HIGH_RAM = 0x170000000;
static const struct md_boot_span temporary_banks[] = {{0x70000000, 4 * PAGE}, {0x170000000, 2 * PAGE}};
static const struct md_boot_selection kernel_only[] = {{17, MD_BOOT_KERNEL}};
static const struct md_boot_requirements temporary_memory = {
    PAGE, temporary_banks, 2, MD_BOOT_TEMPORARY_KERNEL, kernel_only, 1
};

static void put_le(uint8_t *at, unsigned width, uint64_t value) {
    for (unsigned index = 0; index < width; ++index) {
        at[index] = (uint8_t)value;
        value >>= 8;
    }
}

static void prefix(uint8_t *record, const char *magic, uint16_t header_bytes, uint32_t bytes) {
    memset(record, 0, bytes);
    memcpy(record, magic, 4);
    put_le(record + 4, 2, 1);
    put_le(record + 6, 2, header_bytes);
    put_le(record + 8, 4, bytes);
}

static void header(uint8_t *record, uint32_t bytes, uint32_t regions, uint32_t modules,
                   uint16_t path, uint16_t flags) {
    prefix(record, "MDBH", HEADER_BYTES, bytes);
    put_le(record + 16, 4, regions);
    put_le(record + 20, 4, modules);
    put_le(record + 24, 2, path);
    put_le(record + 26, 2, flags);
}

static void region(uint8_t *at, uint64_t physical, uint64_t bytes, uint64_t address,
                   uint32_t owner, uint16_t kind, uint16_t rights) {
    put_le(at, 8, physical);
    put_le(at + 8, 8, bytes);
    put_le(at + 16, 8, address);
    put_le(at + 24, 4, owner);
    put_le(at + 28, 2, kind);
    put_le(at + 30, 2, rights);
}

static void module(uint8_t *at, uint32_t id, uint32_t role, uint64_t entry,
                   uint64_t recipe, uint64_t recipe_bytes) {
    put_le(at, 4, id);
    put_le(at + 4, 4, role);
    put_le(at + 8, 8, entry);
    put_le(at + 16, 8, recipe);
    put_le(at + 24, 8, recipe_bytes);
}

static void temporary_directory(uint8_t *record) {
    header(record, TEMPORARY_BYTES, 5, 1, 5, 8);
    put_le(record + 72, 8, RAM + PAGE + 0x200);
    put_le(record + 80, 8, 32);
    region(record + 96, RAM, PAGE, 0, 0, 2, 0);
    region(record + 128, RAM + PAGE, PAGE, 0, 0, 5, 0);
    region(record + 160, RAM + 2 * PAGE, PAGE, 0, 0, 4, 0);
    region(record + 192, RAM + 3 * PAGE, PAGE, RAM + 3 * PAGE, 17, 6, 5);
    region(record + 224, HIGH_RAM, 2 * PAGE, 0, 0, 1, 0);
    module(record + 256, 17, 1, RAM + 3 * PAGE + 0x60, 0, 0);
}

static void reads_deliberate_temporary_kernel(void) {
    alignas(8) uint8_t record[TEMPORARY_BYTES];
    temporary_directory(record);

    struct md_boot_directory directory;
    assert(md_boot_decode(record, sizeof record, RAM + PAGE, &temporary_memory, &directory));
    assert(directory.path == MD_BOOT_TEMPORARY_KERNEL && directory.flags == MD_BOOT_MONITOR_ARMED);
    assert(directory.region_count == 5 && directory.module_count == 1);
    assert(directory.platform.base == RAM + PAGE + 0x200 && directory.platform.bytes == 32);

    struct md_boot_module kernel;
    assert(md_boot_module_at(&directory, 0, &kernel));
    assert(kernel.id == 17 && kernel.role == MD_BOOT_KERNEL && kernel.entry == RAM + 3 * PAGE + 0x60);
    assert(kernel.recipe.base == 0 && kernel.recipe.bytes == 0);

    struct md_boot_region free_pages;
    assert(md_boot_region_at(&directory, 4, &free_pages));
    assert(free_pages.kind == MD_BOOT_FREE && free_pages.physical == HIGH_RAM && free_pages.bytes == 2 * PAGE);
    assert(!md_boot_module_at(&directory, 1, &kernel) && kernel.id == 17);
    assert(!md_boot_region_at(&directory, 5, &free_pages) && free_pages.physical == HIGH_RAM);
}

static void rejects(const uint8_t *record, size_t length, uint64_t physical,
                    const struct md_boot_requirements *memory) {
    struct md_boot_directory directory = {.path = 42};
    assert(!md_boot_decode(record, length, physical, memory, &directory));
    assert(directory.path == 42);
}

static void rejects_missing_modules_without_downgrade(void) {
    alignas(8) uint8_t record[TEMPORARY_BYTES];
    for (uint16_t path = 1; path <= 6; ++path) {
        if (path == 5)
            continue;
        temporary_directory(record);
        put_le(record + 24, 2, path);
        put_le(record + 26, 2, path == 4 ? 1 : path == 6 ? 8 : 0);
        if (path != 6) {
            put_le(record + 32, 8, 1);
            put_le(record + 40, 8, 3);
            put_le(record + 48, 8, 2);
            put_le(record + 56, 8, path == 3 ? 0 : 8);
            put_le(record + 64, 8, path == 2 ? 41 : 0);
        }
        struct md_boot_requirements required = temporary_memory;
        required.path = path;
        rejects(record, sizeof record, RAM + PAGE, &required);
    }

    temporary_directory(record);
    put_le(record + 26, 2, 0); // Temporary paths are always armed.
    rejects(record, sizeof record, RAM + PAGE, &temporary_memory);
    temporary_directory(record);
    put_le(record + 24, 2, 7);
    rejects(record, sizeof record, RAM + PAGE, &temporary_memory);
    temporary_directory(record);
    put_le(record + 26, 2, 8 | (1 << 5));
    rejects(record, sizeof record, RAM + PAGE, &temporary_memory);
    temporary_directory(record);
    put_le(record + 26, 2, 8 | 1); // Temporary is independent of a developer installation.
    rejects(record, sizeof record, RAM + PAGE, &temporary_memory);
    for (size_t offset = 32; offset <= 64; offset += 8) {
        temporary_directory(record);
        put_le(record + offset, 8, 1);
        rejects(record, sizeof record, RAM + PAGE, &temporary_memory);
    }
    temporary_directory(record);
    put_le(record + 28, 4, 1);
    rejects(record, sizeof record, RAM + PAGE, &temporary_memory);

    for (uint32_t id = 0; id < 2; ++id) {
        temporary_directory(record);
        module(record + 256, id, id ? 5 : 1, RAM + 3 * PAGE, 0, 0);
        rejects(record, sizeof record, RAM + PAGE, &temporary_memory);
    }
}

static void rejects_incomplete_or_unordered_ram(void) {
    alignas(8) uint8_t record[TEMPORARY_BYTES];
    struct md_boot_span banks[] = {{RAM, 4 * PAGE}, {HIGH_RAM, 2 * PAGE}};
    struct md_boot_requirements memory = temporary_memory;
    memory.banks = banks;

    temporary_directory(record);
    put_le(record + 224 + 8, 8, PAGE); // Omits the last frame of the second bank.
    rejects(record, sizeof record, RAM + PAGE, &memory);
    temporary_directory(record);
    put_le(record + 224, 8, HIGH_RAM - PAGE); // Includes the hole instead of RAM.
    rejects(record, sizeof record, RAM + PAGE, &memory);
    temporary_directory(record);
    put_le(record + 128, 8, RAM); // Covers an earlier frame twice.
    rejects(record, sizeof record, RAM + PAGE, &memory);
    temporary_directory(record);
    put_le(record + 192, 8, RAM + PAGE + 1);
    rejects(record, sizeof record, RAM + PAGE, &memory);
    temporary_directory(record);
    put_le(record + 224 + 8, 8, UINT64_MAX - HIGH_RAM + 1);
    rejects(record, sizeof record, RAM + PAGE, &memory);

    temporary_directory(record);
    banks[1].base = RAM + 2 * PAGE; // Independent input must also be sorted and disjoint.
    rejects(record, sizeof record, RAM + PAGE, &memory);
    banks[1].base = HIGH_RAM;
    banks[0].bytes = 0;
    rejects(record, sizeof record, RAM + PAGE, &memory);

    // Compare coverage even when the board lists touching RAM spans.
    const struct md_boot_span touching[] = {{RAM, 2 * PAGE}, {RAM + 2 * PAGE, 2 * PAGE},
                                          {HIGH_RAM, PAGE}, {HIGH_RAM + PAGE, PAGE}};
    memory.banks = touching;
    memory.bank_count = 4;
    struct md_boot_directory directory;
    assert(md_boot_decode(record, sizeof record, RAM + PAGE, &memory, &directory));
}

static void rejects_unusable_segments_and_entry(void) {
    alignas(8) uint8_t record[TEMPORARY_BYTES];
    struct {
        size_t offset;
        unsigned width;
        uint64_t value;
    } cases[] = {
        {160 + 28, 2, 2},               // Reclassify the only bootstrap stack.
        {224 + 28, 2, 4},               // Add a second bootstrap stack.
        {96 + 28, 2, 7},                // Unknown region kind.
        {96 + 24, 4, 17},               // A nonsegment has an owner.
        {96 + 16, 8, RAM},              // A nonsegment has a virtual address.
        {96 + 30, 2, 1},                // A nonsegment has rights.
        {192 + 24, 4, 0},               // A segment is unowned.
        {192 + 24, 4, 18},              // A segment names an absent module.
        {192 + 30, 2, 13},              // Unrecognized rights.
        {192 + 30, 2, 7},               // Writable and executable.
        {192 + 30, 2, 1},               // The entry is outside executable mappings.
        {192 + 16, 8, RAM + 3 * PAGE + 1}, // Misaligned virtual extent.
        {192 + 16, 8, RAM + 2 * PAGE},  // The kernel mapping is not identity.
        {256 + 8, 8, RAM + 4 * PAGE},   // Entry at the exclusive end of its segment.
    };
    for (size_t i = 0; i < sizeof cases / sizeof *cases; ++i) {
        temporary_directory(record);
        put_le(record + cases[i].offset, cases[i].width, cases[i].value);
        rejects(record, sizeof record, RAM + PAGE, &temporary_memory);
    }
}

enum { TRIAL_BYTES = 480, DRIVER_OFFSET = 416 };
static const uint64_t EXAMPLE_RAM = 0x40000000;
static const struct md_boot_span example_banks[] = {{0x40000000, 32768ull * PAGE}};
static const struct md_boot_selection selected[] = {{1, 1}, {2, 2}, {4, 4}, {3, 3}};
static const struct md_boot_requirements example_memory = {
    PAGE, example_banks, 1, MD_BOOT_TRIAL, selected, 4
};

// A4's proposed v1 wire example. These bytes can exercise the decoder
// and the encoders without describing any runnable image.
static void encode_boot_example(uint8_t *record) {
    const uint64_t handoff = EXAMPLE_RAM + PAGE;
    header(record, TRIAL_BYTES, 8, 4, 2, 0);
    put_le(record + 32, 8, 1);
    put_le(record + 40, 8, 3);
    put_le(record + 48, 8, 2);
    put_le(record + 56, 8, 8);
    put_le(record + 64, 8, 41);
    put_le(record + 72, 8, handoff + 0x200);
    put_le(record + 80, 8, 128);
    region(record + 96, EXAMPLE_RAM, PAGE, 0, 0, 2, 0);
    region(record + 128, handoff, PAGE, 0, 0, 5, 0);
    region(record + 160, EXAMPLE_RAM + 2 * PAGE, PAGE, 0, 0, 4, 0);
    for (uint32_t id = 1; id <= 4; ++id) {
        uint64_t physical = EXAMPLE_RAM + (id + 2) * PAGE;
        uint64_t entry = id == 1 ? physical : 0x10000;
        uint64_t recipe = id == 1 ? 0 : handoff + 0x300 + (id - 2) * 16;
        region(record + 160 + id * ENTRY_BYTES, physical, PAGE, entry, id, 6, 5);
        module(record + 320 + id * ENTRY_BYTES, id, id, entry, recipe, id == 1 ? 0 : 16);
    }
    region(record + 320, EXAMPLE_RAM + 7 * PAGE, 32761ull * PAGE, 0, 0, 1, 0);
}

static void rejects_unbounded_or_aliased_handoff_data(void) {
    alignas(8) uint8_t record[TEMPORARY_BYTES];
    temporary_directory(record);
    rejects(record, sizeof record, RAM + 2 * PAGE, &temporary_memory); // Directory is in the stack.
    temporary_directory(record);
    put_le(record + 72, 8, RAM + PAGE); // Platform data is on top of the directory.
    rejects(record, sizeof record, RAM + PAGE, &temporary_memory);
    temporary_directory(record);
    put_le(record + 72, 8, RAM + PAGE + 0x201);
    struct md_boot_directory directory;
    assert(md_boot_decode(record, sizeof record, RAM + PAGE, &temporary_memory, &directory));
    temporary_directory(record);
    put_le(record + 80, 8, PAGE);
    rejects(record, sizeof record, RAM + PAGE, &temporary_memory);
    temporary_directory(record);
    put_le(record + 80, 8, UINT64_MAX);
    rejects(record, sizeof record, RAM + PAGE, &temporary_memory);
    temporary_directory(record);
    put_le(record + 256 + 16, 8, RAM + PAGE + 0x300);
    put_le(record + 256 + 24, 8, 16); // Kernel never takes a user recipe.
    rejects(record, sizeof record, RAM + PAGE, &temporary_memory);

    alignas(8) uint8_t startup[TRIAL_BYTES];
    uint64_t handoff = EXAMPLE_RAM + PAGE;
    struct md_boot_requirements required = example_memory;
    required.path = MD_BOOT_TEMPORARY_STARTUP;
    encode_boot_example(startup);
    put_le(startup + 24, 2, 6);
    put_le(startup + 26, 2, 8);
    memset(startup + 32, 0, 5 * 8); // Convert only the fixture's selection to path 6.
    assert(md_boot_decode(startup, sizeof startup, handoff, &required, &directory));
    rejects(startup, sizeof startup, handoff, &example_memory); // Wrong selection.
    put_le(startup + DRIVER_OFFSET + 4, 4, 4); // Substituting a service cannot satisfy a driver.
    rejects(startup, sizeof startup, handoff, &required);
    put_le(startup + DRIVER_OFFSET + 4, 4, 3);

    // Different owners may use 0x10000. Give the initial process
    // another segment which aliases its own executable page instead.
    region(startup + 96, EXAMPLE_RAM, PAGE, 0x10000, 2, 6, 3);
    rejects(startup, sizeof startup, handoff, &required);
    put_le(startup + 96 + 16, 8, 0x11000);
    assert(md_boot_decode(startup, sizeof startup, handoff, &required, &directory));
    region(startup + 96, EXAMPLE_RAM, PAGE, 0, 0, 2, 0);

    // A syntactically complete startup may still omit the selected
    // driver. Remove its segment and entry, keeping all RAM covered.
    alignas(8) uint8_t short_set[TRIAL_BYTES - ENTRY_BYTES];
    memcpy(short_set, startup, 416);
    memcpy(short_set + 416, startup + 448, ENTRY_BYTES);
    put_le(short_set + 8, 4, sizeof short_set);
    put_le(short_set + 20, 4, 3);
    region(short_set + 256, EXAMPLE_RAM + 5 * PAGE, PAGE, 0, 0, 1, 0);
    rejects(short_set, sizeof short_set, handoff, &required);

    put_le(startup + DRIVER_OFFSET + 16, 8, handoff + 0x300); // Driver recipe aliases the initial process's.
    rejects(startup, sizeof startup, handoff, &required);
    put_le(startup + DRIVER_OFFSET + 16, 8, handoff + 0x200); // Driver recipe aliases the platform payload.
    rejects(startup, sizeof startup, handoff, &required);
    put_le(startup + DRIVER_OFFSET + 16, 8, handoff + 0x100); // Driver recipe aliases the directory.
    rejects(startup, sizeof startup, handoff, &required);
    put_le(startup + DRIVER_OFFSET + 16, 8, handoff + 0x341); // Unaligned opaque bytes, no overlap.
    assert(md_boot_decode(startup, sizeof startup, handoff, &required, &directory));
    put_le(startup + DRIVER_OFFSET + 16, 8, handoff + PAGE - 8); // Aligned, but crosses handoff data.
    rejects(startup, sizeof startup, handoff, &required);
    put_le(startup + DRIVER_OFFSET + 16, 8, 0);
    put_le(startup + DRIVER_OFFSET + 24, 8, 0); // Path 6 still needs every selected user's recipe.
    rejects(startup, sizeof startup, handoff, &required);
}

enum { LAUNCH_BYTES = 80 };
extern const uint8_t assembly_boot_example[TRIAL_BYTES];
extern const uint8_t assembly_launch_example[LAUNCH_BYTES];

static void encode_launch_example(uint8_t *record) {
    prefix(record, "MDLP", 48, LAUNCH_BYTES);
    put_le(record + 16, 8, 4ull * 1024 * 1024);
    put_le(record + 24, 8, 7ull * 1024 * 1024);
    put_le(record + 32, 4, 2);
    put_le(record + 48, 4, 1);
    put_le(record + 52, 4, 11);
    put_le(record + 56, 4, 1);
    put_le(record + 60, 4, 0x00010100);
    put_le(record + 64, 4, 2);
    put_le(record + 68, 4, 12);
    put_le(record + 72, 4, 2);
    put_le(record + 76, 4, 0x00080100);
}

static void independent_encodings_agree(void) {
    alignas(8) uint8_t boot[TRIAL_BYTES], launch[LAUNCH_BYTES];
    encode_boot_example(boot);
    encode_launch_example(launch);
    assert(memcmp(boot, assembly_boot_example, sizeof boot) == 0);
    assert(memcmp(launch, assembly_launch_example, sizeof launch) == 0);

    struct md_boot_directory directory;
    assert(md_boot_decode(boot, sizeof boot, EXAMPLE_RAM + PAGE, &example_memory, &directory));
    assert(directory.path == MD_BOOT_TRIAL && directory.attempt == 41 && directory.module_count == 4);
}

static void rejects_malformed_records(void) {
    alignas(8) uint8_t boot[TRIAL_BYTES + 8];
    const uint64_t handoff = EXAMPLE_RAM + PAGE;
    encode_boot_example(boot);
    for (size_t length = 0; length < TRIAL_BYTES; ++length)
        rejects(boot, length, handoff, &example_memory);
    rejects(boot, TRIAL_BYTES, handoff + 1, &example_memory);
    rejects(boot, sizeof boot, handoff, &example_memory);
    put_le(boot + 8, 4, sizeof boot); // Exact length in the prefix, excess table bytes.
    rejects(boot, sizeof boot, handoff, &example_memory);

    const size_t invalid[] = {0, 4, 6, 12, 16, 20, 384, 388};
    for (size_t index = 0; index < sizeof invalid / sizeof *invalid; ++index) {
        encode_boot_example(boot);
        boot[invalid[index]] = 0xff;
        rejects(boot, TRIAL_BYTES, handoff, &example_memory);
    }
    encode_boot_example(boot);
    put_le(boot + 384, 4, 1); // Two entries claim the same module identity.
    rejects(boot, TRIAL_BYTES, handoff, &example_memory);
    memmove(boot + 1, boot, TRIAL_BYTES);
    rejects(boot + 1, TRIAL_BYTES, handoff, &example_memory);

    alignas(8) uint8_t launch[LAUNCH_BYTES + 8];
    encode_launch_example(launch);
    assert(md_launch_stream_record_valid(launch, LAUNCH_BYTES));
    assert(md_launch_stream_record_valid(assembly_launch_example, LAUNCH_BYTES));
    for (size_t length = 0; length < LAUNCH_BYTES; ++length)
        assert(!md_launch_stream_record_valid(launch, length));
    put_le(launch + 8, 4, sizeof launch);
    assert(!md_launch_stream_record_valid(launch, sizeof launch));

    const size_t invalid_launch[] = {0, 4, 6, 12, 32, 36, 40, 48, 56, 60};
    for (size_t index = 0; index < sizeof invalid_launch / sizeof *invalid_launch; ++index) {
        encode_launch_example(launch);
        launch[invalid_launch[index]] = 0xff;
        assert(!md_launch_stream_record_valid(launch, LAUNCH_BYTES));
    }
    encode_launch_example(launch);
    put_le(launch + 52, 4, 0);
    assert(!md_launch_stream_record_valid(launch, LAUNCH_BYTES));
    encode_launch_example(launch);
    put_le(launch + 64, 4, 1);
    assert(!md_launch_stream_record_valid(launch, LAUNCH_BYTES));

    // One UTF-8 argument occupying four bytes of padding and content.
    encode_launch_example(launch);
    put_le(launch + 8, 4, sizeof launch);
    put_le(launch + 36, 4, 1);
    put_le(launch + 80, 4, 3);
    memcpy(launch + 84, "\xe2\x82\xac", 4);
    assert(md_launch_stream_record_valid(launch, sizeof launch));
    launch[87] = 1;
    assert(!md_launch_stream_record_valid(launch, sizeof launch));
    launch[87] = 0;
    launch[85] = 0;
    assert(!md_launch_stream_record_valid(launch, sizeof launch));
}

int main(void) {
    reads_deliberate_temporary_kernel();
    rejects_missing_modules_without_downgrade();
    rejects_incomplete_or_unordered_ram();
    rejects_unusable_segments_and_entry();
    rejects_unbounded_or_aliased_handoff_data();
    independent_encodings_agree();
    rejects_malformed_records();
    puts("A4 boot handoff and A5 launch record checks passed");
}
