// monitor/test/test_program.c  |  Check the Stage 0 PE description without execution.
//
// Feed the actual writer's files through monitor reservations. A synthetic
// port changes machine, base and alignment. See monitor/docs/program.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "program.h"
#include <md/monitor/target.h>

// One build refuses every image, even a matching one, without user entry.
const struct program_target program_target = {
    .model = 1, .convention = 1, .enabled = ENABLE_ENTRY, .machine = 0xaa64, .subsystem = 0x444d,
    .window_bytes = 0x40000000, .base = 0x50000000, .text_rva = 4096, .entry_alignment = 4
};

enum {
    PE = 192, OPT = 216, ENTRY = OPT + 16, BASE = OPT + 24, SIZE = OPT + 56,
    STACK = OPT + 72, TEXT = 456, RDATA = 496, DATA = 536, BSS = 576
};

static void read_image(const char *path, uint8_t *data, size_t length) {
    FILE *file = fopen(path, "rb");
    assert(file && fread(data, 1, length, file) == length);
    assert(fgetc(file) == EOF && !ferror(file) && !fclose(file));
}

static void put(uint8_t *field, uint64_t value, unsigned width) {
    for (unsigned i = 0; i < width; ++i) field[i] = (uint8_t)(value >> (8*i));
}

static struct program_image check(const uint8_t *data, size_t length, bool valid) {
    assert(!buffer_create("TEST", "8K"));
    buffer_id id = buffer_find("TEST");
    assert(!buffer_begin(id, length));
    for (size_t i = 0; i < length; i++) assert(buffer_append(id, data[i]));
    assert(buffer_finish(id, true));
    size_t free = buffer_free_bytes();
    struct program_image result = {.count = 99};
    const char *error = program_load(id, &result);
    if (valid && ENABLE_ENTRY) {
        if (error) fprintf(stderr, "Rejected valid image: %s\n", error);
        assert(!error && result.count);
    } else {
        assert(error && !result.count);
    }
    size_t size;
    assert(!buffer_export(id, false, &size) && size == length && buffer_free_bytes() == free);
    for (size_t i = 0; i < length; ++i) {
        uint8_t byte;
        assert(buffer_read(id, i, &byte) && byte == data[i]);
    }
    assert(!buffer_drop(id));
    return result;
}

static void small_image(const char *path) {
    uint8_t data[1024];
    read_image(path, data, sizeof data);
    check(data, sizeof data, false);
    data[PE + 5] = 0xaa; // Both machine fields and the linked base must match.
    data[PE - 17] = 0xaa;
    check(data, sizeof data, false);
    data[BASE + 3] = 0x50;
    struct program_image image = check(data, sizeof data, true);
    if (ENABLE_ENTRY) {
        assert(image.count == 1 && image.entry_rva == 4096 && image.image_bytes == 8192);
        assert(image.sections[0].initialized == 7 && image.sections[0].access == PROGRAM_RX);
    }
    // The entire 4 KiB raw page need not be initialized. Exclude nonzero padding.
    uint8_t wide[8192] = {};
    memcpy(wide, data, 512);
    memcpy(wide + 4096, data + 512, 7);
    wide[4103] = 0xdd;
    put(wide + OPT + 36, 4096, 4);
    put(wide + OPT + 60, 4096, 4);
    put(wide + TEXT + 16, 4096, 4);
    put(wide + TEXT + 20, 4096, 4);
    image = check(wide, sizeof wide, true);
    if (ENABLE_ENTRY)
        assert(image.sections[0].file_offset == 4096 && image.sections[0].initialized == 7);

    // Corrupt one independent declaration at a time. Include a mixed role,
    // the last byte of each feature mask and an otherwise hidden import.
    const unsigned fields[] = {0, 2, 4, 6, 8, 0x24, 60, 0xa0, 0xa8, 0xaa, 0xac, 0xae, 0xb0, 0xb1,
                               0xb2, 0xb3, 0xb7, 0xbb, 0xbf, PE, PE+4, PE+20, OPT, BASE+7,
                               OPT+20, OPT+32, OPT+36, OPT+52, OPT+68, OPT+70, OPT+108, OPT+120, OPT+152,
                               TEXT+24, TEXT+32, TEXT+39, SIZE};
    for (unsigned i = 0; i < sizeof fields / sizeof fields[0]; ++i) {
        data[fields[i]] ^= 8;
        check(data, sizeof data, false);
        data[fields[i]] ^= 8;
    }
    // Reject an extra declaration in the reserved extension position.
    memcpy(data + PE - 64, data + PE - 32, 32);
    check(data, sizeof data, false);
    memset(data + PE - 64, 0, 32);
    data[ENTRY] = 1;
    check(data, sizeof data, false); // Inside code but misaligned.
    data[ENTRY] = 0;
    data[OPT+68] = 10;
    data[OPT+69] = 0;
    check(data, sizeof data, false); // EFI application.
}

