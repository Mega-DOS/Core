// hal/test/board/virt/test_virt.c  |  Check the ArmVirt loader, UART and page ownership.
//
// Stand in for the tree decoder to count accesses across stale keys.
// No physical address in a synthetic descriptor is dereferenced here.
// See hal/docs/uefi.md and hal/docs/arm.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include <assert.h>
#include <string.h>
#include "virt/firmware.h"
#include "virt/pl011.h"
#include "virt/prepare.h"
#include "virt/retire.h"
#include "cpu/aarch64/pages.h"
#include "cpu/aarch64/translation.h"

static unsigned calls;
static struct handoff boot;
static const struct virt_resources facts = {
    .memory.banks = {{0x50000000, RAM_BYTES}}, .uart = {0x12340000, PAGE}
};

bool virt_tree(const uint8_t *tree, size_t available, struct virt_resources *out) {
    ++calls;
    assert((uintptr_t)tree == 0x50000008 && available == 2 * PAGE - 8);
    *out = facts;
    return true;
}

static void describe(unsigned i, uint32_t type, uint64_t base, uint64_t pages) {
    struct region r = {.type = type, .base = base, .pages = pages};
    memcpy(boot.map + i * boot.stride, &r, sizeof r);
}

static void test_stop_readback(void) {
    // Last samples after clearing the admin registers. A previous
    // observation of PCIe Device Status cannot stand in for this one.
    uint32_t pci[36] = {[1] = 0x100402, [13] = 0x40, [16] = 0x408011,
                        [24] = 0x30001, [32] = 0x926010};
    uint32_t nvme[14] = {};
    assert(virt_stop_readback(pci, nvme));
    const struct { unsigned word, mask; } changes[] = {
        {1, 4}, {1, 0x400}, {13, 4}, {16, 1}, {16, 1u << 31},
        {32, 1}, {34, 1u << 21}, {1, 1u << 20}, {24, 0x100},
    };
    for (unsigned i = 0; i < sizeof changes / sizeof *changes; ++i) {
        pci[changes[i].word] ^= changes[i].mask;
        assert(!virt_stop_readback(pci, nvme));
        pci[changes[i].word] ^= changes[i].mask;
        assert(virt_stop_readback(pci, nvme));
    }
    for (unsigned i = 5; i <= 13; ++i) {
        if (i == 6 || i == 8) continue;
        nvme[i] = i == 7 ? 2 : 1;
        assert(!virt_stop_readback(pci, nvme));
        nvme[i] = 0;
    }
    assert(virt_stop_readback(pci, nvme));
}

static void test_queue_hold(void) {
    struct virt_claims c = {.submission = 0x468aa000, .completion = 0x468ab000};
    assert(virt_queue_hold(&c, 0x41000000));
    c.stopped = true;
    assert(virt_queue_hold(&c, c.submission) && virt_queue_hold(&c, c.completion));
    assert(virt_queue_hold(&c, 0x41000001) && !virt_queue_hold(&c, 0x41000000));
    // Leave just one retained address, then move it. Previously admitted
    // pages remain subject to the current references on every check.
    c.completion = 0;
    assert(virt_queue_hold(&c, c.submission));
    c.submission = 0x41000000;
    assert(virt_queue_hold(&c, 0x41000000));
}

struct frame_test {
    struct memory_profile profile;
    uintptr_t record;
    struct virt_claims claims;
    uint32_t index;
};

// Each refusal must preserve the result of the last successful query
// as well as the map, the board and both controller observations.
static bool candidate(struct frame_test *t, uintptr_t page, const struct span *holds, size_t n) {
    struct frame_test before;
    struct handoff old;
    memcpy(&before, t, sizeof before);
    memcpy(&old, &boot, sizeof old);
    bool ok = virt_page_index(&boot, t->record, &t->profile, &t->claims, page, holds, n, &t->index);
    if (ok) {
        assert(t->index < 32768 && 0x40000000 + t->index * PAGE == page);
        before.index = t->index;
    }
    assert(!memcmp(&before, t, sizeof before) && !memcmp(&old, &boot, sizeof old));
    return ok;
}

