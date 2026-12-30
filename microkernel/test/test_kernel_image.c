// microkernel/test/test_kernel_image.c | Host bridge to the private kernel reader.
//
// Input is a stable bounded file. Plan synthetic ownership on a captured
// Q35 map before writing either host array. Never jump to those bytes.
// See docs/tools/build.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include "kernel_image.h"
#include <md/microkernel/placement.h>
#include <assert.h>
#include <inttypes.h>
#include <stdio.h>
#include <string.h>

static uint8_t file[KERNEL_FILE_LIMIT + 1], loaded[0x3ff000], resident[0x3ff000];
static struct placement_workspace scratch;
static struct placement_result plan;
static_assert(sizeof scratch + sizeof plan + sizeof(struct kernel_image) <= 2 * KERNEL_PAGE);

static bool reserve(const struct kernel_image *m, const char *layout, const char *conflict) {
    // Match the conservative floor and attributes in test_placement.c.
    bool utm = !strcmp(layout, "q35-utm");
    if (!utm && strcmp(layout, "q35")) return false;
    FILE *map = fopen(utm ? "microkernel/test/fixtures/q35-utm.map" :
                            "microkernel/test/fixtures/q35.map", "r");
    if (!map) return false;
    struct placement_range bank = {0, 128u << 20}, hole = {0xa0000, 0x60000};
    struct placement_region regions[128];
    unsigned count = 0, type;
    uint64_t base, frames, attrs;
    int fields;
    while ((fields = fscanf(map, "%x %" SCNx64 " %" SCNx64 " %" SCNx64,
                            &type, &base, &frames, &attrs)) == 4) {
        if (base >= bank.bytes) continue;
        assert(count < 128 && frames <= PLACEMENT_FRAMES);
        bool free = type == 7 && base >= 0x100000 && attrs == 15;
        regions[count++] = (struct placement_region){
            {base, frames * KERNEL_PAGE}, free ? PLACEMENT_AVAILABLE : PLACEMENT_RETAINED
        };
    }
    bool complete = fields == EOF && !ferror(map);
    if (fclose(map) || !complete) return false;

    // Fixed backing for this example only. The actual transfer path must
    // supply a fresh inventory, including page tables and all live owners.
    enum { copy, move, steady };
    const unsigned rw = PLACEMENT_READ | PLACEMENT_WRITE;
    const unsigned dest = m->base + KERNEL_PAGE, size = m->image - KERNEL_PAGE;
    const unsigned other = 0x2000000, stack = 0x1e00000;
    uint64_t source = !strcmp(conflict, "source") ? dest : 0x1900000;
    uint64_t source_bytes = ((m->length + 4095u) & ~4095u);
    struct placement_request req[16] = {
        {source, source_bytes, true, copy, move, PLACEMENT_READ},
        {stack, m->stack, true, copy, steady, rw},
        {0x1c00000, 2 * KERNEL_PAGE, true, copy, move, rw},
        {dest, size, true, copy, copy, rw},  // NX until the copy is sealed.
        {other, size, true, move, move, rw},
    };
    unsigned n = 5;
    // Incoming virtual reservations must leave the header absent and the
    // identity map free. A free physical frame alone proves neither.
    uint64_t occupied_va = !strcmp(conflict, "virtual") ? dest : stack - KERNEL_PAGE;
    if (!strcmp(conflict, "header")) occupied_va = m->base;
    if (occupied_va < m->base + m->image && occupied_va + KERNEL_PAGE > m->base) return false;
    for (unsigned i = 0; i < m->count; ++i) {
        const struct kernel_section *s = &m->sections[i];
        req[n++] = (struct placement_request){
            m->base + s->rva, s->extent, true, move, move, s->rights
        };
        req[n++] = (struct placement_request){
            other + s->rva - KERNEL_PAGE, s->extent, true, steady, steady, s->rights
        };
    }
    // One pre-existing reservation and an optional writable alias of live RX code.
    unsigned pin = 0;
    if (!strcmp(conflict, "middle")) pin = 0x480000;
    if (!strcmp(conflict, "end")) pin = 0x604000;
    if (!strcmp(conflict, "resident")) pin = other;
    if (!strcmp(conflict, "stack")) pin = stack;
    if (pin) req[n++] = (struct placement_request){pin, KERNEL_PAGE, true, copy, steady, rw};
    if (!strcmp(conflict, "writable"))
        req[n++] = (struct placement_request){dest, KERNEL_PAGE, true, move, move, rw};
    struct placement_live live[] = {
        {{0x100000, KERNEL_PAGE}, move, PLACEMENT_READ | PLACEMENT_EXECUTE},
        {{0x100000, KERNEL_PAGE}, move, rw},
    };
    struct placement_problem task = {
        .map = {.banks = &bank, .bank_count = 1, .holes = &hole, .hole_count = 1,
                .regions = regions, .region_count = count},
        .requests = req, .request_count = n, .live = live,
        .live_count = !strcmp(conflict, "alias") ? 2 : 1, .phases = 3,
    };
    uint8_t before[sizeof plan];
    memset(&plan, 0xa5, sizeof plan);
    memcpy(before, &plan, sizeof plan);
    if (!placement_plan(&task, &scratch, &plan)) {
        assert(!memcmp(before, &plan, sizeof plan));
        return false;
    }
    unsigned extra = (pin != 0) + m->stack / KERNEL_PAGE;
    unsigned staging = source_bytes / KERNEL_PAGE + 2;
    assert(plan.retained == (utm ? 10014 : 13080));
    assert(plan.used[copy] == plan.retained + extra + staging + size / KERNEL_PAGE);
    assert(plan.used[move] == plan.peak && plan.peak == plan.used[copy] + size / KERNEL_PAGE);
    assert(plan.used[steady] == plan.retained + extra + size / KERNEL_PAGE);
    return true;
}

