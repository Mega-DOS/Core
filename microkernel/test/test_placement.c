// microkernel/test/test_placement.c  |  Exercise the public placement calculation on two Q35 maps.
//
// The fixtures preserve the measured UEFI descriptors. Boot code never runs
// in this test. See microkernel/docs/placement.md for the capture procedure.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include <assert.h>
#include <inttypes.h>
#include <stdio.h>
#include <string.h>
#include <md/microkernel/placement.h>

static const struct placement_range banks[] = {{0, 0x8000000}};
static const struct placement_range holes[] = {{0xa0000, 0x60000}};
static struct placement_workspace workspace;
// Both plans charge two frames for the working set and published results.
static_assert(sizeof workspace + sizeof(struct placement_result) <= 2 * PLACEMENT_PAGE);

struct fixture {
    const char *path;
    uint64_t ecam, acpi, warm;
    unsigned descriptors, available, retained;
};

static const struct fixture fixtures[] = {
    {"microkernel/test/fixtures/q35.map", 0xe0000000, 0x7e54000, 0x383000, 90, 19688, 13080},
    {"microkernel/test/fixtures/q35-utm.map", 0xb0000000, 0x7b6f000, 0x783000, 110, 22754, 10014},
};

static void expect_refusal(const struct placement_problem *problem) {
    struct placement_result result;
    unsigned char before[sizeof result];
    memset(&result, 0x5a, sizeof result);
    memcpy(before, &result, sizeof result);
    assert(!placement_plan(problem, &workspace, &result));
    assert(memcmp(before, &result, sizeof result) == 0);
}

// Split one conventional extent to record the warm caller's current owners.
static void reserve_transient(struct placement_map *map, struct placement_region *regions,
                              uint64_t base, uint64_t bytes) {
    for (size_t i = 0; i < map->region_count; ++i) {
        struct placement_region original = regions[i];
        uint64_t end = original.range.base + original.range.bytes;
        if (original.owner != PLACEMENT_AVAILABLE || base <= original.range.base
            || base + bytes >= end) continue;
        for (size_t j = map->region_count; j > i + 1; --j)
            regions[j + 1] = regions[j - 1];
        regions[i].range.bytes = base - original.range.base;
        regions[i + 1] = (struct placement_region){{base, bytes}, PLACEMENT_TRANSIENT};
        regions[i + 2] = (struct placement_region){{base + bytes, end - base - bytes}, original.owner};
        map->region_count += 2;
        return;
    }
    assert(false);
}

static void reject_cold_cases(struct placement_problem problem, struct placement_region *regions,
                              const struct fixture *fixture) {
    const struct placement_request refused[] = {
        {0xa0000, PLACEMENT_PAGE, true, 0, 0, PLACEMENT_READ},         // Strict hole
        {fixture->ecam, PLACEMENT_PAGE, true, 0, 0, PLACEMENT_READ},   // Device window
        {0xffc00000, PLACEMENT_PAGE, true, 0, 0, PLACEMENT_READ},      // Flash
        {fixture->acpi, PLACEMENT_PAGE, true, 0, 0, PLACEMENT_READ},   // Retained ACPI
        {0x7000, PLACEMENT_PAGE, true, 0, 0, PLACEMENT_READ},         // Below conservative Q35 floor
        {UINT64_MAX - 0xfff, 0x2000, true, 0, 0, PLACEMENT_READ},     // Wrapped end
        {0, (uint64_t)(fixture->available + 1) * PLACEMENT_PAGE, false, 0, 0, PLACEMENT_READ},
        {0x390000, PLACEMENT_PAGE, true, 0, 0, PLACEMENT_WRITE | PLACEMENT_EXECUTE},
    };
    for (size_t i = 0; i < sizeof refused / sizeof *refused; ++i) {
        struct placement_request requests[] = {
            {0x394000, PLACEMENT_PAGE, true, 0, 0, PLACEMENT_READ}, refused[i]
        };
        problem.requests = requests;
        problem.request_count = 2;
        expect_refusal(&problem);
    }
    const struct placement_request overlap[] = {
        {0x390000, 0x2000, true, 0, 0, PLACEMENT_READ},
        {0x391000, 0x1000, true, 0, 0, PLACEMENT_READ},
    };
    problem.requests = overlap;
    problem.request_count = 2;
    expect_refusal(&problem);

    problem.request_count = 1;
    struct placement_region first = regions[0];
    regions[0].range.bytes -= PLACEMENT_PAGE;
    expect_refusal(&problem);   // One omitted frame
    regions[0] = first;
    regions[0].range.bytes += PLACEMENT_PAGE;
    expect_refusal(&problem);   // A descriptor overlaps the next owner
    regions[0] = first;
    regions[0].range = (struct placement_range){UINT64_MAX - 0xfff, 0x2000};
    expect_refusal(&problem);   // A descriptor's end wraps
    regions[0] = first;
}