static bool prepare(const struct frame_test *t, uintptr_t page, const struct virt_references *refs,
                    struct virt_page_copy *copy) {
    return virt_prepare_copy(&boot, t->record, &t->profile, &t->claims, page, refs, copy);
}

static void test_prepare_copy(struct frame_test *t) {
    // Own the entire object. The physical label is never a host address.
    uintptr_t page = t->claims.candidate + PAGE;
    alignas(PAGE) static struct {
        uint8_t before[PAGE];
        struct virt_page_copy copy;
        uint8_t after[PAGE];
    } storage, expected;
    memset(&storage, 0xa5, sizeof storage);
    storage.copy.page = page;
    memcpy(&expected, &storage, sizeof storage);

    // Keep the image plus a stale CPU alias. Moving the alias leaves
    // the last byte of an older device write touching the target.
    struct span holds[] = {t->claims.image, {page, PAGE}};
    struct span transfer[] = {{page + PAGE, 512}, {page - 511, 512}};
    struct virt_references refs = {.holds = holds, .count = 2};
    assert(!prepare(t, page, &refs, &storage.copy));
    assert(!memcmp(&storage, &expected, sizeof storage));
    holds[1].base += PAGE;
    assert(!prepare(t, page, NULL, &storage.copy));
    refs.pending = 2;
    assert(!prepare(t, page, &refs, &storage.copy));
    refs.transfers = transfer;
    assert(!prepare(t, page, &refs, &storage.copy));
    assert(!memcmp(&storage, &expected, sizeof storage));

    // Only a complete, bounded list can exclude a write to either edge.
    const struct span bad[] = {
        {page + PAGE - 1, 512}, {page, 1}, {page - PAGE, PAGE + 1}, t->profile.banks[0],
        {page + PAGE, 0}, {0x3fffffff, 1}, {0x47ffffff, 2}, {UINT64_MAX, 2}, {page, UINT64_MAX}
    };
    for (unsigned i = 0; i < sizeof bad / sizeof *bad; ++i) {
        transfer[1] = bad[i];
        assert(!prepare(t, page, &refs, &storage.copy));
        assert(!memcmp(&storage, &expected, sizeof storage));
    }
    transfer[1] = (struct span){page - 512, 512};
    refs.pending = 32769;
    assert(!prepare(t, page, &refs, &storage.copy));
    refs.pending = 2;
    assert(!prepare(t, page, &refs, NULL));
    assert(!prepare(t, page + 2 * PAGE, &refs, &storage.copy));
    t->claims.stopped = false;
    assert(!prepare(t, page, &refs, &storage.copy));
    t->claims.stopped = true;
    assert(!memcmp(&storage, &expected, sizeof storage));

    // The neighboring transfers now end and start exactly at the two
    // edges. Only the dirty bytes of this copy may change on retry.
    assert(prepare(t, page, &refs, &storage.copy));
    memset(expected.copy.bytes, 0, PAGE);
    assert(!memcmp(&storage, &expected, sizeof storage));
    storage.copy.bytes[PAGE - 1] = expected.copy.bytes[PAGE - 1] = 0xff;
    holds[1].base = page;
    assert(!prepare(t, page, &refs, &storage.copy));
    assert(!memcmp(&storage, &expected, sizeof storage));
    holds[1].base += PAGE;
    assert(prepare(t, page, &refs, &storage.copy));
    expected.copy.bytes[PAGE - 1] = 0;
    assert(!memcmp(&storage, &expected, sizeof storage));
}

