# Core ownership and reading map

<a id="md-core-ownership-and-reading-map"></a>

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

Start with the repository [introduction](README.md). This map assigns
code to a layer and points from each owner to its guide. Use the
[glossary map](GLOSSARY-MAP.md) to find the owner of a term. Use the
[domain guide](agents/domain.md) for shared decisions and component
documentation rules.

## Where code belongs

Put behavior in the lowest layer that needs to understand it. The
[six-layer model](https://github.com/Mega-DOS/Design/blob/5451a303d4868f66b2612000a5c56ba2c9e86317/docs/specs/13-kernel-and-ports.md#where-behavior-belongs)
describes responsibilities. Follow these links to the current implementation.

| Owner | Responsibility | Current source and guide |
| --- | --- | --- |
| Hardware | Physical devices, interrupts, and time exposed by a machine. | Stage 0 runs on the emulated [Q35 machine](../tools/qemu/q35.py). |
| Boot adapter | Calls UEFI, collects the evidence needed after firmware exits, and enters Stage 0. | [`hal/firmware/uefi/loader.c`](../hal/firmware/uefi/loader.c) · [UEFI and first boot](../hal/docs/uefi.md) · [first-run observations](../hal/docs/first-boot.md) |
| HAL | Owns translations, protection, interrupts, timers, device bindings, and reset. | [`hal/cpu/x86_64/cpu.c`](../hal/cpu/x86_64/cpu.c) · [HAL guide](../hal/docs/README.md) · [x64 user mappings](../hal/cpu/x86_64/layout.c) · [Arm EL1](../hal/cpu/aarch64/protection.c) · [ArmVirt retirement](../hal/board/virt/retire.c) |
| Microkernel | Owns thread and Process execution, isolation, authority, communication, synchronization, preemption, and placement policy. | [Process](../microkernel/process.c) · [frame ownership](../microkernel/docs/frames.md) · [pool](../microkernel/frame_pool.c) · [placement planner](../microkernel/placement.c) · [boot directory decoder](../microkernel/handoff.c) · [microkernel guide](../microkernel/docs/README.md) |
| Executive | Groups future services for objects, streams and namespaces in one job. Its first reusable library renders text into a surface checked and mapped by HAL. | [Stage 0 renderer](../executive/lib/display/text.c) · [Workstation grid](../executive/lib/display/bitmap.c) · [Bitmap font](../executive/lib/display/workstation.c) · [Executive guide](../executive/docs/README.md) |
| Client arena | Lends aligned byte ranges from an ordinary application's own storage. | [Library](../executive/lib/client/arena.c) · [Counted result](../executive/docs/arena.md) |
| TUI library | Draws into application storage and handles focus and editing within one client. | [Public C header](../executive/include/public/md/executive/tui.h) · [Controls](../tui/lib/tui.c) · [Private UTF-8 field](../tui/lib/field.c) · [Client guide](../tui/docs/README.md) |
| Drivers | Own device protocols and device-specific request handling in isolated programs. | [`drivers/nvme/nvme.c`](../drivers/nvme/nvme.c) · [driver guide](../drivers/docs/README.md) |
| Monitor | Stage 0's privileged developer and recovery interface. It can inspect and operate the current machine before user-space services exist. | [`monitor/monitor.c`](../monitor/monitor.c) · [monitor guide](../monitor/docs/README.md) · [serial protocol](../monitor/docs/serial-protocol.md) |
| Guest fixtures | Exercise the upload and execution path as ordinary user programs. | [COPY example](../test/guest/examples/copy.c) · [GRID probe](../test/guest/probes/grid.c) · [guest program notes](test/guest-programs.md) · [recursive arena guest](test/guest-programs.md#build-the-recursive-arena-guest) |
| Host tools and tests | Build, launch, inspect and verify the guest from the host. | [Q35 runner](../tools/qemu/q35.py) · [combined boot-disk check](../test/host/test_boot_disk.c) · [host tools](tools/README.md) · [regression suites](test/regression.md) · [external compiler](../test/compiler.py) · [translation guide](test/compiler.md) · [guest assembler](test/assembler.md) · [guest linker](test/linker.md) · [self-hosted toolset](test/self-host-cc.md) · [LD parser inputs](../test/read_sections.py) · [parser checks](test/read-sections.md) |

### Module layout

Each of `hal/`, `microkernel/`, `executive/`, `drivers/` and `monitor/`
has a guide at `docs/README.md`, a local `test/`, and two header roots.
Use `include/public/md/<module>/` for declared consumers and
`include/private/` for the implementation that owns a header. Service
libraries keep private headers scoped to their own target.
[Build checks](tools/build.md#check-header-and-link-ownership) enforce
these declarations. Runtime authority comes from the machine's mappings
and Process grants.

The UEFI adapter in `hal/firmware/uefi/` belongs to HAL. The microkernel owns
[the x64 entry stub](../microkernel/cpu/x86_64/kernel_start.S) and the
[startup checklist](../microkernel/docs/README.md). The renderer and font live in `executive/lib/display/`.
Storage code lives in `drivers/nvme/`, with CPU-specific user support
in `drivers/nvme/cpu/`, and the pure parser in `drivers/gpt/`. Stage 0's
serial writer stays in the monitor.

[QEMU sessions](../tools/qemu/q35.py) own machine lifetime and both
control channels. See [console input](../tools/console/keyboard.py) for
host keyboard handling and the [monitor file client](../monitor/tools/artifacts.py)
for serial framing. The [combined runner](../test/regression.py) checks
the [named Q35 suite](../test/q35/suite.py), including the [recursive program](../test/q35/execution/check_arena.py), and the
[ArmVirt checkpoint](../test/virt/checkpoint.py). The
[engine matrix](../test/matrix.py) runs the same observers on two
[explicit emulator profiles](tools/qemu.md#compare-qemu-10-and-11).

Shared host build utilities live in `tools/build/`. HAL keeps both CPU
stack checkers in `hal/tools/` and drivers keeps the NVMe COFF checker in
`drivers/tools/`. Keep focused host tests with their owner and
cross-module host tests in `test/host/`. Keep COPY and COUNT in
`test/guest/examples/`, other uploads in `test/guest/probes/` and the
native entry stub in `test/guest/x86_64/`. The
[ABI probe](../test/guest/x86_64/abi/probe.S) in that directory runs only
as a [disposable supervisor test](test/regression.md#trace-native-entry).

### What runs together?

The HAL, microkernel and developer monitor share privilege. The monitor
must diagnose a failure before the first process starts and regain control
with scheduling suspended. A later [Monitor job](https://github.com/Mega-DOS/Design/blob/f95f8f6f67480f793eb14a4ecf22a69bf688efb8/research/executive-boundaries.md#a-job-for-the-monitor)
would need independent grants and a separate budget. The Executive will
run its services as independently protected processes sharing a single
job guarantee. Stage 0 already links the NVMe driver separately and
carries its text page in the EFI image for execution in ring 3. Process
uses the monitor's [Stage 0 stream adapter](../monitor/include/public/md/monitor/stage0_streams.h)
to read and append bytes by reservation identity. Naming, lifetime and
export stay with the monitor.

## Reading order

Start with the [host setup](tools/qemu.md#check-both-uefi-guests),
[CPU and board selection](tools/build.md#select-the-cpu-and-board) and
[portability rules](adr/0001-guest-portability.md). Follow the
[loader](../hal/docs/uefi.md) through its last firmware call to the
[startup checklist](../microkernel/docs/README.md). See the
[operator guide](../monitor/docs/operator.md) when the star appears. The
[boot directory guide](../microkernel/docs/handoff.md) shows the host checks for the proposed
A4 contract between loader, monitor and kernel. Live startup still uses QMD0.
Read the [ownership decision](adr/0004-cold-frame-release.md), then follow
[physical allocation](../microkernel/docs/frames.md) from the
[boot inventory](../microkernel/memory.c) to the [live pool](../microkernel/frames.c).
Compare the [pressure test](../test/q35/startup/check_frames.py) with
the [uploaded stack](../test/q35/execution/check_stack.py) and its
[x64 guest probes](../test/guest/x86_64/stack.py).
Use the [placement walkthrough](../microkernel/docs/placement.md) to follow
the reference frame budget through a proposed replacement.
Follow the [kernel byte example](tools/build.md#check-the-kernel-byte-example)
from the [writer](../tools/build/kernel_image.py) through the
[private reader](../microkernel/kernel_image.c), [independent inspection](../tools/build/inspect_kernel.py)
and [host checks](../test/host/test_kernel_image.py). The example never boots.
On the Q35 control, follow the [loader call sites](../tools/build/kernel_evidence.py)
to the [linked EFI adapter](../hal/tools/x86_efi.py) and the
[remaining checks before firmware exit](tools/build.md#where-the-firmware-proof-stops).

- [Compare the workstation grids](../executive/docs/README.md#inspect-the-workstation-grid-on-the-host)
  with the [host fixture](../executive/test/test_bitmap.c) and the
  [Stage 0 prompt](../executive/docs/README.md#how-do-you-draw-a-star).
- [Follow the ArmVirt handoff](../hal/docs/arm.md) through the
  [root switch and exception](../hal/cpu/aarch64/protect.S). Compare
  the [live registers](../test/virt/registers.py) with the
  [independent page walk](../test/virt/protection.py).
- [Send a measured grid to an application](../executive/docs/README.md#send-a-measured-grid-to-an-application)
  from the [surface owner](../executive/test/grid_surface.c) through the
  [host check](../test/host/test_grid.py) or the [Q35 check](../test/q35/execution/check_grid.py).
  Then [follow a one-pixel refusal through COM1](../executive/docs/README.md#follow-a-one-pixel-refusal-through-com1).
- [Pack two words](../executive/docs/arena.md) in the
  [ordinary client](../executive/test/arena_client.c). Compare its exact fit
  with the [guarded refusal cases](../executive/test/test_client_arena.c).
- [Follow a split UTF-8 character](../tui/docs/README.md#edit-counted-utf-8-on-the-host)
  through the [field fixture](../tui/test/test_field.c) and compare
  the original bytes with the displayed cells.
- [Link the text UI from a C client](../tui/docs/README.md#link-the-text-ui-from-a-c-client).
  Follow [Field Notes](../tui/test/tui_client.c) through the
  [bitmap presenter](../executive/test/cell_bitmap.c) and try the
  [second client](../executive/test/tui_second.c) with just the public header.
- Compare the [four-section upload](../monitor/docs/program.md#inspect-a-four-section-image)
  with the [working set reservation](../microkernel/docs/frames.md#reserve-a-process-working-set).
  Follow [the larger mapping](../hal/docs/user.md#map-a-larger-image)
  from the [validated sections](../microkernel/include/public/md/microkernel/image.h)
  to the [QMP checks](../test/q35/execution/check_multipage.py).
- [Run the recursive C tool](test/guest-programs.md#retry-a-refused-launch)
  and follow [three BREAKs](test/regression.md#interrupt-a-recursive-c-program)
  through computation, input and output.
- [Translate C on Q35](test/compiler.md) and follow the [guest observations](../test/q35/execution/check_compiler.py)
  and [independent assembly check](../test/q35/execution/compiler_output.py).
- [Pass the text to AS](test/assembler.md) and compare the [two launches](../test/q35/execution/check_assembler.py)
  with the [COFF inspection](../test/q35/execution/assembler_output.py).
- [Link the object with LD](test/linker.md) and follow the [guest handoff](../test/q35/execution/check_linker.py)
  through the [independent program comparison](../test/q35/execution/linker_output.py)
  and its [host fixtures](../test/host/test_linker.py).
- [Build a program with a tool's memory budget](test/tool-images.md).
  Compare the [expected layout](../test/q35/execution/tool_image.py) and
  [host checks](../test/host/test_tool_images.py) with the
  [guest handoff and pressure test](../test/q35/execution/check_tool_images.py).
- [Build COPY from C](test/native-copy.md) and follow the
  [guest stream checks](../test/q35/execution/check_native_copy.py)
  and [host fixtures](../test/host/test_native_copy.py).
- [Compare the two compilers on LD](test/ld-trial.md). Follow the
  [Clang reference and input checks](../test/ld_trial.py),
  [guest handoff](../test/q35/execution/check_ld_trial.py) and
  [observer tests](../test/host/test_ld_trial.py).
- [Read COFF fields with both compilers](test/coff-reader.md). Trace the
  [control object, local calls and relocations](../test/coff_reader.py)
  through the same guest handoff.
- [Compare counted section names](test/sections.md) and follow the
  [Clang layout, loop and frame checks](../test/ld_sections.py).
- [Parse the COFF section table](test/read-sections.md) and compare the
  [two independent fixtures and expected diagnostics](../test/read_sections.py).
- [Lay out the linked image](test/layout.md) with the
  [shared Buildchain fixture, call graph and storage checks](../test/ld_layout.py).
- [Resolve and relocate one staged object](test/link-object.md) through the
  [shared pure-core fixture and complete static call graph](../test/link_object.py).
- [Rebuild and replace LD](test/self-host-ld.md). Follow the immutable input
  checks in [the driver](../test/self_host_ld.py), then the seed removal,
  second-program execution and retry matrix in the
  [Q35 observer](../test/q35/execution/check_self_host_ld.py).
- [Rebuild and replace AS and LD](test/self-host-as.md). Follow the immutable
  input checks in [the driver](../test/self_host_as.py), then the two rebuilt
  tools, seed removal, second-program execution and assembler retry matrix in
  the [Q35 observer](../test/q35/execution/check_self_host_as.py).
- [Rebuild and replace CC, AS and LD](test/self-host-cc.md). Follow the final
  immutable input checks in [the driver](../test/self_host_cc.py), then the
  seed removal, second C program and failure/retry proof in the
  [Q35 observer](../test/q35/execution/check_self_host_cc.py).
- [Repeat the toolchain build on fresh boots](test/toolchain.md). The
  [driver](../test/toolchain.py) uses [shared admission](../test/self_host.py)
  and [reference identities](../test/toolchain.json). Follow the
  [guest inputs](../test/guest/probes/toolchain.py) through the
  [observer](../test/q35/execution/check_toolchain.py) and
  [handoff checks](../test/q35/execution/toolchain.py). The call witnesses and
  LD trials share [fixed frame checks](../test/assembly_frames.py). Compare the
  [host tests](../test/host/test_toolchain.py) with the observed exit words.
- [Collect guest AS objects for LD](../monitor/docs/operator.md#collect-guest-objects-for-ld).
  Follow the [private buffer operation](../monitor/buffers/buffers.c) through
  the [serial check](../test/q35/execution/check_objects.py) and compare
  [independent bytes](../test/q35/execution/object_output.py) after execution.
  For [four objects](test/toolchain.md#collect-four-guest-objects), follow
  the [pinned tools](../test/native_four.py) and [sources](../test/guest/probes/four_objects.py)
  through the [guest session](../test/q35/execution/check_four_objects.py),
  [wire and image checks](../test/q35/execution/four_object_output.py)
  and [host controls](../test/host/test_four_objects.py).
- [Link two C sources on Q35](test/two-source.md). Follow the
  [production compiler inputs](../test/two_source.py) through the
  [guest build](../test/q35/execution/check_two_source.py) and the
  [cross-object call](../test/q35/execution/two_source_output.py).
- `run copy source dest log` starts with [image validation](../monitor/docs/program.md).
  [Process](../microkernel/docs/README.md#follow-a-process-result) owns grants and
  execution. The [HAL](../hal/docs/user.md) installs mappings and enters
  ring 3. The monitor decides which buffers are complete.
- `read 1` launches the [driver](../drivers/docs/README.md#read-a-block).
  After the HAL [retires DMA](../hal/docs/driver-dma.md), the monitor
  [checks the boot disk](../monitor/storage/disk.c) before showing 512 bytes
  beginning with `4546492050415254` (`EFI PART`).
- `go takeover` ends the session with a [VT-d root switch](../hal/docs/dma.md#change-roots-after-a-read).
  Compare the [QMP and device trace checks](../test/q35/storage/check_dma.py)
  with the [simulated register cases](../hal/test/board/q35/test_takeover.c).

Link each new source owner under **Where code belongs**. Keep all guides,
maps and decisions under a `docs/` hierarchy. Add terms to the
[owning glossary](GLOSSARY-MAP.md). See [ArmVirt board ranges](adr/0003-arm-tree.md)
for the handoff from firmware to the Arm port.
