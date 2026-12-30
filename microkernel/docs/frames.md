# From firmware ownership to a process working set

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

[Startup](README.md) · [Placement](placement.md) · [Operator commands](../../monitor/docs/operator.md)

## Count the same boot twice

Use `status` and `map` at the Q35 prompt. A frame is 4 KiB. Divide
frame counts by 256 to get MiB. There are two ways to partition all
32,768 installed frames.

* The **boot ledger** counts conventional, image and retained frames
  at the final successful firmware exit. It stays fixed for this boot.
* The **live pool** counts free and owned frames. Everything else is
  withheld, including the image. Subtract `free + owned` from 32,768
  to get that remainder. The high-water mark `peak` counts simultaneous
  owners in frames, including diagnostic pressure.

The [UEFI adapter](../../hal/firmware/uefi/map.c) recognizes boot services
code and data and preserves the original descriptors. Only ordinary RAM
with the observed attribute mask `0xF` qualifies on this board. A runtime
bit or unfamiliar attributes disqualify a boot candidate. The
[inventory](../memory.c) checks the same installed bank, complete coverage,
reservations, holes and image as the boot ledger. It excludes the first
MiB from both sources. It counts unsafe boot candidates first, then low
ones, then other holds, so a frame with several claims costs one frame.
Only the rest are eligible. Conventional pages already excluded by board
reservations are never subtracted twice.

For this single-image cold boot, the image includes the handoff, active
stacks, tables, private DMA pages and all pool metadata. ACPI and NVS
stay reserved. Additional live ranges can further restrict either set.
The [host fixtures](../test/test_memory.c) inject overlapping holds,
bad maps and incompatible attributes. ArmVirt never starts this pool.
The QMD0 handoff still expires when startup modules or an independent
kernel enter the picture.

## Change ownership once

[Startup](../start.c) checks that the HAL refuses publication both
before device containment and after DMA proof while the inherited CPU
root is still active. Firmware queues must be stopped, DMA confined
and the test write revoked. The kernel must own its stack, exception
path and untagged translations. See [DMA](../../hal/docs/dma.md) and
[the CPU root decision](../../hal/docs/adr/0001-untagged-translations.md).
Unsafe takeover stops startup. No operator command can request release.

On this one CPU, [the pool](../frame_pool.c) first admits only verified
conventional frames (`before`). It checks the entire release set against
the immutable inventory before changing any owner. It then admits that
set exactly once (`released`). The sum is initial free capacity. Release
is a same-boot gross measurement. To compare builds, also subtract
any loss in conventional capacity, including growth of the live image.

The two 4 KiB sets and five 32-bit counters occupy 8,216 bytes including
alignment. The pool uses one byte per installed frame plus an inventory
pointer, five counters and a flag, for 32,800 bytes on x64. A dedicated
4 KiB supervisor window uses an existing leaf. Code, bookkeeping, page
rounding and any extra mapping tables are all included in the measured
image. The 2 MiB Monitor buffer pool, executable copy, launch records,
driver report and built-in stack still have static backing. They cannot
grow by spending released frames.

## Follow the last user

[The kernel](../frames.c) takes a frame by owner. The
[CPU](../../hal/cpu/x86_64/protection.c) changes the window under the
kernel root, invalidates that translation, clears every byte, restores
the supervisor identity mapping and invalidates again. The window is
writable and non-executable. Interrupt handlers never use it. A returned
frame may contain old bytes until the next allocation clears it.

[Process](../process.c) prefers a recovered frame for the stack of a
single-page upload and can fall back to conventional RAM. Only the physical backing
changes. The private stack remains at `0x40005000`, above an unmapped
guard, with initial stack pointer `0x40006000`. Timer and driver fixtures
use their original static stack. A depleted launch refuses before
binding streams. Preemption keeps the grant. BREAK withdraws the user
mapping but keeps the frame, even across a refused continuation. A
successful continuation maps the same backing. Exit, fault and abort
return it once the old root and stack leaf have retired. The privileged
raw handoff transfers the machine and has no such return path.

## Reserve a process working set