static void test_native_charge(struct frame_test *t) {
    uintptr_t page = t->claims.candidate;
    struct virt_inventory source = {&boot, t->record, &t->profile, &t->claims};
    struct span holds[] = {t->claims.image, {page, PAGE}};
    struct span transfer = {page + PAGE - 1, 1};
    struct virt_references refs = {.holds = holds, .count = 2};
    struct span charge = {};
    assert(!virt_charge(&source, &refs, &charge));
    refs.count = 1;
    refs.pending = 1;
    refs.transfers = &transfer;
    assert(!virt_charge(&source, &refs, &charge));
    transfer.base++;
    t->claims.stopped = false;
    assert(!virt_charge(&source, &refs, &charge));
    t->claims.stopped = true;
    assert(!charge.base && !charge.bytes);
    assert(virt_charge(&source, &refs, &charge));
    assert(charge.base == page && charge.bytes == PAGE);
    assert(!virt_charge(&source, &refs, &charge));

    // Exercise the same last check and stores as the mapped guest,
    // with the fixture supplying its own, guarded storage.
    uint8_t bytes[PAGE + 2], expected[PAGE + 2];
    memset(bytes, 0xa5, sizeof bytes);
    memcpy(expected, bytes, sizeof bytes);
    refs.count = 2;
    assert(!virt_clear(&source, &refs, &charge, bytes + 1));
    refs.count = 1;
    transfer.base--;
    assert(!virt_clear(&source, &refs, &charge, bytes + 1));
    transfer.base++;
    struct span wrong = {page + PAGE, PAGE};
    assert(!virt_clear(&source, &refs, &wrong, bytes + 1));
    wrong = (struct span){page, PAGE - 1};
    assert(!virt_clear(&source, &refs, &wrong, bytes + 1));
    assert(!memcmp(bytes, expected, sizeof bytes));
    assert(virt_clear(&source, &refs, &charge, bytes + 1));
    memset(expected + 1, 0, PAGE);
    assert(!memcmp(bytes, expected, sizeof bytes));
    assert(charge.base == page && charge.bytes == PAGE);
    assert(!candidate(t, page, &charge, 1));
}

static unsigned withdrawals;
static bool withdrawn;

bool arm_program(const volatile uint64_t *pages, enum arm_view from, enum arm_view to) {
    assert(pages[0] && pages[1] && pages[2]);
    assert((from == ARM_FILL || from == ARM_SCRUB) && to == ARM_EMPTY);
    withdrawals++;
    return withdrawn;
}