static void warm_map(const struct fixture *fixture, struct placement_map map,
                     struct placement_region *regions) {
    enum { OLD_HANDOFF = 5, SHARED_READER = 6, WORKSPACE = 8 };
    const unsigned copy = 0, transfer = 1, takeover = 2, retire_devices = 3, steady = 4;
    const unsigned rx = PLACEMENT_READ | PLACEMENT_EXECUTE;
    const unsigned rw = PLACEMENT_READ | PLACEMENT_WRITE;
    uint64_t base = fixture->warm;
    reserve_transient(&map, regions, base, 13 * PLACEMENT_PAGE);
    const struct placement_live live[] = {
        {{base,          0x1000}, transfer, rx},               // Active copy and jump code
        {{base + 0x1000, 0x2000}, copy, PLACEMENT_READ},        // Selected source bytes
        {{base + 0x3000, 0x2000}, takeover, rw},                // Stack through the switch
        {{base + 0x5000, 0x2000}, takeover, rw},                // Active translations
        {{base + 0x7000, 0x1000}, takeover, PLACEMENT_READ},    // Exception state
        [OLD_HANDOFF] = {{base + 0x8000, 0x1000}, retire_devices, PLACEMENT_READ},
        [SHARED_READER] = {{base + 0x8000, 0x1000}, takeover, PLACEMENT_READ},
        {{base + 0x9000, 0x2000}, retire_devices, rw},          // Device-reachable queue and buffer
        [WORKSPACE] = {{base + 0xb000, 0x2000}, copy, rw},
        {{fixture->acpi, 0x2000}, retire_devices, PLACEMENT_READ}, // External ACPI within retained RAM
    };
    const struct placement_request requests[] = {
        {0x390000, 0x8000, true, copy, steady, rx},
        {base + 0x1000, 0x2000, true, transfer, steady, rw},     // Reuse only after the copy
        {base + 0x8000, 0x1000, true, steady, steady, rw},       // Reuse after the final reader
        {0, 0x4000, false, transfer, steady, rw},               // Fresh bootstrap stack
        {0, 0x1000, false, transfer, steady, rw},               // New table root
        {0, 0x1000, false, transfer, steady, rw},               // New middle table
        {0, 0x1000, false, transfer, steady, rw},               // New leaf table
        {0, 0x1000, false, copy, retire_devices, rw},          // Fresh directory and payloads
    };
    struct placement_problem problem = {
        map, live, sizeof live / sizeof *live, requests, sizeof requests / sizeof *requests, steady + 1
    };
    struct placement_result result;
    assert(placement_plan(&problem, &workspace, &result));
    assert(result.physical[0] == 0x390000);
    assert(result.physical[1] == base + 0x1000 && result.physical[2] == base + 0x8000);
    if (fixture->warm == 0x383000) {
        assert(result.physical[3] == 0x398000 && result.physical[4] == 0x382000);
        assert(result.physical[5] == 0x38e000 && result.physical[6] == 0x38f000);
        assert(result.physical[7] == 0x39c000);
    } else {
        assert(result.physical[3] == 0x382000 && result.physical[4] == 0x386000);
        assert(result.physical[5] == 0x387000 && result.physical[6] == 0x388000);
        assert(result.physical[7] == 0x389000);
    }
    assert(result.installed == 32768 && result.retained == fixture->retained);
    assert(result.physical[7] != live[OLD_HANDOFF].range.base);
    assert(result.used[copy] == fixture->retained + 22);
    assert(result.used[transfer] == fixture->retained + 27);
    assert(result.used[takeover] == fixture->retained + 26);
    assert(result.used[retire_devices] == fixture->retained + 21);
    assert(result.used[steady] == fixture->retained + 18);
    assert(result.peak == result.used[transfer]);

    struct placement_live changed[sizeof live / sizeof *live];
    memcpy(changed, live, sizeof changed);
    changed[OLD_HANDOFF].rights = rx;
    changed[SHARED_READER].rights = rw;
    problem.live = changed;
    expect_refusal(&problem);

    memcpy(changed, live, sizeof changed);
    changed[WORKSPACE].range.bytes = PLACEMENT_PAGE;
    expect_refusal(&problem);   // One transient frame without a live owner

    problem.live = live;
    for (size_t i = 0; i < sizeof live / sizeof *live; ++i) {
        const struct placement_request premature = {
            live[i].range.base, PLACEMENT_PAGE, true, live[i].last, steady, rw
        };
        problem.requests = &premature;
        problem.request_count = 1;
        expect_refusal(&problem);   // The last-use phase still owns the frame
    }

    reserve_transient(&problem.map, regions, 0x391000, PLACEMENT_PAGE);
    struct placement_live blocked[sizeof live / sizeof *live + 1];
    memcpy(blocked, live, sizeof live);
    blocked[sizeof live / sizeof *live] = (struct placement_live){{0x391000, PLACEMENT_PAGE}, transfer, rw};
    problem.live = blocked;
    ++problem.live_count;
    problem.requests = requests;
    problem.request_count = sizeof requests / sizeof *requests;
    expect_refusal(&problem);   // A live reservation occupies the middle of the fixed kernel
}

