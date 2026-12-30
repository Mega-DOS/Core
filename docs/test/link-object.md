# Resolve and relocate one object

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

This comparison carries both compiler candidates through LD's continuous pure
core from `align` to `link_object`. The shared
[`link_object_case.py`](https://github.com/Mega-DOS/Buildchain/blob/fff82fac3d6d199bb93756ccf0cbd23e651e533d/experiments/ld-trial/link_object_case.py)
copies those linker functions byte-for-byte and appends one bounded caller.

The caller stages an independently packed 325-byte AMD64 COFF object with
`.text`, `.rdata`, `.data`, `.bss` and `.mdabi`. Its long `program_main`
symbol is used by one `REL32` and two `ADDR64` relocations. The historical
`link-object` case checks the image length, 13 selected bytes, section RVAs
and diagnostic state. The additional `link-object-full` case checks **all
2,560 bytes** of the image, including the complete relocation fields, header
and padding. Both retain the original linker functions and input.

The seed LD links each comparison program. Inside that outer program,
`link_object` constructs a second image in memory. The full caller compares
this inner image with an independent answer built by
[Core's ABI 0 writer](../../tools/build/program.py) before returning zero.
It returns 2 for a size mismatch or 3 for a byte mismatch. The extract has
no input or output streams and never publishes the inner image.

## Run it

Start in this Core checkout. Use the pinned Core writer and TinyCC source from
[the base trial](ld-trial.md#prepare-the-inputs), plus a clean Buildchain
checkout at the link-object revision. An ordinary clone omits the original
pull request head. Fetch it and verify its full revision before building.

```sh
git clone --no-checkout https://github.com/Mega-DOS/Core.git ../Core-cc65
git -C ../Core-cc65 switch --detach ac82d547e7a8ab3bd1ab0c38ef29e6761cb0c3ab
git clone --no-checkout https://github.com/Mega-DOS/Buildchain.git ../Buildchain-link
git -C ../Buildchain-link fetch origin refs/pull/11/head || exit 1
test "$(git -C ../Buildchain-link rev-parse FETCH_HEAD)" = fff82fac3d6d199bb93756ccf0cbd23e651e533d || exit 1
git -C ../Buildchain-link switch --detach fff82fac3d6d199bb93756ccf0cbd23e651e533d
git clone --no-checkout https://repo.or.cz/tinycc.git ../tinycc
git -C ../tinycc switch --detach 3d75aa81765c1231b00a54249e3febb3619f0fb0
make -C ../Buildchain-link -j3 stream-compiler assembler linker MD_CORE=../Core-cc65
make -C ../Buildchain-link tinycc-trial test-tinycc-trial TINYCC=../tinycc
```

Use the default `original` profile for the historical Fedora toolset.

```sh
make ld-trial BUILDCHAIN=../Buildchain-link TINYCC=../tinycc LD_TRIAL_ARGS=--link-object
```

On arm64 macOS with Apple Clang 21.0.0 (`clang-2100.5.3.3`) and Zig 0.14.1
providing LLD 19.1.7, use the [Apple profile](../../test/link_object.py).
It pins the TinyCC adapter and the three seed images as one set. The writer,
Buildchain, TinyCC and input source revisions remain identical.

```sh
make ld-trial BUILDCHAIN=../Buildchain-link TINYCC=../tinycc LD_TRIAL_ARGS="--link-object --seed-profile apple"
```

The run retains every earlier alignment, reader, section-table, parser and
layout case, then adds two rows.

```text
link-object 0
link-object-full 0
```

## What the comparison fixes

Before boot, the driver verifies the Buildchain and TinyCC revisions, fixture,
source and staged-object digests, adapter digest and all three guest tool
manifests. Clang runs the same caller as a native little-endian LP64 reference.
Guest CC receives the fixture through its source stream. Host TinyCC supplies
only symbolic assembly. Both candidates then use the same uploaded AS and LD
inside one Q35 guest.

The freestanding target reference keeps Core's x86-64 flags but omits the
forced model header because that header and the candidate source both define
`INT32_MIN` and `INT32_MAX`. The explicit target triple fixes the target data
model. The executed native reference separately asserts 32-bit `unsigned`,
LP64 pointers and `long`, and little-endian byte order.

The [same frame checker as layout](layout.md#what-is-held-equal) counts
`call` and `callq` in all fourteen extracted functions and the caller. It
checks each direct slot's full access width relative to RBP or RSP, rejects
changes to either register in the body and enforces the 16 KiB default stack
limit. The object check requires the canonical staged input, the initialized
section table and at least 269,000 bytes of zero-filled storage. For the full
case it also requires the complete independent answer in `.rdata`.

This fixture produces more than 32 KiB of assembly. The observer therefore
uses a 128 KiB assembly buffer and 32 KiB object and executable buffers only
for the two link-object cases. It first gives guest CC a four-byte
destination, verifies that the `.tex` prefix remains incomplete, and retries
from the unchanged C source. A final guest-CC repeat must reproduce the
assembly, object and executable hashes exactly.

The evidence directory contains `report.json`, `expected-inner.exe` and a
directory for each case. The reference has SHA-256
`d2784a255cb27f7317fa62f52cd38d7a10074a451631c95ab95a70010a0964dd`.
Under `link-object-full/`, inspect `cc/`, `tinycc/` and `repeat/` for the
intermediates and the **outer** `unit.exe` programs. A passing full case
records `inner_image_bytes_checked` for each execution. Host and guest
timings cover different operations.

## Recorded runs

The historical `link-object` row used Buildchain `fff82fa`, Fedora Clang/LLD
23 and QEMU 10.0.12.

| Candidate | Assembly | Object | Executable | Static stack | Compile | AS | LD |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Guest CC | 83,088 B | 18,433 B | 17,920 B | 336 B | 194.58 ms | 242.33 ms | 70.29 ms |
| Host TinyCC | 57,730 B | 13,754 B | 13,312 B | 304 B | 2.05 ms host | 162.22 ms | 61.53 ms |
| Guest CC repeat | 83,088 B | 18,433 B | 17,920 B | 336 B | 231.57 ms | 327.12 ms | 89.70 ms |

The first and repeated guest-CC assembly, object and executable hashes match.

The `link-object-full` case at the same Buildchain revision with the Apple
profile and QEMU 10.0.12 produced the following results. Both callers exited
zero and the CC repeat reproduced all three outer artifacts.

| Candidate | Assembly | Object | Outer program | Static stack | Inner bytes checked |
| --- | ---: | ---: | ---: | ---: | ---: |
| Guest CC | 103,032 B | 20,079 B | 19,456 B | 352 B | 2,560 |
| Host TinyCC | 79,722 B | 15,825 B | 15,360 B | 320 B | 2,560 |

In separate Q35 checks, a modified caller changed one inner byte just after
`link_object` returned. Offsets 1040, 1543 and 2055 cover the high bytes of
the three relocations. Offset 2559 is the final padding byte. Both compilers'
programs returned 3 for each of the four changes, as required for a mismatch.
