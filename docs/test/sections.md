# Compare COFF section names

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

A COFF section name occupies eight bytes. When comparing `.text`, does
a change **after** the first NUL matter? LD’s `equal` checks exactly the
requested number of bytes. Both compiler paths detect the change when
asked for eight bytes and ignore it when asked for seven.

This [Core #76](https://github.com/Mega-DOS/Core/issues/76) trial runs
the actual [comparison loop and section declarations](https://github.com/Mega-DOS/Buildchain/blob/be4518cdb074decff0d30a3ff696b6cea762c6fc/experiments/ld/ld.c)
on one Q35 CPU with 128 MiB. CC translates C in the guest. TinyCC supplies
assembly from the host. Both listings pass through the same guest AS and
LD before the monitor runs the programs.

## Run the trial

Use the [host requirements and setup](ld-trial.md#run-the-trial) for
the original alignment test. Reuse its `../Core-cc65` image writer and
`../tinycc` source. Keep the [older reader checkout](coff-reader.md#run-the-comparison)
for measuring the change in stack use. From the current Core checkout run

```sh
git clone --no-checkout https://github.com/Mega-DOS/Buildchain.git ../Buildchain-sections
git -C ../Buildchain-sections switch --detach be4518cdb074decff0d30a3ff696b6cea762c6fc
make -C ../Buildchain-sections -j 3 stream-compiler assembler linker MD_CORE=../Core-cc65
make -C ../Buildchain-sections tinycc-trial test-tinycc-trial TINYCC=../tinycc
make ld-trial BUILDCHAIN=../Buildchain-sections TINYCC=../tinycc LD_TRIAL_ARGS=--sections
```

The [driver](../../test/ld_trial.py) tries the full linker, repeats the
seven alignment and nine integer reader cases and adds eleven comparisons.
The expected failures are `full-ld`, `malformed` and `sections`. Look for
`"outcome": "passed"` and `"full_linker_rebuilt": false` in the printed
directory’s `report.json`. Keep the raw files private.

## Follow a comparison

The [inputs](../../test/ld_sections.py) pair an object address in RDI
with a table name in RSI and an unsigned count in EDX. The object is
the same [256-byte control](coff-reader.md#follow-the-bytes) staged as
a read-only array, with a single byte changed for some cases. LD’s
`enum` declarations, record type, initialized table, pointer array and
`equal` function are copied verbatim. The harness supplies two unsigned
typedefs and a caller that returns 9 if the last pointer slot is nonzero.

| Case | Expected exit | What the caller checks |
| --- | ---: | --- |
| `match` | 1 | All eight bytes of the padded code name match. |
| `empty` | 1 | Zero bytes compare equal even with different names. |
| `first` | 0 | The first byte differs by its high bit. |
| `after-nul` | 0 | The last padding byte of the code name differs. |
| `prefix` | 1 | Same object as above, comparing only seven bytes. |
| `stack-name` | 1 | The eight characters of `.mdstack` fill the field. |
| `eighth` | 0 | The eighth character of `.mdstack` differs. |
| `mismatch` | 0 | The object’s `.rdata` differs from the table’s `.data`. |
| `tag` | 1 | The final name is `.mdabi`. |
| `flags` | 3225419841 | Add the match result to the unsigned `.data` flags, 0xc0400040. |
| `zero-field` | 1 | Add the omitted, zero-initialized `file` member of the BSS row. |

The TinyCC adapter defines `bool`, `true` and `false` as `_Bool`, `1` and
`0`. Its front end predates those C23 spellings. Both candidates receive
identical C bytes. Freestanding x86-64 Clang uses `-O2` for all eleven new
cases so even the seven-byte loop folds to one constant. The earlier
cases keep `-Os`. Each exit must agree with Clang and the worked result.

Inspect `clang-layout.txt` and `flags/cc/unit.obj`. LD keeps a ninth byte
for the terminator. Three padding bytes place the first unsigned field
at offset 12. The [observer](../../test/q35/execution/check_ld_trial.py)
checks all six 40-byte records, including their trailing zero fields,
and the 56 bytes reserved for seven pointers. It also checks that the
local comparison has a loop and two byte loads. The flags case forces
a short assembly write, then verifies two complete builds from retained
source. The marker stays `MD0-SYSV-LP64-NR`.

## Measure the stack change

Compare `unaligned` in the [reader report](coff-reader.md#inspect-the-handoff)
and in the new run. Both evaluate the same `u64(189)`.

| Measurement in bytes | Earlier CC | Current CC | Current TinyCC |
| --- | ---: | ---: | ---: |
| Assembly | 4,283 | 3,873 | 3,760 |
| COFF object | 857 | 742 | 727 |
| Program | 2,048 | 2,048 | 2,048 |
| Calculated stack for the generated reader | 1,152 | 112 | 128 |
| Translator arena occupied | 5,270 | 4,860 | Unmeasured |
| Translator stack sample | 616 | 552 | Unmeasured |

CC used to reserve 256 bytes per function plus separate temporary
allocations. It now sizes a frame from the maximum number of live slots.
The caller uses no local slots. Each of the three helpers reserves 16
bytes. Four return addresses and four saved frame pointers add 64 bytes,
giving 112 in total. Both compilers’ `flags` programs use 96 bytes across
two frames. These figures come from the emitted instructions. The parser
sample is a lower bound on the compiler’s own stack usage.

The new CC seed occupies 30,208 bytes, up from 20,992. AS occupies
14,848 bytes and the unchanged LD occupies 8,704. The host adapter is
459,192 bytes. Host library costs and peak heap use remain unmeasured.

## Where the full parser stops

The [next comparison](read-sections.md) runs this same parser with newer tools.

The `sections` case keeps the earlier `read_sections` attempt separate
from the eleven successful comparisons. CC now reaches its
`static const char *` return declaration. TinyCC reaches `count*40` and
its symbolic backend rejects multiplication. The complete file still
stops at the header boundary. A linker rebuilt inside Mega-DOS remains
open in [Buildchain #6](https://github.com/Mega-DOS/Buildchain/issues/6)
and [Buildchain #7](https://github.com/Mega-DOS/Buildchain/issues/7).
