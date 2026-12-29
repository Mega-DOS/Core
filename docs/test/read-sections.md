# Parse the COFF section table

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

What happens when the first section has bit 63 set in its reserved field?
The [integer reader](coff-reader.md) recovered the high bit. Now both
builds of [LD’s original section parser](https://github.com/Mega-DOS/Buildchain/blob/b27c9d7eb7ad1e6b6ac8400a9ebc2932c6f81483/experiments/ld/ld.c#L44-L85)
return `section fields`. The Clang-built LD reports the same error,
leaves an empty incomplete output and preserves the input.

CC compiles C on one emulated Q35 CPU with 128 MiB of RAM. The TinyCC
adapter compiles identical C on the host. Guest AS and LD build both
listings. The resulting programs run inside Mega-DOS. The test
covers 13 parser cases, including all nine diagnostics.

## Repeat the comparison

Follow [the host setup](ld-trial.md#run-the-trial) and prepare the
[Core writer and TinyCC checkouts](ld-trial.md#prepare-the-inputs).
Use a trusted sibling checkout named `../Buildchain` containing the revision below.
From Core, keep the older trials’ seeds separate.

```sh
git clone --no-checkout ../Buildchain ../Buildchain-parser
git -C ../Buildchain-parser switch --detach b27c9d7eb7ad1e6b6ac8400a9ebc2932c6f81483
make -C ../Buildchain-parser -j 3 stream-compiler assembler linker MD_CORE=../Core-cc65
make -C ../Buildchain-parser tinycc-trial test-tinycc-trial TINYCC=../tinycc
make ld-trial BUILDCHAIN=../Buildchain-parser TINYCC=../tinycc LD_TRIAL_ARGS=--read-sections
```

The [driver](../../test/ld_trial.py) checks the full LD digest before
extracting its declarations, `equal`, `u16`, `u32`, `u64` and
`read_sections`. The harness supplies two typedefs, a read-only object
and a caller. The adapter defines C23 `nullptr` as `((void *)0)` alongside
the [three Boolean definitions](sections.md#follow-a-comparison).

Keep the printed directory private. Expect `full-ld` and `malformed` to
fail translation and the remaining 40 cases to run on each path. They
include the seven alignment, nine field and eleven name tests. Check
`report.json` for `"outcome": "passed"` and `"full_linker_rebuilt": false`.

## Follow the object

The [fixtures](../../test/read_sections.py) specify two objects byte for
byte. Guest AS reproduces each and the seed LD links both into programs
that return 42. The 256-byte [original](coff-reader.md#follow-the-bytes)
omits two sections. Its fourth index must point to the sixth record,
`.mdabi`. The 315-byte object has no stack request. It adds `.data`,
16 bytes of zero-fill in `.bss` and two ten-byte ADDR64 relocations for
`program_main`. The sites start at 260 and 270. The symbols begin at 280.

| Case | Expected parser result | What changes |
| --- | --- | --- |
| `sections` | Success | The exact [previously blocked caller](sections.md) runs unchanged. |
| `indexed` | Success | Check the one-based pointer map, empty slots, sizes and offsets. |
| `relocations` | Success | Check both relocation offsets, BSS, missing stack and the last two indices. |
| `truncated` | truncated sections | The header table needs 180 bytes and gets 179. |
| `name` | unexpected section | The last padding byte of the first name changes. |
| `fields` | section fields | The top reserved bit changes. |
| `bss` | BSS payload | The BSS row claims a raw offset. |
| `extent` | section extent | Read-only bytes start one byte late. |
| `marker` | ABI marker | The last byte of the ABI tag changes. |
| `stack-size` | stack size | The stack record claims a relocation. Its size stays eight so the following row still starts at the right offset. |
| `sites` | relocation extent | The second relocation starts one byte late. |
| `short-site` | relocation extent | Only nine bytes remain for the last relocation. |
| `gap` | unexpected COFF bytes | One byte before the symbols is unclaimed. |

A zero exit means the caller saw the expected result. On rejection it
checks the returned text through the terminating NUL. The [observer](../../test/q35/execution/check_ld_trial.py)
checks every literal in the generated object independently, including
the caller's copy. It runs the Clang-built seed LD on the same bytes and
checks the diagnostic, output extent and original input. The driver
also retains freestanding x86-64 Clang IR. The parser mutates records,
so the reference executes the same caller with host Clang on little-endian
LP64 using `-std=c23 -O2`. No host-generated object enters either path.

## Measure the handoff

For `sections`, CC first fills a four-byte assembly destination with
`.tex`. That result stays incomplete. Two complete builds from the
retained 3,976-byte source produce identical assembly, objects and images.
The experimental marker remains `MD0-SYSV-LP64-NR`.

| Measurement in bytes | Guest CC | Host TinyCC |
| --- | ---: | ---: |
| Translator executable | 34,816 | 458,888 |
| Assembly | 21,526 | 17,861 |
| COFF object | 4,642 | 3,837 |
| Program | 5,632 | 4,608 |
| Deepest generated call chain | 240 | 240 |
| Translator arena occupied | 25,502 | Unmeasured |
| Translator stack sample | 840 | Unmeasured |

The deepest path goes from the caller to `read_sections`, then through
`u64`, `u32` and `u16`. Five saved frame pointers and return addresses
use 80 bytes. Local reservations add 160. The callers checking diagnostic
strings raise those totals to 272 and 256 bytes respectively. The
[frame check](../../test/read_sections.py) verifies call targets, slots,
alignment, returns and the default 16 KiB limit. The translator sample
measures a different stack and gives only a lower bound.

The guest uses a 14,848-byte AS and the unchanged 8,704-byte LD. The
entire run peaked at 141 owned frames and released all frames and
buffers. In one run of `sections`, CC took 26.84 ms, followed by 30.23 ms
in AS and 14.23 ms in LD. The host adapter took 5.58 ms, followed by
27.24 ms and 12.77 ms in the guest. These timings include different
launch costs. Host peak allocation and comparable engineering hours
remain unknown.

## What remains

CC added indexed records, stores, control flow and literal diagnostics.
TinyCC needed symbolic loads, stores, arithmetic and branches. Both
shared new AS encodings, inputs and observation code. The complete
14,736-byte LD still stops at line 4 for CC and at the missing
`stdint.h` in `streams.h` for TinyCC. The next function, `layout`, must
write an image. Input streams, building LD in the guest and linking a
second program with that replacement remain open in [Core #76](https://github.com/Mega-DOS/Core/issues/76)
and [Design #25](https://github.com/Mega-DOS/Design/issues/25).
