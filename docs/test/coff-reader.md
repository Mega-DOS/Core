# Read a COFF object with both compilers

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

Can a reader on Mega-DOS recover the top bit of a 64-bit field from eight
individual bytes? On one Q35 CPU with 128 MiB, both compilers agree with
Clang on nine reads. The [source](https://github.com/Mega-DOS/Buildchain/blob/ea0d241a27d29542b9572745a8be098b5c77afb4/experiments/ld/ld.c)
of `u16`, `u32` and `u64` comes straight from LD. The harness supplies the
two unsigned typedefs, a read-only copy of the object and a caller.

CC translates C in the guest. TinyCC translates the same C on the host.
Both paths run guest AS, LD and the resulting program. The complete linker
still needs a writable input buffer, streams and a section parser.

Continue with [the section declarations and equality loop](sections.md)
for the next comparison and the smaller reader frames.

## Run the comparison

Use the [alignment trial prerequisites](ld-trial.md#run-the-trial) and
[prepare its Core writer and TinyCC checkouts](ld-trial.md#prepare-the-inputs).
Keep the original Buildchain directory for the earlier trial. From the
current Core checkout, use a fresh directory for the new tools.

```sh
git clone --no-checkout https://github.com/Mega-DOS/Buildchain.git ../Buildchain-coff
git -C ../Buildchain-coff switch --detach ea0d241a27d29542b9572745a8be098b5c77afb4
make -C ../Buildchain-coff -j 3 stream-compiler assembler linker MD_CORE=../Core-cc65
make -C ../Buildchain-coff tinycc-trial test-tinycc-trial TINYCC=../tinycc
make ld-trial BUILDCHAIN=../Buildchain-coff TINYCC=../tinycc LD_TRIAL_ARGS=--coff-reader
```

The [driver](../../test/ld_trial.py) verifies both checkouts, the adapter,
headers and three seed manifests. It first tries the complete LD file and
repeats the seven [alignment cases](ld-trial.md#read-the-results) with
the new seeds. Expect diagnostics for `full-ld`, `malformed` and `sections`.
Look for `"outcome": "passed"` and `"full_linker_rebuilt": false` in
`report.json` in the printed directory. Keep that directory private.

## Follow the bytes

The [control](../../test/coff_reader.py) starts with a hand-written
program that returns 42. Guest AS must produce exactly the independently
laid out 256-byte object in `coff-control/unit.obj`. Its four sections
are `.text`, `.rdata`, `.mdstack` and `.mdabi`. The last still carries
`MD0-SYSV-LP64-NR`. One padding byte before the test value leaves both
that value and the stack request at odd offsets.

| Case | Width in bits | Byte offset | Expected exit | Field |
| --- | --- | --- | --- | --- |
| `machine` | 16 | 0 | 34404 | AMD64 machine number, 0x8664 |
| `count` | 16 | 2 | 4 | Number of sections |
| `symbols` | 32 | 8 | 221 | Offset of the symbol table |
| `attributes` | 32 | 56 | 1613758496 | Code section flags |
| `upper` | 32 | 193 | 4275878552 | Upper word, zero-extended to 64 bits |
| `stack` | 64 | 197 | 262144 | Stack request reached through `u64(u32(120))` |
| `unaligned` | 64 | 189 | 18364758544493064720 | 0xfedcba9876543210 |
| `reserved` | 64 | 28 | 0 | Two unused fields of the first section |
| `damaged` | 64 | 28 | 9223372036854775808 | Bit 7 of byte 35 set |

In `unaligned/source.c`, the first call to `u32` returns 0x76543210.
The second returns 0xfedcba98. Casting the second value to `uint64_t`
before shifting it left by 32 keeps the high half intact. Freestanding
x86-64 Clang folds the caller to `ret i64 -81985529216486896` in
`clang.ll`. The monitor prints the same bits in RAX as an unsigned word.
The driver checks both answers against the worked value.

Compare `reserved` with `damaged`. Both readers must report the changed
field. Enforcing the zero rule belongs to `read_sections`. The original
Clang-built LD accepts the control object, rejects the altered one with
`section fields` and leaves an empty incomplete result.

## Inspect the handoff

The [observer](../../test/q35/execution/check_ld_trial.py) checks local
calls, two byte loads, two AMD64 REL32 relocations to the local array and
the complete initializer in read-only storage. It runs each program before
exporting the intermediates. For `unaligned` it also forces a four-byte
assembly destination, checks the incomplete `.tex` prefix and retries
from the original C. Two successful CC builds must match byte for byte.

| Unaligned case | Guest CC | Host TinyCC |
| --- | ---: | ---: |
| Translator bytes | 20,992 | 439,512 |
| Assembly bytes | 4,283 | 3,760 |
| Object bytes | 857 | 727 |
| Program bytes | 2,048 | 2,048 |
| Stack bytes calculated from emitted instructions | 1,152 | 128 |

The stack calculation follows these straight-line calls from LD’s entry
stub. It counts return addresses, saved frame pointers, local reservations
and expression temporaries, and checks 16-byte alignment before each call.
It describes the generated readers only. CC reports 5,270 arena bytes
and a 616-byte parser stack sample for this case. The sample is a lower
bound. The adapter reserves separate 128 KiB source and text buffers.
Host heap and stack peaks remain unmeasured. See the report for individual
timings, peak guest frames and final recovery. Host translation and
emulated translation run under different conditions.

## Where translation stops

The full-file attempt still stops at the include in CC and the missing
`stdint.h` in TinyCC. The smaller `sections/source.c` supplies the byte
array and retains LD’s section declarations, equality helper and
`read_sections`. Clang accepts it. CC stops at the first `enum`. TinyCC
reports `';' expected (got 'equal')` at `static bool equal`. Neither
candidate emits usable assembly for that file. There is no rebuilt LD
to link a second program.

The [host tests](../../test/host/test_ld_trial.py) check the case table,
call and stack checks, relocation targets and earlier pins. [Core #76](https://github.com/Mega-DOS/Core/issues/76)
tracks the full handoff alongside [Buildchain #6](https://github.com/Mega-DOS/Buildchain/issues/6)
and [Buildchain #7](https://github.com/Mega-DOS/Buildchain/issues/7).
