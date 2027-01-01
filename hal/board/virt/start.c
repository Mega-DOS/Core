// hal/board/virt/start.c  |  Validate entry and reach protected EL1.
//
// The single image retains every frame while replacing firmware translations.
// PL011 polling follows the Design UEFI probe. See ../../docs/arm.md.
//
// Copyright (c) 2026 Mega-DOS contributors. Co-authored with OpenAI Codex.
// MIT, see LICENSE.

#include "uefi/bootstrap.h"
#include <md/microkernel/memory.h>
#include "cpu/aarch64/cpu.h"
#include "virt/firmware.h"
#include "virt/pl011.h"
#include "cpu/aarch64/protection.h"
#include "virt/prepare.h"
#include "virt/retire.h"

static volatile uint32_t *console;

static void put(char c) {
    if (!pl011_put(console, (uint8_t)c)) cpu_halt();
}

static void line(const char *s) {
    while (*s) put(*s++);
}

static void number(uint64_t value, unsigned base) {
    char digits[20];
    unsigned n = 0;
    do {
        digits[n++] = "0123456789ABCDEF"[value % base];
        value /= base;
    } while (value);
    while (n) put(digits[--n]);
}

static void decimal(uint64_t value) { number(value, 10); }

static bool same(const uint8_t *a, const void *expected, unsigned count) {
    const uint8_t *b = expected;
    for (unsigned i = 0; i < count; ++i)
        if (a[i] != b[i]) return false;
    return true;
}

static bool matches_boot_source(const struct handoff *boot) {
    // This is a trusted test fixture, not a signature check. Match the
    // actual loaded file, NVMe namespace and ESP to tools/build/disk.py.
    static const uint16_t file[] = u"\\EFI\\BOOT\\BOOTAA64.EFI";
    static const uint8_t disk[] = {
        0x3b,0xa0,0x0c,0x22,0x51,0xe1,0xab,0x46,0x9a,0x6b,0x9a,0x2f,0x75,0x2d,0x2d,0x99
    };
    static const uint8_t esp[] = {
        0xe0,0xac,0x1f,0x62,0x82,0xe9,0xfa,0x46,0x86,0x95,0x06,0xb3,0x2c,0x27,0x8c,0x5d
    };
    // The file node adds a four-byte header and a four-byte end node
    // to the UTF-16 path including its terminator.
    if (boot->platform_table || boot->disk_blocks != 135168
        || !same(boot->disk_guid, disk, sizeof disk)
        || boot->file_bytes != sizeof file + 8 || boot->file[0] != 4 || boot->file[1] != 4
        || boot->file[2] != sizeof file + 4 || boot->file[3]
        || !same(boot->file + 4, file, sizeof file)
        || !same(boot->file + 4 + sizeof file, "\x7f\xff\x04\0", 4)
        || boot->device_bytes != 80
        || !same(boot->device, "\x02\x01\x0c\0\xd0\x41\x03\x0a\0\0\0\0"
                               "\x01\x01\x06\0\0\x01", 18)) return false;
    // The final 46 bytes are a GPT hard drive node and end node.
    // The preceding 16-byte messaging node must name NVMe namespace 1.
    // In the hard drive node the 16-byte partition signature begins at
    // byte 24. Bytes 40 and 41 select GPT and a GUID signature.
    const uint8_t *hd = boot->device + boot->device_bytes - 46;
    return same(hd - 16, "\x03\x17\x10\0\x01\0\0\0", 8)
        && same(hd, "\x04\x01\x2a\0\x01\0\0\0", 8) && same(hd + 24, esp, sizeof esp)
        && same(hd + 40, "\x02\x02\x7f\xff\x04\0", 6);
}

