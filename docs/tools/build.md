# Build guest images on the host

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

## Check the ownership map

Run `PYTHONPATH=. python3 -B test/host/test_docs.py` from the checkout. This part of
`make test-host` works offline, before the first build and without a guest.

A source component is a top-level folder containing C, headers, assembly,
Objective-C or Python (`.c`, `.h`, `.s`, `.S`, `.m` or `.py`) at any depth.
The walk skips hidden directories, including `.build` with its images and
local toolchain. Documentation alone does not create a component.

Add a local file link under [Where code belongs](../CONTEXT-MAP.md#where-code-belongs)
for each such component. A component can serve several responsibilities.
A link in the reading order or troubleshooting table alone leaves the owner
unclear. The ordinary link check also verifies the destination and any
heading fragment.

## Select the CPU and board

`make build` selects `ARCH=x86_64 PLATFORM=q35`. To name them explicitly
and exercise protected execution, use `make ARCH=x86_64 PLATFORM=q35 native`.
Use `make dma` for the live VT-d checks. The same selectors reach
`make programs`, the EFI builder and the runner. The latter two can also
read the exported environment directly.

[Port selection](../../tools/build/ports.py) checks the pair before the first output
or firmware access. `make ARCH=aarch64 PLATFORM=virt run` builds the
[Arm checkpoint](#boot-the-arm-checkpoint) and boots it twice. Both
crossed pairs and unknown names fail. Only Q35 supports programs and
the interactive monitor. Follow the Q35 build below.

1. Select common sources, UEFI adaptation, CPU files and board files.
   Each translation unit gets the [header roots it can use](#check-header-and-link-ownership).
   The [native x64 build](#native-x64-objects) uses System V AMD64
   and LP64. Device discovery still runs inside the selected board.
2. [Preprocess](../../tools/build/build.py) each selected assembly file into the private
   build directory. Check the actual instructions, including board
   constants, then assemble those same files. The loader abandons its
   firmware stack at [enter](../../hal/cpu/x86_64/takeover.S). The call graph
   charges the first kernel CALL to the new bootstrap stack. Check each
   object and linked image against the selected machine and ABI.
3. Build objects and the embedded driver header in a new temporary
   directory per invocation. Publish successful images under
   `.build/x86_64-q35/`. Relative links keep `.build/monitor.efi` and
   the existing program paths usable on Q35. The [runner](../../tools/qemu/q35.py)
   checks the selected EFI file before building a fresh disk in memory.
   Each guest has its own private disk snapshot and variable store.

Run `PYTHONPATH=. python3 -B test/host/test_ports.py` for the [selection checks](../../test/host/test_ports.py).
They include an old image beside an unsupported request, an omitted EFI
adapter, a wrong stack register and an image of the wrong CPU type.

## Native x64 objects

[ADR 0014](https://github.com/Mega-DOS/Design/blob/5a7abb44a58a19a755c9bf0dc9bc912613f1e160/docs/adr/0014-native-abi.md)
chooses System V AMD64 with LP64 and no red zone. The [model checks](../../tools/build/x86_model.h)
require eight-byte pointers and `long`, four-byte `int`, signed plain
`char` and the specified integer typedefs. All Stage 0 C runs with
general registers only. Floating-point calls and a complete ABI 1
toolchain remain outside this experiment.

1. [Clang](../../tools/build/ports.py) generates position-independent code
   for `x86_64-unknown-none-elf`. The first pass disables LLVM optimization
   passes while retaining the same preprocessor settings. Inspect the IR
   for calls, foreign conventions and the no-red-zone attribute.
2. [The native builder](../../tools/build/x86_native.py) consumes Clang assembly.
   It removes ELF metadata, maps constants to read-only COFF data, preserves
   local zero storage and alignment, and binds direct calls within the
   image. It requires static references. GOT, TLS and unknown sections
   fail. The Windows target is used only to assemble the checked instructions.
   No C passes through Windows type selection.
3. Check AMD64 COFF relocations before linking. Code uses REL32 and
   initialized data can carry ADDR64 pointers. A link-only `.mdabi`
   section declares `MD0-SYSV-LP64-NR` on each input. The linker drops it.
   The builder checks the same identifier in the reserved DOS words at
   0x24 of linked x64 images, including the intermediate program link.
4. Repack ordinary uploads with the [program writer](../../tools/build/program.py).
   The [32-byte record](../../monitor/docs/program.md#recognize-an-x86-64-upload)
   identifies their program role. The separate kernel example below uses
   its own role. Both formats belong to disposable ABI 0 builds.

The tested tools are Apple Clang 21.0.0 and Zig 0.14.1's LLD 19.1.7.
The translator depends on this assembly syntax and the LLVM option
`-no-x86-call-frame-opt`. That option keeps outgoing arguments in the
fixed frame recorded by `-fstack-usage`. Use `-Os` throughout to avoid
temporary push/pop pairs for small constants. Unknown helpers stop any
link. Recursion, unverified stack frames and indirect C calls stop a
[restricted build](#stage-0-critical-programs). Run
`make portable`, `make test` and `make regression` before changing tools.
Inspect the [native entry traces](../test/regression.md#trace-native-entry)
as well as the build reports.

## Check the kernel byte example

[Design #49](https://github.com/Mega-DOS/Design/blob/5c707db8f5242d1e4b5ae5d75a663e163f38ac2b/docs/specs/04-execution-abi.md#kernel-byte-example)
defines a **non-booting** AMD64 test file. Its CALL at `0x401000`
targets `0x401007`. Both the target and return site trap. Never start
this file. The ordinary builds still boot the combined EFI applications.

Run from Core with the [host tools](qemu.md#prepare-the-host) on PATH.
Only the last command should fail.

```sh
make test-kernel-image
make kernel-fixture
make build
make kernel-image
```

The [writer](../../tools/build/kernel_image.py) reports the bytes it emits.
The [private reader](../../microkernel/kernel_image.c) checks a stable
pointer and length and returns a [layout](../../microkernel/include/private/kernel_image.h)
only on success. It uses no firmware, filesystem or monitor state.
`make portable` compiles it for both CPUs outside the live links.
The [offline inspector](../../tools/build/inspect_kernel.py) decodes
the same file independently. The [host bridge](../../microkernel/test/test_kernel_image.c)
returns the C layout and actual page bytes. The [fixture check](../../tools/build/kernel_fixture.py)
hashes the supplied bytes and returned pages, compares all three descriptions
and compares every mapped byte. It checks the selected identities separately.

| Selected input or result | Expected value |
| --- | --- |
| File, 2,560 bytes including padding | SHA-256 `eb9761271869cb425ca852cf637f2cd3b72f81b5f57a023f02b03ecb3b0800ac` |
| Pages from `0x401000` up to `0x604000` exclusive | SHA-256 `6403ee141fd1e0af0a8ad11f15a12e84c89be1093bb4214e9cad27edec86805f` |
| ABI at `0xA0` | Schema 1, 32 bytes, generation 0, AMD64, LP64, System V without red zone, binary role `0x08` only, flags and feature masks zero |
| PE32+ at `0xC0` | Provisional subsystem `0x444D`, fixed base `0x400000`, 512-byte file alignment, 4 KiB pages, 16 KiB bootstrap allocation in both stack fields |

The kernel's binary role would correspond to directory role 1 in A4.
The role `0x04` inside constants is inert. No directory or driver is
produced. Only `.build/kernel-example.zip` is replaced, with a single
rename after rereading its `example.pe` and `layout.json` members.
The [tests](../../test/host/test_kernel_image.py) check preservation
after changed padding, contents, entry, stack, reports, page bytes
and a failed rename. They send the six specified corruptions, an extra
declaration, the wrong machine, an ordinary upload, the real EFI application
and the driver directly to both readers. A selection mismatch cannot
mask a parser accepting the wrong file.

### Account for both copies

The file limit is 2 MiB. The 4 MiB linked window includes one unmapped
header page. A full image can occupy 1,023 frames twice during a move.
The host checks both limits, 4 KiB file alignment and a folded zero tail.
It uses the [two captured Q35 maps](../../microkernel/docs/placement.md#repeat-the-two-q35-cases)
and the existing planner before copying into host arrays. During the
first copy the destination is writable with execution disabled.
The move reserves RX code, R constants, RW data and zero-fill, plus
distinct writable backing outside the window. The resident copy
uses the same final rights. File padding stays private. The tests
reject conflicting source, stack, virtual ranges and writable aliases.
A frame pinned at `0x480000` blocks the example. One at `0x604000`
costs a frame and blocks the full-size case only.

| Older map, no extra pin | Retained frames | Peak during move | After release |
| --- | ---: | ---: | ---: |
| Q35 | 13,080 | 14,117 | 13,599 |
| Q35 UTM | 10,014 | 11,051 | 10,533 |

Above retained RAM, peak use is 515 frames twice, one separate
source frame, four bootstrap frames and two for the planner and
description. The model retains 515 plus four. It models reservations
only. A live transfer still needs fresh ownership, page tables, guards,
protected switch state, device retirement and a final mapping check.
Host arrays and test bookkeeping run outside the guest.

### Why the critical build refuses output

`make kernel-image` runs a [control link](../../tools/build/kernel_evidence.py)
in fresh private storage. Keep its output private. Compare the existing
EFI length and SHA-256 with the new link. Inspect the input identities,
map, section rights, emitted call edges and frame sizes. The tool checks
the [linked EFI entry and service calls](#where-the-firmware-proof-stops),
then the first kernel CALL and trap against the linked symbols. It
compares the separately linked NVMe text with its
read-only, non-executable embedded bytes. It has no critical output destination.

At Core `f9755de` with Apple Clang 21.0.0, Zig 0.14.1 and LLD 19.1.7
the combined AMD64 EFI was 93,696 bytes, subsystem 10, entry RVA
`0x9B30`, SHA-256 `68dc14b4c2bbb57c25ef02d6812153c5214bf49ea66dbee3c558268fa325cd58`.
The intermediate driver was 2,560 bytes, subsystem 1, entry RVA
`0x1000`, SHA-256 `99a9136268103ee928cc7fc0c456f7c89cd32a6e11abe970272e9b5268c7e973`.
Its 2,048 code bytes at EFI RVA `0x11C70` carry no independent
kernel or driver admission proof. The [existing stub](../../microkernel/cpu/x86_64/kernel_start.S)
at EFI RVA `0x9E08` takes the QMD0 arguments and charges an eight-byte
return slot for the call to `kernel_entry` at RVA `0xBFC0`.
It still shares the EFI link with firmware code. The loader calls
[`enter`](../../hal/cpu/x86_64/takeover.S) with 328 bytes charged on
the old stack. That stub takes the new RSP from RDX and jumps to
`kernel_start`. The new 16 KiB stack starts aligned and empty. Only
the kernel's CALL pushes a return address there. This control supplies
QMD0 from the combined image. An independent kernel needs its own
entry, identity and bootstrap allocation with a validated A4 directory.

The [C6 requirements](https://github.com/Mega-DOS/Design/blob/30584539ec136d050a8b461ec765fb9c8743580a/docs/specs/06-base-languages.md#first-independent-kernel-build)
and [N3 bounds](https://github.com/Mega-DOS/Design/blob/30584539ec136d050a8b461ec765fb9c8743580a/docs/specs/09-native-tools.md#required-stack-bounds)
remain open for all three outputs.

- The loader still needs checked platform inputs, separate file selection,
  validation, placement, live allocation records, map and exit retries,
  failure paths and the final switch with both stacks backed.
- The resident kernel still needs the A3 stub and A4 validation, bootstrap
  guard, image move and HAL, interrupt, trap, fault and emergency paths
  through stack switches. Bound all permitted nesting, live stacks,
  monitor BREAK, panic, driver cleanup, replacement and safe stop
  after the loader retires.
- The driver still needs its own role, selected dependencies, entry,
  embedded extent, user backing and independent stack and exit evidence.
  Reconcile every helper and emitted edge with its owner, including
  the reader and identity checks on each producer path.

The expected diagnostic is `Independent kernel refused: C6/N3 proof missing`.
A different diagnostic needs investigation. The fixture and a successful
ordinary boot cannot certify an independent kernel.

### Where the firmware proof stops

The first gap is in [efi_main](../../hal/firmware/uefi/loader.c). It reads
the system table at offsets 96 and 88 and stores the boot and runtime
service pointers before validating the tables. The current build can
check where these values go. It cannot establish the required table,
handle, protocol and buffer checks at runtime.

1. Follow [the linked entry](../../hal/tools/x86_efi.py) from the PE
   entry RVA. The checker matches the saves, argument moves, direction
   flag, direct call to `efi_main`, restores and return in the final bytes.
2. Follow each `loader.obj CALL` line. The checker matches the
   [loader](../../tools/build/kernel_evidence.py) assembly list against
   ordered AMD64 REL32 records and final CALL displacements. Three
   HandleProtocol calls and two Blt calls each retain their own sites.
   The check includes the call to `enter`. It compares the other loader
   instructions outside relocation fields. Only the named transfers
   and the two service cell stores get their relocation values checked here.
3. Check the two table loads and stores against the slots above and
   distinct aligned cells in writable zero-fill. Each linked bridge then
   loads the selected cell or takes the protocol receiver in RCX.
   Compare [the stack layouts](../../hal/docs/uefi.md#the-last-two-firmware-calls)
   with the complete instructions through the indirect call, frame release
   and return with status in RAX.

This check accepts the current Clang and LLD instruction forms and object
layout. Review changes to those forms. The [tests](../../test/host/test_kernel_image.py)
change each adapter byte, redirect each loader call, and compile a loader
that copies the system table's count in place of the boot services pointer.
That build must refuse the incorrect store before the producer comparison.
The previous EFI file and example archive must survive unchanged.

Read each `EFI boundary` line in the private report. It follows the
longest local stack path to one [indirect CALL](../../hal/firmware/uefi/x86_64/efi.S).
The slot is a byte offset in a table or protocol supplied at boot.
These counts for the combined control also hold with Clang and LLD 23.1.8.

| Operation | Table or interface and slot | Bridge bytes | Local bytes through CALL |
| --- | --- | ---: | ---: |
| HandleProtocol | Boot services +152 | 48 | 376 |
| LocateDevicePath | Boot services +184 | 48 | 376 |
| ReadBlocks | Block I/O +24 | 48 | 376 |
| GetVariable | Runtime services +72 | 48 | 376 |
| LocateProtocol | Boot services +320 | 48 | 1,896 |
| Blt | Graphics output +16 | 96 | 1,912 |
| GetMemoryMap | Boot services +56 | 48 | 376 |
| ExitBootServices | Boot services +232 | 48 | 376 |

For Blt, count 40 bytes of incoming home space and return address,
184 in `efi_entry`, 88 in `efi_main`, 1,480 in `show_failure` and
three eight-byte local return addresses. Add the bridge's 88-byte
reservation and eight-byte firmware return address once. The error
path also drives LocateProtocol above the ordinary display path's
424 bytes. Sequential calls and the [three exit attempts](../../hal/include/private/uefi/exit.h)
reuse space. No resident entry reaches a bridge in this call graph.

The [UEFI x64 environment](https://uefi.org/specs/UEFI/2.11/02_Overview.html#x64-platforms)
requires at least 128 KiB available on entry and 4 KiB at a runtime call.
The separate 4 KiB loader budget covers local work only.
[A3](https://github.com/Mega-DOS/Design/blob/30584539ec136d050a8b461ec765fb9c8743580a/docs/specs/04-execution-abi.md#preparing-to-leave-firmware)
treats conforming service internals as a platform dependency. Verify
the entry conditions and keep the whole stack backed through the switch.
No firmware callback into Mega-DOS is permitted during bootstrap.
Prove that exclusion separately, including on failure and retry. The
bridge returns RAX unchanged, but the build still needs to verify caller
arguments, status handling, returned lengths and every failure transfer.
Keep the critical build refused even when the local paths fit.

### LocateProtocol on the pinned Q35 inputs

Run `make build`, `make test-kernel-image` and then `make kernel-image`.
The last command must refuse. The [host probe](../../tools/build/_locate_protocol.py)
reads the local Q35 pair in `.build/firmware` and the Q35-UTM pair in
`Contents/Resources/qemu` inside the installed UTM app. It needs LLVM's
`llvm-objdump` on PATH or via `xcrun`. Missing evidence leaves a
`LocateProtocol HOLD` line for that pair. The probe runs no firmware.

The loader copies `system->boot` from offset 96. For graphics discovery
it passes a graphics protocol identifier, null registration and the
address of an interface pointer. The linked bridge moves these from
RDI, RSI and RDX to RCX, RDX and R8. It reserves 40 bytes, loads the
table from `boot_services` and calls through offset 320. The 1,896
bytes on the longer failure path already include this return address.

After matching both input digests, the probe expands the pinned LZMA
section and checks the DXE Core executable's digest. Both images have
zero preferred base and matching file offsets and RVAs. Follow the
initial system table to Boot Services, then offsets 320 and 32 to
`LocateProtocol` and `RestoreTPL`. All three pointers have DIR64 fixups.
The addresses below are RVAs before relocation.

| Pair | System | Boot | LocateProtocol | RestoreTPL | Direct entries | Unresolved sites |
| --- | --- | --- | --- | --- | ---: | ---: |
| Q35 | `0x27500` | `0x26ec0` | `0x40fc` | `0xd952` | 100 | 12 |
| Q35-UTM | `0x16100` | `0x15500` | `0xbe01` | `0x80a4` | 72 | 11 |

The walk follows both sides of conditional branches, including error
and debug paths. Missing instructions or unsupported operations stop
the check for that pair. A direct jump keeps the current activation. At each
CALL add the live RSP displacement and eight return bytes. Sequential
calls share space. An unknown transfer, including Q35's TDCALL, or a
call cycle keeps that entry and its callers open. These are possible
paths in the binaries. The walk cannot determine which events ran.

Read each `entry@call +bytes` in the report from left to right.
On Q35, the lookup, lock release and priority restoration hold
88, 56 and 104 bytes before their respective calls. On Q35-UTM
they hold 104, 40 and 120. A pending notification can call through
`0xdb74` or `0x8183` with 2,168 or 2,184 bytes live at callback entry.
Releasing the event lock can instead nest another `RestoreTPL` with
2,232 bytes live on either image. Even a path without dispatch has
an indirect protocol call at `0xb607` or `0x1881`. These counts stop
before the target's own work. They establish no service ceiling.

The [tests](../../test/host/test_kernel_image.py) compare exact fits
and one-byte overruns on closed synchronous subgraphs at `0x121a1`
(32 bytes) and `0xb192` (176 bytes). This checks stack arithmetic
only. The initializers cannot establish which table reaches the loader
or whether Mega-DOS can receive a callback. Keep this inspection of
the two pinned inputs separate from the local proof. Neither a DXE call
graph nor a firmware rebuild is required by the bootstrap contract.

## Boot the Arm checkpoint

Use `make arm` for two fresh boots and a rejected handoff. The
[runner](../../tools/qemu/virt.py) uses `qemu-system-aarch64` on PATH or builds the
UTM engine adapter. It looks for `edk2-aarch64-code.fd` and
`edk2-aarch64-vars.fd` in `.build/firmware`. If both are absent, UTM's
installed template pair is eligible. Each boot uses its own variables
copy and NVMe overlay. Nothing is downloaded. For explicit inputs use

```sh
make arm VIRT_ARGS="--qemu /path/qemu-system-aarch64 --resources /path/qemu --code /path/code.fd --vars /path/vars.fd --timeout 30"
```

Run `make test-virt` for the [synthetic trees](../../hal/test/board/virt/test_tree.c),
[table permissions, retained queues and UART failures](../../hal/test/board/virt/test_virt.c). Run `make test-memory`
to check how reservations affect the page ledger. For each good boot
the [runner](../../tools/qemu/virt.py) asks QEMU for `info mtree -f` on a private QMP
socket. Only the CPU's effective view counts. The RAM and PL011 bases
and sizes must match the native serial output. The combined report
stores both views in `machine_maps` for inspection. The full suite also
requires the [stopped CPU and live tables](../../hal/docs/arm.md).
Run `PYTHONPATH=. python3 -B -m unittest test.host.test_arm_protection test.host.test_virt`
for broken maps, stale observations and invalid returns.

The [build](../../tools/build/build.py) selects `aarch64-pc-windows-msvc`, C23,
freestanding general registers, no red zone, stack protector, jump tables,
unwind tables or sibling calls. See [CPU flags](../../tools/build/ports.py). Apple Clang
21.0.0 (clang-2100.5.3.3) used `-Os`. LLD links `/machine:arm64` at
`0x41000000` with `/entry:efi_main` and the EFI application subsystem.
Each image in `.build/aarch64-virt` must have a valid aligned entry
in initialized executable bytes. The disk builder places that image
at the target's own FAT fallback path.

[Arm stack checking](../../hal/tools/arm_stack.py) compares the preprocessed stubs
to their exact contracts and checks direct calls in IR before optimization
passes and in the actual assembly. Both passes use the same preprocessing
flags. BL sets X30. Clang's static frame report includes any spill, so
there is no x64 return-address charge. Check the per-build EFI and
native bounds and the simultaneous [exception stack](../../hal/docs/arm.md).
The EFI count excludes firmware internals and re-entry.

## Check guest portability

Run `make portable` with Python 3.9 or later. Clang needs C23,
freestanding x64 code generation and both COFF assemblers. The check
runs in `make test` too.
It needs no linker, emulator, firmware or Arm host. The measured run
used Apple Clang 21.0.0 (clang-2100.5.3.3).

The [inventory](../../tools/build/guest_sources.py) lists each guest C or assembly
unit by path. It records COPY and COUNT under `test/guest/examples/`,
other uploads under `test/guest/probes/`, and their x64 entry stub under
`test/guest/x86_64/` as target exceptions. Each exception names its owner,
the native dependency and its retirement condition or reason to stay.
The [checker](../../tools/build/portable.py) walks visible directories for `.c`,
`.S` and `.s`. It excludes known host-only roots, including module-local
`test/` and `tools/` directories plus `test/host/` and the root `tools/`.
New, stale and overlapping guest classifications fail the check.
[Port selection](../../tools/build/ports.py) and the user build recipes
specify the actual link inputs independently.

The common set covers [UEFI decoding and accounting](../../microkernel/docs/README.md#read-a-line-of-map),
[Process](../../microkernel/docs/README.md#follow-a-process-result),
[NVMe protocol](../../drivers/docs/README.md#what-belongs-in-user-support),
[boot directory decoding](../../microkernel/docs/handoff.md), bitmap text,
key decoding, monitor buffers, hex input, byte streams,
transfer framing, [command decisions and PE checks](../../monitor/docs/program.md#how-the-target-participates). Each compiles with the
freestanding guest flags into a fresh temporary directory. Check the
first little-endian COFF word for AMD64 (`8664`) or ARM64 (`AA64`).
No object enters the guest build. The command prints the compiler,
per-target successes and each exception with its owner and reason.
The [negative cases](../../test/host/test_portable.py) try an x86 fence on Arm,
a real object of the wrong machine type and an out-of-date inventory.

See the [shared decision](../../docs/adr/0001-guest-portability.md)
for the limits of this evidence. Run `make build` for the selected
port's stack checks and `make native` for protected execution and
storage behavior on Q35.

## Check header and link ownership

[Header checks](../../tools/build/headers.py) give each translation unit its
own public search path, including declared dependencies, and restrict
private headers to the owning target. Spell public imports
`<md/module/header.h>`. NVMe and the Executive display library each
get their own private search root. The GPT parser uses public headers.
Common host tests use public interfaces across modules. HAL sources
can use private CPU and board headers only for their selected port.
The shared map and route have only UEFI internals. The scan decoder
can see only its byte-input header from the private tree. The linker
also checks calls between firmware, CPU, board and input code against
explicit caller, provider and symbol lists. The microkernel's boot directory
decoder exports its own [public header](../../microkernel/include/public/md/microkernel/handoff.h).
The loader and monitor already have access to microkernel public headers.
Host checks link the decoder and [placement planner](../../microkernel/docs/placement.md)
directly. Both use their own public headers and build for both targets
outside the live images. A live caller
requires an explicit link edge and startup stack evidence.

The [TUI library](../../tui/docs/README.md) owns its two objects and
private field header. Buildchain copies `<md/executive/tui.h>` as one
file, so its source stays in the Executive public tree. The compiler
checks that single header separately. TUI sources cannot include the
rest of Executive. Executive, HAL and monitor code cannot use the TUI
header. The [second client](../../executive/test/tui_second.c) at its
compatibility path has only client access. On each CPU the symbol check
allows the controls to call the private field and gives the field no
imports. Neither object nor its definitions belong in a privileged image.

`make portable` compiles each public header by itself for both supported
targets with its advertised public dependencies. The compiler reports
the full dependency graph, including transitive and relative includes.
The checker verifies the resolved path and rejects foreign private
headers, public headers that expose private state, and path aliases.
The [header fixtures](../../test/host/test_headers.py) include an approved
public client and illegal includes.

The x64 guest C command includes the [model header](../../tools/build/x86_model.h)
during dependency scanning too. Only that exact header gets an exception.
Its dependencies still follow the source owner's rules. Standalone public
header checks omit the forced header so missing includes remain visible.

The [link checker](../../tools/build/linkage.py) verifies the COFF machine
and exact source and object membership before passing objects to the
linker for EFI, NVMe and each uploaded program. It checks referenced
symbols against their defining objects and the explicit cross-module
edges. A handwritten `extern` can compile but still fails when its
provider is forbidden. Missing, duplicate, ambiguous and wrong-image
inputs also fail. For [compiler proofs](../test/compiler.md#check-the-translation)
the link inputs are the ordinary entry stub and one object from the case's
`output.s`. The compiler test uses the host assembler. In the
[guest assembler test](../test/assembler.md) AS supplies the exact
`output.obj` and the host checks it before the same link. Require `program_main` and exactly the expected helper
(`scale`, `shift` or none). In the [guest linker check](../test/linker.md)
the monitor first runs PROGRAM directly. The checked host link then
provides an independent comparison for the code-only cases.
The builds pass ordinary objects to the linker today. The archive
fixture extracts a selected member and audits it as an ordinary input. Keep file-local helpers `static` so they can never become
providers for another file.

Run `make test-host` for the [link fixtures](../../test/host/test_linkage.py)
and [driver object checks](../../drivers/test/test_driver_objects.py).
Run `make regression` for the live machine tests. Runtime isolation
depends on installed translations, Process grants and DMA retirement.
The header and link checks establish which code may use a declaration
and which objects may enter an image.

## What connects a C function to an assembly label?

Look at `firmware_exit` in [loader.c](../../hal/firmware/uefi/loader.c). There's a
declaration and a call, but no C body. Its body lives in
[efi.S](../../hal/firmware/uefi/x86_64/efi.S). The linker connects them by name.

Start with `make build` in the [Makefile](../../Makefile). That recipe
runs [build.py](../../tools/build/build.py) on the host. Follow `compile_image`.

| Step | What goes in | What comes out |
| --- | --- | --- |
| Compile | A C source file and its headers | Clang produces assembly instructions for the guest CPU in a temporary `.s` file. |
| Assemble | Generated `.s` or hand-written `.S` | An object file containing machine instructions, names and references that still need addresses. Clang preprocesses uppercase `.S` first. |
| Link | Checked objects for one image | LLD resolves names such as `firmware_exit` and writes the PE32+ EFI application. Q35 exposes it at `.build/monitor.efi`. |

COFF stands for Common Object File Format. PE32+ is the 64-bit executable
format the firmware loads. Each object is a piece the linker can combine.

The host can be an Arm Mac. The guest has no host libraries. LLD selects
[`efi_entry`](../../hal/firmware/uefi/x86_64/efi.S) on Q35 and `efi_main` on ArmVirt. The Q35 image contains the loader, HAL, microkernel, monitor,
display library and GPT parser. ArmVirt links its startup code, memory
accounting and firmware diagnostic font.

## See the assembly Clang wrote

After `make build`, run this from the repository root. It uses the build's
compiler settings and leaves a readable listing at `.build/loader.s`.

```sh
python3 -B - <<'PY'
from pathlib import Path
from tools.build.x86_native import native_assembly
from tools.build.headers import checked_flags
from tools.build.ports import selected

port = selected()
source = Path("hal/firmware/uefi/loader.c")
command = port.cpu.compiler() + port.cpu.flags() + ["-Os"]
includes = checked_flags(source, port.cpu.arch, command)
native_assembly(command + includes, source, Path(".build/loader.s"))
PY
grep -B 2 -A 2 'callq.*firmware_exit' .build/loader.s
```

Here is the relevant output from Apple Clang 21.0.0.

```text
movq    (%rsp), %rsi
movq    %rbx, %rdi
callq   firmware_exit
testq   %rax, %rax
je      .LBB0_43
```

Read the first line as “copy eight bytes from the stack into RSI.”
That is the map key. The next line copies the image handle into RDI.
The `q` suffix means a 64-bit operation. After the call, the compiler
tests the status in RAX. A zero result takes the success branch.
Local labels, stack offsets and temporary registers can change on another
build. Compare the two argument registers with the [firmware stub](../../hal/firmware/uefi/x86_64/efi.S).

## Why a build can stop before linking

The guest has fixed stacks. A recursive call can grow one without limit.
One pass through Clang records calls before optimization can hide a cycle.
The second generates the instructions we assemble and a `.su` file with
each function's stack use. [The x64 checker](../../hal/tools/x86_stack.py) also checks the
hand-written assembly against a small set of known stubs.

If A calls B and then C, A's frame stays live for both calls. B and C
take turns. Count A plus the larger child and the return address.
[The x64 stack tests](../../hal/test/cpu/x86_64/test_x86_stack.py) include a shared child, a cycle and
unresolved destinations. See the [first run](../../hal/docs/uefi.md)
for the first measured inputs. Count call alignment, return addresses,
the switch to the kernel stack and one non-nesting interrupt. The 4 KiB
EFI budget covers our adapter. See [where the firmware proof stops](#where-the-firmware-proof-stops)
for the missing external costs and re-entry evidence. This check depends on the current
Clang output and stubs. A general linker proof is still open under
[Spec 06 C6](https://github.com/Mega-DOS/Design/blob/main/docs/specs/06-base-languages.md#c6--recursion-and-assembly).

### Stage 0 critical programs

[Spec 06 C1 and C6](https://github.com/Mega-DOS/Design/blob/main/docs/specs/06-base-languages.md)
require a decision for every driver. The NVMe program runs in ring 3,
but access to the controller gives it authority over media. A programming
error could change persistent data. It therefore requires the same
call graph and stack checks as the privileged image.

| Critical output | Entry points | Stack budget |
| --- | --- | --- |
| Firmware loader | `efi_entry`, `efi_main` | 4 KiB on our side of the firmware boundary |
| Native kernel, HAL and monitor | `kernel_start`, `irq_entry`, `spurious_entry`, `fault_entry` | 16 KiB per kernel stack |
| Ring transitions | `user_enter`, `timer_entry`, `stream_entry`, `exit_entry` and the [exception stubs](../../hal/cpu/x86_64/switch.S) | 48 bytes parked on the caller's stack, up to 176 bytes on a separate 16 KiB entry stack |
| NVMe driver | `driver_start`, `nvme_main` | 4 KiB including the initial eight-byte CALL slot |

The measured loader path uses 1,912 bytes, including the incoming
40 bytes, 184 bytes of saved state and alignment, and the longest
outgoing firmware bridge. In the [combined control](#why-the-critical-build-refuses-output)
the kernel path through `monitor`, `run_program`, `program_load` and
`sections` uses 2,087 bytes including one 263-byte interrupt allowance.
The separate `raw_handoff` path uses 512 bytes. A stale timer tick
needs up to 63 bytes on the interrupted stack. A terminal fault uses 136 bytes on
its own stack. The five hardware words, error and vector take 56 bytes.
Rounding down to align the stack consumes eight more before CALL. These bounds include hardware frames, return addresses
and alignment slack. The [protected map](../../hal/cpu/x86_64/protection.c)
keeps one bootstrap, privilege, emergency, double-fault and NMI stack
live together, with 20 usable frames and five lower guard pages.
The driver has its own 264-byte path. The CPU
switches stacks when the driver enters the kernel. The build reports
the longest path for each output and stops before replacing the working
image if a bound is unknown or exceeds its budget. The operator's
uploaded examples have no device authority and are ordinary programs.

### An ordinary recursive program

The [program builder](../../tools/build/build_programs.py) selects
[arena.c](../../test/guest/probes/arena.c) explicitly before compilation.
This target uses the [ordinary program rules](https://github.com/Mega-DOS/Design/blob/main/docs/specs/06-base-languages.md#c1--what-the-bootstrap-must-build).
It requests a resident stack of 256 KiB and can call itself. The five
small uploads keep their existing one-page stack check. A failed
restricted proof still stops the build.

For the recursive target, [compile_unit](../../tools/build/portable.py)
checks the same x64 model, native calling convention, no-red-zone
attribute, object machine, ABI marker and relocation types. Only the
verified `start` stub and the selected C object may enter the link.
There is no C runtime or default library. An unresolved helper fails
the [ownership check](../../tools/build/linkage.py). The
[writer](../../tools/build/program.py) checks that the linker placed
code, constants and data at the expected addresses and preserved the
stack declaration before repacking the upload.

Run `PYTHONPATH=. python3 -B test/host/test_arena.py`. Its
[restricted case](../../test/host/test_arena.py) submits the same C source
to the restricted compiler path. The recursive edge must fail that build.
See the [guest guide](../test/guest-programs.md#build-the-recursive-arena-guest)
for the two ordinary images and their expected results.

## How the file reaches firmware

`make run` starts [q35.py](../../tools/qemu/q35.py). The [disk builder](../../tools/build/disk.py)
creates a disk with a GUID partition table (GPT) and a FAT32 EFI System
Partition. It writes the boot file at the x64 fallback path. The runner
attaches that disk to an emulated NVMe controller. The guest's firmware
has to find and load the file itself.

Two independent connections reach QEMU. COM1 carries the operator's
bytes. A private socket carries the QEMU Machine Protocol (QMP). For
example, `:break` travels over QMP and the guest's reply comes back on
COM1. The [guest tests](../../test/q35/startup/check_guest.py) use the same separation to
compare a reported memory edit with a direct read of guest RAM.

## How the driver enters the image

[build_driver](../../tools/build/build.py) compiles the NVMe driver as a separate x64
program and links it at the fixed user address. A [COFF check](../../drivers/tools/driver_objects.py)
verifies both machine fields, calls from protocol code to the three user
operations and the instructions at their definitions. The same check
runs on both CPU builds under `make portable` before any firmware is needed. The host refuses an
extra section, directories or an entry outside its one text page. The
generated header carries the machine code as constant bytes. Only the
[x64 port](../../hal/cpu/x86_64/execution.c) includes this header. It copies
the bytes to the user code page and supplies the entry offset to Process.
The kernel call graph has no call into the driver.

[The live test](../../test/q35/storage/check_storage.py) identifies the namespace, faults
the driver on an unmapped page and tries again. It checks the live
admin mapping during the fault fixture. After each launch,
[QMP](../../test/q35/storage/check_driver_dma.py) checks the registers and VT-d root. A
successful relaunch alone would miss stale permissions.
