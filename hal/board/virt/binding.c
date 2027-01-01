// hal/board/virt/binding.c  |  Retain the Arm board description across UEFI exit.
//
// One CPU, one loader image. Never read the transient device tree again
// after preparing the board. Keep page queries read-only after the
// root switch. See ../../docs/uefi.md and ../../docs/arm.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include "virt/firmware.h"
#include "virt/retire.h"
#include "uefi/map_validation.h"

// Owned by the same retained image as the bootstrap stack. The native
// refusal path can use the validated console even for a bad record version.
static struct virt_resources board;
static bool prepared;

static bool uart_conflict(struct span window) {
    return board.uart.base < window.base + window.bytes
        && window.base < board.uart.base + board.uart.bytes;
}

bool platform_prepare(struct handoff *boot, bool retry) {
    if (!retry) {
        prepared = false;
        size_t available = map_tree_bytes(boot);
        // The decoder bounds the declared length independently of how
        // much firmware storage surrounds the blob.
        if (!available || !virt_tree((const uint8_t *)boot->platform_table, available, &board))
            return false;
        boot->platform_table = 0;
    } else if (!prepared || boot->platform_table) return false;

    prepared = false;
    // This board inherits firmware's device mappings. PL011 is outside
    // RAM and outside all UEFI descriptors, including runtime devices.
    // Reject any contrary owner before authorizing even a diagnostic.
    if (!board.uart.base || board.uart.base % PAGE || board.uart.bytes != PAGE
        || board.uart.base > UINT64_MAX - PAGE) return false;
    for (unsigned i = 0; i < sizeof board.memory.banks / sizeof *board.memory.banks; ++i)
        if (uart_conflict(board.memory.banks[i])) return false;
    for (unsigned i = 0; i < sizeof board.memory.devices / sizeof *board.memory.devices; ++i)
        if (uart_conflict(board.memory.devices[i])) return false;
    size_t count = map_count(boot);
    if (!count) return false;
    for (size_t i = 0; i < count; ++i) {
        struct span s;
        enum backing owner;
        if (!map_extent(boot, i, &s, &owner) || uart_conflict(s)) return false;
    }
    prepared = true;
    return true;
}

const struct virt_resources *virt_board(void) {
    return prepared ? &board : NULL;
}

bool virt_queue_hold(const struct virt_claims *claims, uintptr_t page) {
    return !claims->stopped || !page || page % PAGE || page == claims->submission
        || page == claims->completion;
}

bool virt_backing(const struct handoff *boot, uintptr_t submission, uintptr_t completion,
                  struct virt_claims *out) {
    if (!boot || !out || submission == completion || (submission | completion) % PAGE) return false;
    struct virt_claims c = {.submission = submission, .completion = completion,
                            .image = {boot->image, boot->image_bytes}};
    bool sq = false, cq = false;
    for (size_t i = 0, n = map_count(boot); i < n; ++i) {
        struct span extent;
        enum backing owner;
        if (!map_extent(boot, i, &extent, &owner)) return false;
        if (owner == BOOT_SERVICES || owner == BOOT_SERVICES_UNSAFE) {
            sq |= submission - extent.base < extent.bytes;
            cq |= completion - extent.base < extent.bytes;
            c.boot += extent.bytes / PAGE;
        }
        if (owner == CONVENTIONAL || owner == CONVENTIONAL_UNSAFE) {
            if (!c.candidate || extent.base < c.candidate) c.candidate = extent.base;
            c.conventional += extent.bytes / PAGE;
        }
    }
    if (!sq || !cq || !c.candidate) return false;
    __builtin_memcpy_inline(out, &c, sizeof c);
    return true;
}

bool virt_page_index(const struct handoff *boot, uintptr_t record,
                     const struct memory_profile *profile, const struct virt_claims *claims,
                     uintptr_t page, const struct span *holds, size_t count, uint32_t *index) {
    if (!boot || !profile || !claims || !index || (count && !holds) || count > RAM_BYTES / PAGE
        || boot->magic != STAGE0 || boot->version != HANDOFF_VERSION
        || boot->length != sizeof *boot || boot->armed || record % alignof(struct handoff)
        || boot->image != claims->image.base || boot->image_bytes != claims->image.bytes
        || virt_queue_hold(claims, page)) return false;
    // Same single bank as retirement. The common ledger checks every
    // trailing slot, device window, loader page and descriptor overlap.
    // Rebuild it here so a stale total cannot vouch for the current map.
    struct span bank = profile->banks[0];
    struct ledger now;
    if (bank.base != 0x40000000 || bank.bytes != RAM_BYTES
        || profile->holes[0].bytes || profile->reserved[0].bytes
        || page < bank.base || page - bank.base >= bank.bytes
        || !memory_account(boot, record, profile, &now)
        || now.free != claims->conventional || now.retained < claims->boot) return false;

    struct virt_claims current;
    if (!virt_backing(boot, claims->submission, claims->completion, &current)
        || current.candidate != claims->candidate || current.boot != claims->boot
        || !map_conventional_wb_only(boot, page)) return false;

    // A reference takes precedence even over otherwise suitable RAM.
    // Validate the whole interval without adding an untrusted length.
    for (size_t i = 0; i < count; ++i) {
        struct span s = holds[i];
        if (!s.bytes || (s.base | s.bytes) % PAGE || s.base < bank.base
            || s.bytes > bank.bytes || s.base - bank.base > bank.bytes - s.bytes
            || (page >= s.base && page - s.base < s.bytes)) return false;
    }
    *index = (page - bank.base) / PAGE;
    return true;
}
