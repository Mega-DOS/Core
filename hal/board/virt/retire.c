// hal/board/virt/retire.c  |  Stop the one ArmVirt firmware NVMe controller.
//
// Only the published virt-10.0 route is accepted. Use the inherited
// Device mappings for this last access, then discard those mappings.
// No DMA requests, queue adoption or free-list publication. See ../../docs/arm.md.
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include "virt/retire.h"
#include "cpu/aarch64/cpu.h"
#include "cpu/aarch64/protection.h"


static bool virt_window(const struct handoff *boot, struct span window) {
    // The tree has already excluded overlapping nodes and RAM. Refuse
    // any other firmware claim even for just the first config page.
    for (size_t i = 0; i < map_count(boot); ++i) {
        struct span extent;
        enum backing owner;
        if (!map_extent(boot, i, &extent, &owner)
            || (extent.base < window.base + window.bytes
                && window.base < extent.base + extent.bytes)) return false;
    }
    return true;
}

static bool virt_backing(const struct handoff *boot, struct virt_claims *c) {
    bool sq = false, cq = false;
    if (c->submission == c->completion || (c->submission | c->completion) % PAGE) return false;
    for (size_t i = 0; i < map_count(boot); ++i) {
        struct span extent;
        enum backing owner;
        if (!map_extent(boot, i, &extent, &owner)) return false;
        if (owner == BOOT_SERVICES || owner == BOOT_SERVICES_UNSAFE) {
            sq |= c->submission - extent.base < extent.bytes;
            cq |= c->completion - extent.base < extent.bytes;
            c->boot += extent.bytes / PAGE;
        }
        if (owner == CONVENTIONAL || owner == CONVENTIONAL_UNSAFE) {
            if (!c->candidate || extent.base < c->candidate) c->candidate = extent.base;
            c->conventional += extent.bytes / PAGE;
        }
    }
    return sq && cq && c->candidate;
}

bool virt_retire(const struct virt_resources *board, const struct handoff *boot,
                 struct virt_claims *claims) {
    const struct memory_profile *p = &board->memory;
    // Reject a different bank layout or reservations for which the
    // first conventional descriptor might not name a complete candidate.
    if (p->banks[0].base != 0x40000000 || p->banks[0].bytes != RAM_BYTES
        || p->holes[0].bytes || p->reserved[0].bytes
        || board->uart.base != 0x09000000
        || board->ecam.base != 0x4010000000ULL || board->ecam.bytes != 256ULL << 20
        || board->high_mmio.base != 0x8000000000ULL || board->high_mmio.bytes != 1ULL << 39
        || !virt_window(boot, board->ecam) || !virt_window(boot, board->high_mmio)) return false;

    // One 4 KiB ECAM page per function. There must be no bridge to
    // another bus or peer capable of submitting work behind our back.
    for (unsigned i = 0; i < 256; ++i) {
        uintptr_t page = board->ecam.base + i * PAGE;
        if (!cpu_device_page(page)) return false;
        uint32_t id = *(volatile uint32_t *)page;
        if (id != (i == 0 ? 0x00081b36U : i == 8 ? 0x00101b36U : UINT32_MAX)) return false;
    }
    uintptr_t config = board->ecam.base + 8 * PAGE;
    volatile uint32_t *pci = (volatile uint32_t *)config;
    volatile uint16_t *command = (volatile uint16_t *)(config + 4);
    // Type zero header, 64-bit BAR0, single disabled MSI-X capability
    // followed by PCIe. The checked route is 00:01.0, namespace one.
    uintptr_t bar = ((uint64_t)pci[5] << 32) | (pci[4] & ~15U);
    if (pci[2] >> 8 != 0x010802 || pci[3] >> 16 & 0xff || *command != 7
        || (pci[4] & 15) != 4 || bar != board->high_mmio.base
        || (pci[13] & 255) != 0x40 || (pci[16] & 0x8000ffff) != 0x8011
        || (pci[32] & 0xffff) != 0x6010 || (pci[24] & 0xffff) != 1
        || !cpu_device_page(bar)) return false;
    volatile uint32_t *nvme = (volatile uint32_t *)bar;
    enum { CC = 5, CSTS = 7, AQA = 9, ASQ = 10, ACQ = 12 };
    // The two-entry admin queues each occupy at most one aligned
    // page. Keep both pages even after the registers have been cleared.
    if (!(nvme[CC] & 1) || (nvme[CSTS] & 3) != 1 || nvme[AQA] != 0x10001) return false;
    struct virt_claims c = {
        .submission = nvme[ASQ] | (uint64_t)nvme[ASQ + 1] << 32,
        .completion = nvme[ACQ] | (uint64_t)nvme[ACQ + 1] << 32,
    };
    if (!virt_backing(boot, &c)) return false;

    // Mask INTx, stop the controller, then withdraw bus mastering.
    // Keep BAR decoding until we have read back every queue register.
    *command = 0x406;
    arm_order();
    if (*command != 0x406) return false;
    nvme[CC] = 0;
    arm_order();
    for (unsigned n = 0; nvme[CSTS] & 1; ++n)
        if (n == 1000000) return false;
    *command = 0x402;
    arm_order();
    if (*command != 0x402 || (nvme[CC] & 1) || (nvme[CSTS] & 3)
        || (pci[34] & (1u << 21))) return false;  // Transactions Pending
    for (unsigned i = AQA; i <= ACQ + 1; ++i) nvme[i] = 0;
    arm_order();
    for (unsigned i = AQA; i <= ACQ + 1; ++i) if (nvme[i]) return false;
    if (*command != 0x402 || (nvme[CC] & 1) || (nvme[CSTS] & 3)) return false;
    c.stopped = true;
    __builtin_memcpy_inline(claims, &c, sizeof c);
    return true;
}
