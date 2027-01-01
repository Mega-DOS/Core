"""test/virt/checkpoint.py  |  Validate ArmVirt PL011 and live memory maps.

Match the complete startup ledger or the exact terminal refusal after
the native entry boundary. See ../../docs/test/regression.md.

Copyright (c) 2026 Mega-DOS contributors. Co-authored with OpenAI Codex.
MIT, see LICENSE.
"""

import re

from tools.build.ports import CPUS
from tools.qemu.engine import MACHINES

SUCCESS = b"MD-CORE ARM POST-UEFI OK\r\n"
REFUSAL = b"MD-CORE ARM HANDOFF REFUSED\r\n"
PAGE_BYTES = 4096
RAM_PAGES = MACHINES["virt"].ram_mib * 1024 * 1024 // PAGE_BYTES
HEX_ADDRESS = rb"(0|[1-9A-F][0-9A-F]{0,15})"
CHECKPOINT = re.compile(
    rb"UEFI revision [0-9]{1,10} firmware [0-9]{1,10}\r\n"
    rb"Native EL1  stack used ([0-9]{1,5})\r\n"
    rb"MD-CORE AArch64 virt-10\.0 DT PL011 base " + HEX_ADDRESS + rb" bytes ([1-9][0-9]{0,19})\r\n"
    rb"Boot NVMe GPT EFI/BOOT/BOOTAA64\.EFI\r\n"
    rb"RAM base " + HEX_ADDRESS + rb" pages ([0-9]{1,5}) conventional ([0-9]{1,5}) "
    rb"image ([0-9]{1,5}) retained ([0-9]{1,5})\r\n"
    rb"EL1 SVC 93 returned  NVMe stopped  queues held " + HEX_ADDRESS + b" " + HEX_ADDRESS +
    rb"\r\nBoot pages held ([1-9][0-9]{0,4})  candidate " + HEX_ADDRESS +
    rb" unmapped  lendable 0\r\n"
    rb"EL1 conflict preserved  retry cleared 4096  native 1  remaining ([0-9]{1,5})\r\n"
    rb"EL1 program code " + HEX_ADDRESS + rb"  record " + HEX_ADDRESS +
    rb"  guard " + HEX_ADDRESS + rb"  stack " + HEX_ADDRESS + rb"\r\n"
    rb"Program charged 3  conflict preserved  rollback 3  retry sealed  released 3  owned 0\r\n" + SUCCESS)


def machine_ranges(mtree):
    if not isinstance(mtree, str) or not mtree:
        raise ValueError("Missing QEMU memory map for Arm checkpoint")
    # A FlatView shows the effective physical addresses after alias and
    # priority resolution. Only the CPU's system view can prove the ranges
    # seen by native code. QEMU prints inclusive ends.
    views = [part.splitlines() for part in re.split(r"^FlatView #[0-9]+\r?$", mtree, flags=re.M)[1:]]
    cpu = ' AS "cpu-memory-0", root: system'
    system = ' AS "memory", root: system'
    visible = [view for view in views if cpu in view]
    if len(visible) != 1 or visible[0].count(cpu) != 1 or visible[0].count(system) != 1:
        raise ValueError("Missing or ambiguous QEMU CPU memory view")
    ram, uart = [], []
    for line in visible[0]:
        region = re.fullmatch(r"  ([0-9a-f]{16})-([0-9a-f]{16}) \(prio -?[0-9]+, ([^)]*)\): (.*)", line)
        if region is None:
            continue
        start, end, kind, name = region.groups()
        extent = int(start, 16), int(end, 16)
        if kind == "ram":
            ram.append((name, extent))
        if name.split(" @", 1)[0] == "pl011":
            uart.append((kind, name, extent))
    if len(ram) != 1 or ram[0][0] != "mach-virt.ram":
        raise ValueError("Missing or ambiguous QEMU RAM range")
    if len(uart) != 1 or uart[0][:2] != ("i/o", "pl011"):
        raise ValueError("Missing or ambiguous QEMU PL011 range")
    ram_start, ram_end = ram[0][1]
    uart_start, uart_end = uart[0][2]
    if (ram_end - ram_start + 1 != RAM_PAGES * PAGE_BYTES or ram_start % PAGE_BYTES
            or uart_end < uart_start or max(ram_start, uart_start) <= min(ram_end, uart_end)):
        raise ValueError("Invalid QEMU RAM or PL011 range")
    return (ram_start, ram_end - ram_start + 1), (uart_start, uart_end - uart_start + 1)


def report(serial, negative=False, *, mtree=None):
    # Firmware shares the UART. Require one complete report starting on
    # its own line. Never skip a failed attempt to find a later success.
    first = re.search(rb"UEFI revision |Native EL|MD-CORE", serial)
    if first and (not first.start() or serial[first.start() - 1] == 10):
        native = serial[first.start():]
        if negative and native == REFUSAL:
            return native
        if not negative and (match := CHECKPOINT.fullmatch(native)):
            used, uart_base, uart_size, ram_base, pages, *counts = match.groups()[:8]
            sq, cq, held, first, remaining, *program = match.groups()[8:]
            addresses = {int(x, 16) for x in (sq, cq, first)}
            used, pages = int(used), int(pages)
            counts = tuple(map(int, counts))
            if (0 < used <= CPUS["aarch64"].stack and used % 16 == 0
                    and min(counts) > 0 and int(remaining) + 1 == counts[0]
                    and sum(counts) == pages == RAM_PAGES):
                ram, uart = machine_ranges(mtree)
                if (int(ram_base, 16), pages * PAGE_BYTES) != ram:
                    raise ValueError("Arm checkpoint RAM does not match QEMU memory map")
                if (int(uart_base, 16), int(uart_size)) != uart:
                    raise ValueError("Arm checkpoint PL011 does not match QEMU memory map")
                if (not 2 <= int(held) <= counts[2] or len(addresses) != 3 or any(
                        address % PAGE_BYTES or not ram[0] <= address < sum(ram) for address in addresses)):
                    raise ValueError("Invalid Arm candidate or inherited queue charge")
                table = int(first, 16)
                code, record, guard, stack = (table + i * PAGE_BYTES for i in range(1, 5))
                # Check the guard's virtual position. It has no backing
                # frame, so a held physical queue can have that address.
                if ([int(x, 16) for x in program] != [code, record, guard, stack] or counts[0] < 4
                        or stack >= sum(ram) or stack >> 21 != table >> 21
                        or addresses.intersection((code, record, stack))):
                    raise ValueError("Invalid Arm program backing or guard")
                return native
    raise ValueError(f"Invalid Arm checkpoint on PL011: {serial[-512:]!r}")
