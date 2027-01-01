# Follow ArmVirt program preparation through protected EL1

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
the active RAM translations, then builds [thirteen 4 KiB tables](../include/private/cpu/aarch64/pages.h)
inside the retained image. TTBR0_EL1 selects one root at a time. The
ordinary root uses six tables. One L1 table selects two branches, each
with an L2 and an L3. The temporary root shares the image L3 and the
two PL011 tables. Its own L0, L1 and RAM L2 lead to one extra L3.
The program root shares the same three tables. Its L0, L1 and RAM L2
cost another 12 KiB in the image. Its last level uses the cleared
native frame outside the image. The image must fit in one 2 MiB window.
The frame and program must fit in a different window in the same
1 GiB range. Reject any other layout.

| Pages | EL1 rights | Backing |
| --- | --- | --- |
| Linked instructions and vectors | Read, execute | Image |
| PE header, constants, retained data including QMD0 and tables | Read | Image |
| Ordinary stack and exception stack | Read, write | Four pages and one page in the image |
| Low guard for each stack | None | Two charged image pages |
| PL011 | Read, write as Device-nGnRnE | One external MMIO page |
| Native frame under the temporary root | Read, write, never execute | One conventional page |
| Program code and launch record under the program root | Read, write during preparation and scrub, read only when sealed, never execute | One page each |
| Program stack under the program root | Read, write, never execute | One page |
| Low guard for the program stack | None | No program charge |
| Other devices and remaining RAM outside the image | None | No CPU mapping |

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
32,767. The board verifies the address reconstructed from the index
and charges the page to a single native slot on the ordinary stack.
PL011 reports the immutable conventional total and the number left
after that charge. Arm starts no [frame pool](../../microkernel/docs/frames.md).

Keep the image including both guards, all boot services memory and
other reservations charged. The queues are already part of those
charges. A retained span covering even one otherwise suitable page
vetoes that page. Run `make test-virt` to check both bank ends, move
such a reference, change the map and retry. A refused query preserves
the last index and all input records.

## How can EL1 clear one page while every frame is held?

1. After SVC returns, the [board](../board/virt/start.c) checks the
   final inventory and [live references](../include/private/virt/prepare.h).
   It starts no native I/O. The CPU compares **every** descriptor,
   including empty slots, before admitting the frame. The active root
   must still give L2 translation faults for reads and writes at both
   privilege levels.
2. Switch TTBR0_EL1 to the temporary root. Both roots agree on every
   common mapping. Drain stores before the switch, synchronize, invalidate
   all EL1 translations on this CPU with `TLBI VMALLE1`, then complete
   the invalidation with `DSB SY` and `ISB`. The tables themselves
   stay read-only. Only one identity leaf now reaches the frame. Check
   EL1 read and write translations for the same write-back page and
   require EL0 permission faults. Execute-never applies at both levels.
3. Fill 4,096 bytes with `0xA5`. Hold a reader's reference to the
   page and compare every byte. The clear must refuse and a second
   comparison must find every byte intact. Drop only the reader's
   reference. Retry the same map and ownership checks, store zeros
   and compare all 4,096 bytes again. The assembly loop accumulates
   differences across the full page.
4. Restore the ordinary root and repeat the invalidation, including
   on a failed comparison. Check the root, four translation faults
   and the complete table contents. The inactive descriptors remain
   in the image. The ordinary root cannot reach the frame. Its charge
   remains until halt and refuses a second reservation.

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

## How does the program use that frame?

The temporary root still has a descriptor for the frame. Keep its
native charge and use it only as the program's L3 table. The
[layout](../include/private/cpu/aarch64/protection.h) uses the existing
[`user_layout`](../include/public/md/hal/execution.h) with no writable
data segment. Starting at the table, count one page to code, two to
the launch record, three to the unmapped guard and four to the stack.
The stack grows down from the next boundary. Check alignment, the
address limit and room for all five slots before adding offsets.

1. Recheck each backing page against the final inventory, image,
   native slot and live references. Reserve all three together on
   the ordinary stack. Keep the original map and queue holds intact.
   No mapping names the guard. No program page can alias the table.
2. Return to the ordinary root and invalidate before editing the
   inactive L3 through the temporary root. Compare all 512 previous
   entries before storing and read back all 512 afterwards. Return
   through the ordinary root again. Each switch uses the same barriers
   and invalidation. Under the program root both the table's own
   address and the guard must fault at L3. Check EL1 and EL0 read and
   write translations at all five addresses.
3. Clear and verify three whole pages. Copy the eight instruction bytes
   and hold a reader's reference to the empty record. The record copy
   must fail. Verify the code and all remaining zeroes, including the
   untouched record and stack. Drop the reader, scrub and verify all
   three pages, then withdraw every program leaf. Demand L2 faults
   under the ordinary root before dropping the three charges.
4. Reserve the same pages again and repeat the initial clear. This time
   copy the code and the 48-byte MDLP launch record with no grants.
   Its minimum and maximum are both 12,288 bytes. Seal the code and
   record read-only and verify both prefixes, all padding and the empty
   stack. The instructions would load the record length at X0 + 8 into
   W0 and return 48. **Neither instruction executes here.**
5. Reopen the pages for scrub, verify zeroes and repeat withdrawal.
   At halt only the native table charge remains outside the original
   reservations. An unexpected failure parks without granting access.
   Never drop an uncertain charge or hand a page to an allocator.

The next proof needs EL0 entry, a checked return and a contained fault
on a separate boot. Common code retains permission to resume. This
single-CPU exercise makes no user loan and starts no native transfer.

## Recheck the evidence

The [entry trace](../../test/virt/entry.py) follows the linked PCs from
EFI through the stack switch, SVC, vector and continuation. It samples
TTBR0_EL1 and all four translation results before, during and after the
window. At each byte-loop exit check the address, expected value,
six leading words, prefix length, final offset 4,096 and zero accumulated
difference. The loop starts after any independently checked prefix.
After the marker,
QMP stops that guest. A [private register reader](../../test/virt/registers.py)
asks QEMU for the system register numbers. It reads the actual roots,
control registers, vector base and banked exception stack. No guest
write, breakpoint or software single step is involved.

The [independent reader](../../test/virt/protection.py) compares the
physical image with the linked code and constants. It uses the traced X0
and X1 to find QMD0, reconciles all 32,768 frames and walks all three
observed roots in the retained image. The permitted leaves come from
the PE, observed stack and UART ranges and the lowest conventional
page in the raw map. Only the temporary walk may map that page.
The final program walk must use that external L3 and add no leaves.
Check the native and program slots against each sampled stack pointer
and the final stack bytes. The native charge must survive and all
three program slots must be empty.

For the two attempts the trace adds 42 translation probes and 18 page
comparisons. The host checks five sampled descriptor readbacks per
edit and the resulting permissions. Only the guest checks all 512
entries during each edit. At the stop, separate physical reads of
`frame.bin`, `code.bin`, `record.bin` and `stack.bin` must each return
4,096 zeros. A stage name only identifies the probe reached. Require
the full protection result to confirm the checks.

The SP just before the stack switch must name a boot services data
page separate from both queues. Those three pages must be absent
from the new root. This identifies one former stack page only.
Compare the disk's full LBA 1 with a single aligned, read-only data
page outside QMD0, stacks, guards and tables. Also compare its header
with QMD0. These bytes locate a retained copy inside the charged image.
See [the report guide](../../docs/tools/qemu.md#locate-an-incomplete-arm-boot)
for filenames. Short boots check PL011 and the machine ranges only.