static void test_program_pages(struct frame_test *t) {
    uintptr_t table = t->claims.candidate;
    struct user_layout layout;
    assert(arm_program_layout(table, &layout));
    assert(layout.text == table + PAGE && layout.record == table + 2 * PAGE);
    assert(layout.stack == table + 4 * PAGE && layout.top == table + 5 * PAGE);
    assert(!arm_program_layout(table + 1, &layout));
    assert(!arm_program_layout(UINTPTR_MAX - 3 * PAGE + 1, &layout));
    assert(arm_program_layout(table + 507 * PAGE, &layout));
    assert(!arm_program_layout(table + 508 * PAGE, &layout));

    uint64_t leaf[512] = {}, saved[512];
    assert(arm_program_table(leaf, table, ARM_EMPTY, ARM_FILL));
    assert(!leaf[0] && !leaf[3] && !leaf[5]);
    assert(leaf[1] == 0x60000040001707ULL && leaf[2] == 0x60000040002707ULL);
    assert(leaf[4] == 0x60000040004707ULL);
    // An old descriptor anywhere, even outside the requested region,
    // must block replacement without affecting an earlier entry.
    leaf[511] = leaf[1];
    memcpy(saved, leaf, PAGE);
    assert(!arm_program_table(leaf, table, ARM_FILL, ARM_SEALED));
    assert(!memcmp(leaf, saved, PAGE));
    leaf[511] = 0;
    assert(arm_program_table(leaf, table, ARM_FILL, ARM_SEALED));
    assert(leaf[1] == 0x60000040001787ULL && leaf[2] == 0x60000040002787ULL);
    assert(!leaf[0] && !leaf[3] && leaf[4] == 0x60000040004707ULL);
    assert(!arm_program_table(leaf, table, ARM_SEALED, ARM_EMPTY));
    assert(arm_program_table(leaf, table, ARM_SEALED, ARM_SCRUB));
    assert(arm_program_table(leaf, table, ARM_SCRUB, ARM_EMPTY));
    for (unsigned i = 0; i < 512; ++i) assert(!leaf[i]);

    struct virt_inventory source = {&boot, t->record, &t->profile, &t->claims};
    struct span native = {table, PAGE};
    struct span holds[] = {t->claims.image, native, {table + 4 * PAGE, PAGE}};
    struct virt_references refs = {.holds = holds, .count = 3};
    struct virt_program job = {};
    assert(!virt_reserve_program(&source, &refs, &native, &job));
    assert(!job.pages[0] && !job.pages[1] && !job.pages[2]);
    refs.count = 2;
    native.base += PAGE;
    assert(!virt_reserve_program(&source, &refs, &native, &job));
    native.base = table;
    assert(virt_reserve_program(&source, &refs, &native, &job));
    assert(!virt_reserve_program(&source, &refs, &native, &job));
    assert(job.pages[0] == table + PAGE && job.pages[1] == table + 2 * PAGE
           && job.pages[2] == table + 4 * PAGE);
    // First install the actual program. Preserve it and both guards
    // through a blocked record and a one-byte transfer overlap.
    uint8_t code[PAGE] = {}, record[PAGE+2], original[PAGE+2];
    memset(record, 0xa5, sizeof record);
    memcpy(original, record, sizeof record);
    assert(virt_populate(&source, &refs, &job, ARM_CODE, code));
    assert(!memcmp(code, "\x00\x08\x40\xb9\xc0\x03\x5f\xd6", 8));
    for (size_t i = 8; i < PAGE; ++i) assert(!code[i]);
    holds[2].base = job.pages[1];
    refs.count = 3;
    assert(!virt_populate(&source, &refs, &job, ARM_RECORD, record + 1));
    struct span write = {job.pages[1] + PAGE - 1, 1};
    refs = (struct virt_references){holds, 2, &write, 1};
    assert(!virt_populate(&source, &refs, &job, ARM_RECORD, record + 1));
    write.base++;
    job.pages[1] = job.pages[0];
    assert(!virt_populate(&source, &refs, &job, ARM_RECORD, record + 1));
    job.pages[1] = job.pages[2] - 2 * PAGE;
    assert(!memcmp(record, original, sizeof record));
    assert(!memcmp(code, "\x00\x08\x40\xb9\xc0\x03\x5f\xd6", 8));
    assert(virt_populate(&source, &refs, &job, ARM_RECORD, record + 1));
    assert(record[0] == 0xa5 && record[PAGE+1] == 0xa5);
    assert(!memcmp(record + 1, "MDLP\1\0\60\0\60\0\0\0", 12));
    assert(record[18] == 0x30 && record[26] == 0x30);
    for (unsigned i = 12; i < PAGE; ++i)
        if (i != 17 && i != 25) assert(record[i+1] == (i < 48 ? 0 : 0xa5));

    // Keep every charge until both the outstanding reference and the
    // CPU's last descriptor are gone. A second release has no effect.
    write.base--;
    assert(!virt_finish_program(&source, &refs, &job, ARM_SCRUB) && !withdrawals);
    write.base++;
    assert(!virt_finish_program(&source, &refs, &job, ARM_SCRUB) && withdrawals == 1);
    assert(job.pages[0] == table + PAGE && job.pages[1] == table + 2 * PAGE
           && job.pages[2] == table + 4 * PAGE);
    withdrawn = true;
    assert(virt_finish_program(&source, &refs, &job, ARM_SCRUB));
    assert(!job.pages[0] && !job.pages[1] && !job.pages[2]);
    assert(!virt_finish_program(&source, &refs, &job, ARM_SCRUB) && withdrawals == 2);
    assert(virt_reserve_program(&source, &refs, &native, &job));
    assert(virt_finish_program(&source, &refs, &job, ARM_FILL) && withdrawals == 3);
    assert(native.base == table && native.bytes == PAGE);
}

