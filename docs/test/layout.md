# Lay out the linked image

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

This is the next bounded step toward rebuilding LD. Both compiler candidates
translate the same source assembled by
[`layout_case.py`](https://github.com/Mega-DOS/Buildchain/blob/4263ffdbb04a4de418ca9252f101407e6c5a87ca/experiments/ld-trial/layout_case.py).
That fixture copies LD's `align`, `write_le`, `copy` and `layout` bodies
byte-for-byte, stages one `.text` section and checks the PE header cursor,
section addresses and four payload bytes.

The test does not rebuild the complete linker. Stream ingestion, symbol
resolution, relocation and final stream publication remain outside this
extract.

## Run it

Start in this Core checkout. Prepare the same pinned Core writer and TinyCC
source described in [the base LD trial](ld-trial.md#prepare-the-inputs), plus
a clean Buildchain checkout at the layout revision.

```sh
git clone --no-checkout https://github.com/Mega-DOS/Core.git ../Core-cc65
git -C ../Core-cc65 switch --detach ac82d547e7a8ab3bd1ab0c38ef29e6761cb0c3ab
git clone --no-checkout https://github.com/Mega-DOS/Buildchain.git ../Buildchain-layout
git -C ../Buildchain-layout switch --detach 4263ffdbb04a4de418ca9252f101407e6c5a87ca
git clone --no-checkout https://repo.or.cz/tinycc.git ../tinycc
git -C ../tinycc switch --detach 3d75aa81765c1231b00a54249e3febb3619f0fb0
make -C ../Buildchain-layout -j3 stream-compiler assembler linker MD_CORE=../Core-cc65
make -C ../Buildchain-layout tinycc-trial test-tinycc-trial TINYCC=../tinycc
make ld-trial BUILDCHAIN=../Buildchain-layout TINYCC=../tinycc LD_TRIAL_ARGS=--layout
```

The run retains every earlier alignment, reader, section-table and parser
case, then adds `layout`. A passing run includes the following line.

```text
layout 0
```

## What is held equal

The driver verifies the Buildchain revision, fixture digest, source digest,
TinyCC revision, adapter digest and all three guest tool manifests before
boot. The source bytes, Clang target flags and expected exit are shared.
Clang runs the caller as a native little-endian LP64 reference. Guest CC
receives those C bytes through its input stream. Host TinyCC contributes only
assembly text. Both listings then pass through the same uploaded AS and LD in
one Q35 guest.

The observer requires the local call graph—three `align`, six `copy`, twenty
`write_le` and one `layout` call site—and checks the byte store, variable
right shift, static tables, initialized section table and at least 135,228
bytes of zero-filled storage. It records assembly, object and executable size
and SHA-256 for both candidates, along with host TinyCC time, guest CC/AS/LD
times and calculated static stack depth.

The [frame checker](../../test/assembly_frames.py) counts both `call` and `callq`.
Each call saves eight bytes for the return address. Each callee saves eight
more for RBP and allocates a multiple of 16 bytes. With RSP fixed at the
bottom of that allocation, each direct stack access must fit entirely in
`[RSP, RBP)`. For example, `-1(%rbp)` can hold one byte. An eight-byte store
there would overwrite the saved RBP. The checker rejects extra pushes, pops,
writes to the stack or frame pointer and returns without `leave`. This
calculation covers direct frame slots and the known call graph. It cannot
prove the bounds of accesses through arbitrary pointers.

Before the successful guest compilation, CC receives a four-byte output
buffer. The retained `.tex` prefix is marked incomplete and cannot be reused
as AS input. The observer retries from the unchanged C source with fresh
buffers, then repeats the complete CC path and requires identical assembly,
object and executable hashes. Failed seed links likewise publish no partial
image.

See the generated `report.json` and the `layout/cc`, `layout/tinycc` and
`layout/repeat` directories for the measured sizes, stack depths, timings and
retained intermediates.

The following measurements come from the original layout revision
`4263ffdbb04a4de418ca9252f101407e6c5a87ca` with Fedora Clang/LLD 23 and
QEMU 10.0.12.

| Candidate | Assembly | Object | Executable | Static stack | Compile | AS | LD |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Guest CC | 19,959 B | 4,816 B | 6,144 B | 240 B | 78.32 ms | 61.75 ms | 28.33 ms |
| Host TinyCC | 14,701 B | 3,664 B | 4,608 B | 192 B | 1.65 ms host | 51.21 ms | 28.04 ms |
| Guest CC repeat | 19,959 B | 4,816 B | 6,144 B | 240 B | 59.87 ms | 59.87 ms | 28.92 ms |

The first and repeat CC artifact hashes match. Host and guest timings have
different boundaries and must not be compared as compiler benchmarks.

Continue with [the pure `link_object` comparison](link-object.md) to add
symbol resolution and both supported relocation kinds to this same layout path.