static void describe(const struct kernel_image *m) {
    printf("{\"length\":%u,\"subsystem\":%u,\"base\":%u,\"section_alignment\":%u,"
           "\"file_alignment\":%u,\"headers\":%u,\"image\":%u,\"entry\":%u,"
           "\"stack\":%u,\"record\":\"", m->length, m->subsystem, m->base,
           m->section_alignment, m->file_alignment, m->headers, m->image, m->entry, m->stack);
    for (unsigned i = 0; i < sizeof m->record; ++i) printf("%02x", m->record[i]);
    printf("\",\"sections\":[");
    for (unsigned i = 0; i < m->count; ++i) {
        const struct kernel_section *s = &m->sections[i];
        printf("%s{\"name\":\"%s\",\"offset\":%u,\"raw\":%u,\"rva\":%u,"
               "\"initialized\":%u,\"size\":%u,\"extent\":%u,\"rights\":%u}",
               i ? "," : "", s->name, s->offset, s->raw, s->rva, s->initialized,
               s->size, s->extent, s->rights);
    }
    printf("]}\n");
}

int main(int argc, char **argv) {
    if (argc != 3) return 2;
    size_t length = fread(file, 1, sizeof file, stdin);
    if (ferror(stdin)) return 2;
    struct kernel_image m;
    uint8_t before[sizeof m];
    memset(&m, 0xa5, sizeof m);
    memcpy(before, &m, sizeof m);
    const char *error = kernel_read(file, length, &m);
    if (error) {
        assert(!memcmp(before, &m, sizeof m));
        fprintf(stderr, "%s\n", error);
        return 1;
    }
    if (!reserve(&m, argv[1], argv[2])) {
        fprintf(stderr, "placement refused\n");
        return 1;
    }
    // Both arrays omit the header page. Do not copy any raw file padding.
    size_t bytes = m.image - KERNEL_PAGE;
    memset(loaded, 0, bytes);
    for (unsigned i = 0; i < m.count; ++i) {
        const struct kernel_section *s = &m.sections[i];
        memcpy(loaded + s->rva - KERNEL_PAGE, file + s->offset, s->initialized);
    }
    memcpy(resident, loaded, bytes);
    assert(!memcmp(resident, loaded, bytes));
    describe(&m);
    fprintf(stderr, "%s retained %u peak %u steady %u\n", argv[1], plan.retained, plan.peak, plan.used[2]);
    return fwrite(resident, 1, bytes, stdout) == bytes && !fflush(stdout) ? 0 : 2;
}
