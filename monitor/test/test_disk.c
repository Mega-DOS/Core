// monitor/test/test_disk.c  |  Exercise the monitor’s post-retirement disk policy.
//
// Supply the confirmed route through HAL’s public interface. The actual GPT
// parser checks bytes from a synthetic NVMe read. See drivers/docs/README.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include <md/monitor/disk.h>
#include <md/hal/q35_route.h>

static struct handoff handoff;
static struct boot_route route;

bool q35_boot_route(const struct handoff *boot, uint16_t requester, struct boot_route *out) {
    if (boot != &handoff || requester != 24) return false;
    *out = route;
    return true;
}

static void put32(uint8_t *p, uint32_t value) {
    for (unsigned i = 0; i < 4; ++i) p[i] = (uint8_t)(value >> (i * 8));
}

static void put64(uint8_t *p, uint64_t value) {
    for (unsigned i = 0; i < 8; ++i) p[i] = (uint8_t)(value >> (i * 8));
}

// A nibble-based IEEE CRC-32 encoder for the fixture's on-disk bytes.
static uint32_t fixture_crc(const uint8_t *p, size_t bytes) {
    static const uint32_t nibble[] = {
        0, 0x1db71064, 0x3b6e20c8, 0x26d930ac, 0x76dc4190, 0x6b6b51f4, 0x4db26158,
        0x5005713c, 0xedb88320, 0xf00f9344, 0xd6d6a3e8, 0xcb61b38c, 0x9b64c2b0,
        0x86d3d2d4, 0xa00ae278, 0xbdbdf21c
    };
    uint32_t crc = UINT32_MAX;
    for (size_t i = 0; i < bytes; ++i) {
        crc ^= p[i];
        crc = (crc >> 4) ^ nibble[crc & 15];
        crc = (crc >> 4) ^ nibble[crc & 15];
    }
    return ~crc;
}

static struct nvme_report report;
static struct nvme_identity controller;

static void seal_gpt(void) {
    put32(report.header + 88, fixture_crc(report.entries, sizeof report.entries));
    put32(report.header + 16, 0);
    put32(report.header + 16, fixture_crc(report.header, sizeof handoff.disk_header));
    __builtin_memcpy(handoff.disk_header, report.header, sizeof handoff.disk_header);
}

static void setup_disk(uint32_t stride) {
    handoff = (struct handoff){};
    static const uint8_t disk_guid[16] = {
        0x8a,0xd8,0xac,0x92,0x40,0x16,0x66,0x4a,0x9a,0x9f,0x55,0x7a,0xb6,0x24,0xc5,0x33
    };
    static const uint8_t efi_type[16] = {
        0x28,0x73,0x2a,0xc1,0x1f,0xf8,0xd2,0x11,0xba,0x4b,0,0xa0,0xc9,0x3e,0xc9,0x3b
    };
    // The firmware selected slot 3, namespace 7 and the third GPT entry.
    // The array starts at LBA 7 and the ESP occupies LBAs 512 through 1535.
    route = (struct boot_route){
        .nsid = 7, .partition_number = 3, .first_lba = 512, .sectors = 1024,
        .eui = {0xf0, 0xde, 0xbc, 0x9a, 0x78, 0x56, 0x34, 0x12},
        .partition_guid = {0xe0,0xac,0x1f,0x62,0x82,0xe9,0xfa,0x46,0x86,0x95,0x06,0xb3,0x2c,0x27,0x8c,0x5d}
    };
    __builtin_memcpy(handoff.disk_guid, disk_guid, sizeof disk_guid);
    handoff.disk_blocks = 4096;

    __builtin_memset(&report, 0, sizeof report);
    controller.vendor = 0x1b36;
    controller.subsystem = 0x1af4;
    __builtin_memcpy(controller.serial, "Different NVMe SN 07", sizeof controller.serial);
    __builtin_memcpy(controller.model, "NVMe disk                               ", sizeof controller.model);
    __builtin_memcpy(controller.firmware, "07.05.01", sizeof controller.firmware);
    report.mode = NVME_READ_BLOCK;
    report.lba = 4095;
    report.blocks = handoff.disk_blocks;
    report.block_bytes = 512;
    report.nsid = 7;
    report.entries_bytes = sizeof report.entries;
    __builtin_memcpy(report.eui, route.eui, sizeof report.eui);
    report.controller = controller;
    __builtin_memcpy(report.header, "EFI PART", 8);
    put32(report.header + 8, 0x10000);
    put32(report.header + 12, sizeof handoff.disk_header);
    put64(report.header + 24, 1);
    put64(report.header + 32, report.blocks - 1);
    put64(report.header + 40, 64);
    put64(report.header + 48, report.blocks - 34);
    __builtin_memcpy(report.header + 56, disk_guid, sizeof disk_guid);
    put64(report.header + 72, 7);
    put32(report.header + 80, sizeof report.entries / stride);
    put32(report.header + 84, stride);

    uint8_t *esp = report.entries + 2 * stride;
    __builtin_memcpy(esp, efi_type, sizeof efi_type);
    __builtin_memcpy(esp + 16, route.partition_guid, sizeof route.partition_guid);
    put64(esp + 32, 512);
    put64(esp + 40, 1535);
    seal_gpt();
}

