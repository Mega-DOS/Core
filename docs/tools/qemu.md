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
2. Prepare the [pinned OVMF pair and check the hashes](https://github.com/Mega-DOS/MD-Design/blob/5451a303d4868f66b2612000a5c56ba2c9e86317/research/small-uefi.md#repeat-the-experiment).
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
Arm keeps separate serial transcripts for its two checkpoints and
invalid handoff.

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
