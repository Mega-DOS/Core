// hal/include/public/md/hal/q35_route.h  |  Match the bounded UEFI route to a Q35 requester.
//
// The route records one PCI function, NVMe namespace and GPT partition.
// Firmware supplies evidence for the request. See hal/docs/uefi.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#pragma once
#include <md/hal/stage0.h>

struct boot_route {
    uint32_t hid, uid;
    uint8_t device, function;
    uint32_t nsid, partition_number;
    uint8_t eui[8], partition_guid[16];
    uint64_t first_lba, sectors;
};

bool q35_boot_route(const struct handoff *boot, uint16_t requester,
                                  struct boot_route *route);