static struct disk_conflict why;

static int matches_read(void) {
    return boot_match(&handoff, &report, &controller, 4095, 24, &why);
}

static int accepts_moved_gpt(void) {
    setup_disk(128);
    return matches_read();
}

static void add_partition(uint32_t index, uint32_t stride, uint64_t first, uint64_t last) {
    uint8_t *entry = report.entries + index * stride;
    __builtin_memcpy(entry, report.entries + 2 * stride, stride);
    entry[16] ^= 1;
    put64(entry + 32, first);
    put64(entry + 40, last);
    seal_gpt();
}

static int rejects_invalid_crc(void) {
    setup_disk(128);
    report.header[16] ^= 1;
    handoff.disk_header[16] ^= 1;
    if (matches_read()) return 0;

    setup_disk(256);
    add_partition(63, 256, 2048, 3071);
    // Change a name in the last sector without invalidating its geometry.
    report.entries[63 * 256 + 56] = 'x';
    return !matches_read();
}

static int accepts_larger_entry_stride(void) {
    setup_disk(256);
    add_partition(0, 256, 2048, 3071);
    return matches_read();
}

static int rejects_invalid_entries(void) {
    setup_disk(128);
    report.entries[2 * 128 + 48] = 8; // GPT attribute bit 3 is reserved.
    seal_gpt();
    if (matches_read()) return 0;

    setup_disk(128);
    add_partition(0, 128, 1535, 2047); // One block overlaps the ESP.
    if (matches_read()) return 0;

    setup_disk(128);
    add_partition(0, 128, 2048, 3071);
    report.entries[16] ^= 1; // Distinct extents with the same unique GUID.
    seal_gpt();
    if (matches_read()) return 0;

    setup_disk(128);
    add_partition(0, 128, 2048, 3071);
    __builtin_memset(report.entries + 16, 0, 16);
    seal_gpt();
    if (matches_read()) return 0;

    setup_disk(128);
    add_partition(0, 128, 2048, 2047);
    if (matches_read()) return 0;

    setup_disk(128);
    add_partition(0, 128, 2048, UINT64_MAX);
    if (matches_read()) return 0;

    setup_disk(128);
    add_partition(0, 128, 63, 511);
    if (matches_read()) return 0;

    setup_disk(128);
    __builtin_memset(handoff.disk_guid, 0, sizeof handoff.disk_guid);
    __builtin_memset(report.header + 56, 0, sizeof handoff.disk_guid);
    seal_gpt();
    return !matches_read();
}

static int accepts_identify_without_read(void) {
    setup_disk(128);
    report.mode = NVME_IDENTIFY;
    report.entries_bytes = 0;
    __builtin_memset(report.header, 0, sizeof report.header);
    return identity_match(&handoff, &report, &controller, 24, &why) && !matches_read();
}

