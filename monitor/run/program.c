// monitor/run/program.c  |  Decode the fixed Stage 0 PE32+ program profile.
//
// The single monitor loop owns the complete buffer until it can pin it.
// Read only bounded headers. No section content or physical frame is
// needed to describe the image. See monitor/docs/program.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include "program.h"
#include <md/monitor/target.h>

// This writer places the 32-byte ABI 0 record after the DOS program.
// Bound the entire table before following any image-controlled field.
enum { PE = 0xc0, OPTIONAL = PE + 24, TABLE = OPTIONAL + 240, ROW = 40 };

static uint16_t u16(const uint8_t *p) {
    return p[0] | (uint16_t)p[1] << 8;
}

static uint32_t u32(const uint8_t *p) {
    return u16(p) | (uint32_t)u16(p + 2) << 16;
}

static uint64_t u64(const uint8_t *p) {
    return u32(p) | (uint64_t)u32(p + 4) << 32;
}

static bool zero(const uint8_t *p, unsigned bytes) {
    for (unsigned i = 0; i < bytes; ++i)
        if (p[i]) return false;
    return true;
}

static bool name_is(const uint8_t *p, const char *name) {
    for (unsigned i = 0; i < 8; ++i)
        if (p[i] != (uint8_t)name[i]) return false;
    return true;
}

static bool program_record(const uint8_t *header, const struct program_target *target) {
    // A2 schema 1. The record must immediately precede PE. The DOS
    // image ends at that record. A second record in the fixed slot
    // just before it would be an unsupported extension. Never scan code.
    const uint8_t *r = header + PE - 32;
    // One partial DOS sector, no relocations, four 16-byte header paragraphs.
    return u16(header + 2) == PE - 32 && u16(header + 4) == 1 &&
           !u16(header + 6) && u16(header + 8) == 4 && zero(header + 0x24, 16) &&
           !name_is(r - 32, "Mega-DOS") && name_is(r, "Mega-DOS") &&
           u16(r + 8) == 1 && u16(r + 10) == 32 && u16(r + 12) == 0 &&
           u16(r + 14) == target->machine && r[16] == target->model &&
           r[17] == target->convention && r[18] == 1 && zero(r + 19, 13);
}

// File bytes and pages advance independently. Requiring packed ranges
// in the declared order rules out both overlap and hidden trailing data.
static bool sections(const uint8_t *table, unsigned count, uint32_t alignment,
                     size_t offset, size_t length, struct program_image *out) {
    uint64_t next = program_target.text_rva;
    enum kind { NONE, CODE, CONSTANTS, DATA, BSS } previous = NONE;
    for (unsigned i = 0; i < count; ++i) {
        const uint8_t *row = table + ROW * i;
        uint32_t extent = u32(row + 8), rva = u32(row + 12);
        uint32_t raw = u32(row + 16), file = u32(row + 20), flags = u32(row + 36);
        if (!extent || rva != next || !zero(row + 24, 12)) return false;

        // Require exactly one .text, then at most one of each optional
        // section. No combination grants write and execute on one page.
        enum kind kind;
        enum program_access access;
        if (!i && name_is(row, ".text\0\0") && flags == 0x60000020) {
            kind = CODE;
            access = PROGRAM_RX;
        } else if (i && name_is(row, ".rdata\0") && flags == 0x40000040) {
            kind = CONSTANTS;
            access = PROGRAM_R;
        } else if (i && name_is(row, ".data\0\0") && flags == 0xc0000040) {
            kind = DATA;
            access = PROGRAM_RW;
        } else if (i && name_is(row, ".bss\0\0\0") && flags == 0xc0000080) {
            kind = BSS;
            access = PROGRAM_RW;
        } else return false;
        if (kind <= previous) return false;
        previous = kind;

        uint64_t rounded = ((uint64_t)extent + alignment - 1) / alignment * alignment;
        if (kind == BSS) {
            if (file || raw) return false;
        } else if (!raw || file != offset || raw % alignment || raw > length - offset ||
                   raw > rounded || (kind != DATA && raw < extent)) return false;

        struct program_section *section = &out->sections[i];
        section->rva = rva;
        section->extent = extent;
        section->file_offset = file;
        section->initialized = raw < extent ? raw : extent;
        section->access = access;
        offset += raw;
        next += ((uint64_t)extent + PAGE - 1) / PAGE * PAGE;
    }
    return length == offset && next == out->image_bytes;
}

const char *program_load(buffer_id id, struct program_image *out) {
    out->count = 0;
    const struct program_target *target = &program_target;
    if (!target->enabled || !target->entry_alignment) return "No user entry ABI";
    if (!id) return "No such buffer";
    size_t length;
    const char *error = buffer_export(id, false, &length);
    if (error) return error;

    uint8_t header[TABLE + PROGRAM_SECTIONS * ROW];
    if (length < TABLE) return "Truncated PE header";
    for (unsigned i = 0; i < TABLE; ++i)
        if (!buffer_read(id, i, &header[i])) return "Truncated PE header";
    if (u16(header) != 0x5a4d) return "Missing DOS MZ header";
    if (u32(header + 60) != PE || u32(header + PE) != 0x4550) return "Invalid PE signature";
    const uint8_t *coff = header + PE + 4;
    if (u16(coff) != target->machine) return "Unsupported PE machine";
    if (!program_record(header, target)) return "Unsupported native ABI";
    unsigned count = u16(coff + 2);
    if (!count || count > PROGRAM_SECTIONS || u16(coff + 16) != 240 ||
        u16(coff + 18) != 0x22 || !zero(coff + 8, 8)) return "Unsupported PE layout";

    const uint8_t *opt = header + OPTIONAL;
    uint32_t alignment = u32(opt + 36), headers = u32(opt + 60);
    unsigned end = TABLE + ROW * count;
    if (u16(opt) != 0x20b || u16(opt + 68) != target->subsystem ||
        u32(opt + 20) != target->text_rva || u64(opt + 24) != target->base ||
        u32(opt + 32) != PAGE || u32(opt + 52) ||
        (alignment != 512 && alignment != PAGE) || headers < end || headers > length ||
        headers % alignment || headers > target->text_rva ||
        u16(opt + 70) || !zero(opt + 88, 240 - 88)) return "Unsupported PE requirements";

    // Check the whole virtual window first. In addition to this image
    // and the usable stack, leave a page for MDLP and an unmapped guard.
    // No stack size is narrowed before the subtraction-based fit check.
    uint32_t image = u32(opt + 56);
    uint64_t stack = u64(opt + 72);
    if (target->base > UINT64_MAX - target->window_bytes ||
        target->window_bytes < 2 * PAGE || image > target->window_bytes - 2 * PAGE ||
        !stack || stack % PAGE || stack != u64(opt + 80) ||
        stack > target->window_bytes - 2 * PAGE - image) return "Invalid program or stack size";

    for (unsigned i = TABLE; i < end; ++i)
        if (!buffer_read(id, i, &header[i])) return "Truncated section table";
    out->image_bytes = image;
    if (!sections(header + TABLE, count, alignment, headers, length, out))
        return "Invalid program sections";
    uint32_t entry = u32(opt + 16);
    const struct program_section *code = &out->sections[0];
    if (entry < code->rva || entry - code->rva >= code->initialized ||
        entry % target->entry_alignment) return "Invalid program entry";
    out->entry_rva = entry;
    out->base = target->base;
    out->stack_bytes = stack;
    out->count = count;
    return NULL;
}
