# Compare the compilers on LD

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

Can two compilers agree on the next file offset when a 32-bit calculation
wraps around? Run the same function from [the linker](https://github.com/Mega-DOS/Buildchain/blob/0d0daf182ee19f34333aa154016d3410c08be066/experiments/ld/ld.c)
through both compilers. Q35 runs seven programs from each compiler and
one handwritten assembly control.

**The passing test covers one function, `align`.** Both compilers
still reject the complete linker. [CC](https://github.com/Mega-DOS/Buildchain/issues/6)
runs in the guest. [TinyCC](https://github.com/Mega-DOS/Buildchain/issues/7)
runs on the host. [Core #76](https://github.com/Mega-DOS/Core/issues/76)
tracks the combined test.

Continue with [the COFF reader](coff-reader.md) to exercise byte loads,
nested calls and 64-bit shifts. That trial uses a separate Buildchain revision.

## Run the trial

Start in the Core checkout containing this guide. Use an arm64 Mac with
Apple Clang 21.0.0, Git, Python 3.9 or newer and Make. Put Zig 0.14.1
on PATH for LLD 19.1.7 in both Core checkouts. Use the
[Q35 emulator and reference OVMF pair](../tools/qemu.md#prepare-the-host)
from steps 1 and 2 for x86-64. Put the two files from the
[`q35` fixture](../../tools/qemu/ovmf.json) in `.build/firmware/`.
The trial uses one disposable guest with standard VGA.

### Prepare the inputs

Use new sibling directories. If you already have the matching Core writer
from [COPY](native-copy.md#repeat-the-four-boots) or the matching TinyCC
source from the [host quick start](https://github.com/Mega-DOS/Buildchain/blob/main/experiments/ld-trial/README.md#reproduce-on-arm64-macos),
skip the two Git commands for that checkout. Keep COPY’s Buildchain directory
intact. This trial uses [`../Buildchain-ld`](#buildchain).

```sh
git clone --no-checkout https://github.com/Mega-DOS/Core.git ../Core-cc65
git -C ../Core-cc65 switch --detach ac82d547e7a8ab3bd1ab0c38ef29e6761cb0c3ab
git clone --no-checkout https://github.com/Mega-DOS/Buildchain.git ../Buildchain-ld
git -C ../Buildchain-ld switch --detach 0d0daf182ee19f34333aa154016d3410c08be066
git clone --no-checkout https://repo.or.cz/tinycc.git ../tinycc
git -C ../tinycc switch --detach 3d75aa81765c1231b00a54249e3febb3619f0fb0
```

### Build and run

Cross-build the [three guest tools](https://github.com/Mega-DOS/Buildchain/blob/main/README.md#how-a-guest-build-works)
using the older Core writer. Build and test the
[host adapter](https://github.com/Mega-DOS/Buildchain/blob/main/experiments/ld-trial/README.md#tinycc-trial).
Run [`make ld-trial`](#ld-trial) from the current Core checkout.

```sh
make -C ../Buildchain-ld -j 3 stream-compiler assembler linker MD_CORE=../Core-cc65
make -C ../Buildchain-ld tinycc-trial test-tinycc-trial TINYCC=../tinycc
make ld-trial BUILDCHAIN=../Buildchain-ld TINYCC=../tinycc
```

Look for the directory printed after `LD trial`. The first two cases
print expected diagnostics. The last lines of a successful run include

```text
wrap 0
widen 4294967295
nested 16
```

The final message is `LD extract passed on Q35. Full linker remains blocked.`

## Read the results

Open `report.json` in the printed directory. A successful report has
`"outcome": "passed"` and `"full_linker_rebuilt": false`. The linker
that produced these programs was one of the tools uploaded at boot.

### The common input

LD uses `align` to round a file offset up to a power-of-two boundary.
The [driver](../../test/ld_trial.py) copies the definition verbatim
and appends one caller per case. Clang targets freestanding x86-64 with
[Core’s ABI flags](../tools/build.md#native-x64-objects) at `-Os`.
It reduces the caller to a constant in LLVM IR. The driver checks that
constant against each worked answer before boot.

| Case | Arguments | Expected result | What it checks |
| --- | --- | ---: | --- |
| `round-up` | `513, 512` | 1024 | Cross a file block boundary. The handwritten control checks the same answer. |
| `exact` | `4096, 4096` | 4096 | Preserve an exact page boundary. |
| `zero` | `0, 512` | 0 | Keep an empty extent empty. |
| `order` | `17, 4` | 20 | Detect reversed arguments. |
| `wrap` | `-1, 512` | 0 | Convert to unsigned and wrap modulo 2³². |
| `widen` | `-1, 1` | 4294967295 | Widen the result without sign extension. |
| `nested` | `1, align(9, 8)` | 16 | Preserve the first argument across the second call. |

### The guest handoff

Follow `round-up/source.c` through [both compiler paths](https://github.com/Mega-DOS/Buildchain/blob/main/experiments/ld-trial/README.md#what-each-path-does).
The [observer](../../test/q35/execution/check_ld_trial.py) sends the C
source to CC on Q35. For TinyCC it uploads the host’s assembly text.
Both listings must contain a local `align` and the expected calls.
The same guest AS and LD assemble and link both listings.

The monitor runs each program before the observer exports its intermediates.
Compare the files in `round-up/cc/` and `round-up/tinycc/`. These sizes
come from the pinned run.

| File | Guest CC | Host TinyCC | Contents |
| --- | ---: | ---: | --- |
| `unit.s` | 1,067 B | 647 B | Assembly text |
| `unit.obj` | 364 B | 265 B | AMD64 COFF with the [experimental ABI marker](https://github.com/Mega-DOS/Buildchain/blob/main/experiments/as/README.md#object-and-memory-limits) |
| `unit.exe` | 1,024 B | 1,024 B | Runnable program |

Why are both programs the same size? LD [rounds file sections to 512 bytes](https://github.com/Mega-DOS/Buildchain/blob/main/experiments/ld/README.md#input-and-output).
Both code sections fit in one block after the headers. Look at the
`reply` field for the full 64-bit return value. The host time includes
process startup. Guest times include the monitor command and reply.
The frame peak covers the whole boot. These measurements cannot rank
compiler speed or memory use.

### Expected failures

- **Full LD.** In `full-ld/`, Clang emits assembly. CC stops at the
  include on line 4. TinyCC reaches a missing `stdint.h` through
  `streams.h`. The [Design study](https://github.com/Mega-DOS/Design/blob/ebbb60c41e2af2a5ac2b4278c6ecd5d13a9d00e5/research/compiler-comparison.md#the-starting-line)
  records a separate run with temporary declarations.
- **Malformed call.** In `malformed/`, check the diagnostics for the
  missing second argument. Neither candidate publishes assembly.
- **Short write.** In `round-up/`, `rejected.s.incomplete` holds only
  `.tex`. The monitor refuses that prefix as input. CC retries with
  the same source and fresh output buffers.

The observer compares each retained C input with its original bytes.
At the end it checks that the frame balance and buffer inventory have
returned to their starting values.

## Reference

### ld-trial

`make ld-trial BUILDCHAIN=path TINYCC=path` builds the monitor and runs the
[guest handoff](#the-guest-handoff). Both paths are required. Run the
[build commands](#build-and-run) first. Any unexpected result fails the
target. The [host checks](../../test/host/test_ld_trial.py) in
`make test-host` exercise the observer without external tools or Q35.

### BUILDCHAIN

`BUILDCHAIN` or `--buildchain` selects the [pinned checkout](#prepare-the-inputs)
containing LD’s source, the three guest images and manifests, and the
macOS adapter. For a revision or hash mismatch, check the selected
directory and rebuild the tools from clean inputs. The [COPY build](native-copy.md)
has different pins.

If the tool hashes still differ, check the `lld` field in each
`manifest.json`. In each Core checkout the [build script](../../tools/build/build.py)
tries `LLD_LINK`, then `lld-link` on PATH, then the cached Zig in
`.build/tools/ziglang/`, then Zig on PATH. An earlier match can select
a different linker.

### TINYCC

`TINYCC` or `--tinycc` selects the [upstream source](#prepare-the-inputs).
The driver verifies its revision and the header used in the
[full LD test](#expected-failures). Use the same source checkout that you supplied to the adapter build.

### LD_TRIAL_ARGS

`LD_TRIAL_ARGS` passes extra options to [the driver](../../test/ld_trial.py).
Set `LD_TRIAL_ARGS="--evidence-root /path/to/reports"` to change the
parent directory for [results](#read-the-results). Use `--coff-reader`
for the [integer readers](coff-reader.md), `--sections` for the
[section name comparisons](sections.md), or `--read-sections` for the
[complete parser](read-sections.md). Use `--layout` for the
[PE image layout extract](layout.md), or `--link-object` for the
[pure symbol-resolution and relocation core](link-object.md). Each needs its own pinned seeds.
The default results directory is
`.build/regression/`. Each run gets a new `ld-trial-*` directory.
Keep the raw reports private. They include local paths and machine details.
