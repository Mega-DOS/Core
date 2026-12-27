// monitor/storage/checks.c  |  Verify a completed Process report against boot evidence.
//
// Process retires the driver binding before returning evidence. The
// monitor compares it with the boot identity. See monitor/docs/operator.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include "storage_checks.h"
#include "format.h"
#include <md/monitor/disk.h>

static void storage_conflict(const char *operation, const struct disk_conflict *why) {
    text(operation); text(" refused Boot identity mismatch  "); text(why->field);
    if (why->expected != why->observed) {
        text(" byte "); number(why->byte, 10);
        text(" expected "); print_hex_byte(why->expected);
        text(" observed "); print_hex_byte(why->observed);
    }
    text("\r\n");
}

void storage_check(const struct machine *state, const struct handoff *boot,
                   enum nvme_operation mode, const char *block) {
    uint64_t lba = 0;
    if (mode == NVME_READ_BLOCK) {
        for (const char *p = block; *p; ++p) {
            unsigned d = (unsigned)(*p - '0');
            if (d > 9 || lba > (UINT64_MAX - d) / 10) {
                text("Expected decimal block\r\n");
                return;
            }
            lba = lba * 10 + d;
        }
    }
    struct process_result event = process_driver(state, mode, lba);
    if (event.outcome == REFUSED) { text("Launch refused\r\n"); return; }
    if (mode == NVME_READ_BLOCK && event.outcome == EXITED && event.status == 2) {
        text("READ out of range\r\n");
        return;
    }
    // Process makes data visible only after successful driver retirement.
    // The monitor still decides whether this is the intended boot disk.
    const struct nvme_report *r = event.data;
    if (!r) { cpu_print_driver_result(&event); return; }
    struct disk_conflict why = {.field = "operation"};
    if (mode == NVME_READ_BLOCK) {
        if (!boot_match(boot, r, board_disk_controller(state), lba,
                        board_disk_requester(state), &why)) {
            storage_conflict("READ", &why);
            return;
        }
        text("READ "); number(lba, 10); text(" OK 512 bytes\r\n");
        for (unsigned i = 0; i < sizeof r->data; i += 32) print_bytes(r->data + i, 32);
        return;
    }
    if (r->mode != NVME_IDENTIFY
        || !identity_match(boot, r, board_disk_controller(state), board_disk_requester(state), &why)) {
        storage_conflict("NVMe", &why);
        return;
    }
    text("NVMe ");
    unsigned length = nvme_serial_length(&r->controller);
    for (unsigned i = 0; i < length; ++i) monitor_character(r->controller.serial[i]);
    text(" NS "); number(r->nsid, 10);
    text(" blocks "); number(r->blocks, 10);
    text(" bytes "); number(r->block_bytes, 10);
    cpu_print_driver_result(&event);
}
