# Running guests in QEMU

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

## Check both UEFI guests

Run `make regression` from the checkout root. The runner builds the
x86-64 monitor once. It boots a fresh copy of the same disk with each
pair, both serial-only and with standard VGA. It repeats the full Q35
suite for each pair, then runs the [Arm checkpoint](build.md#boot-the-arm-checkpoint).
Use `make regression REGRESSION_ARGS=--arm-first` for the opposite CPU
order. The two CPUs have [separate build outputs](build.md#select-the-cpu-and-board).
Save the first reports before repeating the run.

### Prepare the host

Use the [monitor prerequisites](../README.md#run-the-monitor) with
Clang supporting the [freestanding x64 build](build.md#native-x64-objects)
and Clang and LLD supporting both COFF targets. Both emulators
need TCG, NVMe and their machine's IOMMU. The measured run used Python
3.9.6, Apple Clang 21.0.0, Zig 0.14.1's LLD and both QEMU 10.0.12
engines from UTM 5.0.9.

1. Put `qemu-system-x86_64` and `qemu-system-aarch64` on PATH or install
   UTM 5 in Applications on macOS. The [selector](../../tools/qemu/engine.py) tries
   each executable separately. If absent, it builds the [UTM CLI
   adapter](../../tools/qemu/utm.c) for that CPU and uses the bundle's ROM directory.
   Standalone engines use their own defaults. `QEMU` selects x86-64
   and `QEMU_AARCH64` selects Arm. Explicit flags override those variables.
   A missing requested executable or resource directory fails that guest.
2. Prepare the [pinned OVMF pair and check the hashes](https://github.com/Mega-DOS/Design/blob/5451a303d4868f66b2612000a5c56ba2c9e86317/research/small-uefi.md#repeat-the-experiment).
   Place `edk2-x86_64-code.fd` and `edk2-i386-vars.fd` in `.build/firmware/`
   or supply their paths. For an independent serial boot with UTM's
   pair, set `fw=/Applications/UTM.app/Contents/Resources/qemu` and run
   `make run Q35_ARGS="--code $fw/edk2-x86_64-code.fd --vars $fw/edk2-i386-vars.fd"`.
   [Q35 discovery](../../hal/docs/README.md#where-the-pcie-window-came-from)
   checks the PCIe window at startup for either pair.
3. Supply UTM 5.0.9's x86 code and variables as well. The defaults
   use the same two filenames under `/Applications/UTM.app/Contents/Resources/qemu`.
   On any host, supply both paths together with `--utm-code` and `--utm-vars`
   to use local copies. The [fixture manifest](../../tools/qemu/ovmf.json) identifies
   both code/template combinations by SHA-256. A partial, duplicate,
   changed or mixed pair fails before the PC boots. The reference variables
   are raw and UTM's use qcow2. Both code images are raw. These identities
   belong to the regression. The guest discovers its resources at boot.
4. Supply the [ArmVirt pair](build.md#boot-the-arm-checkpoint) or leave both
   local Arm files absent to use UTM's installed templates. Each guest
   gets a private variables copy and fresh GPT disk with a temporary
   overlay. The runner refuses variable containers that depend on an
   external file. No firmware download, display, network or physical
   disk is involved.

For example, with paths set in your shell, the same command accepts
all inputs separately. Omit either resources flag if unneeded.

```sh
python3 -Bum test.regression \
  --q35-qemu "$pc_qemu" --q35-resources "$pc_roms" \
  --q35-code "$ovmf" --q35-vars "$pc_vars" \
  --utm-code "$utm_x86_code" --utm-vars "$utm_i386_vars" \
  --virt-qemu "$arm_qemu" --virt-resources "$arm_roms" \
  --virt-code "$armvirt" --virt-vars "$arm_vars"
```

### Compare QEMU 10 and 11

Use the [matrix runner](../../test/matrix.py) to change the emulator while
keeping the guest configuration fixed. The full comparison produces
six reports because Q35 runs once per OVMF pair. Each pair uses the same
two flash templates on both engines. ArmVirt uses the pinned UTM 5.0.9
Arm code and variables. All six tests use TCG, one CPU and 128 MiB.

| Guest | Machine and CPU | QEMU 10.0.12 | QEMU 11.2.0 |
| --- | --- | --- | --- |
| AMD64 | `pc-q35-10.0`, Nehalem | Reference and UTM | Reference and UTM |
| AArch64 | `virt-10.0`, Cortex-A53 | ArmVirt | ArmVirt |

On macOS, keep UTM as the default and select an unlinked Homebrew QEMU
11.2.0 by absolute path. Prepare the reference OVMF files as above.
The following commands use the same UTM device ROMs on both engines.

```sh
q11="$(brew --cellar qemu)/11.2.0/bin"
roms=/Applications/UTM.app/Contents/Resources/qemu
matrix="--q35-qemu11 $q11/qemu-system-x86_64 --virt-qemu11 $q11/qemu-system-aarch64 --resources $roms"
make test-matrix                           # focused host tests during edits
make matrix-check MATRIX_ARGS="$matrix"    # input checks only, zero boots
make matrix-short MATRIX_ARGS="$matrix"    # four boots before a code push
make matrix MATRIX_ARGS="$matrix"          # six suites for the full comparison
```

For standalone engines, supply `--q35-qemu10` and `--virt-qemu10` as
well. Omission uses the [normal selection order](../../tools/qemu/engine.py).
A mismatched engine fails its check. The firmware flags from the preceding
example also work with the matrix. Use a common `--resources` directory.
The runner validates the exact engine versions and records their executable
hashes. All three matrix commands require every [Q35 trace event](../../test/q35/storage/check_dma.py)
by its complete name. Choose the check that fits the change. The boot
commands perform their own input checks.

#### Before a code push

`make matrix-short` builds the two normal EFI images once and starts
[one guest](../../test/short_boot.py) for each machine on each engine.
It selects reference OVMF for Q35 and the pinned ArmVirt pair for Arm.
The full comparison uses the same launchers and primary GPT disks.
Each boot gets its own disk overlay, flash copies, control socket and
serial capture. Both engines must use identical EFI and disk bytes per
machine and the same Q35 test program.

- **Q35** must reach the native banner on COM1. The host uploads the
  [exit program](../../tools/build/program.py), checks `User CS 33  exit 42`
  and the prompt, then requires exact `help` and `buffers` replies.
  The fresh program name in the listing rules out an earlier transcript.
- **ArmVirt** stops at the [native PL011 checkpoint](../../hal/docs/uefi.md#armvirt-serial-checkpoint).
  The full report must balance 32,768 pages and match RAM and UART ranges
  from that guest's live QEMU memory map. This port has no command loop,
  EL0 program launch or controlled user return yet.

Follow the printed `.build/matrix/short-…/` path. Its `report.json` lists
all four outcomes and seconds per attempt, plus total elapsed time after
the builds. A failed probe or guest leaves the other attempts scheduled
and fails the command. Inspect `<profile>/<board>/report.json` and
`console.log` for the first failure. Compare a checked `reply.json` with
the same boot's `com1.bin` or `serial.log`. Preserve the first run before
retrying. A new attempt uses a fresh directory.

#### Full comparison

Run all six suites for milestones and changes to shared kernel, memory,
boot or hardware contracts. Include isolation and storage changes.

`make matrix` runs host tests and builds the guest images before launching
the suites. By default they run serially. Append `--jobs 2` or `--jobs 4`
to `MATRIX_ARGS` to overlap independent guests. Read the fresh report in
`.build/matrix/` and the nested reports for both profiles. Each suite keeps
its own console log, launch inputs and observations. A failure leaves the
other suites scheduled. Compare only reports from one run. The final check
requires identical EFI, primary and alternate disk and native program
hashes across the Q35 suites. It also compares both Arm images and disks.
The checked guest memory ledgers may differ by firmware allocation.

**Coverage differs in one place.** QEMU 10 can disable DMA draining.
[Upstream removed the switch](https://patchew.org/QEMU/20260309155219.62400-1-philmd%40linaro.org/20260309155219.62400-8-philmd%40linaro.org/).
QEMU 11 reports `iommu-no-dma-drain` as unavailable and independently
requires `iommu-caching-mode`. Both profiles require the other 53 Q35
scenarios. A green matrix leaves the live no-drain refusal proved on
QEMU 10 alone. The [host layout test](../../hal/test/board/q35/test_vtd.c)
also withholds each drain bit independently.

Use `make regression` for the QEMU 10 control. Machine changes and
milestone qualification also need [the separate native tool proofs](../test/toolchain.md#select-the-emulator).
Two emulator versions still exercise the same virtual board.

### Read the results

The [combined runner](../../test/regression.py) verifies both OVMF pairs
before running `make test-host`.
That includes the [two-CPU object checks](build.md#check-guest-portability),
synthetic Process and monitor targets, memory fixtures, ownership checks
and stack tests. Each real build also checks its own assembly, stack and
linked image. Follow the printed
`Evidence` path to `.build/regression/<run>/`. Each invocation allocates a
fresh directory. The host checks write `host/console.log` and `host/report.json`.

| Report | What a pass establishes |
| --- | --- |
| `q35/report.json` | Reference OVMF, raw variables. COM1 and PS/2 worked on Q35 with the 1280 × 800 display. The serial-only boot also answered commands. |
| `q35-utm/report.json` | UTM OVMF, qcow2 variables. The same checks passed with 800 × 600 and serial-only. EFI and disk SHA-256 values match the reference run. |
| `virt/report.json` | Two fresh boots reported [native entry and a balanced memory ledger](../../hal/docs/uefi.md#armvirt-serial-checkpoint) on PL011. The invalid handoff produced only the refusal marker. Arm stops there. User execution, interrupts, independent NVMe reads, SMMU isolation and an interactive monitor remain open. |

Both PC reports require the full `make test` guest suite, including
protected execution, BREAK and `cont`, DMA denial and revocation, driver
recovery, [sector comparisons](../test/regression.md#how-to-check-native-reads) and replaced
disk refusal. Inspect `boots.serial` and `boots.vga` for actual command
replies, the ledger, ECAM and NVMe ranges. The VGA entry includes GOP
geometry, the framebuffer range and a keyboard reply. The runner checks
the original firmware files again after each suite, including on failure.

Each guest report records the run, Git revision (null for an archive),
target, CPU, memory, compiler, commands, emulator, firmware and image
hashes, checked serial output and outcome when available. Replay from
the root with the recorded `arch` and `board` as `ARCH` and `PLATFORM`.
Use a new directory for `--evidence-dir` and a fresh file for `--record`.
The original scratch overlays and temporary variable copies expire with
the guest. Build products stay in `.build/<cpu>-<board>/`.

Open `console.log` beside each report to locate the last launch. Inside
each Q35 directory, open `scenarios/vga-startup/monitor.png` and compare
it with the other pair. Each scenario keeps its own `launch.json`,
`com1.bin` and `qmp.jsonl`. Inspect `scenarios/dma-isolation/dma.trace`
for the remapper and `scenarios/com1-artifacts/exports/` for transfers.
Search the console log for `Upload SHA-256` and `Replacement SHA-256`
to identify the input even when a transfer or disk swap fails.
A start record without a result marks an interrupted observation.
Arm keeps separate [boot evidence](#locate-an-incomplete-arm-boot) for
its two checkpoints and invalid handoff.

Run `make regression REGRESSION_ARGS="--arm-first --utm-first"` to
reverse both CPU and firmware order. Compare each tree using its printed
path. Retain the original tree to investigate differences.

The first failing step stops the run. A pending report means the target
has no result from this attempt. A successful host check or a marker
printed to host stdout cannot pass a guest. The default deadline is
600 seconds per command (`--timeout`) and 30 seconds per Arm boot
(`--virt-timeout`). On timeout the host stops the runner and its guest.
The [failure tests](../../test/host/test_regression.py) use disposable files and
short deadlines. Use `make test` for Q35 alone or `make arm` for Arm.
Neither guest provides physical-machine evidence.

### Locate an incomplete Arm boot

For the full Arm suite, start with the printed evidence directory.
Open `checkpoint-1/`, `checkpoint-2/` or `invalid-handoff/` for the first
incomplete attempt. `make arm` also keeps these directories under
`.build/regression/virt-…/` by default. The short pre-push check retains
its own single PL011 and QMP observation per engine.

Read `progress.json` beside the original `serial.log` and `entry.trace`.
The [observer](../../test/virt/entry.py) records the last confirmed stage,
missing observations, any firmware exit errors, elapsed seconds and the
input and capture hashes. The host polls at 50 ms intervals. Several
stages can first appear in one sample. The times include host scheduling
and file buffering. A pending report means observation was interrupted.
On a timeout the observer also saves the last sampled bytes in
`timeout-serial.log` and `timeout-entry.trace`. Preserve these even if
the final logs contain more data after QEMU stops.

| Last confirmed stage | Evidence and limits |
| --- | --- |
| `disk-loading` or `disk-starting` | ArmVirt reported loading the NVMe boot option or starting that same option. Either message can precede EFI execution. |
| `efi-entry` | The CPU reached the entry address from this disk's linked EFI application. |
| `firmware-exit` | X0 was zero at the return from [ExitBootServices](../../hal/firmware/uefi/aarch64/efi.S). A nonzero result in `exit_errors` records an actual failed call. A stale map key allows a [bounded retry](../../hal/include/private/uefi/exit.h). |
| `switch-entry` | The CPU reached the [stack switch](../../hal/cpu/aarch64/takeover.S). SP has yet to change at this PC. |
| `native-el1` | At the first native C frame the CPU reported EL1h, the new aligned SP, the expected link register and the same X0 and X1 handoff. |

TCG logs CPU state only at four addresses decoded from the actual PE.
Both engines have logged consecutive identical EFI entry snapshots.
The observer lists adjacent byte-identical repeats of a confirmed stage
in `repeated_frames` and preserves every byte in the trace. Repeats
cannot confirm another stage. Each failed exit call counts separately.
A missing frame can reflect the observation itself, including a changed
image layout or log format. It cannot establish that execution failed
there. A complete trace still needs the [checked PL011 output](../../test/virt/checkpoint.py).
Each good boot must match its own live QMP map and balance 32,768 pages.
The invalid disk must reach native entry and emit only the handoff
refusal after firmware output. Neither case exercises EL0.

Run `python3 -B -m unittest -v test.host.test_virt` for injected stalls,
truncated frames and stale evidence. These fixtures use disposable
files and short test deadlines. The real Arm boot deadline remains
30 seconds. For fresh controls, run the [Arm suite](build.md#boot-the-arm-checkpoint)
on each pinned engine separately, then run the [full matrix](#full-comparison)
with `--jobs 4` to overlap ordinary guest work. Record competing activity
and the first result for each run. Passing QEMU 11.2.0 controls leave
the historical 11.1.4 second-boot timeout unexplained.