static bool prepare_frame(const struct virt_inventory *source, volatile struct span *slot) {
    // No native requests exist. The retired queues remain boot pages,
    // and the complete image, both guards included, remains reserved.
    struct span holds[2] = {source->claims->image};
    struct virt_references refs = {.holds = holds, .count = 1};
    if (!virt_charge(source, &refs, slot)) return false;
    volatile uint8_t *bytes = arm_open(slot->base);
    if (!bytes) return false;

    // Give a reader a retained reference to a known dirty page. Refuse
    // the clear while it still needs the original data. Compare all the
    // bytes again, drop only that reference, then retry on the same page.
    for (size_t i = 0; i < PAGE; ++i) bytes[i] = 0xa5;
    holds[1] = (struct span){slot->base, PAGE};
    refs.count = 2;
    bool preserved = !arm_difference(&slot->base, 0xa5, 0)
        && !virt_clear(source, &refs, slot, bytes)
        && !arm_difference(&slot->base, 0xa5, 0);
    refs.count = 1;
    bool cleared = preserved && virt_clear(source, &refs, slot, bytes)
        && !arm_difference(&slot->base, 0, 0);
    // Withdraw even on comparison or retry failure. Keep the slot live
    // on the caller's stack and require it to veto another reservation.
    return arm_close() && cleared && slot->base == source->claims->candidate
        && slot->bytes == PAGE && !virt_charge(source, &refs, slot);
}

// The observer independently checks the six leading words, the length
// skipped by the byte loop and the result over every remaining byte.
static bool verify_program(const struct virt_program *job, unsigned populated) {
    for (unsigned i = 0; i < ARM_PARTS; ++i) {
        const volatile uint8_t *bytes = (const volatile uint8_t *)job->pages[i];
        const uint8_t *data = i == ARM_CODE ? (const uint8_t *)arm_code : (const uint8_t *)virt_record;
        size_t prefix = i >= populated ? 0 : i == ARM_CODE ? sizeof arm_code : sizeof virt_record;
        for (size_t j = 0; j < prefix; ++j)
            if (bytes[j] != data[j]) return false;
        if (arm_difference(&job->pages[i], 0, prefix)) return false;
    }
    return true;
}

static bool scrub_program(const struct virt_inventory *source, const struct virt_references *refs,
                          const struct virt_program *job) {
    if (!virt_program_ready(source, refs, job)) return false;
    for (unsigned i = 0; i < ARM_PARTS; ++i) {
        volatile uint8_t *bytes = (volatile uint8_t *)job->pages[i];
        for (size_t j = 0; j < PAGE; ++j) bytes[j] = 0;
    }
    return verify_program(job, 0);
}

static bool prepare_program(const struct virt_inventory *source, const volatile struct span *native,
                            struct virt_program *job, bool conflict) {
    struct span holds[] = {source->claims->image, {native->base, native->bytes}, {0, PAGE}};
    struct virt_references refs = {.holds = holds, .count = 2};
    if (!virt_reserve_program(source, &refs, native, job)
        || !arm_program(job->pages, ARM_EMPTY, ARM_FILL)
        || !scrub_program(source, &refs, job)
        || !virt_populate(source, &refs, job, ARM_CODE, (volatile uint8_t *)job->pages[ARM_CODE]))
        return false;
    // A reader keeps the empty record across the first attempted copy.
    // Verify the earlier code, empty record and stack before rollback.
    holds[2].base = job->pages[ARM_RECORD];
    if (conflict) refs.count++;
    bool copied = virt_populate(source, &refs, job, ARM_RECORD,
                                (volatile uint8_t *)job->pages[ARM_RECORD]);
    if (conflict) {
        if (copied || !verify_program(job, 1)) return false;
        refs.count--;
    } else {
        if (!copied || !arm_program(job->pages, ARM_FILL, ARM_SEALED)
            || !verify_program(job, 2)
            || !arm_program(job->pages, ARM_SEALED, ARM_SCRUB)) return false;
    }
    return scrub_program(source, &refs, job)
        && virt_finish_program(source, &refs, job, conflict ? ARM_FILL : ARM_SCRUB);
}

