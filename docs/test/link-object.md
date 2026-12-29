# Resolve and relocate one object

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

This comparison carries both compiler candidates through LD's continuous pure
core from `align` to `link_object`. The shared
[`link_object_case.py`](https://github.com/Mega-DOS/Buildchain/blob/fff82fac3d6d199bb93756ccf0cbd23e651e533d/experiments/ld-trial/link_object_case.py)
copies those linker functions byte-for-byte and appends one bounded caller.

The caller stages an independently packed 325-byte AMD64 COFF object with
`.text`, `.rdata`, `.data`, `.bss` and `.mdabi`. Its long `program_main`
symbol is used by one `REL32` and two `ADDR64` relocations. The program checks
the 2,560-byte image, entry stub, copied payload, relocated values, section
RVAs and diagnostic state before returning zero.

This is not yet a self-hosted LD. The extract has no input streams, dynamic
object staging, output stream or final publication path. The uploaded seed LD
still turns each candidate object into the runnable comparison program.

## Run it

Start in this Core checkout. Use the pinned Core writer and TinyCC source from
[the base trial](ld-trial.md#prepare-the-inputs), plus a clean Buildchain
checkout at the link-object revision.

```sh
git clone --no-checkout https://github.com/Mega-DOS/Core.git ../Core-cc65
git -C ../Core-cc65 switch --detach ac82d547e7a8ab3bd1ab0c38ef29e6761cb0c3ab
git clone --no-checkout https://github.com/Mega-DOS/Buildchain.git ../Buildchain-link
git -C ../Buildchain-link switch --detach fff82fac3d6d199bb93756ccf0cbd23e651e533d
git clone --no-checkout https://repo.or.cz/tinycc.git ../tinycc
git -C ../tinycc switch --detach 3d75aa81765c1231b00a54249e3febb3619f0fb0
make -C ../Buildchain-link -j3 stream-compiler assembler linker MD_CORE=../Core-cc65
make -C ../Buildchain-link tinycc-trial test-tinycc-trial TINYCC=../tinycc
make ld-trial BUILDCHAIN=../Buildchain-link TINYCC=../tinycc LD_TRIAL_ARGS=--link-object
```

The run retains every earlier alignment, reader, section-table, parser and
layout case, then adds the final row:

```text
link-object 0
```

## What the comparison fixes

Before boot, the driver verifies the Buildchain and TinyCC revisions, fixture,
source and staged-object digests, adapter digest and all three guest tool
manifests. Clang runs the same caller as a native little-endian LP64 reference.
Guest CC receives the fixture through its source stream; host TinyCC supplies
only symbolic assembly. Both candidates then use the same uploaded AS and LD
inside one Q35 guest.

The freestanding target reference keeps Core's x86-64 flags but omits the
forced model header because that header and the candidate source both define
`INT32_MIN` and `INT32_MAX`. The explicit target triple fixes the target data
model; the executed native reference separately asserts 32-bit `unsigned`,
LP64 pointers and `long`, and little-endian byte order.

The call-graph check accounts for every call site in the fourteen extracted
functions and rejects exported helpers, incomplete frames, out-of-frame slots
or a static stack path above LD's default. The object check requires the
canonical staged input, the exact initialized section table and at least
269,000 bytes of zero-filled compiler output storage. Runtime checks cover the
actual symbol resolution and all three relocation applications.

This fixture produces more than 32 KiB of assembly. The observer therefore
uses a 128 KiB assembly buffer and 32 KiB object and executable buffers only
for `link-object`. It first gives guest CC a four-byte destination, verifies
that the `.tex` prefix remains incomplete, and retries from the unchanged C
source. A final guest-CC repeat must reproduce the assembly, object and
executable hashes exactly.

Open `report.json` and the `link-object/cc`, `link-object/tinycc` and
`link-object/repeat` directories in the printed evidence directory for the
retained intermediates, hashes, calculated stack depths and timings. Host and
guest timing boundaries differ, so the measurements are not compiler
benchmarks.

In the recorded Fedora Clang/LLD 23 and QEMU 10.0.12 run, the final row was:

| Candidate | Assembly | Object | Executable | Static stack | Compile | AS | LD |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Guest CC | 83,088 B | 18,433 B | 17,920 B | 336 B | 194.58 ms | 242.33 ms | 70.29 ms |
| Host TinyCC | 57,730 B | 13,754 B | 13,312 B | 304 B | 2.05 ms host | 162.22 ms | 61.53 ms |
| Guest CC repeat | 83,088 B | 18,433 B | 17,920 B | 336 B | 231.57 ms | 327.12 ms | 89.70 ms |

The first and repeated guest-CC assembly, object and executable hashes match.