static void test_page_index(void) {
    enum { LOW = 0x40000000, END = 0x48000000, IMAGE = 0x41000000,
           SQ = IMAGE + 33 * PAGE, CQ = SQ + PAGE };
    // Deliberately out of order, with the firmware's 48-byte stride.
    struct region map[] = {
        {.type = 7, .base = CQ + 3 * PAGE, .pages = (END - CQ) / PAGE - 3, .attributes = 8},
        {.type = 1, .base = IMAGE, .pages = 33, .attributes = 8},
        {.type = 4, .base = SQ, .pages = 2, .attributes = 8},
        {.type = 0, .base = CQ + PAGE, .pages = 1, .attributes = 8},
        {.type = 7, .base = CQ + 2 * PAGE, .pages = 1, .attributes = (1ULL << 63) | 8},
        {.type = 7, .base = LOW, .pages = 4096, .attributes = 8},
    };
    boot = (struct handoff){.magic = STAGE0, .version = HANDOFF_VERSION, .length = sizeof boot,
                            .image = IMAGE, .image_bytes = 33 * PAGE,
                            .map_version = 1, .stride = 48, .map_bytes = 6 * 48};
    for (unsigned i = 0; i < 6; ++i) memcpy(boot.map + i * boot.stride, &map[i], sizeof map[i]);
    struct frame_test t = {.profile.banks = {{LOW, RAM_BYTES}}, .record = IMAGE + PAGE};
    struct ledger sum;
    assert(memory_account(&boot, t.record, &t.profile, &sum));
    assert(sum.total == 32768 && sum.free == 32731 && sum.image == 33 && sum.retained == 4);
    assert(virt_backing(&boot, SQ, CQ, &t.claims));
    assert(t.claims.candidate == LOW && t.claims.conventional == sum.free && t.claims.boot == 2);
    assert(!candidate(&t, LOW, NULL, 0));
    t.claims.stopped = true;  // Synthetic stop for the host check only.
    assert(candidate(&t, LOW, &t.claims.image, 1) && t.index == 0);
    assert(candidate(&t, END - PAGE, NULL, 0) && t.index == 32767);
    const uintptr_t invalid[] = {0, LOW - PAGE, LOW + 1, END, UINTPTR_MAX - PAGE + 1,
                                 IMAGE, SQ - PAGE, SQ, CQ, CQ + PAGE, CQ + 2 * PAGE};
    for (unsigned i = 0; i < sizeof invalid / sizeof *invalid; ++i)
        assert(!candidate(&t, invalid[i], NULL, 0));

    // A new reference to an otherwise suitable page is sufficient to
    // veto it. Moving just that reference enables an exact retry.
    struct span held[] = {t.claims.image, {LOW + PAGE, 2 * PAGE}};
    assert(!candidate(&t, LOW + 2 * PAGE, held, 2));
    held[1].base = LOW;
    assert(candidate(&t, LOW + 2 * PAGE, held, 2) && t.index == 2);
    const struct span bad[] = {{LOW, 0}, {LOW - PAGE, PAGE}, {LOW, PAGE - 1},
                               {LOW + 1, PAGE}, {END - PAGE, 2 * PAGE}, {LOW, UINT64_MAX}};
    for (unsigned i = 0; i < sizeof bad / sizeof *bad; ++i)
        assert(!candidate(&t, LOW + 2 * PAGE, &bad[i], 1));
    assert(!candidate(&t, LOW, NULL, 1) && !candidate(&t, LOW, held, 32769));

    // A whole-map total cannot detect most of these attribute changes.
    for (unsigned i = 0; i < 64; ++i) {
        struct region changed = map[5];
        changed.attributes ^= 1ULL << i;
        memcpy(boot.map + 5 * boot.stride, &changed, sizeof changed);
        assert(!candidate(&t, LOW, NULL, 0));
    }
    struct region other = map[5];
    other.attributes = 15; // The shared pool's profile differs from Arm's.
    memcpy(boot.map + 5 * boot.stride, &other, sizeof other);
    assert(!candidate(&t, LOW, NULL, 0));
    memcpy(boot.map + 5 * boot.stride, &map[5], sizeof map[5]);
    struct region moved = map[0];
    moved.base -= PAGE; // Overlap and gap with the same page count.
    memcpy(boot.map, &moved, sizeof moved);
    assert(!candidate(&t, LOW, NULL, 0));
    memcpy(boot.map, map, sizeof moved);

    struct frame_test saved = t;
    t.profile.reserved[0] = (struct span){LOW, PAGE};
    assert(!candidate(&t, LOW, NULL, 0));
    t = saved; t.profile.banks[0].base = 0;
    assert(!candidate(&t, LOW, NULL, 0));
    t = saved; t.record++;
    assert(!candidate(&t, LOW, NULL, 0));
    t = saved; t.claims.completion = LOW + PAGE;
    assert(!candidate(&t, LOW, NULL, 0));
    t = saved; t.claims.submission = CQ;
    assert(!candidate(&t, LOW, NULL, 0));
    t = saved; t.claims.boot++;
    assert(!candidate(&t, LOW, NULL, 0));
    t = saved; t.claims.candidate += PAGE;
    assert(!candidate(&t, LOW, NULL, 0));
    t = saved; t.claims.conventional--;
    assert(!candidate(&t, LOW, NULL, 0));
    t = saved;
    boot.image_bytes -= PAGE; // Still large enough for QMD0.
    assert(memory_account(&boot, t.record, &t.profile, &sum));
    assert(!candidate(&t, LOW, NULL, 0));
    boot.image_bytes += PAGE;
    assert(candidate(&t, LOW, NULL, 0) && t.index == 0);
    test_prepare_copy(&t);
    test_native_charge(&t);
    test_program_pages(&t);
}

