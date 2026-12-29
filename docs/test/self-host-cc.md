# Rebuild and replace CC, AS and LD on Q35

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

This focused qualification completes the Stage 0 replacement chain. It builds
the complete compiler inside one fresh Q35 guest, uses that compiler to rebuild
AS and LD, removes all three seed tools, and then compiles, assembles, links and
runs an independent C program that returns 29. This is the final slice in
[Buildchain #16](https://github.com/Mega-DOS/Buildchain/issues/16) and
[Core #85](https://github.com/Mega-DOS/Core/issues/85). The QEMU 11 and wider
platform matrix remains the separate follow-up in Core #80.

## Prepare the immutable inputs

Use the archived Core writer required by Buildchain, then build all three seeds
from the pinned revision. Every manifest must report `dirty: false`.

```sh
git -C ../Buildchain switch --detach 6698caea5fabd7b58629777fc0dd2a15754d69d6
make -C ../Buildchain stream-compiler assembler linker MD_CORE=.build/core-cc65
```

The Q35 driver admits only these clean seed images:

| Tool | Bytes | SHA-256 |
| --- | ---: | --- |
| CC | 47104 | `844e046a649c37ab39178d27f43b8faa3f038191de7c3badd91d9c398f2ca57d` |
| AS | 15360 | `9a684d65b3434ff2e71643d47537423665c73ec8ff9d69e972388f76b0d89cb0` |
| LD | 8704 | `32fbdb190cd6f4583ce038cbd0e2cb71035ef29ff114faa0d2c246ce7a29e519` |

The driver separately pins the complete 63,891-byte replacement CC source,
the ordinary 61,054-byte `cc.c`, the 28,336-byte replacement AS source and the
15,674-byte replacement LD source. All are uploaded verbatim. No preprocessor,
source extraction, host splice or helper object enters the guest build. The
39-byte second source is independently fixed as:

```c
long program_main(void) { return 29; }
```

## Run the proof

Build Core and start one disposable one-CPU, 128 MiB Q35 guest:

```sh
make self-host-cc BUILDCHAIN=../Buildchain
```

Set `SELF_HOST_CC_ARGS=--qemu=/path/to/qemu-system-x86_64` to select the
qualified QEMU 10.0.12 executable. The default firmware is the pinned pair in
`.build/firmware`; `--code` and `--vars` may select the same verified fixture
elsewhere.

The [driver](../../test/self_host_cc.py) verifies the Buildchain checkout,
sources, manifests, monitor, firmware and emulator before boot. The
[Q35 observer](../../test/q35/execution/check_self_host_cc.py) then performs:

1. Give ordinary `cc.c` to seed CC and preserve its first exact unsupported
   diagnostic. It must publish no assembly.
2. Pass complete replacement CC through seed CC, seed AS and seed LD. Check the
   425,843-byte assembly, 98,771-byte object and 79,872-byte `NEWCC` image.
3. Use `NEWCC` to translate complete replacement AS. Seed AS and seed LD create
   the checked 35,840-byte `NEWAS` image.
4. Use `NEWCC` to translate complete replacement LD, `NEWAS` to assemble it,
   and seed LD once to create the checked 17,920-byte `NEWLD` image.
5. Drop seed `CC`, `AS` and `LD`, and inspect the buffer inventory to prove
   that only rebuilt tool names remain.
6. Use `NEWCC`, `NEWAS` and `NEWLD`—in that order—on the separate C source,
   then run the resulting 1,024-byte program and require exit 29.
7. Reuse unchanged complete second input against malformed source, a missing
   log grant, a one-byte-short assembly destination and a four-byte log. Retry
   through all three rebuilt tools, compare every artifact byte-for-byte and
   execute the return-29 program again.
8. Drop every remaining buffer and require the final frame ledger and buffer
   inventory to equal their initial state apart from the recorded peak.

The source/assembly arena is bounded at 496 KiB. AS accepts 448 KiB of source,
2,048 symbols and 4,096 fixups; LD accepts 1,024 symbols and 4,096 relocation
sites. Code and initialized data remain bounded at 128 KiB. Rebuilt CC, AS and
LD each request a static 16 KiB stack. Ordinary seed CC reports its sampled
stack; replacement CC currently reports zero because its bootstrap source has
no stack sampler, so a replacement high-water measurement remains unavailable.

## Read the evidence

Each run creates `.build/regression/self-host-cc-*/report.json`. A passing
report records every source, assembly, object and executable size and SHA-256;
seed and rebuilt-tool timings; CC arenas and available stack samples; static
stack requests; the seed-free inventory; malformed, missing-grant, short-write,
short-log and retry replies; emulator, firmware, monitor and disk identities;
and initial, peak and final frame ownership. Adjacent files are the exact guest
artifacts and logs retrieved before their buffers were dropped.

Passing this proof satisfies the self-hosted CC/AS/LD prerequisite for Core
#80 without broadening this qualification into the deferred QEMU matrix.
