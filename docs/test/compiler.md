# Translate C on Q35

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

`run CC SOURCE ASSEMBLY DIAGNOSTICS` runs a small C compiler as one
[ordinary program](../../monitor/docs/program.md). It reads one complete
translation unit, parses it and writes x86-64 assembly in ring 3. The
compiler has zero arguments and three counted streams. There is no
preprocessor, file lookup, service process or swap. This exercises the
[first compilation contract](https://github.com/Mega-DOS/Design/blob/main/docs/specs/09-native-tools.md#stage-0--replacing-the-tools).

For a second guest process, [pass the same buffer to AS](assembler.md).

## Repeat the test

Prepare [QEMU, both OVMF pairs and the host tools](../tools/qemu.md#prepare-the-host).
Run the following from Core, with two new sibling directories. Keep the
Core used to build CC separate from the Core running the tests. The
[experiment](https://github.com/Mega-DOS/Buildchain/blob/68b2dea61d9a88d31c2628d5c374e6e76fc588b4/README.md#build-the-first-experiment)
pins its entry stub, stream header and image writer.

```sh
git clone https://github.com/Mega-DOS/Buildchain.git ../Buildchain
git -C ../Buildchain switch --detach 68b2dea61d9a88d31c2628d5c374e6e76fc588b4
git clone https://github.com/Mega-DOS/Core.git ../Core-cc65
git -C ../Core-cc65 switch --detach ac82d547e7a8ab3bd1ab0c38ef29e6761cb0c3ab
make -C ../Buildchain build test MD_CORE=../Core-cc65
make compiler COMPILER_DIR=../Buildchain/.build/cc65
```

Use Apple Clang 21.0.0 and LLD 19.1.7 from Zig 0.14.1 for the reference
build. Make `lld-link` or `zig` available on PATH to both checkouts.
[Admission](../../test/compiler.py) checks the manifest, source identity,
clean revisions, program format and exact 9,216 bytes of `CC.EXE`.
The supported SHA-256 is
`7aead0722db02570e227bb5e2512e013b69e21b3864ecf0f70beeb61eeb871f5`.
A different compiler build needs a separate review of layout and output.
The test needs just these two files. It never imports Buildchain.

`make compiler` alone records **unexercised**. A supplied directory
missing CC also returns failure. A missing manifest or mismatch with
CC present fails before boot. Run `make portable`, `make test` and
`make regression` independently. They include no external compiler runs.
[ARENA](regression.md#interrupt-a-recursive-c-program) covers launch and
recovery even when CC is absent.

The test prints its evidence directory under `.build/regression/`.
Keep the complete directory privately. Its `report.json` records the
monitor revision, build instructions, compiler manifest, firmware hashes,
parameters and results for both pairs in serial and VGA modes. Each boot
starts from reset with one CPU and 128 MiB. Look in each case for
`input.c`, exported bytes, diagnostics, the retained input and the
result with hashes. Incomplete exports carry the `.incomplete` suffix.
The boot also retains the launch command, COM1 bytes and QMP transcript.

To replay the measurements below, use the same compiler and parameters.
Pass alternative firmware locations in `COMPILER_ARGS` with paired
`--q35-code` and `--q35-vars`, or `--utm-code` and `--utm-vars`.
Both [fixture identities](../../tools/qemu/ovmf.json) must match.

```sh
make compiler COMPILER_DIR=../Buildchain/.build/cc65 \
  COMPILER_ARGS="--parameters 1146 1667 12 3112"
```

## Check the translation

For a manual run, start `make run` in Core and use new export paths.

```text
create CC 9216
:load CC ../Buildchain/.build/cc65/CC.EXE
create SOURCE 4K
:load SOURCE ../Buildchain/experiments/cc65/linear.c
create ASSEMBLY 16K
create DIAGNOSTICS 512
run CC SOURCE ASSEMBLY DIAGNOSTICS
buffers
:save ASSEMBLY .build/linear.s
:save DIAGNOSTICS .build/linear.log
```

Expect `User CS 33  exit 0` from CC. The sample computes 29.
The [automated run](../../test/q35/execution/check_compiler.py) chooses
new constants after fixing the compiler bytes. It checks the exports
against monitor RAM and retained inputs. The [independent check](../../test/q35/execution/compiler_output.py)
computes two sums directly in Python. Only the exported assembly goes
to the host assembler. Core adds the ABI marker, links the ordinary
entry stub and uploads the result as PROOF. A second `run` on the same
guest must return the predicted sum. The monitor prints the unsigned
64-bit value of RAX. For example, parameters `2 2 2 9000` give a signed
square result of −44,901 and an exit of `18446744073709506715`.
The [link check](../tools/build.md#check-header-and-link-ownership)
requires the entry stub and the declared functions for that case.
No host C compiler sees the test input. Successful output and diagnostics must agree across boots.

| Case | Source bytes | Assembly bytes | Expected observation |
| --- | ---: | ---: | --- |
| Linear | 216 | 1,136 | Start at 3,112 and add `1146*x + 1667` for x from 0 to 11. PROOF returns 98,752. |
| Square | 228 | 1,380 | Start at 9 and add `(x+1667)*(x+1146)-3112` for x from 0 to 14. PROOF returns 28,905,439. |
| Syntax error | 61 | 0 | Expected expression at line 3, byte 57. |
| One byte short | 216 | 1,135 | Exact prefix with an output-full diagnostic. |
| Arena full | 12,150 | 0 | 1,100 increments exhaust the arena while emitting. |
| Uninterrupted | 6,210 | 90,316 | PROOF returns 560. |
| Continue | 6,210 | 90,316 | After BREAK and `cont`, both streams match the uninterrupted run and PROOF returns 560. |
| Abort | 6,210 | Partial | After BREAK and `abort`, only the observed prefix and an empty log remain. |
| Exact-fit retry | 216 | 1,136 | The first output, log and return value repeat. |

The three compiler errors exit 1 with complete diagnostics and incomplete
assembly. Abort makes both destinations incomplete. Ordinary `save`
must refuse each incomplete buffer. Inspect one with `:dump`. The test
also interrupts a framed export of the exact-fit result before the
first data acknowledgement, recovers the link and saves the complete
assembly again. It exports the original source after every attempt, checks CC again at
the end and releases every name.

## Account for the working set

During a long write QMP observes the first assembly bytes, pauses the
CPU for a [page-table walk](../../test/q35/execution/check_multipage.py)
and resumes it before COM1 BREAK. The host compares the mapped code,
constants, padding and read-only launch record with the image and three
expected grants. The saved ring-3 context, partial buffer and detached
tables distinguish a suspended compiler from an exited one.

| Charge | Resident pages | Size |
| --- | ---: | ---: |
| Code, constants and writable data including the 128 KiB arena | 2 + 1 + 33 | 144 KiB |
| Launch record and stack | 1 + 64 | 260 KiB |
| Leaf table | 1 | 4 KiB |
| Total | 102 | 408 KiB |

The guard consumes no frame. The 101 user pages are resident before
entry. [Staging](guest-programs.md#retry-a-refused-launch) reuses a
4 KiB copy page, a 4 KiB record page and a 4 KiB table workspace
in the system image. No extra frame is charged during loading.
Suspension held 102 frames. Exit and abort restored all 30,361 free
frames on the first pair and 30,554 on the UTM pair, with zero owned.
This leaves 32,360 KiB of the [32 MiB ordinary build allowance](https://github.com/Mega-DOS/Design/blob/main/research/workstation-memory.md#inside-the-build-job)
for other costs in this experiment.

The compiler stages source and assembly together. The arena reached
96,526 bytes on the long success and 131,072 on exhaustion. The deepest
compiler stack sample was 440 bytes. The observed nonzero stack span
at BREAK was 297 bytes. Both observations give lower bounds on use.

The separate 16-name, 2 MiB monitor pool holds CC in three pages.
Including CC, input, output and a 512-byte log, reservations were
36 KiB for ordinary runs, 24 KiB for short and exact-fit runs,
132 KiB for the long runs and 176 KiB for exhaustion. With only CC
present, `create BIG 2M` failed with `Not enough buffer RAM` and
left the frame and buffer ledgers unchanged.

These are elapsed milliseconds for one uninterrupted long run per
configuration under TCG. Upload and export include the serial protocol.
Run spans the command through its reply, including eight-byte guest
transfers. Interrupted runs also include the independent observations.
Timing varies with the host.

| Firmware and display | Upload CC | Upload source | Run CC | Export assembly |
| --- | ---: | ---: | ---: | ---: |
| Q35 serial | 111.08 | 77.53 | 63.86 | 57.16 |
| Q35 VGA | 139.91 | 85.85 | 73.37 | 65.71 |
| UTM serial | 118.15 | 74.98 | 35.20 | 57.70 |
| UTM VGA | 112.99 | 83.81 | 38.23 | 56.39 |

This qualifies a small integer subset in emulation. [Compiler selection](https://github.com/Mega-DOS/Design/issues/25),
a native assembler and linker, a clean self-build and physical hardware
remain separate work.
