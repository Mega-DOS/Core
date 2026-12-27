# From firmware ownership to an uploaded stack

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

[Process](../process.c) prefers a recovered frame for an uploaded
program and can fall back to conventional RAM. Only the physical backing
changes. The private stack remains at `0x40005000`, above an unmapped
guard, with initial stack pointer `0x40006000`. Timer and driver fixtures
use their original static stack. A depleted launch refuses before
binding streams. Preemption keeps the grant. BREAK withdraws the user
mapping but keeps the frame, even across a refused continuation. A
successful continuation maps the same backing. Exit, fault and abort
return it once the old root and stack leaf have retired. The privileged
raw handoff transfers the machine and has no such return path.

## Repeat the capacity test

Run `make test-memory test-process` for injected cases. Run `make native`
for the [pressure](../../test/q35/startup/check_frames.py) and
[stack](../../test/q35/execution/check_stack.py) scenarios, or
`make regression` for both firmware pairs and ArmVirt. See the
[regression guide](../../docs/test/regression.md) for evidence paths.
