// microkernel/include/public/md/microkernel/placement.h  |  Plan physical backing before transfer.
//
// The caller supplies the board profile and current ownership. The planner
// uses the reference machine's 128 MiB and 4 KiB frames. See microkernel/docs/placement.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

enum {
    PLACEMENT_PAGE = 4096,
    PLACEMENT_FRAMES = 32768,
    PLACEMENT_MAX_REQUESTS = 64,
    PLACEMENT_MAX_PHASES = 8,
};

struct placement_range { uint64_t base, bytes; };

// A transient frame requires at least one live claim. A retained frame
// remains occupied after any live claims over it expire.
enum placement_owner { PLACEMENT_AVAILABLE, PLACEMENT_RETAINED, PLACEMENT_TRANSIENT };

struct placement_region {
    struct placement_range range;
    enum placement_owner owner;
};

// Each range array is sorted and disjoint. Holes are inside banks,
// devices are outside banks, and regions cover exactly the RAM outside holes.
struct placement_map {
    const struct placement_range *banks, *holes, *devices;
    size_t bank_count, hole_count, device_count;
    const struct placement_region *regions;
    size_t region_count;
};

enum placement_rights { PLACEMENT_READ = 1, PLACEMENT_WRITE = 2, PLACEMENT_EXECUTE = 4 };

// All current claims start in phase zero. Rights describe a mapping or
// other access to the backing. Zero rights still reserve the frames.
struct placement_live {
    struct placement_range range;
    unsigned last, rights;
};

// The interval includes both first and last. Floating requests pass base zero.
struct placement_request {
    uint64_t base, bytes;
    bool fixed;
    unsigned first, last, rights;
};

struct placement_problem {
    struct placement_map map;
    const struct placement_live *live;
    size_t live_count;
    const struct placement_request *requests;
    size_t request_count;
    unsigned phases;
};

// Addresses are in request order. Frame counts are in phase order.
struct placement_result {
    uint64_t physical[PLACEMENT_MAX_REQUESTS];
    unsigned installed, retained, peak, used[PLACEMENT_MAX_PHASES];
};

struct placement_workspace {
    uint64_t occupied[PLACEMENT_FRAMES / 64];
    uint64_t staged[PLACEMENT_MAX_REQUESTS];
};

// Inputs, workspace, and result use separate storage. Failure leaves result
// unchanged. Success writes the requested addresses, phase counts, and totals.
bool placement_plan(const struct placement_problem *problem,
                    struct placement_workspace *workspace, struct placement_result *result);