static void put32(uint8_t *p, uint32_t value) {
    for (unsigned i = 0; i < 4; ++i) p[i] = value >> (8 * i);
}

static void test_handoff(void) {
    // The last page belongs to the image even though QMD0 also fits
    // within a shorter claim. Use a real aligned host record for loads.
    static alignas(PAGE) struct {
        uint8_t pe[25 * PAGE];
        struct handoff record;
        uint8_t rest[15 * PAGE - sizeof(struct handoff)];
    } image;
    static_assert(sizeof image == 40 * PAGE);
    uintptr_t base = (uintptr_t)&image;
    uint8_t *pe = image.pe, *coff = pe + 128, *opt = coff + 24;
    put32(pe, 0x5a4d);
    put32(pe + 60, 128);
    put32(coff, 0x4550);
    put32(coff + 4, 0x0003aa64);
    put32(coff + 20, 240);
    put32(opt, 0x20b);
    put32(opt + 24, base);
    put32(opt + 28, base >> 32);
    put32(opt + 32, PAGE);
    put32(opt + 56, sizeof image);
    put32(opt + 68, 10);
    const uint32_t types[] = {0x60000020, 0x40000040, 0xc0000040};
    for (unsigned i = 0; i < 3; ++i) {
        uint8_t *s = opt + 240 + i * 40;
        put32(s + 8, (i == 2 ? 37 : 1) * PAGE);
        put32(s + 12, (i + 1) * PAGE);
        put32(s + 36, types[i]);
    }
    struct handoff *b = &image.record;
    b->image = base;
    b->image_bytes = sizeof image;
    struct arm_layout l = {.base = base, .trap_guard = base + 10 * PAGE,
                           .tables = base + 12 * PAGE, .main_guard = base + 34 * PAGE};
    assert(arm_handoff(pe, &l, b, sizeof *b));
    b->image_bytes -= PAGE;
    assert(!arm_handoff(pe, &l, b, sizeof *b));
    b->image_bytes += 2 * PAGE;
    assert(!arm_handoff(pe, &l, b, sizeof *b));
    b->image_bytes = sizeof image;
    b->image += PAGE;
    assert(!arm_handoff(pe, &l, b, sizeof *b));
    b->image = base;
    assert(!arm_handoff(pe, &l, b, sizeof *b - 1));
    assert(!arm_handoff(pe, &l, NULL, sizeof *b));
    assert(!arm_handoff(pe, &l, (const void *)pe, sizeof *b));
    struct arm_layout bad = l;
    bad.tables += PAGE;
    assert(!arm_handoff(pe, &bad, b, sizeof *b));
    bad = l;
    bad.trap_guard = (uintptr_t)b - PAGE;
    assert(!arm_handoff(pe, &bad, b, sizeof *b));
    bad = l;
    bad.main_guard -= PAGE;
    assert(!arm_handoff(pe, &bad, b, sizeof *b));
    put32(opt + 56, sizeof image - PAGE);
    assert(!arm_handoff(pe, &l, b, sizeof *b));
    put32(opt + 56, sizeof image);
    assert(arm_handoff(pe, &l, b, sizeof *b));
    put32(opt + 24, base + PAGE);
    assert(!arm_handoff(pe, &l, b, sizeof *b));
    put32(opt + 24, base);
    // Page rounding cannot turn section padding into record storage.
    l.main_guard = base + 4 * PAGE;
    uint8_t *data_size = opt + 240 + 2 * 40 + 8;
    put32(data_size, 22 * PAGE + sizeof *b);
    put32(opt + 56, 34 * PAGE);
    b->image_bytes = 34 * PAGE;
    assert(arm_handoff(pe, &l, b, sizeof *b));
    put32(data_size, 22 * PAGE + sizeof *b - 1);
    assert(!arm_handoff(pe, &l, b, sizeof *b));
}

