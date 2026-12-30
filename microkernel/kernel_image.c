// microkernel/kernel_image.c | Bounded reader for the #49 AMD64 PE32+ subset.
//
// The identifiers below describe a file format, independent of the CPU
// compiling this reader. See docs/tools/build.md. No EFI or monitor calls.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include "kernel_image.h"

static uint64_t le(const uint8_t *p, unsigned bytes) {
    uint64_t value = 0;
    for (unsigned i = 0; i < bytes; ++i) value |= (uint64_t)p[i] << (8 * i);
    return value;
}

static bool same(const uint8_t *p, const void *expected, size_t bytes) {
    const uint8_t *q = expected;
    for (size_t i = 0; i < bytes; ++i)
        if (p[i] != q[i]) return false;
    return true;
}

static bool zero(const uint8_t *p, size_t bytes) {
    for (size_t i = 0; i < bytes; ++i)
        if (p[i]) return false;
    return true;
}

// The full stub is fixed. A second declaration in that stub fails even
// when the selected declaration is correct. Section contents are opaque.
static const uint8_t stub[] = {
    [0] = 'M', 'Z', 160, 0, 1, 0, 0, 0, 4, 0, 16, 0, 255, 255, 6, 0, 0, 1,
    [24] = 64, [60] = 192,
    [64] = 14, 31, 186, 14, 0, 180, 9, 205, 33, 184, 1, 76, 205, 33,
};
static const char message[] =
    "This program requires Mega-DOS.\r\nYour DOS is insufficiently Mega.\r\n$";

static const struct {
    char name[9];
    uint32_t flags, rights;
} kinds[] = {
    {".text",  0x60000020, 5},
    {".rdata", 0x40000040, 1},
    {".data",  0xc0000040, 3},
    {".bss",   0xc0000080, 3},
};

static const char *sections(const uint8_t *file, struct kernel_image *m) {
    const uint8_t *opt = file + 216;
    uint32_t pos = m->headers, rva = KERNEL_PAGE;
    uint32_t align = m->file_alignment, initialized = 0, bss = 0;
    unsigned kind = 0;
    for (unsigned i = 0; i < m->count; ++i) {
        const uint8_t *s = file + 456 + i * 40;
        struct kernel_section *row = &m->sections[i];
        while (kind < 4 && !same(s, kinds[kind].name, 8)) ++kind;
        if (kind == 4 || (!i && kind)) return "section order";
        if (!zero(s + 24, 12) || le(s + 36, 4) != kinds[kind].flags)
            return "section fixups or permissions";
        for (unsigned j = 0; j < 8; ++j) row->name[j] = s[j];
        row->rights = kinds[kind].rights;
        row->size = le(s + 8, 4);
        row->rva = le(s + 12, 4);
        row->raw = le(s + 16, 4);
        row->offset = le(s + 20, 4);
        // The image limit is page-aligned. Prove the unrounded length
        // fits the remaining window before either rounding or advancing.
        if (row->rva != rva || !row->size || row->size > m->image - rva)
            return "virtual section bounds";
        row->extent = (row->size + 4095u) & ~4095u;
        rva += row->extent;
        if (kind == 3) {
            if (row->offset || row->raw) return "file-backed BSS";
            bss = row->size;
        } else {
            if (row->offset != pos || !row->raw || row->raw % align ||
                row->raw > m->length - pos || row->raw >= row->size + align ||
                (kind != 2 && row->raw < row->size)) return "raw section bounds";
            row->initialized = row->raw < row->size ? row->raw : row->size;
            pos += row->raw;
            if (kind) initialized += row->raw;
        }
        ++kind;
    }
    if (pos != m->length || rva != m->image || le(opt + 4, 4) != m->sections[0].raw ||
        le(opt + 8, 4) != initialized || le(opt + 12, 4) != bss) return "image totals";
    uint64_t entry = le(opt + 16, 4);
    if (entry < KERNEL_PAGE || entry - KERNEL_PAGE >= m->sections[0].initialized)
        return "entry outside initialized text";
    m->entry = m->base + entry;
    return NULL;
}

const char *kernel_read(const uint8_t *file, size_t length, struct kernel_image *out) {
    if (!file || !out || length < 512 || length > KERNEL_FILE_LIMIT) return "file length";
    const size_t end_stub = sizeof stub + sizeof message - 1;
    if (!same(file, stub, sizeof stub) || !same(file + sizeof stub, message, sizeof message - 1) ||
        !zero(file + end_stub, 160 - end_stub))
        return "DOS stub or extra declaration";
    const uint8_t *r = file + 160;
    if (!same(r, "Mega-DOS", 8) || le(r + 8, 2) != 1 || le(r + 10, 2) != 32 ||
        le(r + 12, 2) || le(r + 14, 2) != 0x8664 || r[16] != 1 || r[17] != 1 ||
        r[18] != 8 || !zero(r + 19, 13)) return "kernel ABI or features";
    if (!same(file + 192, "PE\0\0", 4) || le(file + 196, 2) != 0x8664 ||
        !zero(file + 200, 12) || le(file + 212, 2) != 240 || le(file + 214, 2) != 35)
        return "COFF header";

    const uint8_t *p = file + 216;
    if (le(p, 4) != 0x20b || le(p + 20, 4) != KERNEL_PAGE || le(p + 24, 8) != 0x400000 ||
        le(p + 32, 4) != KERNEL_PAGE || !zero(p + 40, 16) || le(p + 64, 4) ||
        le(p + 68, 4) != 0x444d || !zero(p + 88, 152)) return "PE header or load fixup";
    uint64_t stack = le(p + 72, 8);
    if (!stack || stack != le(p + 80, 8) || stack % KERNEL_PAGE || stack >= 128u << 20)
        return "bootstrap stack";
    struct kernel_image m = {
        .length = length, .subsystem = 0x444d, .base = 0x400000, .section_alignment = KERNEL_PAGE,
        .file_alignment = le(p + 36, 4), .headers = le(p + 60, 4), .image = le(p + 56, 4),
        .stack = stack, .count = le(file + 198, 2),
    };
    for (unsigned i = 0; i < sizeof m.record; ++i) m.record[i] = r[i];
    if (!m.count || m.count > 4 || (m.file_alignment != 512 && m.file_alignment != 4096) ||
        m.image < 2 * KERNEL_PAGE || m.image > 0x400000 || m.image % KERNEL_PAGE)
        return "section count, alignment or image size";
    unsigned end = 456 + m.count * 40;
    if (m.headers < end || m.headers >= end + m.file_alignment || m.headers % m.file_alignment ||
        m.headers > length || !zero(file + end, m.headers - end)) return "header span";
    const char *error = sections(file, &m);
    if (!error) *out = m;
    return error;
}
