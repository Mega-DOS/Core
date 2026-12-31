# Rebuild the Stage 0 tools on three fresh Q35 boots

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

The [original replacement run](self-host-cc.md) ends with a second C
program. [Buildchain #22](https://github.com/Mega-DOS/Buildchain/issues/22)
and [Core #88](https://github.com/Mega-DOS/Core/issues/88) ask two further
questions. Can the replacements build their own sources again? Do they give
the right answers? A compiler can reproduce the same incorrect code every
time, so this test checks both.

This test uses the self-contained Stage 0 sources. To build a different
compiler with the same seeds, follow [Buildchain’s native C23 test](https://github.com/Mega-DOS/Buildchain/blob/a87cdeaa5b301383b87073e792b1603e64d77258/compiler/README.md#reproduce-the-checks).
That test removes CC and keeps the seed AS and LD.
For a separate production build that also replaces AS and LD, see
[Link two C sources on Q35](two-source.md). It compares both engines
after a helper edit, refusals and retry.
To collect four guest AS products with a newer linker, see
[Collect four guest objects](#collect-four-guest-objects).

## Run the qualification

Start in Core. [Prepare the Q35 host](../tools/qemu.md#prepare-the-host)
with QEMU 10.0.12 and the pinned firmware. This seed profile uses arm64
macOS, Apple Clang 21.0.0 (`clang-2100.5.3.3`) and Zig 0.14.1's LLD
19.1.7. Put Zig on PATH. If you installed it with the
[local Python command](../README.md#run-the-monitor), use
`export PATH="$PWD/.build/tools/ziglang:$PATH"`.

Use fresh sibling directories. Reuse an existing clean writer checkout
if it already names the same commit.

```sh
git clone --no-checkout https://github.com/Mega-DOS/Core.git ../Core-cc65
git -C ../Core-cc65 switch --detach ac82d547e7a8ab3bd1ab0c38ef29e6761cb0c3ab
git clone --no-checkout https://github.com/Mega-DOS/Buildchain.git ../Buildchain-reviewed
git -C ../Buildchain-reviewed switch --detach 9ab82c03c4db6270562156b416c1a30329f31939
make -C ../Buildchain-reviewed stream-compiler assembler linker MD_CORE=../Core-cc65
make test-host
make toolchain BUILDCHAIN=../Buildchain-reviewed
```

The [driver](../../test/toolchain.py) prints a new private directory under
`.build/regression`. To change it, pass
`TOOLCHAIN_ARGS="--evidence-root=/path/to/private/directory"`. The
[common admission checks](../../test/self_host.py) accept one clean
Buildchain checkout and one complete seed profile. They record the Core
revision and dirty flag, monitor, disk, firmware and emulator identities.
Read `outcome` first. The `expected` field describes the test even if
admission fails. A pending or failed report cannot qualify a build.

### Select the emulator

The default `qemu10` profile requires 10.0.12. Selecting a different
executable alone cannot change the admission rule. After preparing the
same seeds and [matrix inputs](../tools/qemu.md#compare-qemu-10-and-11),
run the two guest proofs separately on each engine. From Core on macOS,
keep the candidate Buildchain checkout in `../Buildchain` alongside
`../Buildchain-reviewed`.

```sh
make toolchain BUILDCHAIN=../Buildchain-reviewed
make -C ../Buildchain compiler-q35 CORE="$PWD" STAGE0=../Buildchain-reviewed
q11="$(brew --cellar qemu)/11.2.0/bin/qemu-system-x86_64"
roms=/Applications/UTM.app/Contents/Resources/qemu
q11_args="--engine-profile qemu11 --qemu $q11 --resources $roms"
make toolchain BUILDCHAIN=../Buildchain-reviewed TOOLCHAIN_ARGS="$q11_args"
make -C ../Buildchain compiler-q35 CORE="$PWD" STAGE0=../Buildchain-reviewed COMPILER_ARGS="$q11_args"
```

Compare `unit.s`, `unit.obj` and `unit.exe` for each matching build.
Keep the probe results, refusal reasons and final frame and buffer
balances beside those byte comparisons. Neither guest proof runs as
part of `make matrix`.

### Compare the shared baseline

On the [Core #91 candidate](../tools/qemu.md#reproduce-the-shared-baseline),
check the four fresh reports against the same monitor, disk, reference
firmware, reviewed seeds and clean source pins. Match `engine_profile`
and `qemu_version` to the requested engine. Check `dirty` on every report
and `compiler_revision` and `compiler_dirty` on both compiler reports.
Require four independent passing attempts before comparing files.

For each pair of evidence directories, compare the same relative paths
and bytes for every `unit.s`, `unit.obj` and `unit.exe`. To reproduce
the SHA-256 column, sort the paths relative to each report directory
in byte order. Hash the concatenated UTF-8 lines, each containing the
lowercase file SHA-256, two spaces, the relative path without `./` and LF.

| Command | Assembly | Objects | Programs | SHA-256 of the file list on both engines |
| --- | ---: | ---: | ---: | --- |
| `toolchain` | 49 | 57 | 49 | `1016734aa88c2b30b836c87340c9922fef949bde5d2b86991daaf854f9e9b57d` |
| `compiler-q35` | 101 | 95 | 95 | `2275c19555eb53b678c30ba839423cf573192a450848ef2d8f64176387bb5db3` |

All **446 files** matched byte for byte. The earlier 399 comprise 147
replacement products and 252 from building the compiler and 83 programs.
Eleven external callers added 33 products. Each used native AS, a host
reference link and guest execution. Eight standalone operand objects
and six assembly outputs from the compiler's limit tests account for
the remaining 14 files.

On both engines, boots 2 and 3 repeated 39 products and returned the
ten expected [probe answers](#check-the-results). Both later boots refused
to run the missing AS, then succeeded after upload. BREAK and abort
preserved the inputs. One-byte-short CC, AS and LD products stayed
incomplete and unusable. Replacement boots peaked
at 247, 203 and 203 owned frames and used at most 925,696 buffer bytes.

After CC removal, the [production compiler](https://github.com/Mega-DOS/Buildchain/blob/e0eeae1d70524973ed3a2f7a340e9a3c5f9aaccd/compiler/README.md)
passed 81 arithmetic pairs, returned 511,255 and 4,294,967,297 for the
two other programs and passed all 11 reference calls. Missing or short
diagnostics and short assembly left no reusable product. Retry matched
the original bytes. The fitting stack trace reached 3,872 bytes.
With 23 frames free, the 24-frame variant was refused with buffers
intact and the 23-frame variant ran. After release the 24-frame variant
and the original 26-frame compiler reproduced the saved assembly.
Pressure occupied all 30,360 frames. The largest individual reservation
was 247 frames and the buffer peak was 671,744 bytes.

Each native boot finished with 30,360 free frames, zero owned frames,
zero stack charge and the original empty 2 MiB buffer inventory. The
host still transfers tools across resets. These runs leave offline
rebuilds and physical hardware untested.

## Follow the generations

1. Boot a one-CPU Q35 guest with 128 MiB. Run the probes on the seeds.
   Build CC with the seeds, AS with the new CC, and LD with the new CC
   and AS. Check every tool before removing the seeds.
2. Boot again with empty buffers. Supply the previous CC and LD. Translate
   the complete CC source, then try to assemble it without AS. Require
   `RUN refused No such buffer`. Supply the previous AS and retry. Use
   the previous trio to build **all three** tools from complete sources.
3. Repeat step 2 with the outputs of step 2. Compare the actual assembly,
   object and executable of every tool and every replacement-built probe
   between boots 2 and 3. That makes 39 byte-for-byte comparisons.

On every boot the monitor transfers the original sources and complete tool
images. Each stage reads its input from the preceding guest buffer. Exports
let the host inspect those bytes. No earlier assembly or object goes into
the next guest. The observer checks the prior images before dropping them,
lists the three remaining tools, runs the probes using those replacements
alone, then requires the original empty buffer inventory and frame balance.

This exercises the experimental ABI on Q35 with host-assisted transfers.
Reopening files from storage after reset, physical hardware and the wider
[QEMU matrix](https://github.com/Mega-DOS/Core/issues/80) remain separate.

## Check the results

The [pins](../../test/toolchain.json) came from running the ordinary and
replacement tools as Clang-built host programs. The two paths agreed on
all nine products before the guest ran. Sizes are bytes.

| Tool | Complete source | Assembly | COFF | PE |
| --- | ---: | ---: | ---: | ---: |
| CC | 64,925 | 407,357 | 95,359 | 76,800 |
| AS | 28,204 | 171,335 | 40,803 | 36,352 |
| LD | 15,674 | 85,609 | 19,515 | 18,432 |

CC has 35,622 bytes left in its 496 KiB arena when compiling itself.
[Host tests](../../test/host/test_toolchain.py) require at least 24 KiB
free and check the ten [C inputs](../../test/guest/probes/toolchain.py)
against freestanding x86-64 Clang in C23 mode. The monitor reports the
whole unsigned 64-bit exit word, so −1 and 4,294,967,295 remain distinct.

| Probe | Required result |
| --- | ---: |
| Seven earlier promotion and truth checks | 29 |
| `-3 % 2` | −1 |
| Unsigned variables `7 % 4` and the literal-divisor control | 3 each |
| `6 + 5 % 4` | 7 |
| `1 ? -1 : a` with unsigned `a`, returned as long | 4,294,967,295 |
| `4294967295u > 1` | 1 |
| `4294967295u` returned as long | 4,294,967,295 |
| `1 + f(2)` and `1 + mix(2,f(3),4+f(5))` | 3 and 240 |

The [observer](../../test/q35/execution/check_toolchain.py) also traces
16-byte stack alignment at every call in the two straight-line witnesses.
The [fixed frame checker](../../test/assembly_frames.py) counts 64 and 112
bytes respectively along their deepest call paths, including return
addresses and saved frame pointers.
It checks the exact encodings of `sete %al` and `movzbq (%rbx), %rax`.
AS must reject CL and SIL as SETcc destinations and leave no usable object.
The [paired linker trial](link-object.md) independently checks the full
2,560-byte inner image.

## Interrupt and retry

Each boot suspends CC during its own rebuild, checks the live reservation
and aborts. During the LD rebuild, each of CC, AS and LD gets a destination
one byte too short. Incomplete outputs must fail both save and reuse.
Retries must preserve the input, reproduce the available prefix and match
the complete pinned product.

For each run, `buffer_bytes` measures allocated monitor buffer space before
execution. `reservation_peak` counts [pool frames](../../microkernel/docs/frames.md#check-the-charges)
claimed for that launch. A refusal before launch has no such sample.
`after.peak` is the boot-wide maximum. Check `after.owned` and `after.stack`
for release. In the seed-free runs CC, AS and LD reserved 152, 203 and
81 pool frames respectively. The highest observed buffer allocation was
925,696 bytes.

The [PE checks](../../test/q35/execution/toolchain.py) require
a 16 KiB stack reserve and commit. A replacement CC log with
`stack_sample=0` means the sampler is unavailable. It gives no bound on
actual stack consumption.

## Repeat with padded source

After preparing the same host and seeds, run
`make toolchain-capacity BUILDCHAIN=../Buildchain-reviewed`.
The [separate experiment](../../test/toolchain_capacity.py) verifies the stock
files first. It prepends spaces in memory to reach 73,728 bytes for CC,
32,769 for AS and 16,385 for LD. The report records both source identities
and the unchanged expected products. Inspect `outcome`, the three completed
generations, `repeat_identical` and `repeat_products` (39).

This checks the old source boundaries with a real guest build. It cannot
replace the stock qualification. Generated assembly still competes with
the source for the same arena. A short function can use more space than
all the extra blanks. Use Buildchain's `make test-bootstrap-capacity` for
the dense case and both reserve checks. Raw logs stay in private storage.

## Collect four guest objects

For [Core #118](https://github.com/Mega-DOS/Core/issues/118), prepare the
same Q35 engines, firmware and Core-cc65 writer as above. Give the
[four-member linker](https://github.com/Mega-DOS/Buildchain/tree/ba70dc12cae6e768bca58ce7ad8830a08ce5cf11)
its own clean checkout. Keep the earlier tools for the
[one-, two- and three-object controls](../../monitor/docs/operator.md#repeat-the-guest-handoff).

```sh
git clone --no-checkout https://github.com/Mega-DOS/Buildchain.git ../Buildchain-four
git -C ../Buildchain-four switch --detach ba70dc12cae6e768bca58ce7ad8830a08ce5cf11
make -C ../Buildchain-four assembler linker MD_CORE=../Core-cc65
make test-buffers
python3 -B -m unittest test.host.test_four_objects
make native-four BUILDCHAIN=../Buildchain-four
q11="$(brew --cellar qemu)/11.2.0/bin/qemu-system-x86_64"
roms=/Applications/UTM.app/Contents/Resources/qemu
make native-four BUILDCHAIN=../Buildchain-four \
  FOUR_ARGS="--engine-profile qemu11 --qemu $q11 --resources $roms"
```

Each [run](../../test/native_four.py) starts a fresh guest. Compare
`inputs.tx` with the [operator sequence](../../monitor/docs/operator.md#link-four-objects).
The [observer](../../test/q35/execution/check_four_objects.py) records the
actual host writes. Only the pinned AS and LD executables and nine assembly
sources enter as payloads. Both links and exits precede the first export.
Check the returned bytes in `com1.bin` and the replies in `report.json`.
The [byte checks](../../test/q35/execution/four_object_output.py) follow
the four calls from the entry stub, compare both data pointers and the
read-only pointer, and check the complete PE against the predicted bytes.
Compare `GOOD.exe`, `BACK.exe` and `retry.exe` across orders and engines.
Only the glyph immediate changes in `edit.exe`.

The padded caller makes `exact.mdl` 131,072 bytes including framing.
One more byte fails collection on input 4. LD sees the complete
collections for the legacy ABI, missing glyph, duplicate glyph and short
output trials. Check their separate diagnostics and incomplete prefixes.
GOOD must keep returning 42 and the retained buffers must match their
original bytes. This session uses ordinary direct objects. The end-to-end
CHARMAP build remains separate.

For each launch, `simultaneous_bytes` adds the live monitor reservations
to that launch's peak physical frames times 4,096. The monitor pool
already occupies space in the image. This sum measures concurrent use,
excluding unused pool space. The largest assembly uses 188,416 buffer
bytes and 248 frames together. The exact-fit link keeps the assembler
log until execution and uses 454,656 buffer bytes and 140 frames.
The separate pressure control holds the entire
2 MiB pool and runs GOOD with ten frames. Require the empty inventory
and the initial free frame count at the end of the boot.
