# Build COPY from C on Q35

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

The first two bytes in this example spell `//`. CC reads them as a
comment in the C source. The program it helps build copies those
same bytes, the NUL and the final `1D` without interpreting them.

[Core #75](https://github.com/Mega-DOS/Core/issues/75) exercises the
[stream compiler](https://github.com/Mega-DOS/Buildchain/tree/13897278204afd138409aa6b16c596a986ec02bc/experiments/ccstream)
from [Buildchain #5](https://github.com/Mega-DOS/Buildchain/issues/5).
The host cross-builds the three seeds. Guest CC reads one C file and
emits the stream routines in the same assembly unit as the C functions.
Guest AS writes one AMD64 object. LD reads that object and writes an
ordinary program. The monitor can launch it immediately.

## Repeat the four boots

[Prepare QEMU and both firmware pairs](../tools/qemu.md#prepare-the-host).
Use Apple Clang 21.0.0 and LLD 19.1.7 from Zig 0.14.1 for the pinned
build. Make the linker available to both Core checkouts. From Core,
with two new sibling directories, run

```sh
git clone https://github.com/Mega-DOS/Core.git ../Core-cc65
git -C ../Core-cc65 switch --detach ac82d547e7a8ab3bd1ab0c38ef29e6761cb0c3ab
git clone https://github.com/Mega-DOS/Buildchain.git ../Buildchain
git -C ../Buildchain switch --detach 13897278204afd138409aa6b16c596a986ec02bc
make -C ../Buildchain stream-compiler test-stream-compiler assembler test-assembler linker test-linker MD_CORE=../Core-cc65
make native-copy COMPILER_DIR=../Buildchain/.build/ccstream \
  ASSEMBLER_DIR=../Buildchain/.build/as LINKER_DIR=../Buildchain/.build/ld \
  COPY_SOURCE=../Buildchain/experiments/ccstream/copy.c
```

The [driver](../../test/compiler.py) checks the C file and all three
clean manifests and binaries before boot. Supplying no inputs reports
**unexercised**. A partial set or a mismatch fails. The
[earlier experiments](tool-images.md) keep their original revisions.
Ordinary Core regression still runs without Buildchain.

## Try four bytes at the prompt

Start `make run` in Core. Use the same sibling directories. The four
`:load` commands send complete files from the host. Everything after
the last upload happens in the guest.

```text
create CC 16K
:load CC ../Buildchain/.build/ccstream/CC.EXE
create AS 16K
:load AS ../Buildchain/.build/as/AS.EXE
create LD 16K
:load LD ../Buildchain/.build/ld/LD.EXE
create SOURCE 4K
:load SOURCE ../Buildchain/experiments/ccstream/copy.c
create ASSEMBLY 32K
create CCLOG 512
run CC SOURCE ASSEMBLY CCLOG
create OBJECT 16K
create ASLOG 512
run AS ASSEMBLY OBJECT ASLOG
create COPY 16K
create LDLOG 512
run LD OBJECT COPY LDLOG
create SRC 4
put SRC 2F 2F 00 1D
create DEST 4
create LOG 32
run COPY SRC DEST LOG
exam DEST 0
```

All four programs should exit 0. Expect `2F 2F 00 1D` in DEST and
an empty LOG. The name COPY refers to the output of this link.
The [Core example](../../test/guest/examples/copy.c) supplies the
behavioral reference. Its prebuilt executable stays off this guest.

## What the observer checks

The [Q35 test](../../test/q35/execution/check_native_copy.py) starts from
reset with one CPU and 128 MiB, in serial and VGA modes for each firmware
pair. Its first copy feeds another copy before either destination or any
intermediate is exported. It checks empty input, the four bytes above,
every octet and 4,101 bytes spanning two pages. The second launch omits
the diagnostic grant.

The C loop calls a one-byte reader and writer. The entry layer finds
handles by role in the launch record. Each [counted call](../../monitor/docs/program.md#counted-raw-transfers)
requests one byte in R8 through INT 81h. The reader maps confirmed EOF
to `-1` so a byte with value 255 survives. Missing input or output
returns 1 with a separate diagnostic. A full destination returns 2.

For the full case, only the first 11 of 19 bytes fit. The monitor allows
a diagnostic dump of this prefix and refuses both a normal save and a
launch using the prefix as input. Retry uses the original source and
the same fresh writers left untouched by that refusal. All 19 bytes
must arrive and the new log must be empty.

Finally change `return byte;` to `return 255 - byte;` in the C input.
Run CC, AS and LD again. The assembly, object and image must all change.
One pass inverts every byte. A second restores the original. Start the
sequence at 73 and wrap after 255 so reading backwards cannot pass.
The check compares exports with expected bytes, inspects the experimental
ABI record and checks buffer and frame recovery. Keep the local evidence
directory private. Rebuilding the seeds themselves is a later step.