static void large_image(const char *path) {
    uint8_t data[6657];
    const size_t length = 6656;
    read_image(path, data, length);
    data[PE+5] = data[PE-17] = 0xaa;
    data[BASE+3] = 0x50;
    struct program_image image = check(data, length, true);
    if (ENABLE_ENTRY) {
        assert(image.base == 0x50000000 && image.entry_rva == 8192 && image.count == 4);
        assert(image.image_bytes == 0x1005000 && image.stack_bytes == 262144);
        const struct program_section expected[] = {
            {1024, 4103, 4096, 4103, PROGRAM_RX}, {5632, 5, 12288, 5, PROGRAM_R},
            {6144, 3, 16384, 3, PROGRAM_RW}, {0, 0, 20480, 16777216, PROGRAM_RW}
        };
        for (unsigned i = 0; i < 4; ++i) {
            const struct program_section *s = image.sections + i;
            assert(s->rva == expected[i].rva && s->extent == expected[i].extent);
            assert(s->file_offset == expected[i].file_offset && s->initialized == expected[i].initialized);
            assert(s->access == expected[i].access);
        }
    }
    data[length] = 0;
    const size_t cuts[] = {0, 63, 191, STACK+7, STACK+15, BSS+39, 1023, 6655, 6657};
    for (unsigned i = 0; i < sizeof cuts / sizeof cuts[0]; ++i)
        check(data, cuts[i], false);

    // Exercise the last available stack page, including MDLP and the guard.
    uint64_t limit = 0x40000000 - 0x1005000 - 8192;
    const uint64_t sizes[] = {0, 4095, 4097, 1ULL << 32, UINT64_MAX - 4095, limit + 4096, limit};
    for (unsigned i = 0; i < sizeof sizes / sizeof sizes[0]; ++i) {
        put(data + STACK, sizes[i], 8);
        put(data + STACK + 8, sizes[i], 8);
        check(data, length, sizes[i] == limit);
    }
    put(data + STACK, 4096, 8);
    check(data, length, false); // Both sizes valid separately, unequal together.
    put(data + STACK + 8, 4096, 8);
    check(data, length, true);

    const struct { unsigned field; uint32_t value; } invalid[] = {
        {PE+6, 0}, {PE+6, 5}, {PE+6, 65535}, {OPT+60, 512}, {SIZE, 0x1004000},
        {ENTRY, 0}, {ENTRY, 8200}, {ENTRY, 12288}, {ENTRY, 20480},
        {TEXT+8, 0}, {TEXT+8, 4612}, {TEXT+12, 0}, {TEXT+16, 4103},
        {TEXT+20, 512}, {TEXT+36, 0xe0000020}, {RDATA+12, 8192},
        {RDATA+20, 5120}, {RDATA+36, 0xc0000040}, {DATA+20, 0xfffffe00},
        {DATA+16, 0xfffffe00}, {DATA+36, 0xe0000040}, {BSS+8, 0xffffffff},
        {BSS+12, 16384}, {BSS+16, 512}, {BSS+20, 6144}, {BSS+36, 0xc0000040}
    };
    for (unsigned i = 0; i < sizeof invalid / sizeof invalid[0]; ++i) {
        uint8_t *at = data + invalid[i].field, original[4];
        memcpy(original, at, 4);
        put(at, invalid[i].value, 4);
        check(data, length, false);
        memcpy(at, original, 4);
    }

    // Fold the arena into .data. The first 512 bytes now come from the
    // file. The remaining tail has no serialized bytes.
    put(data + PE + 6, 3, 2);
    memset(data + BSS, 0, 40);
    put(data + DATA + 8, 0x1001000, 4);
    image = check(data, length, true);
    if (ENABLE_ENTRY) {
        assert(image.count == 3 && image.sections[2].extent == 0x1001000);
        assert(image.sections[2].initialized == 512 && image.sections[2].access == PROGRAM_RW);
    }
}

int main(int argc, char **argv) {
    assert(argc == 3);
    small_image(argv[1]);
    large_image(argv[2]);
}
