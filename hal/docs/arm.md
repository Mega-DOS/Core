# Follow one ArmVirt exception through protected EL1

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

[Boot the checkpoint](../../docs/tools/build.md#boot-the-arm-checkpoint) with
`make arm`. Use QEMU only. The first two launches must each reach the
native PL011 marker. The third changes the private handoff version.
Native code must reject it through the independently validated UART
before changing the controller or translation root. Each boot has a
fresh disk overlay, variables store and observation directory.

## Which addresses can the board touch?

The [tree reader](../board/virt/tree.c) retains numeric extents while
the firmware allocation is valid. For this checkpoint require the
generic ECAM host on buses 0 through 255 and an identity-translated
64-bit PCI window. A device-tree node and a firmware descriptor play
different roles. The [loader](uefi.md#armvirt-serial-checkpoint) checks
the UART against every final map. Native entry first checks the
[linked image](../include/private/cpu/aarch64/pages.h) and the whole
aligned handoff record. The record must lie in data, clear of the
tables and guarded stacks. Its base and byte count must match the
loaded PE exactly. The [shared page ledger](../../microkernel/memory.c)
can account for a shorter claim even when it omits a loader page.
Such a claim must produce the PL011 handoff refusal before changing
VBAR or touching the controller. Only a consistent handoff, disk path,
namespace, partition and memory map can reach takeover. No later step
reads the original tree.

The [board](../board/virt/retire.c) accepts the single 128 MiB bank at
`0x40000000` with complete coverage. It checks that firmware has no
conflicting owner in either PCI window. Before each type of register
access it verifies identity translations with Device attributes. An
ECAM page is one PCI function. The 256 pages on bus zero must reveal
only the host and 00:01.0. Check the NVMe class, BAR, interrupt
capabilities and the two inherited admin queue references. Both must
name distinct boot services pages.

## What does a successful firmware exit establish?

Firmware loads `BOOTAA64.EFI` from NVMe namespace one. The
[loader](../firmware/uefi/loader.c) then opens the whole disk and
calls [ReadBlocks](../firmware/uefi/aarch64/efi.S) on LBA 1. X3
requests 512 bytes and X4 points to a page-aligned buffer in the
image. The loader saves the 92-byte GPT header in QMD0.

Check the actual return status of `ExitBootServices()`. On a stale map
key, obtain and validate a fresh map before each retry. Use the final
map from the successful attempt.

**Mega-DOS assumes that a successful exit ends firmware boot activity,
including prior firmware boot I/O.** This is our platform assumption.
We claim no UEFI or hardware guarantee. A failed exit or a warm entry
provides no such assurance.

Check Mega-DOS's own requests, live reservations and inherited device
state independently. A successful exit says nothing about completion
of native work. Refuse takeover on evidence of pending work or any
other contradiction. The separate stack and image placement checks
still apply.

Mask INTx and require MSI-X disabled. Clear controller enable, bound
the wait for ready to clear and withdraw bus mastering. Check PCIe
Transactions Pending before clearing the admin queue registers.
After the final `DSB SY`, [read back](../include/private/virt/retire.h)
the queue sizes, both 64-bit addresses, enable, ready and fatal status.
Require PCI command `0x402` and follow the same MSI-X, PCIe and power
management capability chain. Recheck interrupt masking and pending
work before recording the stop. A late change refuses takeover and
leaves the output claims untouched. The device may already have
changed. Retry from a fresh boot. Never ring a doorbell.

Only PL011 survives the root switch. The host also checks for absence
of a rendered QEMU NVMe bus-master view. A live view contradicts the
reported stop and fails the checkpoint. The presence of an SMMU in
the machine profile alone establishes no isolation.

## Who owns the page tables and stacks?

The [CPU](../cpu/aarch64/protection.c) checks the linked PE extent and
the active RAM translations, then builds [six 4 KiB tables](../include/private/cpu/aarch64/pages.h)
inside the retained image. Only the low root can walk. One L1 table
selects two branches. Each has an L2 and an L3 table. This layout
requires the image to fit in one 2 MiB window. No block or writable
executable mapping is needed.

| Pages | EL1 rights | Backing |
| --- | --- | --- |
| Linked instructions and vectors | Read, execute | Image |
| PE header, constants, retained data including QMD0 and tables | Read | Image |
| Ordinary stack and exception stack | Read, write | Four pages and one page in the image |
| Low guard for each stack | None | Two charged image pages |
| PL011 | Read, write as Device-nGnRnE | One external MMIO page |
| Other devices and all RAM outside the image | None | No CPU mapping |

Every leaf denies EL0 access and execution. The [assembly bridge](../cpu/aarch64/protect.S)
sets VBAR_EL1 and keeps asynchronous exceptions masked. It drains the
table writes and crosses a register-only identity span with translation
off, invalidating the old EL1 translations on this single CPU. It
installs TTBR0_EL1, disables TTBR1 walks, chooses the new memory
attributes and enables write-implies-execute-never. It moves the
ordinary C stack to SP_EL0 while still at EL1 and sets aside SP_EL1
for exceptions. The low guards take effect with the new root.

The CPU probes reads and writes at every former RAM identity address.
It also checks that a less privileged read would fail, without executing
an EL0 instruction. SVC 0x93 then selects the current-level SP0 vector.
Hardware saves the syndrome, return PC and status in registers. The
handler saves two scratch registers and records the syndrome and return
PC in a 32-byte frame on SP_EL1. Only the exact syndrome, continuation
and masked EL1t state can return. ERET restores the ordinary stack.
Unexpected entries park. A nested fault on SP_EL1 uses a different
vector which needs no additional stack. The serial line after return
requires the expected result and both retained queue vetoes.

## Which frames can be lent?

**None in this checkpoint.** Before stopping NVMe the board records the
two inherited queue addresses, the image extent, counts of conventional
and boot services pages and the lowest conventional address. After the
EL1 exception returns, the [board](../board/virt/binding.c) checks that
address against the current QMD0 map. This second call to
[`memory_account`](../../microkernel/memory.c) repeats the coverage and
overlap checks. The original check still precedes controller access.
Both queue addresses must still name distinct boot services pages.

The [firmware adapter](../include/private/uefi/map_validation.h) requires
conventional memory with exactly `0x8` (write-back capability only) for
this Arm candidate. Additional restrictions or capabilities fail the
check. The [shared release classification](../firmware/uefi/map.c)
still requires `0xF`. The Arm query returns only the page's index in
the bank. Page `0x40000000` has index 0 and page `0x47fff000` has index
32,767. PL011 prints the address reconstructed from that index. The
page stays unmapped. Arm starts no [frame pool](../../microkernel/docs/frames.md).

Keep the image including both guards, all boot services memory and
other reservations charged. The queues are already part of those
charges. A retained span covering even one otherwise suitable page
vetoes that page. Run `make test-virt` to check both bank ends, move
such a reference, change the map and retry. A refused query preserves
the last index and all input records.

## How can we test clearing while every frame is held?

`make test-virt` gives the [preparation check](../include/private/virt/prepare.h)
one dirty 4 KiB copy owned by the host test. Its physical address
label is only an input to the comparison with the current page query.
The check never follows that address. The fixture supplies retained
pages and live transfer ranges. A missing list, a stale alias, an
invalid range or even a one-byte overlap vetoes the copy before any
store. Move the last reference outside the page and retry. The test
compares every byte, the label and the adjacent storage.

Use a whole-bank veto only for an explicit unresolved live conflict
that could reach the entire bank. For example, withhold every page
if a known outstanding Mega-DOS transfer could write anywhere in RAM.
After a successful exit, prior firmware boot I/O adds no such hold.

The guest still clears no frames. The next native test is to reserve
and charge one eligible frame exclusively. Recheck the final map,
live references and cache attributes before the first store. Give the
frame a single writable, non-executable EL1 mapping. Verify that no
other CPU mapping or device can reach it. Maintain that isolation
while clearing and checking all 4,096 bytes. Remove the temporary
mapping, invalidate its translation and independently verify its
absence. Keep the frame charged and inaccessible to EL0 throughout
the test.

## Recheck the evidence

The [entry trace](../../test/virt/entry.py) follows the linked PCs from
EFI through the stack switch, SVC, vector and continuation. After the
marker, QMP stops that guest. A [private register reader](../../test/virt/registers.py)
asks QEMU for the system register numbers. It reads the actual roots,
control registers, vector base and banked exception stack. No guest
write, breakpoint or software single step is involved.

The [independent reader](../../test/virt/protection.py) compares the
physical image with the linked code and constants. It uses the traced X0
and X1 to find QMD0, reconciles all 32,768 frames and walks the live
root across every slot. The permitted leaves come from the PE and the
observed stack and UART ranges. Any extra alias, wrong permission,
missing guard, live queue or conflicting count fails the boot.
The SP just before the stack switch must name a boot services data
page separate from both queues. Those three pages must be absent
from the new root. This identifies one former stack page only.
Compare the disk's full LBA 1 with a single aligned, read-only data
page outside QMD0, stacks, guards and tables. Also compare its header
with QMD0. These bytes locate a retained copy inside the charged image.
See [the report guide](../../docs/tools/qemu.md#locate-an-incomplete-arm-boot)
for filenames. Short boots check PL011 and the machine ranges only.
