// microkernel/placement.c  |  Plan placement from current physical ownership.
//
// The caller supplies platform ranges and backing lifetimes. This calculation
// runs before transfer. See microkernel/docs/placement.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include <md/microkernel/placement.h>

static bool valid_range(struct placement_range range) {
    return range.bytes && !((range.base | range.bytes) % PLACEMENT_PAGE)
        && range.bytes <= UINT64_MAX - range.base;
}

static bool sorted_ranges(const struct placement_range *ranges, size_t count) {
    if (count && !ranges) return false;
    uint64_t end = 0;
    for (size_t i = 0; i < count; ++i) {
        struct placement_range range = ranges[i];
        if (!valid_range(range) || range.base < end) return false;
        end = range.base + range.bytes;
    }
    return true;
}

static bool overlaps(struct placement_range a, struct placement_range b) {
    return a.base < b.base + b.bytes && b.base < a.base + a.bytes;
}

// Give each bank its own consecutive bitmap indices. Physical gaps do
// not consume bits and cannot be crossed by a contiguous placement.
static unsigned locate(const struct placement_map *map, struct placement_range range) {
    unsigned start = 0;
    for (size_t i = 0; i < map->bank_count; ++i) {
        struct placement_range bank = map->banks[i];
        if (range.base >= bank.base && range.base + range.bytes <= bank.base + bank.bytes)
            return start + (unsigned)((range.base - bank.base) / PLACEMENT_PAGE);
        start += (unsigned)(bank.bytes / PLACEMENT_PAGE);
    }
    return PLACEMENT_FRAMES;
}

static bool validate_map(const struct placement_map *map) {
    if (!map->regions || !sorted_ranges(map->banks, map->bank_count)
        || !sorted_ranges(map->holes, map->hole_count)
        || !sorted_ranges(map->devices, map->device_count)) return false;

    uint64_t total = 0;
    for (size_t i = 0; i < map->bank_count; ++i) {
        struct placement_range bank = map->banks[i];
        if (bank.bytes / PLACEMENT_PAGE > PLACEMENT_FRAMES - total) return false;
        total += bank.bytes / PLACEMENT_PAGE;
        for (size_t j = 0; j < map->device_count; ++j)
            if (overlaps(bank, map->devices[j])) return false;
    }
    if (total != PLACEMENT_FRAMES) return false;

    unsigned covered = 0;
    for (size_t i = 0; i < map->hole_count; ++i) {
        struct placement_range hole = map->holes[i];
        if (locate(map, hole) == PLACEMENT_FRAMES) return false;
        covered += (unsigned)(hole.bytes / PLACEMENT_PAGE);
    }

    uint64_t end = 0;
    for (size_t i = 0; i < map->region_count; ++i) {
        struct placement_region region = map->regions[i];
        if (!valid_range(region.range) || region.range.base < end
            || locate(map, region.range) == PLACEMENT_FRAMES
            || (region.owner != PLACEMENT_AVAILABLE && region.owner != PLACEMENT_RETAINED
                && region.owner != PLACEMENT_TRANSIENT))
            return false;
        for (size_t j = 0; j < map->hole_count; ++j)
            if (overlaps(region.range, map->holes[j])) return false;
        covered += (unsigned)(region.range.bytes / PLACEMENT_PAGE);
        end = region.range.base + region.range.bytes;
    }
    // Validated RAM subsets are disjoint. Equality proves no frame was omitted.
    return covered == total;
}

static bool occupied(const struct placement_workspace *workspace, unsigned frame) {
    return workspace->occupied[frame / 64] & (UINT64_C(1) << (frame % 64));
}

static void mark(struct placement_workspace *workspace, unsigned first, unsigned frames) {
    for (unsigned i = first; i < first + frames; ++i)
        workspace->occupied[i / 64] |= UINT64_C(1) << (i % 64);
}

static void clear(struct placement_workspace *workspace) {
    for (unsigned i = 0; i < PLACEMENT_FRAMES / 64; ++i)
        workspace->occupied[i] = 0;
}

static void mark_range(const struct placement_map *map, struct placement_workspace *workspace,
                       struct placement_range range) {
    mark(workspace, locate(map, range), (unsigned)(range.bytes / PLACEMENT_PAGE));
}

static unsigned mark_retained(const struct placement_map *map, struct placement_workspace *workspace) {
    clear(workspace);
    unsigned retained = 0;
    for (size_t i = 0; i < map->hole_count; ++i) {
        struct placement_range hole = map->holes[i];
        unsigned frames = (unsigned)(hole.bytes / PLACEMENT_PAGE);
        mark(workspace, locate(map, hole), frames);
        retained += frames;
    }
    for (size_t i = 0; i < map->region_count; ++i) {
        struct placement_region region = map->regions[i];
        if (region.owner == PLACEMENT_RETAINED) {
            unsigned frames = (unsigned)(region.range.bytes / PLACEMENT_PAGE);
            mark(workspace, locate(map, region.range), frames);
            retained += frames;
        }
    }
    return retained;
}

static bool unoccupied(const struct placement_workspace *workspace, unsigned first, unsigned frames) {
    for (unsigned i = first; i < first + frames; ++i)
        if (occupied(workspace, i)) return false;
    return true;
}

static bool first_fit(const struct placement_map *map, const struct placement_workspace *workspace,
                      unsigned frames, uint64_t *base) {
    unsigned start = 0;
    for (size_t i = 0; i < map->bank_count; ++i) {
        struct placement_range bank = map->banks[i];
        unsigned count = (unsigned)(bank.bytes / PLACEMENT_PAGE);
        unsigned run = 0;
        for (unsigned j = 0; j < count; ++j) {
            run = occupied(workspace, start + j) ? 0 : run + 1;
            if (run == frames) {
                *base = bank.base + (uint64_t)(j + 1 - frames) * PLACEMENT_PAGE;
                return true;
            }
        }
        start += count;
    }
    return false;
}

