# Stage 0 program image

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

`run name [input [output [log]]]` reads a complete program image from
a named monitor buffer and validates the entire image before execution. [The microkernel](../../microkernel/process.c) owns the
private pages and grants. [The HAL](../../hal/docs/user.md) owns the saved
CPU state and controls entry.

## How the target participates

The [target interface](../include/public/md/monitor/target.h) binds directly to the selected port.
The [x64 implementation](../../hal/cpu/x86_64/presentation.c) supplies the PE
machine, subsystem, data model, calling convention, fixed base, virtual
window, text offset and entry alignment.
The [parser](../run/program.c) checks these alongside the shared bounds before
`run` pins anything. A port must also provide a working user entry ABI.
An ARM64 machine field alone cannot enable execution.

`regs` displays a copy when a program is stopped. Only Process can
authorize `cont`. The [Q35 report](../../hal/board/q35/evidence.c) uses saved
controller and VT-d results for `status`. It never restarts a device.
Process owns grants and the stream cursor. The monitor owns command
spelling, both drafts, buffer reservations and the [completion rules](#which-result-can-another-tool-use).

Run `make test-target` for the [alternate console](../test/test_target.c)
and [image cases](../test/test_program.c). Run `make native` for the Q35
uploads, BREAK and storage reports.

## Accepted image

The [reader](../run/program.c) implements a fixed subset of
[04 A2](https://github.com/Mega-DOS/Design/blob/main/docs/specs/04-execution-abi.md#loading-a-fixed-image)
for ordinary programs. Q35 checks the complete physical charge before
entering a program. Rebuild older ABI 0 uploads with `make programs` or the
[example writer](../../tools/build/program.py). The firmware, standalone
kernel and driver have separate entry contracts.

### Recognize an x86-64 upload

The experimental ABI 0 writer emits an MZ stub that prints a message
and exits with status 1 under DOS. Use a 64-byte MZ header without
relocations. The DOS image occupies one partial sector ending at offset
`0xa0`. The pointer at `0x3c` must select the PE signature at `0xc0`.
Read the 32 bytes immediately before that signature. All multibyte
fields are little-endian.

| Record offset | Required value |
| --- | --- |
| `00` | Eight ASCII bytes `Mega-DOS` |
| `08`, `0a`, `0c`, `0e` | Four 16-bit words for schema 1, length 32, generation 0 and machine `0x8664` |
| `10`, `11`, `12`, `13` | Four bytes for LP64 (1), System V AMD64 without a red zone (1), ordinary program (1) and flags (0) |
| `14`, `18`, `1c` | Three zero 32-bit masks for required CPU, runtime and loader features |

The PE machine must agree. The subsystem is `0x444d`. These numbers
are provisional while [Design #23](https://github.com/Mega-DOS/Design/issues/23)
is open. This integer-only profile accepts no extensions or additional
roles. Leave the old marker slot at `0x24` clear. The declaration
identifies a contract. It cannot establish who supplied the file.

### Read the sections

Use PE32+ with COFF characteristics `0x22`, a 240-byte optional header,
base `0x40000000`, 4 KiB section alignment and 512-byte or 4 KiB file
alignment. The aligned headers must cover the entire section table and
end at or before the first code page. Omit directories, symbols, imports,
TLS, heap requests and relocations. The reader never rebases a program.

The first section is required. Include each of the others at most once,
in this order. Omit empty sections. Advance from the end of the headers
by each aligned raw size in the file. Advance independently from RVA
`0x1000` by each virtual size rounded up to a page. A relative virtual
address (RVA) is a byte offset from the image base. Both walks must end
exactly at their respective file length and `SizeOfImage`.

| Section | Characteristics | Bytes to copy | Final access |
| --- | --- | --- | --- |
| `.text` | `0x60000020` | Entire virtual size, including entry | Read and execute |
| `.rdata` | `0x40000040` | Entire virtual size | Read |
| `.data` | `0xc0000040` | Smaller of raw and virtual sizes | Read and write |
| `.bss` | `0xc0000080` | None, raw size and file offset are zero | Read and write |

The [description](../../microkernel/include/public/md/microkernel/image.h) gives a file offset,
initialized length, RVA, virtual extent and permissions for each section.
Start with cleared pages. Copy only initialized bytes. This keeps file
padding private and leaves zeros in the unused part of each exposed page.
A linker can fold zero storage into a longer `.data` extent. It must
write zeros for the part of that tail covered by raw file alignment.
Headers stay unmapped. Entry must lie inside initialized code.

Stack reserve and commit at optional header offsets 72 and 80 must be
equal, positive multiples of 4 KiB. The whole image, usable stack, a
lower guard page and one launch record page must fit the port's 1 GiB
virtual window. The guard stays unmapped. Physical admission is a
separate [working set check](../../microkernel/docs/frames.md#reserve-a-process-working-set).

### Inspect a four-section image

Run `make test-target` to build `.build/fixtures/LAYOUT.EXE` and check
the reader without starting a process. The [independent header test](../../test/host/test_ports.py)
reads the writer's fields directly. The 6,656-byte file has 1,024 bytes
of headers and a 256 KiB stack declaration.

| Section | File offset | Bytes copied | RVA | Virtual size |
| --- | ---: | ---: | --- | ---: |
| `.text` | 1,024 | 4,103 | `0x1000` | 4,103 B |
| `.rdata` | 5,632 | 5 | `0x3000` | 5 B |
| `.data` | 6,144 | 3 | `0x4000` | 3 B |
| `.bss` | 0 | 0 | `0x5000` | 16 MiB |

Entry is on the second code page at RVA `0x2000`. The arena costs
4,096 frames and zero file bytes. Together with four other section
pages, 64 stack pages and one launch record, the image needs 4,165
user frames. The x64 mapper charges nine more frames for leaf tables.

Try this in a fresh `make run` session.

```text
create LAYOUT 8K
:load LAYOUT .build/fixtures/LAYOUT.EXE
run LAYOUT
```

Expect `Running` and `User CS 33  exit 42`. Check `status` before and
after the command on a fresh boot. The free count returns to its
original value and peak ownership reaches 4,174 frames. The [launch
path](../run/lifecycle.c) pins the image while Process copies the
initialized bytes through a single scratch page. The [x64 mapper](../../hal/docs/user.md#map-a-larger-image)
keeps the record, guard and stack above the last section. A failed
first launch unpins the image and gives the streams back unchanged.

### Run a small image

`program_load` reads at most 616 header bytes from a complete monitor
buffer. It returns no pointer into that buffer and sets the section count
to zero on failure. The single command loop prevents mutation through
validation and copying. Keep that exclusion if commands become concurrent.

For a single `.text` of at most one page with a one-page stack,
`run` keeps the smaller fixed layout. Process copies the initialized bytes into a cleared
private page. The HAL maps it RX at `0x40001000`. Process supplies
`RDI = MDLP` and the record length in RSI (48 bytes plus 16 per supplied
stream, up to 96). The initial stack top is `0x40006000`. Each uploaded
program receives a cleared [physical frame](../../microkernel/docs/frames.md)
above the stack guard. A shortage returns `Launch refused` and rolls back
the provisional stream pins.

## Choosing streams

`run copy source dest log` pins the image and the complete source, then
starts two writers in distinct empty reservations. All four names must
refer to different buffers. A refusal leaves their original states intact.
Omit trailing roles or use `-` in any slot. For example, `run count source`
has input alone and `run producer - - log` has diagnostics alone. A missing
role has no grant or implicit fallback. A complete zero-byte input has a
grant and immediately returns EOF on a positive read.

The read-only [A5 record](https://github.com/Mega-DOS/Design/blob/main/docs/specs/04-execution-abi.md#launch-record)
has a 48-byte header. At offset 32, read the grant count. Starting at 48,
read that many entries of four little-endian 32-bit fields each. Each role
appears at most once. Look up the local handle by role on every launch.

| Role | Current handle | Rights | Interface flags |
| --- | --- | --- | --- |
| 1 · input | 10 | 1 · read | `0x00010100` |
| 2 · output | 11 | 2 · write | `0x00080100` |
| 3 · diagnostics | 12 | 2 · write | `0x00080100` |

These grants permit no delegation. The kernel keeps the backing buffer
identities private. The same number in another Process has meaning only
under that Process's own grants. [The C examples](../../docs/test/guest-programs.md)
check lengths, roles and rights before using a handle.

Process uses the [Stage 0 adapter](../include/public/md/monitor/stage0_streams.h)
to append a byte or read a byte at an offset using a reservation identity.
The monitor keeps the image and input pinned and the destination writers
reserved throughout suspension. The guest ABI exposes only Process-local
grant handles. Monitor naming, buffer drop and export stay behind the
monitor's private interface.

## Counted raw transfers

The x86-64 Stage 0 binding uses `int 81h`. It passes only registers.

| Register | On entry | On return |
| --- | --- | --- |
| RAX | 2 to write, 3 to read | 0 success, 1 invalid request or access, 2 full, 3 EOF |
| RCX | Process-local handle | Preserved |
| R8 | Requested byte count from 0 through 8 | Exact number transferred |
| RDX | Write data or zero for a read | Preserved for writes, returned data for reads |

Use the least significant byte first. Unused bytes on read return zero.
Other general registers and saved flags are preserved. Zero-length requests
check the handle and direction but consume nothing, even at EOF. Each launch
starts at source byte zero. A read stops at the produced length. The final
bytes return success, then positive reads repeatedly return EOF with count
zero. There is no text conversion or special end byte.

A write that runs out of space returns status 2 with the accepted count,
possibly zero. The prefix stays inspectable. An invalid count on a granted
writer or a short write records a loss for that writer. A missing counted
handle or wrong direction returns status 1 with zero progress. BREAK takes
effect after the call's result and position are saved. `cont` starts at
the next instruction, so the tool must use the returned count exactly once.

## Writing a byte

Generate the examples with `python3 -Bm tools.build.program .build`. Start
`make run` and enter these commands. The host handles the two colon commands.

```text
create HELLO 4K
:load HELLO .build/HELLO.EXE
create DEST 4K
run HELLO - DEST
exam DEST 0
:save DEST .build/hello.txt
```

The dash leaves input absent. The program writes exactly `Hello, Mega-DOS!`
(16 bytes, no newline). Choose a fresh host filename for each export.
A second run needs another empty destination. Bare `run HELLO` exits 1
because it received no output grant.

HELLO scans the launch record for role 2 and reads its local handle.
Without it the program exits 1, even if it received a diagnostic grant.

For this Stage 0 byte call, put 1 in RAX, the handle in RCX and the byte
(0 through 255) in RDX. Zero the upper bits. Execute `int 81h`. The CPU
saves the following instruction address. The x64 port returns 0 in RAX for a
successful append or 1 for failure. The other general registers and saved
flags are preserved. No program address is passed. The original byte call
treats an unknown handle as an output failure when output was granted. See the
[HELLO generator](../../tools/build/program.py) for the instructions.

Exit with `int 80h` and status in RAX. The trap binding is local to Stage 0.

## Keeping diagnostics separate

Generate the examples as above. In a fresh monitor session, give MIX
three bytes of output space and five bytes for its diagnostic message.

```text
create MIX 4K
:load MIX .build/MIX.EXE
create BIN 3
create LOG 5
run MIX - BIN LOG
exam BIN 0
exam LOG 0
:save BIN .build/mix.bin
:save LOG .build/mix.log
```

The Monitor checks both reservations before starting either writer. Each
name must identify a different empty buffer. The two `exam` commands show
what the program wrote, even though it switched streams between bytes.

| Buffer | Bytes in hex | Meaning |
| --- | --- | --- |
| BIN | `00 80 FF` | Three binary bytes, including a zero |
| LOG | `52 75 6E 0D 0A` | The word `Run` followed by CR and LF |

Neither stream prints to the console. Both consoles show the Monitor's
ordinary launch and exit messages. A completed LOG uses `save` just like
a completed BIN. Each export ends at that buffer's own produced length.

### How MIX chooses a stream

With just the two writers, the count at offset 32 is 2. Their entries
start at 48 and 64. An input shifts both by 16 bytes. The [MIX example](../../tools/build/program.py)
searches for roles 2 and 3 and saves their handles in ESI and EDI before
writing any bytes. For each call, copying one handle into ECX clears the
upper half of RCX. MIX exits 1 if either writer is missing or a write fails.

### Inspect a failed run

After the successful example, try a one-byte log.

```text
create NEXT 3
create SHORT 1
run MIX - NEXT SHORT
exam SHORT 0
:dump SHORT .build/short
```

Only the initial `R` fits. MIX remembers the first error and exits 1.
The host saves that single byte in `.build/short.incomplete`. NEXT still
contains all three binary bytes. It stays incomplete because MIX exited 1.

### Which result can another tool use?

Apply [the stream rules](https://github.com/Mega-DOS/Design/blob/main/docs/specs/12-streams-and-pipes.md#independent-results)
to each supplied destination separately. A complete result can be empty.

| Observation | Output | Log |
| --- | --- | --- |
| Exit 0, both fit | Complete | Complete |
| Exit 0, only log overflows | Complete | Incomplete |
| Exit 0, only output overflows | Incomplete | Complete |
| Orderly nonzero exit | Incomplete | Complete if every log write succeeded |
| Both overflow, fault or `abort` | Incomplete | Incomplete |

The monitor prints `Output incomplete` or `Diagnostics incomplete` for each
loss before the exit or fault report. A missing destination has no result.
Use `exam` and `:dump` on an incomplete prefix. Only complete buffers can
be saved, run or used as input. BREAK keeps the image, source and writers
in use. `cont` preserves positions and losses. `abort` retires access before
restoring the image and source and releasing both incomplete results.

## When continuation is refused

A suspended program may already have consumed input and written a
prefix. The [run code](../run/lifecycle.c) keeps its image and input
pinned and both writers reserved, including an empty writer. The
[Process snapshot](../../microkernel/process.c) tells the monitor
whether to *try* `cont`. Process checks the saved state again.

| Result | What the monitor does |
| --- | --- |
| First launch refused | Cancel this attempt’s empty writers and unpin its sources. |
| Continuation refused | Leave every reservation in place. Inspect with `regs`, `buffers` and `exam`, then retry `cont` or use `abort`. |
| Exit, fault or abort | After Process retires access, finish each writer once and unpin the sources. |

Run `make test-target test-process`. The [command fixture](../test/test_target.c)
simulates a safe snapshot followed by refusal. A retry must produce
`XY` and a separate log `LG` without replaying a byte. In the abort
case the retained prefix is `X` and the incomplete log has zero bytes.
The [Process fixture](../../microkernel/test/test_process.c) checks its
own refusal decision. The [Q35 uploads](../../test/q35/execution/check_streams.py)
exercise real BREAK, resume and abort. They do not establish that the
late refusal is reachable on the live guest.

## Operator examples

Run `python3 -Bm tools.build.program [directory]` to write `HELLO.EXE`, `MIX.EXE`,
`SPIN.EXE` and `EXIT.EXE`. SPIN increments RAX forever without changing RSP. EXIT requests
status 42 through the initial Stage 0 `int 0x80` exit stub. These examples
exercise the envelope and are not a general compiler or linker output claim.

Follow [the operator example](operator.md#run-an-uploaded-program).
The [guest checks](../../test/q35/execution/check_program_image.py) upload valid and malformed
images, inspect user mappings and the launch record, interrupt the same
program twice and verify that a stale or unsafe continuation is refused.
