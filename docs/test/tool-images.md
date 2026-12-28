# Give a program room to work

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

Two guest-built programs both occupy 26,624 bytes in monitor buffers.
One needs 201 physical frames to run. The other needs 202. Keep exactly
201 frames available and try both.

[Core #74](https://github.com/Mega-DOS/Core/issues/74) exercises the
[Buildchain #4](https://github.com/Mega-DOS/Buildchain/issues/4) pair.
The old assembler and linker capped each section at 128 KiB. The
assembler itself needs 284,736 bytes of zero-filled storage in the
reference cross-build. Its source and object buffers would both grow
if we simply raised their common limit.

## Repeat the four boots

Use the Core checkout containing this guide and
[prepare the host tools and both OVMF pairs](../tools/qemu.md#prepare-the-host).
Use Apple Clang 21.0.0 and LLD 19.1.7 from Zig 0.14.1 for the pinned
builds. Make the linker available to both Core checkouts. Starting
from Core with three new sibling directories, run

```sh
git clone https://github.com/Mega-DOS/Core.git ../Core-cc65
git -C ../Core-cc65 switch --detach ac82d547e7a8ab3bd1ab0c38ef29e6761cb0c3ab
git clone https://github.com/Mega-DOS/Buildchain.git ../Buildchain-tools
git -C ../Buildchain-tools switch --detach 0e117ef5da4486f08b205a871906658f6d2e53fb
git -C ../Buildchain-tools worktree add --detach ../Buildchain-cc65 68b2dea61d9a88d31c2628d5c374e6e76fc588b4
make -C ../Buildchain-cc65 build test MD_CORE=../Core-cc65
make -C ../Buildchain-tools assembler test-assembler linker test-linker MD_CORE=../Core-cc65
make tool-images COMPILER_DIR=../Buildchain-cc65/.build/cc65 \
  ASSEMBLER_DIR=../Buildchain-tools/.build/as LINKER_DIR=../Buildchain-tools/.build/ld
```

[The host driver](../../test/compiler.py) checks the clean manifests,
source and tool identities before boot. With no directories it records
**unexercised**. A partial set, a changed binary or an earlier AS or LD
fails the command. The [original linker experiment](linker.md) keeps
its original pins. Core regression requires no external tools.

Each firmware pair boots separately in serial and VGA modes with
one CPU and 128 MiB. Add `TOOL_IMAGES_ARGS="--parameters 3 6 3 2"`
to repeat the C example returning 29. Otherwise the driver chooses
fresh inputs. Keep the evidence directory private.

## Read the object and image

The first C example goes through CC, AS and LD with the default 16 KiB
stack. For the larger cases the [test](../../test/q35/execution/check_tool_images.py)
supplies [assembly](../../test/q35/execution/tool_image.py) directly.
AS and LD receive counted streams, a separate diagnostic stream and
zero arguments. The last three commands for a fresh destination are

```text
run AS ASSEMBLY OBJECT ASLOG
run LD OBJECT PROGRAM LDLOG
run PROGRAM
```

AS stores the `.stack 262144` request in a removable `.mdstack`
section as one eight-byte little-endian value. The last section still
contains exactly the experimental `MD0-SYSV-LP64-NR` marker. LD consumes
both records. The four payload sections enter the [ordinary program
image](../../monitor/docs/program.md#accepted-image). The stack reserve
and commit fields both declare 256 KiB. This is a reservation. Measuring
a compiler's actual stack usage is a separate exercise.

Each probe places a pointer to the last eight bytes of `.bss` in
`.rdata`. The program reads the initial zero, writes all ones and
subtracts the value it reads back from the initial value. Expect exit 1.
With a read grant the same program stops in a loop after also writing
the lowest word of its stack. Inspect the live tables, send BREAK and
check the backing pages. The lower guard must remain unmapped.

| Zero-filled bytes | Why this case matters | Frames |
| ---: | --- | ---: |
| 131,072 | Former limit | 106 |
| 131,073 | Last word crosses a page boundary | 107 |
| 284,736 | Seed assembler's storage requirement | 144 |
| 520,192 | Previous program, GOOD | 201 |
| 524,288 | New limit, PROGRAM | 202 |

The maximum needs one code page, one read-only page, six initialized
data pages, 128 zero pages, a launch record, 64 stack pages and one
leaf table. The monitor reserves a separate 136 KiB for the tools,
inputs, logs and both images during replacement. The zero pages take
no file space. Every object occupies 25,000 bytes.

After each successful guest launch, compare the complete object and
program bytes with independently constructed expectations. The
[host tests](../../test/host/test_tool_images.py) also change individual
fields and check that these comparisons detect the changes. Only
deliberate rejection cases supply an object from the host. Test an
extra byte of storage, a duplicate or unaligned stack declaration,
nonzero high bits in the stack request and an altered ABI marker.

## Interrupt a replacement

Keep GOOD while LD writes PROGRAM. Wait for a prefix that distinguishes
the two images. Interrupt the write with BREAK and abort LD. Check that
the partial result cannot run and that GOOD still works. Drop only the
incomplete destinations and link again using the same complete OBJECT.

Suspend GOOD and hold every spare frame. Aborting GOOD frees exactly
201 frames. The monitor must refuse PROGRAM and immediately run GOOD
again. Release the pressure, inspect PROGRAM with the same mapping
checks and run it again. Compare both saved programs byte for byte
and check that the original frame and buffer balances return.

This exercises an in-memory replacement. The [native self-build](https://github.com/Mega-DOS/Design/issues/36)
still needs tools that can translate their own sources and a workspace
that survives reset.