static int rejects_identity_change(void) {
    setup_disk(128);
    // Changing any byte of Identify Controller, including serial byte 20,
    // must invalidate both the Identify result and any attempted read.
    uint8_t *identity = (uint8_t *)&report.controller;
    for (size_t i = 0; i < sizeof report.controller; ++i) {
        identity[i] ^= 1;
        if (identity_match(&handoff, &report, &controller, 24, &why) || matches_read()) return 0;
        if (why.byte != i || why.observed != identity[i]
            || why.expected != (identity[i] ^ 1)) return 0;
        identity[i] ^= 1;
    }

    report.nsid = 1;
    if (identity_match(&handoff, &report, &controller, 24, &why) || matches_read()) return 0;
    report.nsid = 7;
    report.eui[7] ^= 1;
    if (identity_match(&handoff, &report, &controller, 24, &why) || matches_read()) return 0;
    report.eui[7] ^= 1;
    report.blocks++;
    if (identity_match(&handoff, &report, &controller, 24, &why) || matches_read()) return 0;
    report.blocks--;
    report.block_bytes = 4096;
    return !identity_match(&handoff, &report, &controller, 24, &why) && !matches_read();
}

static int rejects_disk_or_partition_change(void) {
    setup_disk(128);
    handoff.disk_guid[15] ^= 1;
    if (matches_read()) return 0;
    handoff.disk_guid[15] ^= 1;
    handoff.disk_header[72] ^= 1;
    if (matches_read()) return 0;
    handoff.disk_header[72] ^= 1;
    route.partition_guid[15] ^= 1;
    if (matches_read()) return 0;
    route.partition_guid[15] ^= 1;
    route.sectors = 1023;
    if (matches_read()) return 0;
    route.sectors = 1024;
    route.partition_number = 1;
    if (matches_read()) return 0;
    route.partition_number = UINT32_MAX;
    if (matches_read()) return 0;
    route.partition_number = 3;
    report.entries[2 * 128] ^= 1; // The selected entry is no longer an ESP.
    seal_gpt();
    return !matches_read();
}

static int rejects_invalid_read(void) {
    setup_disk(128);
    if (boot_match(&handoff, &report, &controller, 1, 24, &why)) return 0;
    report.lba = 4096;
    if (boot_match(&handoff, &report, &controller, 4096, 24, &why)) return 0;
    report.lba = 4095;
    report.entries_bytes -= 512;
    if (matches_read()) return 0;
    report.entries_bytes += 1024;
    return !matches_read();
}

static int rejects_invalid_header_geometry(void) {
    static const struct {
        unsigned offset;
        uint64_t value;
    } bad_lbas[] = {
        {24, 0}, {32, 4094}, {40, 38}, {48, 4063}, {72, 1}, {72, UINT64_MAX},
    };
    for (size_t i = 0; i < sizeof bad_lbas / sizeof *bad_lbas; ++i) {
        setup_disk(128);
        put64(report.header + bad_lbas[i].offset, bad_lbas[i].value);
        seal_gpt();
        if (matches_read()) return 0;
    }

    setup_disk(128);
    // The product wraps to 16 KiB under 32-bit arithmetic.
    put32(report.header + 80, 0x02000080);
    seal_gpt();
    if (matches_read()) return 0;
    put32(report.header + 80, 256);
    put32(report.header + 84, 64);
    seal_gpt();
    if (matches_read()) return 0;
    put32(report.header + 80, 128);
    put32(report.header + 84, 128);
    put32(report.header + 12, 91);
    seal_gpt();
    return !matches_read();
}

static int rejects_reserved_gpt_bytes(void) {
    setup_disk(128);
    report.header[511] = 1; // Reserved bytes outside the header CRC.
    if (matches_read()) return 0;

    setup_disk(256);
    report.entries[2 * 256 + 128] = 1;
    seal_gpt();
    return !matches_read();
}

int main(void) {
    return accepts_moved_gpt() && rejects_invalid_crc() && accepts_larger_entry_stride()
        && rejects_invalid_entries() && accepts_identify_without_read()
        && rejects_identity_change() && rejects_disk_or_partition_change()
        && rejects_invalid_read() && rejects_invalid_header_geometry()
        && rejects_reserved_gpt_bytes() ? 0 : 1;
}
