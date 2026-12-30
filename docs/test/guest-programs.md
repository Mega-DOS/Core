# Copy a binary file in guest RAM

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

[Operator guide](../../monitor/docs/operator.md#run-an-uploaded-program) · [Program calls](../../monitor/docs/program.md#counted-raw-transfers) · [Context map](../CONTEXT-MAP.md)

Run `make programs` in Core, then `make run`. The first command builds
ordinary PE32+ programs on the host. The second boots a fresh machine.
Use the host terminal for this session. Only commands beginning with
a colon ask the host to handle files.

```text
create copy 4K
:load copy .build/copy.exe
create count 4K
:load count .build/count.exe
create source 64
put source 000D0A1AFF
create dest 5
create log 32
run copy source dest log
create next 5
run copy dest next
create length 8
run count next length
exam next 0
exam length 0
buffers
:save next .build/roundtrip.bin
```

Expect three exits with status 0. The first copy fills `dest` exactly.
The second reads that result directly, with diagnostics omitted.
`next` holds the five original octets, including CR, LF and a final
`FF`. The length buffer contains one byte, hex `35`, the digit **5**.
The log is complete with zero bytes. Use a fresh filename for each export.

## See a short write

Continue in the same session.

```text
create small 4
create notes 32
run copy source small notes
exam notes 0
run count small
:dump small .build/partial
:save notes .build/copy.log
```

The monitor reports `Output incomplete` and exit 2. The log says
`copy output full` followed by CR LF. It can be saved because the program
exited normally and wrote the whole message. The monitor refuses to
start the reader on `small`. The dump contains `00 0D 0A 1A` and the host
adds `.incomplete` to its name. The source is ready for another attempt.

[copy.c](../../test/guest/examples/copy.c) exits 1 for a missing input or output and 2 for a
transfer failure. With a diagnostic grant it explains the error there.
A complete copy needs no log. [count.c](../../test/guest/examples/count.c) can also consume a
source without writing a result. `run count source` should exit 0.

## From C to the first instruction

[The host builder](../../tools/build/build_programs.py) cross-compiles each tool
and test fixture separately. Each image contains its C unit and the x64
entry stub. For the six small uploads, the builder checks the C call
graph, stack frames and
[object ownership](../tools/build.md#check-header-and-link-ownership)
before linking at the guest's fixed address. It verifies one
read-execute page with no dependencies and wraps it in the same
[PE envelope](../../tools/build/program.py) as the assembly examples.
The monitor receives these programs as uploaded files. The
[recursive guest](#build-the-recursive-arena-guest) uses the same entry
stub with a larger stack and three separate sections.

[The entry stub](../../test/guest/x86_64/start.S) receives the read-only launch record in RDI
and its byte length in RSI. RSP starts aligned to 16. The call to
`program_main` pushes the first eight bytes on the stack (4 KiB for the small uploads).
On return the stub exits through
`int 80h` with the result in RAX.

[streams.h](../../test/guest/x86_64/streams.h) checks the record and finds each grant by role.
The tools choose raw transfers explicitly. They use up to eight bytes
per call and never pass an address across the trap. A final short read
still contains data. Only a subsequent positive read can confirm EOF.
The writer advances by the confirmed count, stops on error or zero
progress and never repeats an uncertain transfer.

The separate [GRID probe](../../test/guest/probes/grid.c) reads a measured
column and row count from its input and writes the last cell's coordinates.
Follow the [host and Q35 checks](../../executive/docs/README.md#send-a-measured-grid-to-an-application)
to see how the display owner uses the result. GRID exits 1 for a missing
stream, 2 for invalid input and 3 for an incomplete write.

## Exercise the failure paths

Run `make native` for the [COM1 and QMP checks](../../test/q35/execution/check_streams.py).

- [probe](../../test/guest/probes/probe.c) checks permissions, zero requests, each octet and repeated EOF.
- [producer](../../test/guest/probes/producer.c) checks the counts for `00 80 FF` and `Run`. Its optional three-byte plan selects exit 0, exit 7, a fault or empty transfers with ASCII `0`, `7`, `F` or `E`. The next two binary bytes give the expected output and log counts for nonempty writes. In the Q35 evidence directory, see `scenarios/program-streams/completion.log` for the replies and compared bytes.
- [pause](../../test/guest/probes/pause.c) reports two progress messages, converts three eight-byte groups of uppercase ASCII to lowercase and makes frequent zero-length calls between groups. QMP waits for the first and second prefixes in RAM before sending BREAK. The tests compare keyboard and COM1 replies in `scenarios/program-streams/streams-2.png` and `scenarios/program-streams/streams-6.png`.
- The same checks interrupt the standalone `copy` during a larger transfer. The stop position can vary. After `abort` the dump must match exactly the prefix reported by `buffers`. After `cont` the export must match the entire source.

## What the guest reported

On disposable x86-64 Q35 with 128 MiB, QEMU 10.0.12 and OVMF, the
three-byte artifact and two-byte log case produced this COM1 exchange.

```text
*run PRODUCER PLAN BIN LOG
Running
Diagnostics incomplete
User CS 33  exit 0
*
```

The host compared `00 80 FF` from `save` and `52 75` from `dump`.
With the capacities reversed, the monitor printed `Output incomplete`
instead. The host retrieved `00 80` by dump and `52 75 6E` by save. In
each case `count` read the complete result and the monitor rejected
the other before starting the program.

With Apple Clang 21.0.0 (clang-2100.5.3.3) and Zig 0.14.1's lld-link,
two builds of `copy.exe` matched byte for byte. The image occupied 1,536
bytes, including 688 bytes of code and constants before padding. The
build charged 136 bytes against the 4 KiB stack. These measurements cover
the cross-built tool and emulated guest only.

## Build the recursive arena guest

[ARENA](../../test/guest/probes/arena.c) reads binary input, reverses
the bytes and writes uppercase hexadecimal digits without a newline.
For example, three bytes `00 0D FF` give the six characters `FF0D00`.
The program takes no arguments. It checks the initialized counter and
every byte of each arena page, marks the first byte and reads the
input into the arena. TINY builds the same source with just one arena
page so a short input can exhaust it.

From the Core root, build the uploads and generate an 8 KiB input
with its expected 16 KiB output.

```sh
make programs
PYTHONPATH=. python3 -B test/host/test_arena.py
python3 -B - <<'PY'
from pathlib import Path
p = Path(".build/arena-69")
p.mkdir(exist_ok=True)
source = bytes((17*i + 31*(i//256)) % 256 for i in range(8192))
(p / "source.bin").write_bytes(source)
(p / "expected.hex").write_bytes(source[::-1].hex().upper().encode())
PY
make run
```

At a fresh Q35 prompt, load both files and reserve the streams.

```text
create ARENA 12K
:load ARENA .build/arena.exe
create TINY 12K
:load TINY .build/tiny.exe
create SOURCE 8K
:load SOURCE .build/arena-69/source.bin
create RESULT 16K
create LOG 32
buffers
```

These five reservations cost 52 KiB of monitor RAM, including one page
for LOG. Check for 2,043,904 bytes free. The [host adapter](../../test/host/arena_io.c)
can exercise the transformation with counted stdio transfers. The
[Q35 check](../../test/q35/execution/check_arena.py) runs the uploaded
binaries in ring 3 with real stream grants. The [external compiler test](compiler.md)
uses that path to translate a new C source into assembly.

### Retry a refused launch

Keep the five buffers above. This transcript uses the reference
OVMF pair with COM1. `test frames` takes all available physical
frames for a diagnostic. It leaves the named buffers alone.
The frame count can differ with another firmware pair or build.

```text
*test frames
Held 30361 frames
*run ARENA SOURCE RESULT LOG
Running
Launch refused
*test release
Returned 30361 frames
*run ARENA SOURCE RESULT LOG
Running
User CS 33  exit 0
*exam LOG 0
00000000  64 6F 6E 65 0D 0A                                 |done..          |
```

Try `buffers` after the refusal. Both destinations are still empty
and the three uploaded files are complete. After the retry, RESULT
holds 16,384 complete bytes and LOG holds six. On a slower run the
host can offer `:break` before the program finishes. If you catch it,
use `regs`, `buffers` and `cont`. The automated [suspension checks](regression.md#interrupt-a-recursive-c-program)
can stop this short program more reliably.

At the prompt, use `:save RESULT .build/arena-69/result.hex` with
a fresh output path. After `:quit`, compare the bytes on the host.

```sh
cmp .build/arena-69/expected.hex .build/arena-69/result.hex
```

To try TINY in the same session, before quitting use `drop RESULT`,
`create RESULT 16K`, `drop LOG` and `create LOG 32` to supply fresh
destinations. The input and both executables survive each run.

| Command | Exit | Result | Log |
| --- | ---: | --- | --- |
| `run ARENA SOURCE RESULT LOG` | 0 | Matches `expected.hex` | `done` plus CR LF |
| `run TINY SOURCE RESULT LOG` | 4 | Empty, incomplete | `arena full` plus CR LF |

TINY accepts exactly 4,096 bytes. The next byte fails before any
output. A short result write returns 5 and reports `write failed` plus CR LF. The longest message
is 16 bytes. Losing diagnostics leaves the exit status unchanged.

### File bytes and resident pages

With Apple Clang 21.0.0 and Zig 0.14.1's LLD, each file occupies 10,752
bytes including 1,024 bytes of headers. The [independent checks](../../test/host/test_arena.py)
read the experimental [ABI 0 record](../../monitor/docs/program.md#recognize-an-x86-64-upload),
stack fields, entry stub and section contents directly from the files.
The [fixed link](../tools/build.md#an-ordinary-recursive-program) keeps
the virtual addresses while removing file padding from the copy ranges.

| Region | Start RVA | File allocation | ARENA pages | TINY pages |
| --- | --- | ---: | ---: | ---: |
| RX code | `0x1000` | 8,704 B | 3 | 3 |
| Read-only constants | `0x4000` | 512 B | 1 | 1 |
| Writable counter and alignment | `0x5000` | 512 B | 1 | 1 |
| Zero-filled tail of writable data | `0x6000` | 0 B | 4,096 | 1 |
| Usable stack | Set at launch | 0 B | 64 | 64 |
| Launch record | Set at launch | 0 B | 1 | 1 |
| **Total user pages** | | | **4,166** | **71** |

The 16 MiB arena crosses eight 2 MiB boundaries. Both stack fields
specify 256 KiB. The lower guard consumes no frame. ARENA's read-only
MDLP reports 17,063,936 bytes at both offsets 16 and 24, exactly
4,166 user pages. Nine more frames pay for leaf tables. TINY needs
one table for a total of 72 frames.

On a fresh boot, `status` before and after an ordinary ARENA run
shows the same free count and a peak of 4,175 frames. Measure this
before `test frames`, which drives the boot peak to the whole pool.
Even including tables, the 16,700 KiB charge leaves 16,068 KiB of
the [32 MiB planning allowance](https://github.com/Mega-DOS/Design/blob/main/research/workstation-memory.md#inside-the-build-job).
Compare [the measured compiler](compiler.md#account-for-the-working-set).
Other tools and services still need their own measurements.

The five monitor reservations use 52 KiB of a separate fixed 2 MiB
pool in the boot image. [Process](../../microkernel/process.c) reuses
a 4 KiB staging page and a separate launch record page already
in the kernel image. The [HAL](../../hal/docs/user.md#map-a-larger-image) reuses
one static 4 KiB leaf to build each table and a temporary supervisor
mapping to copy bytes. The launch needs no additional pool frames for
temporary storage. The forced-reuse check runs with exactly 4,175
frames available.

The first code page calls `program_main` on the second. The aligned
`reverse` routine on the third saves 512 bytes at a time on the
stack and recurses on the suffix. Each 8 KiB block uses sixteen
simultaneous chunks, then emits the chunks in reverse order as calls
return. Larger inputs visit whole blocks starting at the end. Clang
reported a 552-byte local frame for each recursive call in this build.
The [restricted build check](../tools/build.md#an-ordinary-recursive-program)
rejects the same cycle before linking.