static void measured_map(const struct fixture *fixture) {
    struct placement_range devices[] = {{fixture->ecam, 0x10000000}, {0xffc00000, 0x400000}};
    struct placement_region regions[128];
    size_t region_count = 0;
    unsigned descriptors = 0, windows = 0, image = 0;
    FILE *file = fopen(fixture->path, "r");
    assert(file);
    enum { EFI_RESERVED = 0, EFI_LOADER_CODE = 1, EFI_CONVENTIONAL = 7, EFI_MMIO = 11 };
    unsigned type;
    uint64_t base, frames, attributes;
    int fields;
    while ((fields = fscanf(file, "%x %" SCNx64 " %" SCNx64 " %" SCNx64,
                            &type, &base, &frames, &attributes)) == 4) {
        ++descriptors;
        if (base >= banks[0].bytes) {
            assert(windows < 2);
            assert(base == devices[windows].base && frames * PLACEMENT_PAGE == devices[windows].bytes);
            assert((windows == 0 && type == EFI_RESERVED) || (windows == 1 && type == EFI_MMIO));
            ++windows;
            continue;
        }
        if (type == EFI_LOADER_CODE) image += (unsigned)frames;
        assert(region_count < sizeof regions / sizeof *regions);
        bool conventional = type == EFI_CONVENTIONAL && base >= 0x100000 && attributes == 0xF;
        regions[region_count++] = (struct placement_region){
            {base, frames * PLACEMENT_PAGE}, conventional ? PLACEMENT_AVAILABLE : PLACEMENT_RETAINED
        };
    }
    assert(fields == EOF && !ferror(file));
    assert(fclose(file) == 0);
    assert(descriptors == fixture->descriptors && windows == 2 && image == 642);

    const struct placement_map map = {banks, holes, devices, 1, 1, 2, regions, region_count};
    const struct placement_request requests[] = {
        {0, 3 * PLACEMENT_PAGE, false, 0, 0, 0},         // A startup module
        {0x390000, 8 * PLACEMENT_PAGE, true, 0, 0, 0},   // Kernel image destination
        {0x3a0000, 2 * PLACEMENT_PAGE, true, 0, 0, 0},    // Fixed planner workspace above the floor
        {0, 4 * PLACEMENT_PAGE, false, 0, 0, 0},         // Bootstrap stack
        {0, PLACEMENT_PAGE, false, 0, 0, 0},             // Handoff directory
        {0, PLACEMENT_PAGE, false, 0, 0, 0},             // Translation root
        {0, PLACEMENT_PAGE, false, 0, 0, 0},             // Next table
        {0, PLACEMENT_PAGE, false, 0, 0, 0},             // Leaf table
    };
    struct placement_result result;
    const struct placement_problem problem = {.map = map, .requests = requests, .request_count = 8, .phases = 1};
    assert(placement_plan(&problem, &workspace, &result));
    assert(result.physical[0] == 0x382000 && result.physical[1] == 0x390000);
    assert(result.physical[2] == 0x3a0000 && result.physical[3] == 0x385000);
    assert(result.physical[4] == 0x389000);
    assert(result.physical[5] == 0x38a000 && result.physical[6] == 0x38b000 && result.physical[7] == 0x38c000);
    assert(result.installed == 32768);
    assert(result.retained == fixture->retained);
    assert(result.installed - result.peak == fixture->available - 21);
    reject_cold_cases(problem, regions, fixture);
    warm_map(fixture, map, regions);
}

static void separated_banks(void) {
    static const struct placement_range banks[] = {{0, 0x2000}, {UINT64_C(0x100000000), 0x7ffe000}};
    static const struct placement_region regions[] = {
        {{0, 0x2000}, PLACEMENT_AVAILABLE}, {{UINT64_C(0x100000000), 0x7ffe000}, PLACEMENT_AVAILABLE}
    };
    const struct placement_request floating = {0, 0x3000, false, 0, 0, PLACEMENT_READ};
    struct placement_problem problem = {
        .map = {.banks = banks, .bank_count = 2, .regions = regions, .region_count = 2},
        .requests = &floating, .request_count = 1, .phases = 1
    };
    struct placement_result result;
    assert(placement_plan(&problem, &workspace, &result));
    assert(result.installed == 32768 && result.peak == 3 && result.physical[0] == UINT64_C(0x100000000));
    const struct placement_request fixed = {0, 0x3000, true, 0, 0, PLACEMENT_READ};
    problem.requests = &fixed;
    expect_refusal(&problem);   // No destination can bridge the physical gap
}

int main(void) {
    for (size_t i = 0; i < sizeof fixtures / sizeof *fixtures; ++i)
        measured_map(&fixtures[i]);
    separated_banks();
    puts("placement: measured Q35 maps, warm lifetimes, refusals, and split banks");
}
