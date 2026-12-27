// hal/test/firmware/uefi/test_route.c  |  Exercise bounded UEFI path validation on Q35.
//
// The path fixture describes one root, endpoint, namespace and GPT partition.
// See hal/docs/uefi.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include <md/hal/q35_route.h>

// Q35 MAP output for the default UTM disk, from Device path through End.
static const uint8_t fixture[] = {
    0x02,0x01,0x0c,0x00,0xd0,0x41,0x03,0x0a,0x00,0x00,0x00,0x00,0x01,0x01,0x06,0x00,
    0x00,0x01,0x03,0x17,0x10,0x00,0x01,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,
    0x00,0x00,0x04,0x01,0x2a,0x00,0x01,0x00,0x00,0x00,0x00,0x08,0x00,0x00,0x00,0x00,
    0x00,0x00,0x00,0x00,0x02,0x00,0x00,0x00,0x00,0x00,0xe0,0xac,0x1f,0x62,0x82,0xe9,
    0xfa,0x46,0x86,0x95,0x06,0xb3,0x2c,0x27,0x8c,0x5d,0x02,0x02,0x7f,0xff,0x04,0x00,
};

static struct handoff handoff;

static void setup(void) {
    __builtin_memset(&handoff, 0, sizeof handoff);
    __builtin_memcpy(handoff.device, fixture, sizeof fixture);
    handoff.device_bytes = sizeof fixture;
}

static int valid_moved_endpoint(void) {
    setup();
    handoff.device[17] = 3;
    handoff.device[22] = 7;
    handoff.device[38] = 3;
    struct boot_route route;
    return q35_boot_route(&handoff, 24, &route) && !q35_boot_route(&handoff, 280, &route)
        && route.device == 3 && route.function == 0 && route.nsid == 7
        && route.partition_number == 3;
}

static int rejects_invalid_pci_function(void) {
    setup();
    handoff.device[16] = 1;
    struct boot_route route;
    return !q35_boot_route(&handoff, 8, &route);
}

static int rejects_wrapped_partition(void) {
    setup();
    for (unsigned i = 0; i < 8; ++i) handoff.device[42 + i] = 0xff;
    struct boot_route route;
    return !q35_boot_route(&handoff, 8, &route);
}

static int rejects_bad_paths(void) {
    struct boot_route route;
    setup();
    for (unsigned i = 0; i < sizeof fixture; ++i) {
        handoff.device_bytes = i;
        if (q35_boot_route(&handoff, 8, &route)) return 0;
    }
    handoff.device_bytes = sizeof fixture + 4; // Second instance after End Entire.
    if (q35_boot_route(&handoff, 8, &route)) return 0;
    handoff.device_bytes = sizeof handoff.device + 1;
    if (q35_boot_route(&handoff, 8, &route)) return 0;
    // Unknown root UID, oversized PCI node, bridge hop, non-GPT signature,
    // End Instance and a short End Entire all fail before granting access.
    static const uint8_t offsets[] = {8, 15, 18, 75, 77, 78};
    for (unsigned i = 0; i < sizeof offsets; ++i) {
        setup();
        handoff.device[offsets[i]] = 1;
        if (q35_boot_route(&handoff, 8, &route)) return 0;
    }
    return 1;
}

static void put32(uint8_t *p, uint32_t value) {
    for (unsigned i = 0; i < 4; ++i) p[i] = (uint8_t)(value >> (i * 8));
}

static int rejects_invalid_route_numbers(void) {
    struct boot_route route;
    setup();
    put32(handoff.device + 22, 0);
    if (q35_boot_route(&handoff, 8, &route)) return 0;
    put32(handoff.device + 22, UINT32_MAX); // The broadcast NSID names no specific namespace.
    if (q35_boot_route(&handoff, 8, &route)) return 0;
    put32(handoff.device + 22, 1);
    put32(handoff.device + 38, 0);
    return !q35_boot_route(&handoff, 8, &route);
}

int main(void) {
    return valid_moved_endpoint() && rejects_invalid_pci_function()
        && rejects_wrapped_partition() && rejects_bad_paths() && rejects_invalid_route_numbers() ? 0 : 1;
}
