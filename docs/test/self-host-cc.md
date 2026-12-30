# Rebuild and replace CC, AS and LD on Q35

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

This focused qualification completes the Stage 0 replacement chain. It builds
the complete compiler inside one fresh Q35 guest, uses that compiler to rebuild
AS and LD, removes all three seed tools, and then compiles, assembles, links and
runs an independent C program that returns 29. This is the final slice in
[Buildchain #16](https://github.com/Mega-DOS/Buildchain/issues/16) and
[Core #85](https://github.com/Mega-DOS/Core/issues/85). The QEMU 11 and wider
platform matrix remains the separate follow-up in Core #80.

This page preserves the original one-boot qualification. For the corrected
tools and two seed-free rebuilds see [the three-boot test](toolchain.md).

## Prepare the immutable inputs

Use the archived Core writer required by Buildchain, then build all three seeds
from the pinned revision. Every manifest must report `dirty: false`.

```sh
git clone --no-checkout https://github.com/Mega-DOS/Core.git ../Core-cc65
git -C ../Core-cc65 switch --detach ac82d547e7a8ab3bd1ab0c38ef29e6761cb0c3ab
git clone --no-checkout https://github.com/Mega-DOS/Buildchain.git ../Buildchain
git -C ../Buildchain switch --detach 3c238e348bfd9e9027391e9fc46f0d7d08839b63
make -C ../Buildchain stream-compiler assembler linker MD_CORE=../Core-cc65
```

The default `original` profile requires these clean seed images.

| Tool | Bytes | SHA-256 |
| --- | ---: | --- |
| CC | 47104 | `212e1bd9da0b7bd31cb214087a49db47964842602533dfdf7e10012b63a3e478` |
| AS | 15360 | `9a684d65b3434ff2e71643d47537423665c73ec8ff9d69e972388f76b0d89cb0` |
| LD | 8704 | `32fbdb190cd6f4583ce038cbd0e2cb71035ef29ff114faa0d2c246ce7a29e519` |

The driver separately pins the complete 64,005-byte replacement CC source,
the ordinary 61,176-byte `cc.c`, the 28,336-byte replacement AS source and the
15,674-byte replacement LD source. All are uploaded verbatim. No preprocessor,
source extraction, host splice or helper object enters the guest build. The
470-byte second source independently checks the corrected integer semantics:

```c
typedef unsigned char uint8_t;
typedef unsigned long uint64_t;
long program_main(void) {
    uint8_t zero = 0;
    uint8_t one = 1;
    uint8_t two = 2;
    uint8_t max = 255;
    uint64_t flags = (uint64_t)1 << 63;
    if (one - two != -1) return 1;
    if (max + one != 256) return 2;
    if (max + 1 != 256) return 3;
    if (max << 1 != 510) return 4;
    if (~zero != -1) return 5;
    if (!(flags && 1)) return 6;
    if (!(flags || 0)) return 7;
    return 29;
}
```

## Run the proof

Build Core and start one disposable one-CPU, 128 MiB Q35 guest:

```sh
make self-host-cc BUILDCHAIN=../Buildchain
```

On arm64 macOS with Apple Clang 21.0.0 (`clang-2100.5.3.3`) and Zig
0.14.1 providing LLD 19.1.7, select the separate
[`APPLE_HASHES` set](../../test/self_host_cc.py). The guest sources
and expected products stay the same.

```sh
make self-host-cc BUILDCHAIN=../Buildchain SELF_HOST_CC_ARGS="--seed-profile apple"
```

Include `--qemu=/path/to/qemu-system-x86_64` in `SELF_HOST_CC_ARGS` to select the
qualified QEMU 10.0.12 executable. The default firmware is the pinned pair in
`.build/firmware`; `--code` and `--vars` may select the same verified fixture
elsewhere.

The [driver](../../test/self_host_cc.py) verifies the Buildchain checkout,
sources, manifests, monitor, firmware and emulator before boot. The
[Q35 observer](../../test/q35/execution/check_self_host_cc.py) then performs:

1. Give ordinary `cc.c` to seed CC and preserve its first exact unsupported
   diagnostic. It must publish no assembly.
2. Pass complete replacement CC through seed CC, seed AS and seed LD. Check the
   426,345-byte assembly, 98,880-byte object and 79,872-byte `NEWCC` image.
3. Use `NEWCC` to translate complete replacement AS. Seed AS and seed LD create
   the checked 34,816-byte `NEWAS` image.
4. Use `NEWCC` to translate complete replacement LD, `NEWAS` to assemble it,
   and seed LD once to create the checked 17,408-byte `NEWLD` image.
5. Drop seed `CC`, `AS` and `LD`, and inspect the buffer inventory to prove
   that only rebuilt tool names remain.
6. Use `NEWCC`, `NEWAS` and `NEWLD`—in that order—on the separate C source,
   then run the resulting 1,536-byte program and require exit 29. Its guarded
   returns exercise byte promotions and high-bit 64-bit `&&` and `||`.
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
