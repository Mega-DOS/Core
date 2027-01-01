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
  The serial report must balance 32,768 pages, place the program pages
  and guard correctly and match RAM and UART ranges from the live QEMU
  memory map. The [full Arm suite](#locate-an-incomplete-arm-boot) also
  checks translations and physical bytes. Neither check runs code at EL0.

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

#### Reproduce the shared baseline

[Core #91](https://github.com/Mega-DOS/Core/issues/91) used clean siblings
[Core 4b40364](https://github.com/Mega-DOS/Core/commit/4b403648fdd866018734abacb164a3eb20f85426)
and [Buildchain e0eeae1](https://github.com/Mega-DOS/Buildchain/commit/e0eeae1d70524973ed3a2f7a340e9a3c5f9aaccd)
on arm64 macOS 27.2.1 with the [host tools above](#prepare-the-host).
Run the [matrix commands](#compare-qemu-10-and-11) in order, using
`make matrix MATRIX_ARGS="$matrix --jobs 1"` for the last command.
Then [build the reviewed seeds](../test/toolchain.md#run-the-qualification)
with the separate writer. From Core, run `make -C ../Buildchain test-compiler MD_CORE=../Core-cc65`
and `make -C ../Buildchain test-host MD_CORE=../Core-cc65`, followed by
[all four native commands](../test/toolchain.md#select-the-emulator).
Keep each printed directory. Check clean revisions before and after each
command. Reject pending, failed or mixed reports and preserve the first failure.

On 30 December 2026 all six preflights passed in 1.045 s with zero boots.
The four short boots took 20.000 s and the full matrix took 768.734 s,
including builds and the full run's host checks. The corresponding matrix
runners took 0.928, 13.574 and 703.583 s. The first three rows below
measure individual suites in that one serial matrix. The last two rows
measure separate commands on reference OVMF. Costs vary with host load.

| Check | QEMU 10.0.12 | QEMU 11.2.0 |
| --- | ---: | ---: |
| ArmVirt, two fresh boots and one refusal | 15.206 s | 15.281 s |
| Q35, reference OVMF | 177.943 s | 188.447 s |
| Q35, UTM OVMF | 158.080 s | 148.619 s |
| Three-boot CC, AS and LD replacement | 65.359 s | 66.364 s |
| Production compiler | 34.001 s | 36.897 s |

Compare these SHA-256 values with the console and nested reports. The
UTM console prints the framework hash. Its report names the local CLI
adapter in `qemu_sha256`. The native runs used the same Q35 monitor and
primary disk. Short and full checks agreed on each normal EFI and disk.
Check the [flash hashes](../../test/matrix.py) separately for each profile,
including [both OVMF pairs](../../tools/qemu/ovmf.json). Use UTM 5.0.9's
ROM directory for both engines. The [device ROM hashes](../../tools/qemu/container/compare.py)
apply to the same two Q35 files on macOS.

| Input | SHA-256 |
| --- | --- |
| UTM QEMU 10 x86-64 framework | `de6ce472a940ea17e5907247957d30ee25f007ff6b91496d82ec0ee93d3af916` |
| UTM QEMU 10 AArch64 framework | `f224276c2c1900979c82c588295edb131421d86add5513374026362fcc8a1337` |
| QEMU 11 x86-64 executable | `5cc03b87685241362ff61ee2e6864c1a1ce46a8a1c6946186d584f4a3368963a` |
| QEMU 11 AArch64 executable | `d4879d32c434568a096720be2120ac221df818e6e714eeae7fe816f1a3aabe6d` |
| Q35 EFI | `5bade0210810f5afc20067a0a98447d04a13d9039eb3b58f790c72bade0f9b40` |
| Q35 disk | `fdff32a76a0e3b61ec791cd71e68242bbf2f5e3803b439f94c1a75c32329c0a3` |
| Alternate Q35 disk | `dda3658651fac86f0093cb84a13a7693b75c3942fcdf8af77f441a76fc72cc94` |
| Arm EFI | `9e198b4e6072727b091f4743ccd644bfa6bd685288e23aa2a62c1eca7c75e0d2` |
| Arm disk | `c1f0733d404f1b884dffe19e8c16bee0d624201a4ed31ccd477a5371b037e4ae` |
| Invalid handoff EFI | `207b4e427b7c55cd8fddd0b11e4b219d39c0806cef26e5a021f9f147484cb9cc` |
| Invalid handoff disk | `c2dab1bfc42a84bd895289779ca4e61ce331d56525bab65a43e34debdea913f5` |

**Q35.** All four suites passed the 53 common scenarios and one
profile-specific refusal each. The guest refused `dma-drain=off` on
QEMU 10. QEMU 11 lacks that option. Its guest refused the separate
`caching-mode=on` case. Both printed
`STOP  VT-d capabilities`. Check the launch argument to tell them apart.
All seven events appeared in each isolation trace. Before native VT-d
enablement, NVMe recorded 550 completions on reference OVMF and 549
on UTM. After enablement all four traces showed the three expected
completions for the allowed, denied and revoked writes. The legacy fault
records differed in unused PASID bits. Requester 8, write fault reason 5
and both intact 4 KiB pages agreed. QMP labeled the full I/O root `i/o`
on 10 and `container` on 11 with the same COM1 leaf. QEMU 11 warned
about `-mon` and completed the exchanges.

| OVMF | ECAM base | VGA | Serial frames before + released | VGA frames before + released | Free after pressure |
| --- | --- | --- | ---: | ---: | ---: |
| Reference | `0xE0000000` | 1280 × 800 | 19,671 + 10,689 | 19,647 + 10,713 | 30,360 |
| UTM | `0xB0000000` | 800 × 600 | 22,737 + 7,816 | 22,674 + 7,879 | 30,553 |

The maps partitioned the same 32,768 pages differently. Reference VGA
reported 89 descriptors on 10 and 93 on 11. Five conventional pages
changed to eligible boot pages and five changed the other way. The
recovered frame sets matched between engines for each mode and pair.
The seven programs, 16 producer results and five exports matched across
all four suites, including the incomplete export and successful retry.
Each suite recorded four empty 2 MiB buffer listings in `named-buffers`.
All moved layouts completed `go`. The intermittent
[pending interrupt](https://github.com/Mega-DOS/Core/issues/64) remains unexplained.

**ArmVirt.** All six traces reached native EL1. Both normal boots per
engine agreed with their live RAM and PL011 maps. QEMU 10 reported
24,994 conventional, 22 image and 7,752 retained pages. QEMU 11 counted
one more retained page and one fewer conventional page. Both invalid
handoffs produced only the refusal after firmware output. EL0 remains open.

See the [native product comparison](../test/toolchain.md#compare-the-shared-baseline)
for recovery and byte checks. The [published Linux control](https://github.com/Mega-DOS/Core/issues/80#issuecomment-8234247664)
passed 216 Q35 cases in 558.958 s on the older archived inputs below.
Its scope was Q35 alone. Earlier Linux attempts with lost QMP connections
or a keyboard mismatch remain unresolved. All evidence here comes from
emulation.

#### Reproduce Q35 in a clean Linux container

Use this check for [Core #80](https://github.com/Mega-DOS/Core/issues/80).
The [macOS control](https://github.com/Mega-DOS/Core/issues/80#issuecomment-8211284323)
also covered Arm and separate native tool builds. Those comparisons belong
to the [combined candidate](https://github.com/Mega-DOS/Core/issues/91).
Here the four suites exercise Q35 and its ordinary in-memory tool chain.

Use an unprivileged account, Bash, Git, tar and a local Docker Engine
with BuildKit on Linux/arm64. The host may be macOS with a Linux VM.
Keep Core and Buildchain as sibling repositories containing the pinned
commits. The [launcher](../../tools/qemu/container/qualify.sh) exports
these trees with `git archive`, then copies just the container harness
and its focused test onto the Core snapshot. Local guest edits and old
builds cannot enter the comparison.

| Input | Pin |
| --- | --- |
| Core guest and observers | [c7e43a5206a922698071ecff780c6c895339b617](https://github.com/Mega-DOS/Core/commit/c7e43a5206a922698071ecff780c6c895339b617) |
| Buildchain, read-only control | [95e429e353abdad360370b87d0ed107ab75e31d2](https://github.com/Mega-DOS/Buildchain/commit/95e429e353abdad360370b87d0ed107ab75e31d2) |
| Linux host | [Dockerfile](../../tools/qemu/container/Dockerfile) with the Debian image digest, signed 20261227T000000Z snapshot and upstream QEMU 10.0.12 and 11.2.0 release archive hashes |
| Reference OVMF | [Unpacked QEMU 11.2.0 x86 code and 10.0.0 i386 variables](https://github.com/Mega-DOS/Design/blob/c6e4deac1e9274e121f1d187e6e8c846ca68394d/research/small-uefi.md#repeat-the-experiment) |
| UTM OVMF and device ROMs | UTM 5.0.9 `Contents/Resources/qemu`, including `vgabios-stdvga.bin` and `kvmvapic.bin` |

Put each private firmware pair in its own directory. Both expect
`edk2-x86_64-code.fd` and `edk2-i386-vars.fd`. Keep the two ROMs beside
the UTM pair. From Core, run the following commands, replacing the
UTM path with the private directory on another host.

```sh
python3 -B -m unittest -v test.host.test_q35_container test.host.test_engine test.host.test_matrix
bash tools/qemu/container/qualify.sh .build/firmware /Applications/UTM.app/Contents/Resources/qemu
```

Only the Dockerfile goes to the builder. It fetches the pinned public
sources and packages, builds the emulators offline and copies only their
executables into the development image. Debian Clang uses built-in
headers for the freestanding x64 target. QEMU 11 requires explicit HMP
support for QMP's `human-monitor-command`. The observer uses that command
to check the complete I/O root and exact COM1 leaf before register access.

The container has no network, capabilities or writable source mounts.
It runs the focused host tests and builds the guest once. It checks
the [device ROMs](../../tools/qemu/container/compare.py) and
[firmware hashes](../../tools/qemu/ovmf.json) before boot.
The [matrix runner](../../test/matrix.py) launches four independent suites
one at a time, UTM first, with private disks and variable stores.
Each engine must pass its exact version and trace checks. The guest must
refuse `dma-drain=off` on QEMU 10. On QEMU 11 the runner records that case
as unavailable and checks the guest refusal of `caching-mode=on`. Keep
each command, trace and serial refusal together. Both end with
`STOP  VT-d capabilities`.

Read `host.log` and `image.id` in the printed `.build/q35-linux-…/`
directory. Check `output/packages.txt` and `output/comparison-…/report.json`
before opening each engine and firmware directory. A pending or failed
report cannot qualify a run. Keep the entire private directory on failure.
The first failing scenario has its own launch command, COM1 bytes and QMP
exchange under `scenarios/` if it reached guest launch. Every invocation
uses a new directory. Preserve prior evidence when repeating a check.

For each passing scenario the comparison requires the start, launch and
result records, a COM1 recording and a QMP transcript. Only the two
no-COM1 boots have empty serial files. The transcript must show a greeting,
capability negotiation, the initial `info mtree` I/O map and a reply to
every request. Reject conflicting replies and errors. Events do not
count as replies. The live checks still verify the device observations.

Compare the EFI, both GPT disks and seven uploaded program hashes across
all four reports. Inspect the [recovered frames](../test/regression.md#check-reclaimed-ram),
empty buffer listings, byte-identical producer results in
`program-streams/completion.log` and all five exports in
`com1-artifacts/exports/`. The interrupted export stays marked
`.incomplete`. Firmware can change the page split and display mode.
Different host compilers can also produce different guest images.
Compare guest bytes within one run. The producer log must also match
the reviewed bytes of all 16 plans independently of the other suites.
When changing the pinned Core revision, review the producer fixture in
`test/host/test_q35_container.py` before updating its digest.

**Earlier Linux control, before the evidence checks were strengthened.**
On OrbStack with Docker 29.10.2, the uncached image took 112 seconds
to build. The offline run took 554 seconds including 55 focused host
tests, one Clang and LLD 21.1.8 guest build and the four suites below.
Those suites took 538.498 s together. The later
[published #80 comparison](https://github.com/Mega-DOS/Core/issues/80#issuecomment-8234247664)
used for [#91](https://github.com/Mega-DOS/Core/issues/91) took 558.958 s.

Budget about 1.18 GiB for the image plus builder cache and 210 MiB per private
run. Download times and competing host work can change these costs.

| OVMF | QEMU 10.0.12 | QEMU 11.2.0 | Free frames after recovery in both modes |
| --- | ---: | ---: | ---: |
| UTM | 117.030 s | 121.433 s | 30,553 |
| Reference | 149.576 s | 150.392 s | 30,360 |

All 54 scenarios passed per suite. Each suite returned to the empty
2 MiB buffer inventory four times. The 16 producer cases and five
exports matched across suites. Both engines balanced 32,768 pages
with either firmware. The recovered counts include released pages.

The live QMP maps label the full 0–0xFFFF I/O root `i/o` on QEMU 10
and `container` on QEMU 11. Both require the priority-zero `serial` I/O
leaf at 0x3F8–0x3FF. QEMU 11 warns about the shared `-mon` syntax.
VT-d permission diagnostics accompany the deliberate NVMe isolation
probe on both engines. Check the recorded trace and guest outcome.

Keep these runs serial. In development, concurrent UTM-firmware runs
lost the QMP connection during interrupted export on QEMU 10 and left
four punctuation characters in the keyboard preview on QEMU 11 after
the host sent Backspace. Those attempts failed. The causes remain open.
There is no automatic retry or deadline increase here.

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
| `virt/report.json` | Two fresh boots passed [protected EL1 return, program preparation and teardown](../../hal/docs/arm.md) with independent state and permission checks. The invalid handoff produced only the refusal marker. User execution, interrupt delivery, independent NVMe reads, SMMU isolation and an interactive monitor remain open. |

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
| `probe-el1t` | The CPU is still at EL1, now using the guarded ordinary stack as SP_EL0. |
| `vector-el1h` | The SVC reached the current-level SP0 vector with a different stack. |
| `returned-el1t` | The first instruction after SVC has the original stack and the checked result in X0. |
| `frame-before` and `frame-open` | The CPU reached the translation probe before opening the window and again after the switch. |
| `frame-dirty`, `frame-preserved` and `frame-cleared` | The CPU reached the comparison loop exit before refusal, after refusal and on retry. |
| `frame-closed` | The CPU reached the translation probe after closing the single-page window. Program preparation follows. |
| `fill-window` through `rollback-zero-stack` | First mapping, initial clear, preservation after a refused record copy and scrub before rollback. |
| `rollback-window` through `rollback-stack` | First withdrawal of the three program pages. |
| `retry-window` through `retry-zero-stack` | Fresh reservation and clear of the same pages. |
| `sealed-window` through `contents-stack` | Read-only code and launch record, writable stack and comparisons of all three pages. |
| `scrub-window` through `final-zero-stack` | Writable pages for the final scrub and zero checks. |
| `release-window` through `release-stack` | Final withdrawal. The last translation probe targets the stack address. |

Each program phase visits `window`, `descriptors`, `table`, `code`, `record`,
`guard` and `stack` in order. The comparison stages use the suffixes
`code`, `record` and `stack`. The first phase compares each page three
times, under `clear-`, `preserved-` and `rollback-zero-`.

`last_confirmed` names the latest probe reached in order. Even
`release-stack` can appear in a failed attempt. Look for
`outcome` set to `passed` and the [`protection` record](../../test/virt/protection.py)
in that boot's `progress.json`. For the native frame the check verifies
the temporary EL1 mapping, EL0 denial, two full-page matches against
`0xA5` and one against zero. That frame stays charged as the program's
last-level table. Its charge must lie inside the active stack at every
sample during ownership and at the final stop.

TCG logs four PCs decoded from the linked PE on the refusal boot
and nine on each good boot. The positive trace uses `cpu,nochain` so
direct block chaining cannot skip later translation and comparison probes.
The [full protection check](../../hal/docs/arm.md) compares the trace
with `machine.json` and `physical.bin` from the same stop. It walks the
ordinary, temporary and program roots. Only the temporary root maps
the table for writing. The program root must leave the table's own
address and the stack guard unmapped. A held queue can have the same
physical address as the guard's virtual address. It cannot occupy the
table, code, record or stack frame.

Check `protection.program` for the three backing addresses and zero
remaining program charges. Both withdrawals require translation faults
under the ordinary root. The final physical captures `frame.bin` (the
empty table), `code.bin`, `record.bin` and `stack.bin` must each contain
exactly 4,096 zeros. There is no guard page to capture.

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
