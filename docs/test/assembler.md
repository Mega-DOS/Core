# Assemble a guest compiler's output on Q35

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

Run the two tools in the same monitor session. CC reads one C file
and exits. AS reads the exact buffer that CC left behind. Each tool
runs alone in ring 3 with three [stream grants](../../monitor/docs/program.md#counted-raw-transfers),
no arguments and its own guarded stack. Only the buffers outlive a run.

```text
run CC SOURCE ASSEMBLY CCLOG
run AS ASSEMBLY OBJECT ASLOG
```

AS emits an AMD64 COFF object. The host checks and links it with
Core's ordinary entry stub. The resulting program runs back on Q35.
This demonstrates the [Stage 0 tool handoff](https://github.com/Mega-DOS/Design/blob/main/docs/specs/09-native-tools.md#stage-0--replacing-the-tools).
For the next step, [link the object in guest memory](linker.md).
The clean self-build remains ahead.

## Reproduce the four boots

[Prepare the tools and firmware](../tools/qemu.md#prepare-the-host).
The reference build used Apple Clang 21.0.0, LLD 19.1.7 from Zig
0.14.1 and the QEMU 10.0.12 engines in UTM 5.0.9. Make the linker
available to both Core checkouts. Run these commands from Core with
new sibling directories. Both tools use the same pinned image writer.
Separate Buildchain checkouts keep [CC's original manifest](compiler.md#repeat-the-test)
reproducible alongside [AS](https://github.com/Mega-DOS/Buildchain/tree/10d9426680ef92a399cf477eb96cb45e294a63fa/experiments/as).

```sh
git clone https://github.com/Mega-DOS/Core.git ../Core-cc65
git -C ../Core-cc65 switch --detach ac82d547e7a8ab3bd1ab0c38ef29e6761cb0c3ab
git clone https://github.com/Mega-DOS/Buildchain.git ../Buildchain-cc65
git -C ../Buildchain-cc65 switch --detach 68b2dea61d9a88d31c2628d5c374e6e76fc588b4
git clone https://github.com/Mega-DOS/Buildchain.git ../Buildchain
git -C ../Buildchain switch --detach 10d9426680ef92a399cf477eb96cb45e294a63fa
make -C ../Buildchain-cc65 build test MD_CORE=../Core-cc65
make -C ../Buildchain assembler test-assembler MD_CORE=../Core-cc65
make assembler COMPILER_DIR=../Buildchain-cc65/.build/cc65 \
  ASSEMBLER_DIR=../Buildchain/.build/as
```

[Admission](../../test/compiler.py) needs only CC.EXE and AS.EXE with
their respective manifest.json files. The AS image is 10,752 bytes with
SHA-256 `8986d5a10973a571f6f9faf0ee1b69a39232155c84747b6921eb44a859190995`.
Both revisions, clean source identities, executable hashes and program
formats are checked before boot. A missing tool records **unexercised**.
A partial configuration or invalid manifest returns a failure status.
`make compiler` still runs with CC alone. Core's `make portable`,
`make test` and `make regression` need neither external tool.

Use `ASSEMBLER_ARGS="--parameters 3485 4059 2 5678"` on the last
command to repeat the measurements below. Otherwise the
[driver](../../test/q35/execution/check_assembler.py) chooses parameters
after fixing both tools. Firmware options match [the compiler run](compiler.md#repeat-the-test).
Each of the two OVMF pairs boots from reset once over serial and once
with standard VGA, one CPU and 128 MiB.

## Follow one handoff

1. Load CC and AS once. Create SOURCE and load the C input. Reserve
   ASSEMBLY and CCLOG before running CC. Inspect the frame balance
   before launching AS. Save the text for comparison without writing
   anything back into ASSEMBLY.
2. Create OBJECT and ASLOG. Run AS using the same ASSEMBLY name.
   Compare the input before and after and check the exports against
   the actual monitor pages over QMP. The [object checks](../../test/q35/execution/assembler_output.py)
   inspect section extents, symbols, strings and fix-ups independently.
3. Use [the checked link](../../test/q35/execution/compiler_output.py)
   on the guest's output.obj. Only the entry stub is assembled on the
   host. Run PROOF in the same guest and compare RAX with a separate
   computation. [Host fixtures](../../test/host/test_assembler.py) also
   exercise this path without an assembly source file.
4. Drop the case buffers and reuse the same tools. Recover both images
   unchanged and drop them after the last retry. Keep the printed
   evidence directory private. It contains the manifests, original and
   exported files, results, SHA-256 identities, timings and transcripts.

The [current ABI 0 marker](../../tools/build/x86_native.py) is one
removable `.mdabi` section containing the 16 bytes `MD0-SYSV-LP64-NR`.
The [future profile](https://github.com/Mega-DOS/Design/issues/23)
uses a separate 32-byte record. This run qualifies ordinary objects only.

| Input | Object bytes | Independent check |
| --- | ---: | --- |
| Linear and square | 431 and 486 | A REL32 call to the expected helper and results 17,281 and 70,775,164 |
| Seventeen locals and two loops | 598 | A displacement below −128 and a negated result of −23 |
| Hand-written function | 159 | Exact bytes for a move of 42 into RAX and a return |
| External call and two pointers | 341 | REL32 in code, ADDR64 addends +8 and −4 in read-only and mutable data, 16 bytes of zero-fill with no raw payload |
| 560 increments | 20,899 | 90,316 assembly bytes, identical object and log after BREAK and continuation, result 560 |

The external symbol is deliberately unresolved in the fourth case.
Inspect that object without running it. The remaining positive cases
include seven proof executions per boot, counting continuation and retry.

## Recover and measure

A failed compilation leaves ASSEMBLY incomplete. A subsequent launch
must refuse it and leave both AS destinations empty. An unknown opcode,
an undefined label, a 257th symbol and an oversized object produce
diagnostics with a source location and no object bytes. With one byte
too little, AS leaves exactly 430 incomplete bytes. Inspect failures
with `dump`. Ordinary `save` and program input must reject them.

Wait for an object prefix before interrupting. QMP pauses only for
a coherent [page walk](../../test/q35/execution/check_multipage.py).
The CPU resumes before COM1 BREAK. Check the saved context, grants,
detached tables and frame ledger. Compare the text in the suspended
assembler's writable pages with the compiler's export. Abort leaves the
partial object and empty log incomplete. Hold every spare frame just
before abort. Only the 139 returned frames are then available to CC,
AS and the proof program in turn. The exact-fit retry must reproduce
the original bytes even after interrupting a framed SAVE. Release the
held frames last. The pressure test deliberately raises the ledger peak
to the whole pool. The report records the earlier tool peak separately.

CC peaked at 102 frames. It returned them before AS started. AS used
two code pages, one constant page, 70 writable pages, one launch
record and 64 stack pages. The guard has no frame. One leaf table
brought the peak to **139 frames or 556 KiB**. The writable pages
include separate 128 KiB text and object workspaces. The three
[staging pages](guest-programs.md#retry-a-refused-launch) already
reside in the system image. All 30,361 or 30,554 free frames returned
after exit or abort. The observed nonzero stack span at BREAK was
376 bytes, a lower bound.

The seven monitor reservations for the long case used 180 KiB of the
separate 2 MiB pool. Both tools, source, text and two logs stayed
resident alongside the 32,000-byte object reservation. The following
elapsed milliseconds include counted transfers. Export includes the
object and AS log. Host load affects these timings.

| Configuration | Run CC | Run AS | Export |
| --- | ---: | ---: | ---: |
| Q35 serial | 67.77 | 84.54 | 14.67 |
| Q35 VGA | 73.87 | 86.20 | 28.48 |
| UTM serial | 37.87 | 59.34 | 15.01 |
| UTM VGA | 38.91 | 59.34 | 18.57 |
