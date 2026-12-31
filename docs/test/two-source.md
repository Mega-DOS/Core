# Link two C sources on Q35

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

[Core #92](https://github.com/Mega-DOS/Core/issues/92) starts with
two C buffers. The [caller](../../test/guest/probes/two_source.py)
returns `1 + helper(40)`. The helper adds one, so the answer is **42**.
Changing just that one to a two gives **43**.

## Run both engines

Start in Core. Follow the [Q35 setup](toolchain.md#run-the-qualification)
for UTM 5.0.9, the firmware, Apple Clang, Zig 0.14.1 and the clean
`Core-cc65` and `Buildchain-reviewed` siblings. Use an additional
[production Buildchain](https://github.com/Mega-DOS/Buildchain/tree/94743ce83a9f0bf731bce2671b33a26fcac2fd4c)
for the C compiler source and ordinary AS and LD. The commands below
assume macOS. Skip the clone and switch if that exact checkout is ready.

```sh
git clone --no-checkout https://github.com/Mega-DOS/Buildchain.git ../Buildchain
git -C ../Buildchain switch --detach 94743ce83a9f0bf731bce2671b33a26fcac2fd4c
make -C ../Buildchain-reviewed stream-compiler assembler linker MD_CORE=../Core-cc65
make -C ../Buildchain assembler linker MD_CORE=../Core-cc65
python3 -B -m unittest test.host.test_two_source
q11="$(brew --cellar qemu)/11.2.0/bin/qemu-system-x86_64"
roms=/Applications/UTM.app/Contents/Resources/qemu
make two-source BUILDCHAIN=../Buildchain STAGE0=../Buildchain-reviewed \
    TWO_SOURCE_ARGS="--qemu11 $q11 --resources $roms"
```

The [driver](../../test/two_source.py) selects QEMU 10.0.12 as in the
[engine guide](toolchain.md#select-the-emulator). Pass `--qemu10 PATH`
to select it explicitly. It runs that guest and then QEMU 11.2.0 on
fresh copies of the same disk and firmware. To choose the parent of
the new evidence directory, add `--evidence-root PATH` to
`TWO_SOURCE_ARGS`. The default is `.build/regression`.

Read the top-level `report.json`. Require `outcome` equal to `passed`
and a clean Core revision for qualification. Development runs record
`dirty`. Both Buildchain checkouts must always be clean. The driver
checks the [reviewed seeds](../../test/toolchain.json), the production
CC source, its three guest build products and the ordinary tool manifests
and images. The [assembly-only control](../../monitor/docs/operator.md#repeat-the-guest-handoff)
keeps its own Buildchain pin. Run the [three-generation and compiler
controls](toolchain.md#select-the-emulator) separately.

## Trace the call

The [observer](../../test/q35/execution/check_two_source.py) asks the
Monitor to list a fresh buffer name, then drops it. Find that name in
the engine's `com1.bin`. The observer builds NATIVE from `compiler/cc.c`
with the three reviewed seeds, drops the seeds and loads the checked
ordinary AS and LD. The original guest NATIVE stays in its buffer.

Read `first.tx` for every host write from the two C uploads through
the first exit. Compare the [manual sequence](https://github.com/Mega-DOS/Buildchain/blob/94743ce83a9f0bf731bce2671b33a26fcac2fd4c/compiler/README.md#request-ordinary-program-objects).
Each source starts with `#pragma megados role program`. CC emits
`.role program` first. AS checks the instructions and writes the
32-byte ordinary record. [Monitor collection](../../monitor/docs/operator.md#collect-guest-objects-for-ld)
constructs PACK. Only after `run GOOD` returns does the observer export
the assembly, objects, collection and program. In `edit.tx` the only
upload is the changed helper. Both windows exclude intermediate reads,
host object transfers and host linking.

| Translation | C bytes | Assembly bytes | COFF bytes |
| --- | ---: | ---: | ---: |
| A, caller | 99 | 264 | 241 |
| H, original helper | 67 | 252 | 196 |
| D, changed helper | 67 | 252 | 196 |

Inspect `A.obj`, `H.obj`, `first.mdl` and `first.exe` in each engine
directory. The [byte checks](../../test/q35/execution/two_source_output.py)
verify the entire COFF objects and PE. The caller's REL32 operand at
`.text+30` names its undefined symbol 1, `helper`. H defines it.
The collection uses 453 bytes. The 1,024-byte PE starts the helper at
text offset 12 and the caller at 56. The next instruction is at 90,
so the signed displacement is 12 − 90 = −78. The helper receives 40
in RDI and returns its sum in RAX. Each function uses 32 stack bytes
including its return address and saved RBP. Compare `edit.exe` with
`first.exe`. Only byte 550 changes.

## Check recovery

The missing-definition pair supplies an unrelated export. The duplicate
case includes both helpers. The legacy helper omits the request. Each
refusal repeats in reverse order. Inspect the exact original ordinals
in `*.ld.log`. An invalid role and a one-byte-short destination also
exercise CC. Failed outputs cannot be saved or reused as complete input.
Both earlier programs must still run. CC recompiles the retained caller,
then reversed links must reproduce both images. Compare `A.obj` with
`A.after-edit`, `A.O.retained` and `R.obj`.

The two boots must agree on 97 files, including diagnostics and
incomplete prefixes, and on per-run replies, frame charges and buffer
use. Timing and the fresh inventory name may differ. The report separates
`direct_buffer_bytes` from the peak including the compiler rebuild.
Check `initial`, `final` and `empty` for returned frames and the free
2 MiB pool. On the pinned tools, both engines recorded 50 runs apiece.
Eight exited with the expected refusal. These measurements include
the one-page buffer rounding and each process's complete reservation.

| Measurement | QEMU 10.0.12 | QEMU 11.2.0 |
| --- | ---: | ---: |
| Peak buffer use during the direct test | 176 KiB | 176 KiB |
| Peak including the compiler build | 656 KiB | 656 KiB |
| NATIVE / AS / LD reservations in frames | 26 / 248 / 140 | 26 / 248 / 140 |
| Linked program reservation in frames | 7 | 7 |
| Free / owned frames after cleanup | 30,360 / 0 | 30,360 / 0 |

The [host tests](../../test/host/test_two_source.py) cover
wrong revisions, stale replies, altered wire bytes, relocation errors
and mismatched products and costs.
