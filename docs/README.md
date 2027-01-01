# Core

<a id="md-core"></a>

Core is the implementation monorepo for [Mega-DOS](https://mega-dos.dev/). The [design repository](https://github.com/Mega-DOS/Design) holds the specifications and architecture decisions.

[Boot the monitor](https://mega-dos.dev/docs/quick-start/) on a disposable
x86-64 Q35 guest. The same EFI image works with the reference OVMF and
UTM 5.0.9 firmware pairs. The [ArmVirt checkpoint](../hal/docs/uefi.md#armvirt-serial-checkpoint)
reports a [protected EL1 exception and return](../hal/docs/arm.md) after firmware exit.
It keeps all frames charged.

**Use QEMU only. Keep this developer image off physical hardware.**

On Q35, the [frame allocator](../microkernel/docs/frames.md) can back an
uploaded program’s stack with memory recovered from firmware. Try
[counting the frames](https://mega-dos.dev/docs/reclaimed-ram/) or
[running two small programs](https://mega-dos.dev/docs/copy-and-count/).
The [monitor](../monitor/docs/program.md#accepted-image) can run a
[recursive C program](test/guest-programs.md#build-the-recursive-arena-guest)
with a 16 MiB arena and a 256 KiB stack. Try [a refused launch and retry](test/guest-programs.md#retry-a-refused-launch).

## Build a program in the guest

Start by running [Buildchain’s C compiler](test/compiler.md) in the monitor.
Translate a new program, interrupt a long write and [assemble the result on Q35](test/assembler.md).
Then [link and run the program in guest memory](test/linker.md).
With the larger storage limits, [try a tool-sized program](test/tool-images.md)
and run the previous program again when its replacement needs one more page.
Then [build COPY from C](test/native-copy.md) and use it to copy raw bytes.

[Compare guest CC with host TinyCC](test/ld-trial.md#run-the-trial).
Both can translate the linker’s alignment function. Q35 runs the results.
Then [rebuild and replace the complete linker](test/self-host-ld.md) and use
the rebuilt PE to link and run a second program. Next [rebuild and replace the
assembler](test/self-host-as.md), use it to rebuild LD and assemble another
return-29 program, and discard both seed tools. Finally [rebuild CC and remove
all three seeds](test/self-host-cc.md) before the rebuilt trio creates a second
C program from source. [Repeat the rebuild on three fresh boots](test/toolchain.md)
to check the corrected tools against independent answers and compare every
product across the last two boots.

To [build the new C23 compiler](https://github.com/Mega-DOS/Buildchain/blob/a87cdeaa5b301383b87073e792b1603e64d77258/compiler/README.md#reproduce-the-checks),
start with the reviewed Stage 0 seeds. Remove CC after the build and run
83 programs with the new compiler and the existing AS and LD. Buildchain
owns this test and pins the Core revision it runs.

[Follow the code in execution order](CONTEXT-MAP.md), from the host compiler to a command on COM1.
The [glossary map](GLOSSARY-MAP.md) lists the terms each component owns.

For a change, find its [owner](CONTEXT-MAP.md#where-code-belongs) and read the corresponding module guide.

## Run the monitor

Use a POSIX host with Python 3.9 or later, Make, Clang with C23 and
[freestanding x64 and COFF support](tools/build.md#native-x64-objects), and LLVM's `lld-link`. The build can also use `zig lld-link`. To
install just a local toolchain fallback, run
`python3 -m pip install --no-deps --target .build/tools ziglang==0.14.1`.

Use QEMU with `pc-q35-10.0`, Intel IOMMU and NVMe support. The runner finds
`qemu-system-x86_64` on PATH or builds a small [CLI adapter](../tools/qemu/utm.c)
for UTM 5 on macOS. Set `QEMU` to select a particular executable.

Place the two [pinned OVMF files](https://github.com/Mega-DOS/Design/blob/main/research/small-uefi.md#repeat-the-experiment)
in `.build/firmware/` as `edk2-x86_64-code.fd` and `edk2-i386-vars.fd`.
Alternatively supply `Q35_ARGS="--code /path/code.fd --vars /path/vars.fd"`
to Make. Include `--resources /path/to/qemu` there if the emulator needs
an explicit QEMU data directory.

```sh
make run
```

At the star, enter `help` and then `status`. Expect deliberate VT-d
permission errors during the [startup DMA check](../hal/docs/dma.md).
Type `:quit` in the host terminal to close QEMU. Every start gets a
private variables copy and disposable disk.

## Choose a session

| Goal | Host command | Read next |
| --- | --- | --- |
| Operate the serial console | `make run` | [Commands and examples](../monitor/docs/operator.md#at-the-prompt) |
| See the screen without a window | `make display` | [Follow a pixel in `.build/live.png`](../executive/docs/README.md) |
| Type in a guest window | `make keyboard` | [Keyboard and COM1](../monitor/docs/operator.md#use-the-keyboard) |
| Pass one program’s result to another | `make programs`, then `make run` | [Copy and count in RAM](test/guest-programs.md) |
| Inspect the image that booted the guest | `make artifacts Q35_ARGS=--serial` | [Read the DOS stub](https://mega-dos.dev/docs/inspect-the-boot-image/) |
| Interrupt an upload | `make recovery` | [Recover COM1](../monitor/docs/operator.md#try-break-during-an-upload) |
| Hand the CPU to 18 bytes of code | `make billy` | [Billy Gets the Computer](../monitor/docs/billy.md) |

## Check the build

| Scope | Host command |
| --- | --- |
| [Build Q35](tools/build.md#select-the-cpu-and-board) in `.build/x86_64-q35/` | `make build` |
| [Portability](tools/build.md#check-guest-portability) or [Process decisions](../microkernel/docs/README.md#follow-a-process-result) alone | `make portable` or `make test-process` |
| Host checks without a guest | `make test-host` |
| [Protected programs and storage](test/regression.md#how-to-check-native-reads) or [DMA](test/regression.md#how-to-check-dma-isolation) | `make native` or `make dma` |
| Host checks and Q35 with one firmware pair | `make test` |
| [ArmVirt alone](tools/build.md#boot-the-arm-checkpoint) | `make arm` |
| [Compare a linker function with Clang](test/ld-trial.md#run-the-trial) | [`make ld-trial`](test/ld-trial.md#ld-trial) with the [external inputs](test/ld-trial.md#prepare-the-inputs) |
| [Rebuild and replace LD](test/self-host-ld.md#run-the-proof) | `make self-host-ld BUILDCHAIN=../Buildchain` |
| [Rebuild and replace AS and LD](test/self-host-as.md#run-the-proof) | `make self-host-as BUILDCHAIN=../Buildchain` |
| [Rebuild and replace CC, AS and LD](test/self-host-cc.md#run-the-proof) | `make self-host-cc BUILDCHAIN=../Buildchain` |
| [Repeat the Stage 0 rebuild on three boots](test/toolchain.md#run-the-qualification) | `make toolchain BUILDCHAIN=../Buildchain-reviewed` |
| [Both OVMF pairs and ArmVirt](tools/qemu.md#check-both-uefi-guests) | `make regression` |

For debugging, start with the [context map](CONTEXT-MAP.md) or compare
the [first boot measurements](../hal/docs/first-boot.md) with today’s
[regression reports](tools/qemu.md#read-the-results).

## License

Original code is licensed under the [MIT License](../LICENSE). Copyright © 2026 Mega-DOS contributors.

Third-party components retain their own licenses and attribution notices.

## Credits

OpenAI Codex co-authored the repository layout, [agent instructions](agents/AGENTS.md) and [GitHub issue workflow](agents/issue-tracker.md).
Mega-DOS contributors and OpenAI Codex co-authored the Stage 0 monitor, temporary loader, HAL, microkernel entry, bitmap renderer and host tools.