static void test_pages(void) {
    static struct arm_tables tables, saved;
    struct arm_layout l = {
        .base = 0x41000000, .text = 0x41001000, .ro = 0x41003000,
        .data = 0x41004000, .end = 0x41018000, .uart = 0x9000000, .frame = 0x40001000,
        .main_guard = 0x41004000, .trap_guard = 0x41009000, .tables = 0x4100b000,
    };
    memset(&tables, 0xff, sizeof tables);
    assert(arm_pages(&tables, &l));
    assert(tables.root[0] == 0x4100c003 && !tables.root[1]);
    assert(tables.image[1] == 0x40000041001787ULL);
    assert(tables.image[3] == 0x60000041003787ULL);
    assert(tables.image[5] == 0x60000041005707ULL);
    assert(!tables.image[4] && !tables.image[9] && !tables.image[24]);
    assert(tables.image[10] == 0x6000004100a707ULL);
    assert(tables.image[11] == 0x6000004100b787ULL);
    assert(tables.uart[0] == 0x60000009000603ULL && !tables.uart[1]);
    assert(!tables.ram[0] && tables.window_ram[0] == 0x41014003);
    assert(!tables.window[0] && tables.window[1] == 0x60000040001707ULL);
    assert(tables.program_root[0] == 0x41016003 && tables.program_low[1] == 0x41017003);
    assert(tables.program_ram[0] == (l.frame | 3) && tables.program_ram[8] == tables.ram[8]);
    assert(arm_tables_match(&tables, &l));
    saved = tables;
    tables.program_ram[0] = tables.window_ram[0];
    assert(!arm_tables_match(&tables, &l));
    tables = saved;
    // Reject a second reach into the same leaf table, an unrelated
    // alias in an unused VA and every possible change of leaf rights.
    tables.ram[511] = tables.window_ram[0];
    assert(!arm_tables_match(&tables, &l));
    tables = saved;
    tables.uart[17] = tables.window[1];
    assert(!arm_tables_match(&tables, &l));
    tables = saved;
    for (unsigned bit = 0; bit < 64; ++bit) {
        tables.window[1] ^= 1ULL << bit;
        assert(!arm_tables_match(&tables, &l));
        tables.window[1] ^= 1ULL << bit;
    }
    assert(arm_tables_match(&tables, &l));
    struct arm_layout bad = l;
    bad.frame = l.base - 0x1000 + 1;
    assert(!arm_pages(&tables, &bad));
    bad.frame = l.end;
    assert(!arm_pages(&tables, &bad));
    bad.frame = l.uart;
    assert(!arm_pages(&tables, &bad));
    bad = l;
    bad.end -= PAGE;  // one page short
    assert(!arm_pages(&tables, &bad));
    bad = l; bad.trap_guard = l.tables - PAGE;
    assert(!arm_pages(&tables, &bad));
    bad = l; bad.main_guard += 1;
    assert(!arm_pages(&tables, &bad));
    bad = l; bad.uart = l.base;
    assert(!arm_pages(&tables, &bad));
    bad = l; bad.end = l.base + 513 * PAGE;
    assert(!arm_pages(&tables, &bad));
    assert(!memcmp(&saved, &tables, sizeof saved));
}