static bool valid_rights(unsigned rights) {
    const unsigned wx = PLACEMENT_WRITE | PLACEMENT_EXECUTE;
    return !(rights & ~(PLACEMENT_READ | wx)) && (rights & wx) != wx;
}

static bool validate_live(const struct placement_problem *problem, struct placement_workspace *workspace) {
    const struct placement_map *map = &problem->map;
    clear(workspace);
    for (size_t i = 0; i < problem->live_count; ++i) {
        struct placement_live live = problem->live[i];
        if (!valid_range(live.range) || live.last >= problem->phases || !valid_rights(live.rights)
            || locate(map, live.range) == PLACEMENT_FRAMES) return false;
        // All these mappings coexist initially. Check the union of rights
        // for any shared backing, including aliases at different virtual addresses.
        for (size_t j = 0; j < i; ++j) {
            struct placement_live prior = problem->live[j];
            if (overlaps(live.range, prior.range) && !valid_rights(live.rights | prior.rights)) return false;
        }
        for (size_t j = 0; j < map->hole_count; ++j)
            if (overlaps(live.range, map->holes[j])) return false;
        for (size_t j = 0; j < map->region_count; ++j)
            if (map->regions[j].owner == PLACEMENT_AVAILABLE && overlaps(live.range, map->regions[j].range))
                return false;
        mark_range(map, workspace, live.range);
    }
    for (size_t i = 0; i < map->region_count; ++i) {
        struct placement_region region = map->regions[i];
        if (region.owner != PLACEMENT_TRANSIENT) continue;
        unsigned first = locate(map, region.range);
        unsigned end = first + (unsigned)(region.range.bytes / PLACEMENT_PAGE);
        for (unsigned frame = first; frame < end; ++frame)
            if (!occupied(workspace, frame)) return false;
    }
    return true;
}

static void mark_live(const struct placement_problem *problem, struct placement_workspace *workspace,
                      unsigned phase) {
    for (size_t i = 0; i < problem->live_count; ++i)
        if (problem->live[i].last >= phase) mark_range(&problem->map, workspace, problem->live[i].range);
}

static bool place_request(const struct placement_problem *problem, struct placement_workspace *workspace,
                          size_t index) {
    struct placement_request request = problem->requests[index];
    struct placement_range range = {request.base, request.bytes};
    unsigned frames = (unsigned)(range.bytes / PLACEMENT_PAGE);

    mark_retained(&problem->map, workspace);
    // Old users are all live at phase zero. Any that can block this
    // destination are still present when its lifetime begins.
    mark_live(problem, workspace, request.first);

    for (size_t i = 0; i < problem->request_count; ++i) {
        struct placement_request prior = problem->requests[i];
        // Every fixed address has priority, even one used in a future phase.
        bool placed = (i < index && prior.fixed == request.fixed) || (prior.fixed && !request.fixed);
        if (placed && prior.first <= request.last && request.first <= prior.last)
            mark_range(&problem->map, workspace, (struct placement_range){workspace->staged[i], prior.bytes});
    }

    if (request.fixed) {
        unsigned first = locate(&problem->map, range);
        if (first == PLACEMENT_FRAMES || !unoccupied(workspace, first, frames)) return false;
    } else if (!first_fit(&problem->map, workspace, frames, &range.base)) {
        return false;
    }
    workspace->staged[index] = range.base;
    return true;
}

static void publish(const struct placement_problem *problem, struct placement_workspace *workspace,
                    struct placement_result *result) {
    result->installed = PLACEMENT_FRAMES;
    result->peak = 0;
    for (size_t i = 0; i < problem->request_count; ++i)
        result->physical[i] = workspace->staged[i];

    for (unsigned phase = 0; phase < problem->phases; ++phase) {
        result->retained = mark_retained(&problem->map, workspace);
        mark_live(problem, workspace, phase);
        for (size_t i = 0; i < problem->request_count; ++i) {
            struct placement_request request = problem->requests[i];
            if (request.first <= phase && phase <= request.last)
                mark_range(&problem->map, workspace, (struct placement_range){workspace->staged[i], request.bytes});
        }

        unsigned used = 0;
        for (unsigned frame = 0; frame < PLACEMENT_FRAMES; ++frame)
            used += occupied(workspace, frame);
        result->used[phase] = used;
        if (result->peak < used) result->peak = used;
    }
}

bool placement_plan(const struct placement_problem *problem,
                    struct placement_workspace *workspace, struct placement_result *result) {
    if (!problem || !workspace || !result || (problem->request_count && !problem->requests)
        || (problem->live_count && !problem->live) || problem->request_count > PLACEMENT_MAX_REQUESTS
        || !problem->phases || problem->phases > PLACEMENT_MAX_PHASES
        || !validate_map(&problem->map) || !validate_live(problem, workspace)) return false;

    for (size_t i = 0; i < problem->request_count; ++i) {
        struct placement_request request = problem->requests[i];
        if (!valid_range((struct placement_range){request.base, request.bytes})
            || request.bytes / PLACEMENT_PAGE > PLACEMENT_FRAMES
            || (!request.fixed && request.base)
            || request.first > request.last || request.last >= problem->phases
            || !valid_rights(request.rights)) return false;
    }
    // Check fixed requests in order, then add first-fit ranges around them.
    for (size_t i = 0; i < problem->request_count; ++i)
        if (problem->requests[i].fixed && !place_request(problem, workspace, i)) return false;
    for (size_t i = 0; i < problem->request_count; ++i)
        if (!problem->requests[i].fixed && !place_request(problem, workspace, i)) return false;

    publish(problem, workspace, result);
    return true;
}
