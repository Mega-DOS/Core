// microkernel/include/private/kernel_image.h | Private A2 kernel file view.
//
// Stable caller-owned bytes only. No dereferencing physical addresses or
// executing the input. See docs/tools/build.md and Design #49.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#pragma once
#include <stddef.h>
#include <stdint.h>

enum { KERNEL_FILE_LIMIT = 2 * 1024 * 1024, KERNEL_PAGE = 4096 };

struct kernel_section {
    char name[9];
    uint32_t offset, raw, rva, initialized, size, extent, rights;
};

struct kernel_image {
    uint32_t length, subsystem, base, section_alignment, file_alignment;
    uint32_t headers, image, entry, stack, count;
    uint8_t record[32];
    struct kernel_section sections[4];
};

// NULL on structural success. The caller still has to verify the selected
// length, digest, entry, stack proof and ownership. Failure preserves *out.
// The output and immutable source must occupy disjoint storage.
const char *kernel_read(const uint8_t *file, size_t length, struct kernel_image *out);