[[noreturn]] void kernel_entry(const struct handoff *boot, size_t bytes) {
    // The native stub switched stacks and masked interrupts. Sample this
    // C frame before taking ownership. There are no further UEFI calls.
    uintptr_t sp = cpu_stack(), bottom = (uintptr_t)bootstrap.data;
    const struct virt_resources *board = virt_board();
    if (cpu_level() != 1 || !board || sp % 16
        || sp < bottom || sp >= bottom + sizeof bootstrap.data) cpu_halt();
    // The loader proved this console independently of the handoff version.
    // No address from a rejected record is ever used as a device pointer.
    if (!cpu_device_page(board->uart.base)) cpu_halt();
    console = (volatile uint32_t *)board->uart.base;
    struct ledger sum;
    // The ledger accounts for the *claimed* span. First require the
    // complete linked extent and the actual record's place in it while
    // the inherited vector, queues and translations are still intact.
    if (!arm_check_handoff(boot, bytes)
        || boot->magic != STAGE0 || boot->version != HANDOFF_VERSION
        || boot->length != bytes || boot->armed || !matches_boot_source(boot)
        || !memory_account(boot, (uintptr_t)boot, &board->memory, &sum)) {
        line("\r\nMD-CORE ARM HANDOFF REFUSED\r\n");
        cpu_halt();
    }
    struct virt_claims claims;
    if (!arm_prepare() || !virt_retire(board, boot, &claims)
        || claims.conventional != sum.free || claims.boot > sum.retained) {
        line("\r\nMD-CORE ARM TAKEOVER REFUSED\r\n");
        cpu_halt();
    }
    if (!arm_protect(boot, board->uart.base, board->memory.banks[0].base, claims.candidate))
        cpu_halt();
    struct virt_inventory source = {boot, (uintptr_t)boot, &board->memory, &claims};
    volatile struct span native = {};
    if (arm_probe() != 0x93 || cpu_level() != 1
        || !virt_queue_hold(&claims, claims.submission)
        || !virt_queue_hold(&claims, claims.completion)
        || !prepare_frame(&source, &native)) cpu_halt();
    struct virt_program job = {};
    struct user_layout program;
    if (!arm_program_layout(native.base, &program)
        || !prepare_program(&source, &native, &job, true)
        || !prepare_program(&source, &native, &job, false)
        || job.pages[0] || job.pages[1] || job.pages[2]
        || native.base != claims.candidate || native.bytes != PAGE) {
        // No grant on an unexpected result. Withdraw any live mapping,
        // keep uncertain charges and park on the ordinary root.
        arm_close();
        cpu_halt();
    }

    line("\r\nUEFI revision "); decimal(boot->uefi_revision);
    line(" firmware "); decimal(boot->firmware_revision);
    line("\r\nNative EL"); decimal(cpu_level());
    line("  stack used "); decimal(bottom + sizeof bootstrap.data - sp);
    line("\r\nMD-CORE AArch64 virt-10.0 DT PL011 base "); number(board->uart.base, 16);
    line(" bytes "); decimal(board->uart.bytes); line("\r\n");
    line("Boot NVMe GPT EFI/BOOT/BOOTAA64.EFI\r\n");
    line("RAM base "); number(board->memory.banks[0].base, 16);
    line(" pages "); decimal(sum.total);
    line(" conventional "); decimal(sum.free);
    line(" image "); decimal(sum.image);
    line(" retained "); decimal(sum.retained);
    line("\r\nEL1 SVC 93 returned  NVMe stopped  queues held ");
    number(claims.submission, 16); put(' '); number(claims.completion, 16);
    line("\r\nBoot pages held "); decimal(claims.boot);
    line("  candidate "); number(native.base, 16);
    line(" unmapped  lendable 0");
    line("\r\nEL1 conflict preserved  retry cleared 4096  native 1  remaining ");
    decimal(sum.free - 1);
    line("\r\nEL1 program code "); number(program.text, 16);
    line("  record "); number(program.record, 16);
    line("  guard "); number(program.stack - PAGE, 16);
    line("  stack "); number(program.stack, 16);
    line("\r\nProgram charged 3  conflict preserved  rollback 3  retry sealed  released 3  owned 0");
    line("\r\nMD-CORE ARM POST-UEFI OK\r\n");
    cpu_halt();
}
