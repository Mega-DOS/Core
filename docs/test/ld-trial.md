# Compare the compilers on LD

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

[Core #76](https://github.com/Mega-DOS/Core/issues/76) supplies the same input and guest to [Buildchain #6](https://github.com/Mega-DOS/Buildchain/issues/6) and [#7](https://github.com/Mega-DOS/Buildchain/issues/7). The [Design study](https://github.com/Mega-DOS/Design/blob/ebbb60c41e2af2a5ac2b4278c6ecd5d13a9d00e5/research/compiler-comparison.md) records the original host results. This test adds a real function from LD and exercises both resulting programs on the same Q35 boot.

## Run the trial

Use an arm64 Mac with Apple Clang 21.0.0, the [prepared Q35 firmware](../tools/qemu.md#prepare-the-host) and LLD 19.1.7 from Zig 0.14.1. The [driver](../../test/ld_trial.py) pins the clean Buildchain revision, guest seed manifests, host adapter binary, TinyCC revision and complete LD input. Use a separate checkout of the original writer as in the [COPY test](native-copy.md). Keep the COPY checkouts at their original pins.

With Buildchain at `0d0daf182ee19f34333aa154016d3410c08be066` and TinyCC at `3d75aa81765c1231b00a54249e3febb3619f0fb0`, start in Core. Use trusted local sources. The host adapter is a native macOS executable.

```sh
make -C ../Buildchain -j 3 stream-compiler assembler linker MD_CORE=../Core-cc65
make -C ../Buildchain tinycc-trial test-tinycc-trial TINYCC=../tinycc
make ld-trial BUILDCHAIN=../Buildchain TINYCC=../tinycc
```

Open the reported directory under `.build/regression`. The report distinguishes guest CC from host TinyCC. It keeps the original sources, Clang outputs, compiler diagnostics, Q35 transfers and guest-generated files. It also records the complete boot’s frame peak. Host translation time includes process startup. Guest times include the monitor command and reply. These timings do not measure relative compiler speed.

## Read the results

The full LD unit goes first. Clang emits assembly. CC stops at the include on line 4. TinyCC reaches the missing `stdint.h` through the stream header. The unmodified upstream compiler with temporary declarations is a separate control in the Design study. The [guest observer](../../test/q35/execution/check_ld_trial.py) also requires a malformed call to fail and verifies that a four-byte output stays incomplete. CC retries from the same retained C input.

Each successful test appends one caller to the verbatim `align` definition. Clang targets freestanding x86-64 at `-Os` with Core’s ABI flags. The observer checks its constant LLVM IR return against a worked value. Each candidate must produce an actual function call. CC compiles in guest memory. The host passes TinyCC’s unassembled text to the guest. The same AS and LD build both programs. The monitor runs each result before exporting any of its intermediates. Check the full 64-bit exit word, experimental ABI section, executable layout, source retention and release of all frames and buffers.

| Arguments | Expected result | Reason |
| --- | ---: | --- |
| `513, 512` | 1024 | Round to the next file block. A handwritten assembly control runs too. |
| `4096, 4096` | 4096 | Preserve an exact page boundary. |
| `0, 512` | 0 | Keep the empty extent empty. |
| `17, 4` | 20 | Expose reversed arguments. |
| `-1, 512` | 0 | Convert to unsigned and wrap modulo 2³². |
| `-1, 1` | 4294967295 | Widen the result without sign extension. |
| `1, align(9, 8)` | 16 | Preserve the first argument across a call in the second. |

A passing report covers the extract, two expected rejections, short output and retry. It explicitly records `full_linker_rebuilt=false`. The COFF reader, complete linker, a second link with the rebuilt LD, native TinyCC and comparative memory evidence remain open. The [host tests](../../test/host/test_ld_trial.py) exercise the observer without external build products.