The [private frame interface](../include/private/frame_pool.h) serves
one launch at a time. For a [larger image](../../hal/docs/user.md#map-a-larger-image),
Process supplies the user page counts and asks the CPU for its table
charge. The [host test](../test/test_working_set.c) supplies synthetic
sizes independently of the CPU. Both paths use the same pool.

1. Call `working_reserve` with page counts for code, constants, writable
   storage, usable stack and additional page tables. Include the arena
   in writable storage. Where initialized data and zero fill share a
   page, count it once. Add no backing for the unmapped guard. The
   [kernel](../frames.c) includes one launch record automatically.
2. The kernel counts in 64 bits, checks the installed limit and claims
   frames from the pool. A shortage returns every provisional frame,
   restores the allocation cursor and gives the caller zero. Only a
   complete reservation reaches the CPU clearing window. Every frame
   gets zeroed before the caller receives a nonzero launch number.
3. Start a cursor at zero and call `working_next` until it returns zero.
   This walks the physical frames in ascending order. Assign them to
   code, constants, writable data, stack, launch record and tables in
   that order. Repeating the walk gives the same backing. The caller
   keeps the region sizes. Only physical backing belongs to the pool.
4. Take a `working_hold` before installing references. One CPU hold
   covers the whole CPU mapping lifetime and a separate device hold
   covers any device access. Call `working_retire` only after the HAL
   has removed the last reference in that class. The flags record the
   caller's evidence. Hardware retirement still belongs to the HAL.
5. A suspended launch keeps its reservation even with both holds clear.
   On final teardown, including failure during image setup, call
   `working_release`. A live hold, a stale launch number or a second
   release fails. Launch numbers never wrap into use again.

### Check the charges

Read `working_status` alongside `frame_status`. The former reports the
latest reservation attempt that reached the pool. The latter includes
pressure allocations and the high-water mark for the entire boot.
The monitor's `status` command prints that mark on the `Frames` line.
`Last reservation peak` reports the pool frames claimed in the most recent
reservation attempt. It persists after release or rollback. A command
refused before reservation leaves this sample unchanged, so the
[toolchain observer](../../docs/test/toolchain.md) attributes it only to
commands that reached execution.

| Working count | Meaning |
| --- | --- |
| `initial_free` | Pool capacity before the attempt, in frames |
| `user` | Active process pages taken from the pool |
| `system` | Additional active table pages taken from the pool |
| `in_image` | Active process pages already charged to the boot image |
| `peak` | Most frames claimed from the pool during this attempt, including provisional ones |
| `holds` | Outstanding CPU and device references by class |

After rollback or release only `initial_free` and `peak` persist.
A malformed request or a second launch while busy leaves the counts
alone. The small upload has one pool page and two pages in the image
for code and the launch record. Its page tables also remain in the image.
The existing owner bytes identify the single launch's frames. Six 32-bit
counts and a 64-bit launch number add 32 bytes of static state on x64.
The walk uses a cursor without allocating a temporary frame list.

For larger uploads, the [read-only frame walk](../include/public/md/microkernel/frames.h)
lets the CPU map pages from one launch without giving it allocation or
release operations. The launch record reports the user charge in bytes.
The CPU reuses the original root, pointer table and directory, plus the
idle static leaf as temporary workspace. The additional leaf tables
belong to the working set until final release. Suspension wipes their
translations and keeps the frames available for rebuilding on `cont`.

The host fixture uses 3 code pages, 2 constant pages, 2 data pages, a
16 MiB zero-filled arena, a 256 KiB stack and the launch record. That
costs 4,168 user frames. Ten synthetic table pages bring the peak to
4,178. A withheld frame separates each pair of available frames. Test
an exact fit, then ask for an extra stack page. Pressure also forces
the first, middle and final claims to fail. Check the original inventory,
balance, refusal during live holds, suspension under pressure and cleared
reuse after a failed load.

## Repeat the capacity test

Run `make test-memory test-process` for injected cases. Run `make native`
for the [pressure](../../test/q35/startup/check_frames.py) and
[stack](../../test/q35/execution/check_stack.py) scenarios, or
`make regression` for both firmware pairs and ArmVirt. See the
[regression guide](../../docs/test/regression.md) for evidence paths.
