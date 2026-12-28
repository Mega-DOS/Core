# Link and run a program in guest memory

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

The [assembler check](assembler.md) sends an object to the host for
linking. This experiment adds LD as a third ordinary ring-3 program.
The monitor launches the resulting PROGRAM in the same boot. The first
export of a successful case follows that launch.

```text
run CC SOURCE ASSEMBLY CCLOG
run AS ASSEMBLY OBJECT ASLOG
run LD OBJECT PROGRAM LDLOG
run PROGRAM
```

The example assumes the tools and SOURCE are already loaded. Reserve
fresh empty destinations and separate logs for each tool. CC, AS and
LD each receive three [counted streams](../../monitor/docs/program.md#counted-raw-transfers).
Keep each input complete. Bare `run PROGRAM` grants no streams.
All four processes start without arguments. Inspect a failed program
destination with `dump`. The monitor refuses to run it.

## Repeat the four boots

Start from the Core checkout containing this guide.
[Prepare the host tools and both OVMF pairs](../tools/qemu.md#prepare-the-host).
Use the reference Apple Clang 21.0.0 and LLD 19.1.7 from Zig 0.14.1.
Make the linker available to both Core checkouts. The host tools build
the three seeds and the monitor. The guest owns the link of each new
program. Run from Core with four new sibling directories.

```sh
git clone https://github.com/Mega-DOS/Core.git ../Core-cc65
git -C ../Core-cc65 switch --detach ac82d547e7a8ab3bd1ab0c38ef29e6761cb0c3ab
git clone https://github.com/Mega-DOS/Buildchain.git ../Buildchain-cc65
git -C ../Buildchain-cc65 switch --detach 68b2dea61d9a88d31c2628d5c374e6e76fc588b4
git clone https://github.com/Mega-DOS/Buildchain.git ../Buildchain-as
git -C ../Buildchain-as switch --detach 10d9426680ef92a399cf477eb96cb45e294a63fa
git clone https://github.com/Mega-DOS/Buildchain.git ../Buildchain-ld
git -C ../Buildchain-ld switch --detach 9be8ab0128ef23b081ff3a18d286f55c770f99c4
make -C ../Buildchain-cc65 build test MD_CORE=../Core-cc65
make -C ../Buildchain-as assembler test-assembler MD_CORE=../Core-cc65
make -C ../Buildchain-ld linker test-linker MD_CORE=../Core-cc65
make linker COMPILER_DIR=../Buildchain-cc65/.build/cc65 \
  ASSEMBLER_DIR=../Buildchain-as/.build/as LINKER_DIR=../Buildchain-ld/.build/ld
```

[Tool admission](../../test/compiler.py) checks each executable against
its own manifest, clean revision, source hash, program profile and
expected bytes. The [linker](https://github.com/Mega-DOS/Buildchain/tree/9be8ab0128ef23b081ff3a18d286f55c770f99c4/experiments/ld)
is 8,704 bytes with SHA-256
`3297a53f93ec6e9ce621e7bf708919b863400a91658f0398247ba7e6443c7a16`. Calling `make linker` without tools
records **unexercised**. A partial configuration or mismatch returns
failure before boot. Keep the evidence directory private.

Replay the negative result with `LINKER_ARGS="--parameters 2 2 2 9000"`
on the last command. The linear example returns 9,006 and the square
example returns −44,901. The monitor displays the unsigned 64-bit exit
word. Omit the parameters for fresh computations chosen after all three
tools are fixed. Both OVMF pairs run in serial and VGA modes with
one CPU and 128 MiB from reset.

## Follow the checks

1. The [driver](../../test/q35/execution/check_linker.py) loads CC, AS
   and LD once. CC writes the text and exits. AS consumes that buffer
   and exits. LD uses the same OBJECT reservation and writes PROGRAM.
   Each tool releases its pages before the next launch. The host checks
   the exit result of PROGRAM against a separate calculation.
2. On a successful launch, retrieve the source, text, object, program
   and logs. Compare with monitor RAM and the recorded lengths and
   states. The [image check](../../test/q35/execution/linker_output.py)
   gives a copy of the verified object to the [checked host link](../../tools/build/linkage.py)
   in a separate directory after execution. Compare every byte including
   the entry call, REL32 patch, padding, stack declaration and headers.
3. A hand-written program returns 42. A second example adds read-only
   and mutable pointers to a local cell in zero-filled storage. Compare
   its object and image to independently worked layouts. The cell starts
   at 0x40004000. ADDR64 addends +8 and −4 must place 0x40004008 in
   .rdata and 0x40003ffc in .data. No bytes are stored for .bss.
   The guest loads the pointer from .rdata, reads both 64-bit words
   of the cell and returns 42 only if both are zero.
   [Host fixtures](../../test/host/test_linker.py) exercise both comparisons.
4. A failed assembly cannot feed LD. Independently reject an unresolved
   symbol, a complete empty object, a bad ABI marker, truncation and
   out-of-range REL32 and ADDR64 values. Only deliberate rejection
   cases upload objects.
   A one-byte shortage leaves the correct 1,023-byte incomplete prefix.
   Retrying with 1,024 bytes reproduces the program.

## Interrupt a link

The 560-increment input produces 90,316 assembly bytes, 20,899 object
bytes and a 21,504-byte program. The tools share the same MZ stub.
Wait for the first sector and 128 bytes of code to identify this
particular load before BREAK. Inspect the user mappings, grants, saved
registers, input object and staged program. Continuation must produce
the original bytes. Abort must leave the observed prefix incomplete.

Hold every spare frame during the second BREAK. Abort LD, keep the
complete OBJECT and discard only PROGRAM and LDLOG. Relink directly
into an exact-fit buffer using just the frames returned by abort. Even
an interrupted SAVE must leave the new PROGRAM intact. The reported
tool peak excludes this deliberate pressure. Release the held frames
and check that the original ledger and monitor pool are restored.

LD uses 134 user pages including its 256 KiB stack and launch record.
One leaf table brings the charge to 135 frames or 540 KiB. AS sets
the peak at 139 frames or 556 KiB. The three loader staging pages
already reside in the system image. The monitor reservations for the
long case occupy 228 KiB of a separate 2 MiB pool. The report records
elapsed milliseconds for each tool, execution and export. Interrupted
link timings include the observation and operator commands.

This covers one self-contained ordinary object with the provisional
16-byte ABI 0 marker. LD supplies the entry instructions and declares
a 16 KiB stack for these proof programs. Multiple objects, libraries,
restricted links, [the permanent profile](https://github.com/Mega-DOS/Design/issues/23)
and [a clean native rebuild](https://github.com/Mega-DOS/Design/blob/main/docs/specs/09-native-tools.md#stage-0--replacing-the-tools)
remain separate. `make compiler`, `make assembler` and the Core-only
regression run independently of LD. For larger zero-filled sections and
an explicit stack budget, use the [next AS and LD pair](tool-images.md).