int main(void) {
    test_handoff();
    test_stop_readback();
    test_queue_hold();
    test_page_index();
    test_pages();
    boot = (struct handoff){.platform_table = 0x50000008, .stride = sizeof(struct region),
                            .map_bytes = 2 * sizeof(struct region), .map_version = 1};
    describe(1, 7, 0x51000000, 4);
    describe(0, 7, 0x50000000, 2);
    assert(!platform_prepare(&boot, false) && !calls); // Free pages do not hold a tree.
    describe(0, 4, 0x50000000, UINT64_MAX);
    assert(!platform_prepare(&boot, false) && !calls);
    describe(0, 4, 0x50000000, 2);
    describe(1, 11, 0x50001000, 1);
    assert(!platform_prepare(&boot, false) && !calls); // Partial overlap with MMIO.
    describe(1, 7, 0x51000000, 4);
    assert(platform_prepare(&boot, false) && calls == 1 && !boot.platform_table);
    assert(virt_board()->uart.base == facts.uart.base);
    // A stale exit key permits another map, never another tree traversal.
    describe(0, 7, 0x50000000, 2);
    assert(platform_prepare(&boot, true) && calls == 1);
    describe(1, 0, facts.uart.base, 1);
    assert(!platform_prepare(&boot, true) && calls == 1);
    assert(!virt_board());
    boot.platform_table = 0x50000008;
    describe(0, 4, 0x50000000, 2);
    describe(1, 7, facts.uart.base, 1);
    assert(!platform_prepare(&boot, false) && calls == 2 && !virt_board());
    // PAR_EL1 must prove a successful identity translation with Device
    // attributes. A normal cacheable alias is unsafe for a polled UART.
    uint64_t address = facts.uart.base;
    assert(arm_device_page(address, address | 0x900));
    assert(!arm_device_page(address, 1)); // Translation fault.
    assert(!arm_device_page(address, address + PAGE));
    assert(!arm_device_page(address, address | (0xffULL << 56)));
    assert(!arm_device_page(1ULL << 52, 0));
    assert(!arm_device_page(address, address | (1ULL << 56))); // Non-Device ATTR.
    uint32_t uart[7] = {[6] = 32};
    assert(!pl011_put(uart, 'A') && !uart[0]);
    uart[6] = 0;
    assert(pl011_put(uart, 'B') && uart[0] == 'B');
}
