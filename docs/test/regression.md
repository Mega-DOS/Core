# Host regression scenarios

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

## Observe PAUSE during concurrent runs

The [stream test](../../test/q35/execution/check_streams.py) looks for eight
output bytes before BREAK and sixteen after `cont`. PAUSE makes 65,536
system calls between writes. Each QMP memory snapshot copies the monitor
image. Under load, continuous snapshots can delay the very progress they
check. The observer waits 10 ms between unsuccessful `cont` observations
for PAUSE alone and retains the three-second deadline. ARENA needs prompt
sampling to catch a partial transfer before it finishes. Both checks require
the expected bytes before BREAK.

## Choose a guest scenario

Use [the four short boots](../tools/qemu.md#before-a-code-push) before
pushing code. For milestones and shared kernel, memory, boot or hardware
changes, run [all six suites](../tools/qemu.md#full-comparison).

Run `make billy` for scratch placement and handoff, `make native` for
user execution, BREAK and stream grants, or `make dma` for DMA isolation.
The [suite](../../test/q35/suite.py) announces each name before launch
and marks it complete after its observations pass. The [required
names](../../test/q35/coverage.py) are declared independently. The
combined runner verifies completion again from the fresh guest report.
Follow the [printed evidence path](../tools/qemu.md#read-the-results).
For each Q35 pair, paths starting with `scenarios/` below are relative
to that pair’s directory. Standalone suites also print their own
directory. Interactive demonstrations keep their own output paths.

The [shared refusal check](../../test/q35/startup/refusal.py) requires
the expected STOP and reset without reaching a monitor prompt. CPU,
PCI and remapper scenarios also check their own device or execution
evidence. Without COM1 both fixtures require a persistent in-image halt.
The VGA fixture also verifies the pixels. A reset fails the check.
[ArmVirt](../../test/virt/checkpoint.py) ends at a PL011 marker, where
the host verifies the accounting and halts its own QEMU process.
The invalid handoff has a separate terminal marker.

## Check reclaimed RAM

`frames-serial` and `frames-vga` run the same test on fresh disks.
The [host](../../test/q35/startup/check_frames.py) derives two disjoint
sets from the raw firmware rows and compares them to the retained
QMD0 v3 record read from physical memory. It checks the native descriptor
tables and four guarded privilege and exception stacks. It holds and
checks every conventional frame before taking the remaining set. It
then asks once more at zero free and compares every stamped
word over QMP after four native sector reads. A second release must
return zero. The [stack check](../../test/q35/execution/check_stack.py)
walks the live process translation, identifies the original descriptor
from QMP and reads the whole physical page before
the first store and checks the marker after BREAK. Pressure leaves only
the parked frame for reuse after teardown. An exhausted launch must
preserve reservations and a retry must publish its output. Four more
sector reads check the driver and DMA path after stack reuse.

Compare `POOL`, `QMP`, `STACK` and `READ` in the run log with
`scenarios/frames-serial/frames.txt` and `scenarios/frames-vga/frames.txt`.
These capture the final COM1 status and unchanged firmware rows.
Each adjacent `qmd0.bin` holds the physical record. After the last read
the test compares every byte, including descriptor padding.
See [the accounting guide](../../microkernel/docs/frames.md).

## Trace native entry

Run `make native` for one pair or `make regression` for both.
[The ABI scenario](../../test/q35/execution/check_abi.py) decodes the linked
jump and call, then filters QEMU's TCG instruction and CPU log to those
addresses and the user entry. Read `scenarios/native-abi/entries.trace`
beside `com1.bin` and `qmp.jsonl`. Check the retained QMD0 length against
physical RAM, the first kernel stack change and the eight-byte CALL slot.
The driver and COUNT both start at 0x40001000, with a local MDLP at
0x40003000 and RSP at 0x40006000. The driver receives 48 bytes. COUNT
receives 64 with one input. A preceding process fills its registers and
sets DF before each launch.

The last command places a [separate assembly probe](../../test/guest/x86_64/abi/probe.S)
and [C witness](../../test/guest/x86_64/abi/exchange.c) in scratch and executes
raw `go`. They exchange nine integers, including `0x100000009L`, and check
callee-saved sentinels. Local service tables exercise the real bridges,
including a returning callback, writable home slots, GetMemoryMap and Blt.
The test poisons registers before the HAL jump. Its returning kernel
checks the stack, emits `A` and lands on UD2. Only that byte followed by
`STOP  processor exception` and reset passes. This test uses the installed
exception gates. The first production kernel CALL precedes installation.

## Check the command manual

[Monitor evidence](monitor.json) records the expected guest `help` bytes,
host terminal controls and tutorial requests for this revision. Run
`make test-host` to compare them with the [host operator interface](../../test/host/test_manual.py)
and the live suite's expected replies. Run `make regression` to check
those replies over COM1 and the Q35 keyboard with both firmware pairs.
The [manual check](../../test/q35/monitor/check_manual.py) repeats the quick start and
COPY and COUNT on COM1 and the Q35 keyboard. The [reclaimed RAM guide](https://mega-dos.dev/docs/reclaimed-ram/)
uses the [frame scenarios](#check-reclaimed-ram) over COM1 with and without VGA.
The colon commands are host controls
and use the serial file client. The [artifact scenario](../../test/q35/monitor/check_artifacts.py)
supplies BOOT and CUT.

The [native COPY lesson](native-copy.md#try-four-bytes-at-the-prompt)
needs the three external tools. [Run the four boots](native-copy.md#repeat-the-four-boots)
with `make native-copy`. Each boot replays the lesson over COM1 using the
verified inputs, checks the four bytes and empty log, then releases the buffers.
The ordinary regression suite needs no Buildchain checkout.

Give the website build a clean checkout of that commit in `MD_CORE`.
The website compares the revision embedded in the rendered manual with
the checkout, reads this evidence from Git and checks the examples,
signatures and source links offline. After changing a command, update
the expected reply and its manual entry together, then repeat both checks.
A page build alone cannot establish that a guest answered.

## Check image validation and frame ownership separately

Run `make test-target test-memory test-process`. The [reader tests](../../monitor/test/test_program.c)
exercise the [four-section sample](../../monitor/docs/program.md#inspect-a-four-section-image),
including malformed declarations and the last stack page that fits.
The [working set tests](../../microkernel/test/test_working_set.c) use
a separate synthetic layout with [known charges](../../microkernel/docs/frames.md#check-the-charges).

Run `make test-cpu` for [detached table construction](../../hal/test/cpu/x86_64/test_layout.c),
including a missing final leaf, an occupied driver slot and boundaries
for resuming a saved context. Then run `make native`. Under
`scenarios/native-execution/`, compare `com1.bin` with `qmp.jsonl`.
The [PAGES check](../../test/q35/execution/check_multipage.py) walks
the live root, compares every mapped user byte and observes retirement
after BREAK. See [the worked layout](../../hal/docs/user.md#map-a-larger-image).
The [LAYOUT check](../../test/q35/execution/check_program_image.py)
enters the second code page, expects exit 42, compares the exported
file and checks that the free balance returns. The separate serial
and VGA stack tests still force one-page reuse under pressure.

## Interrupt a recursive C program

This Core-only check qualifies the launch path without an external tool.
Use [the compiler test](compiler.md) separately to translate C. The
[host admission tests](../../test/host/test_compiler.py) in `make test` and `make regression`
exercise missing and mismatched artifacts without a Buildchain checkout.

Run `make native` or `make regression` and inspect `arena-serial` and
`arena-vga` under each Q35 suite's `scenarios/`. The [test](../../test/q35/execution/check_arena.py)
loads the [same ARENA and TINY programs](guest-programs.md#build-the-recursive-arena-guest)
and deterministic source as the manual example. It uses the shorter
names SRC and BIN and limits the first log to exactly six bytes.

1. Read `arena.json` for the image, input and result hashes, the first
   run's peak, its command-to-prompt time and the saved registers.
   Upload, export and the later pressure tests fall outside this time.
   The first run's 1,024 eight-byte reads, EOF check, 2,048 eight-byte
   writes and six single-byte log writes use the existing stream gate.
2. Follow `qmp.jsonl` and `com1.bin`. QMP freezes the emulator for a
   coherent walk of the live tables and a byte comparison, including
   MDLP. The host resumes the emulator before sending serial BREAK.
   A prefix of marked arena pages shows where the timer interrupted
   computation. Subsequent BREAKs follow the first visible input and
   output bytes. The input count is the prefix already in the arena.
   One more transfer can be waiting in registers. Both the resumed
   and uninterrupted exports must match the independent expectation.
3. Holding every other frame forces the next launch onto the identical
   physical pages. Check the absent old log grant, cleared deep stack,
   zero tail, and the incomplete prefix retained after abort. The test
   then shortens each destination independently. COUNT reads the full
   result with a truncated log. A copy with a one-page stack reaches
   its guard during recursion. A separate fixture verifies that an
   unsafe continuation preserves all four pins until abort.
4. Compare [the refusal and retry](guest-programs.md#retry-a-refused-launch)
   with the final COM1 exchange. The [host layout test](../../hal/test/cpu/x86_64/test_layout.c)
   withholds the final leaf and checks the partial directory. The
   [Process test](../../microkernel/test/test_process.c) checks the charge,
   CPU hold and backing on late refusal. The [Monitor test](../../monitor/test/test_target.c)
   checks both pins and reuses the two empty writers. These injected
   failures run on the host only.

## How to check program diagnostics

`make native` runs the [MIX walkthrough](../../monitor/docs/program.md#keeping-diagnostics-separate)
on the disposable guest. The [program checks](../../test/q35/execution/check_program_image.py)
compare the two exported files byte for byte and save the verified console
in `scenarios/native-execution/diagnostics.png`. A short writer in either position exercises
`dump`. A separate producer ignores a failed diagnostic write and exits zero.

To inspect the grants while the program is still running, the checks
use a loop with the same launch arguments. QMP reads RDI, RSI and the launch
page through the active page tables, including unused slots after reuse.
The checks interrupt that loop with BREAK and release it with `abort`.

## How to check a chain of tools

`make programs` uses [build_programs.py](../../tools/build/build_programs.py) to build
the [ordinary C tools](guest-programs.md) separately from
the boot image. Both `make native` and `make test` do this automatically.
The [stream checks](../../test/q35/execution/check_streams.py) boot a fresh Q35 guest, upload
the executables over COM1 and run two copies in succession before
exporting either result. The host compares the source and both results
with the original bytes.

In the Q35 evidence directory, see `scenarios/program-streams/completion.log` for the producer plans, launch replies and
byte comparisons. In the three-byte output, two-byte log case, expect
`Diagnostics incomplete` followed by exit 0. The host saves `00 80 FF`,
interrupts the diagnostic dump and retries it for `52 75`. A subsequent
reader accepts only the artifact. The [suspension checks](guest-programs.md#exercise-the-failure-paths)
also compare the framebuffer with COM1 after a keyboard continuation.

## How to check native reads

Run `make test-route` for the host checks. [HAL's firmware route test](../../hal/test/firmware/uefi/test_route.c)
checks the UEFI path parser. [The driver namespace test](../../drivers/test/test_namespace.c)
checks the NVMe replies. [The monitor disk test](../../monitor/test/test_disk.c)
checks publication against expected boot identity. [The combined test](../../test/host/test_boot_disk.c)
takes the parsed route through the post-retirement publication check.

`make native` runs a negative boot without NX and a VGA boot with process
tests, two interruptions of an uploaded loop and driver teardown checks.
See `scenarios/native-execution/process.png` and `scenarios/native-execution/read.png`. The [host](../../test/q35/storage/check_storage.py)
compares every byte from `read 0`, `read 1`, `read 2048` and `read 135167` against
the same in-memory disk used to start the guest. Each success transfers
34 sectors of 512 bytes, covering the header, all 32 sectors of the
partition array and the requested block. The independent alternate
fixture selects namespace 7 and partition 7. It moves the primary array
to LBA 8 and the ESP to LBA 4096 and changes both GUIDs and the serial.
The first out-of-range block must cause zero media reads.

For the final test QMP adds an empty overlay to the temporary drive.
Change its backing to a second read-only copy with a different disk GUID
and recomputed primary and backup header CRCs. The same running guest
must reject the next result. Repeat in a fresh guest with an unchanged
disk GUID and a damaged entry array. Check write and discard counters above the
snapshot throughout. Comparing only the original host file would miss
writes absorbed by the snapshot.

## Follow a moved endpoint

`make test` also boots the same disk with NVMe in slot 3, VGA in slot 4,
then both changes together. [QMP and ECAM](../../test/q35/startup/check_guest.py) identify the
endpoints independently. [Trace events](../../test/q35/storage/check_dma.py) must name the
moved requester for both the successful transfer and the denied writes.
During a driver stop the host [walks the context table](../../test/q35/storage/check_driver_dma.py)
and requires exactly one present requester. The default slot has no
grant after the move. Check the `PCI` lines after BREAK, native reads and
`go`. An extra NVMe function or a PCIe bridge must reset before the prompt.

### Capture a raw GO refusal

The [GO observer](../../test/q35/monitor/check_billy.py) requires the
exact next bytes on COM1. The standalone and moved checks expect `!`.
The two [hand-entered examples](../../monitor/docs/billy.md#reproduce-the-evidence)
expect `BILLY` or `SILLY`. A wrong byte fails the attempt immediately.
When those bytes begin a possible `\r\nSTOP  `, the observer keeps reading
the same stream through the first final CR LF, using the remainder of
the original five seconds. It saves at most 255 reason bytes in a complete
diagnostic. EOF, timeout, an invalid prefix or an oversized reason leaves
a failed attempt with the observed prefix. There is no search for a later
marker or second command. Successful payloads still need the halted CPU,
expected register and mapping state, quiet devices and no trailing bytes.

Keep the **first** scenario's `result.json`, `com1.bin`, `launch.json`,
`qmp.jsonl` and any trace with the enclosing report and console log.
Record the scenario and PCI options, engine, firmware pair, EFI and disk
hashes. A complete stop from another run cannot supply missing digits.
The [native ABI test](../../test/q35/execution/check_abi.py) expects its
own reply and reset and already collects the entire terminal stream.

Read the [HAL decision](../../hal/board/q35/interrupt/apic.c) in order.
The CPU masks ordinary interrupts. The board verifies the console routes,
masks all I/O APIC pins, cancels the timer and masks the other local inputs.
Then it checks in-flight delivery before sampling the timer, routes and
local APIC banks. A busy snapshot takes the terminal stop before the UART
disable and scratch jump. It gives no authority to clear a vector or retry.

| Field | Interpretation |
| --- | --- |
| `delivery` | First pin still delivering, in hex, or `none` at the scan. A pin number is distinct from a CPU vector. |
| `ISR`, `IRR` | In service and awaiting service respectively. Each reports `none` or the nonempty bank mask, first bank, full 32-bit word, first vector and source label. |
| `timer` | LVT, initial count and current count. `00010050:00000000:00000000` means vector `0x50` masked with both counts zero. |
| `UART`, `KEY` | Expected route, observed low word and observed destination. Bit 16 masks a route. An unused route can report three zeros. |
| `polling` | Whether the console returned control to the editor with edge routing restored. |

In the [complete native-abi observation](https://github.com/Mega-DOS/Core/issues/64#issuecomment-8237304259),
delivery and ISR were clear. IRR `04:2:00000010:44:UART` means bank 2,
bit 4, vector `0x44`. The UART route was masked and polling was active.
That snapshot cannot date the edge. The separate `moved-1-2` capture
ended at `IRR 04:2:000`. Its vector is unknown.

Run `python3 -B -m unittest test.host.test_refusal.GoMarker` for split
diagnostics, deadlines, truncation and exact markers. Run `make test-apic`
for [injected delivery, IRR, ISR and idle states](../../hal/test/board/q35/test_apic.c).
Neither test delivers a live interrupt.

### Trace the decision on Q35

Use the [pinned engines and both OVMF pairs](../tools/qemu.md#full-comparison).
For each combination, run [`check_go`](../../test/q35/monitor/check_billy.py)
on a fresh serial guest, then [`check_moved`](../../test/q35/storage/check_variants.py)
on its four layouts. Keep BREAK, driver teardown and all four reads.
Give each guest a private evidence directory. Use `-D` with a fresh file
for standalone GO and reuse the existing trace file for a moved layout.
Just before forwarding the single `go` line to `port.operator`, enable
these QEMU events through the same QMP connection in the diagnostic run.

```python
for event in (
    "ioapic_set_irq", "ioapic_mem_read", "ioapic_mem_write",
    "ioapic_eoi_broadcast", "apic_deliver_irq", "apic_local_deliver",
    "apic_register_read", "apic_register_write", "serial_read",
):
    port.execute("trace-event-set-state", name=event, enable=True)
```

Locate pin 4 assertions and deliveries of vector 68 (decimal). Compare
them with writes to local APIC register `0x0b` (EOI), the UART data read
of CR, the mask of I/O APIC register `0x18` and the final scans. EOI
carries no vector number. The [input loop](../../hal/board/q35/console/serial.c)
can poll data before the next interrupt handler runs. Masking an edge
route cannot recall an accepted interrupt.

On Core `de52aab` with this observer, two rounds passed all 40 attempts.
All had an EOI between the last UART delivery and CR. The route was then
masked, the timer cancelled, all 24 delivery checks clear and all ISR
and IRR words zero. Eight runs showed two deliveries with a read of
`o` between them and no intervening EOI. Twelve additional standalone
runs with `exec_tb` tracing also passed. Seven showed the same sequence
without an intervening console IRQ entry. Counting deliveries alone
cannot establish retirement. Tracing affects timing and these controls
cannot establish the order on a previous stop.

A separate [#64](https://github.com/Mega-DOS/Core/issues/64) run added
`memory_region_ops_read` and `memory_region_ops_write` to the nine events
above. Ten standalone launches per engine and pair gave **39 passes and
one terminal refusal**. In the third QEMU 11.2.0 reference OVMF launch
the guest read the last digit of `go 38f041` after its last EOI. Pin 4
then rose and QEMU delivered edge vector `0x44`. The guest polled CR
from `0x3f8` without another EOI. It verified the live route (`0x44`),
masked it (`0x10000`) and cancelled the timer.

All pins had finished delivering and ISR was empty. The local APIC read
at `0xfee00220` returned `0x10`. The first COM1 byte was CR and the full
185-byte stop reported the pending UART vector and polling mode. There
was no UART disable or `!`. In the other 39 launches, EOI followed the
last delivery before CR, the banks were clear and UART disable preceded
`!`. This identifies a final input edge outstanding at shutdown in this
attempt. It does not date the earlier stops or establish a safe way to
retire the vector.

The first ordinary six-suite comparison failed on `moved-1-2` with
QEMU 11.2.0 and reference OVMF and on `moved-3-4` with QEMU 10.0.12 and
UTM OVMF. In both cases BREAK, driver teardown and the four reads had
passed. The observer retained CR as the first mismatch and the full
stop, including IRR vector `0x44` and a masked keyboard route
(`00000041:00010000:00000000`). The normal device traces lack the APIC
events needed to time those deliveries. Both failures are separate from
the earlier truncated observation with UTM firmware.

A fresh comparison passed all six suites with matching input identities.
Keep the first comparison failed. The two comparisons took 633 and 662
seconds respectively, excluding host preparation. The 40 layout checks,
12 CPU traces and 40 memory traces took 252, 21 and 69 seconds of guest
test time. All Q35 runs used the pinned firmware and machine, one Nehalem
CPU, TCG, 128 MiB and the same EFI and starting disk for these cases.

| Input | SHA-256 |
| --- | --- |
| Monitor EFI | `68dc14b4c2bbb57c25ef02d6812153c5214bf49ea66dbee3c558268fa325cd58` |
| Starting disk | `fe5943a68b38baddbf254ef46d61cf670e203da30abbd8679a5260e68ee7fd8f` |

### When the final input can retire

The normal [console handler](../../hal/board/q35/console/serial.c) can
acknowledge an interrupt the CPU has accepted during the input wait.
**There is no established way to retire a still-pending vector at GO.**
The [Intel SDM, Vol. 3A, §§12.8.4–5](https://cdrdv2-public.intel.com/835754/253668-sdm-vol-3a.pdf#page=423)
describes the transition from IRR to ISR. An EOI completes in-service
work. It cannot acknowledge an IRR bit.
The [idle wait](../../hal/include/private/cpu/x86_64/cpu.h) enables
interrupts and halts. It neither selects a source nor bounds the wait
after shutdown masks the sources and cancels the timer.

The [stop record](../../hal/include/private/q35/apic.h) has no byte
identity, edge count or arrival time. Received data and line status
share the UART route. A final CR and another UART event can leave the
same bit set. Even polling mode, an empty ISR and a masked route cannot
distinguish those histories. Never infer a safe handoff from the vector
label. A future change would need to prove the origin and exclude late
and mixed requests, bound service and stack use, then repeat the whole
quiescence check with interrupts masked. The present decision stays
terminal whenever delivery, ISR or IRR is busy.

After masking, [`refuse_pending`](../../hal/board/q35/interrupt/apic.c)
checks at most 24 delivery words on this machine, three timer registers,
two words per bound console route and eight banks each of ISR and IRR.
All 60 traces below showed one such scan, 45 reads for serial alone or
47 with keyboard. Only the clear path disabled the UART, read back zero
and cleared the receive FIFO before the [bounded transmitter wait](../../hal/include/private/q35/uart_io.h).
These counts bound operations on the pinned model. Device latency can vary.

On Core `a323499`, repeat standalone GO and the four moved layouts with
both memory events and `exec_tb` enabled together. Use the same EFI and
disk digests above.
Locate `irq_entry` in that link's map (`0x106cf5` here). It serves both
console inputs. Compare the last digit, pin 4 rise, message write
(`0x44` to `0xfee00000`), delivery, handler entry, UART interrupt ID,
EOI at `0xfee000b0`, CR and route mask in trace order.

| Group | Guest test time | Passes | Terminal stops |
| --- | ---: | ---: | --- |
| Two rounds | 255 s | 37 | QEMU 10 reference `moved-3-4`, QEMU 10 UTM `moved-3-2`, QEMU 11 UTM `moved-1-2` |
| One fresh round | 129 s | 18 | QEMU 10 `moved-3-2` on both pairs |

All five stops followed BREAK, teardown and the four reads. Between
the last digit and CR each showed the edge and no handler or EOI.
All five retained the full 185-byte refusal, including IRR bank 2
word `0x10`. Of 55 successes, 54 showed one handler entry after the
last delivery and one EOI before CR. One showed two handler entries
around the final delivery. Its exact pairing remains unknown. Tracing
affects timing. Each stop remains failed even if another launch passes.

Run `make test-apic` and `python3 -B -m unittest test.host.test_refusal`.
The [host samples](../../hal/test/board/q35/test_apic.c) combine the UART
request with every ISR and IRR position, including reserved positions as
malformed input. After GO the [QMP check](../../test/q35/startup/check_apic.py)
requires all 24 mask-only pin entries, empty I/O and remote request
rows, masked legacy PICs with no service in progress, all six local
masks, a stopped timer and empty local ISR and IRR. Masked legacy
requests may remain latched. A duplicate or incomplete observation
fails that check even after the expected marker. The host observation
comes too late to authorize a guest transfer.

### Can GO service one last console request?

**Keep service in the ordinary input wait. Once the monitor commits to
GO, keep ordinary interrupts disabled.** On this Q35 implementation a
pending console vector cannot be identified as the request for the
terminating byte. Do not open a service window, issue an extra EOI or
retry a busy scan. Keep the [one-way stop](../../hal/docs/README.md#what-go-leaves-running)
for delivery in progress, any ISR or IRR bit or a failed check.

#### Which byte raised the request?

Count pin 4 edges, message writes and vector 68 deliveries **after the
last physical EOI**, through the read of CR. The five stopped traces
above retained the following histories. Each ended with the same 185
bytes and only bit 4 set in IRR bank 2.

| Group | Engine and firmware | Layout | Deliveries | Bytes polled after EOI |
| --- | --- | --- | ---: | --- |
| First | 10 reference | `moved-3-4` | 1 | `1`, CR |
| First | 10 UTM | `moved-3-2` | 1 | `1`, CR |
| First | 11 UTM | `moved-1-2` | 2 | `41`, CR |
| Second | 10 reference | `moved-3-2` | 1 | `1`, CR |
| Second | 10 UTM | `moved-3-2` | 3 | `041`, CR |

The two UTM `moved-3-2` runs had byte-identical COM1 transcripts.
The first and third rows both had six handler entries with UART
interrupt ID `0xc4` during the command. Neither the transcript nor
that counter identifies the pending work.

For an **injected** counterexample, drive the [input loop](../../hal/board/q35/console/serial.c)
on the host with a simulated FIFO, CPU wake and APIC. Group the four
bytes `0`, `4`, `1` and CR into bursts. Wake the CPU on the first burst
only. Each refill of the empty FIFO before the next poll raises another
edge with IF clear. Splitting at any subset of the three gaps gives
eight schedules. All gave the same reads and one counter increment.
One burst left no request. The other seven schedules left the same
UART bit, including three where CR raised no edge. Even interrupt ID
`0xc1` and line status `0x60` after CR only describe the device at
that read. The five real stops all showed an edge before CR.

#### How many handlers can one wait admit?

On Core `4feeb13` the [interrupt gate](../../hal/cpu/x86_64/protection.c)
clears IF and [IRETQ restores it](https://cdrdv2-public.intel.com/835754/253668-sdm-vol-3a.pdf#page=215).
A second interrupt can enter before the resumed `CLI`. In one QEMU 10
serial control the CPU took vector `0x44`, a second delivery arrived
inside the handler, and both handlers read `0xc4` and issued an EOI
before the single CR read. Both saved the same return PC `0x102094`
and stack pointer `0x175e20`. QEMU 11 showed ten deliveries and nine
CPU acceptances in its serial control. Both produced exactly `!`.

To distinguish acceptance from delivery, run one fresh guest per case
on each engine with reference OVMF, standard VGA and the image above.
Enable HMP `log int` before the trace events above, including `exec_tb`
and both memory events. Match `Servicing hardware INT` and the saved
CPU frame to `irq_entry`, IIR, EOI, the return PC and the actual data
read. Use [the existing GO checks](../../test/q35/monitor/check_billy.py).
Compare ordinary serial submission with the same command entered using
[`type_keys`](../../tools/console/keyboard.py) and a single Return
key-down. Start tracing after the keyboard draft. Both keyboard controls
took vector `0x41` at the same stub, read `0xc1` and consumed scan
code `0x1c`. The QEMU 10 bad-UART control also read `0xc1` on a
serial interrupt. Both bad-UART controls passed the controller scan
and then stopped at `GO UART` on the injected line-control mismatch.
These are timing-sensitive diagnostics. Keep the five-second marker
deadline and every failure.

#### What is bounded?

On the two edge routes a normal handler reads IIR once, optionally
reads line status and line control, and writes one EOI. The direct
monitor wait holds 480 bytes. The [checked link](../../hal/tools/x86_stack.py)
charges up to 263 more for one interrupt including alignment and
hardware saves. Sequential entries reuse the stack. The conservative
kernel peak is 2,087 of 16,384 bytes. This bounds space on that link.
The wait has no service quota or guaranteed wake time. The user slice
timer supplies neither at GO. The [fatal exception stacks](../../hal/docs/README.md#where-the-cpu-goes-on-a-fault)
are separate. This calculation covers the existing Stage 0 link only.

Masking first would still leave the byte identity unresolved. Before
[#54](https://github.com/Mega-DOS/Core/issues/54) or
[#58](https://github.com/Mega-DOS/Core/issues/58) can rely on a new
service step, it must establish which work it owns, exclude late, mixed
and unknown work, and bound both service and overlapping stacks. After any
service it must start the **whole** check again with IF clear, including
route verification, masks, timer cancellation, legacy masks, delivery
before ISR and IRR, UART shutdown and the remaining device and mapping
checks. The [APIC test](../../hal/test/board/q35/test_apic.c) injects
another request during service and a new delivery after an idle sample.
An earlier idle result cannot authorize transfer.

### Check service before the editor

For [Core #119](https://github.com/Mega-DOS/Core/issues/119) keep the
three [integration stops](https://github.com/Mega-DOS/Core/issues/119#issuecomment-8265867817)
separate from the five traced stops above. The first serial matrix
lost `!` on two moved layouts. The second lost `B` in the patched
program. All three reported pending vector `0x44`. The ordinary
traces cannot date its arrival.

Run `make test-console test-apic test-keys`. In the
[port schedule](../../hal/test/board/q35/test_uart_io.c), deliver
`1` and CR in one burst, across an EOI and during the first data read.
The old ordering can publish CR with IRR bank 2 still at `0x10` on
the split input. Check the actual [receiver](../../hal/include/private/q35/receiver.h)
with the second edge suppressed, latched or deferred until rearm.
Check a filtered scan, mixed Return and LF, an overrun, BREAK with NUL
and 1,024 continuous turns. The [bank tests](../../hal/test/board/q35/test_apic.c)
inject every interrupt position. These are host controls.

On each engine and firmware pair repeat [the five traced launches](#trace-the-decision-on-q35).
Include the two memory events, `exec_tb` and HMP `log int`.
Compare the host command with physical COM1 data reads. Check both
routes held through each read, all 24 delivery words before the eight
ISR and eight IRR words, and a fresh scan after the read. Match CPU
acceptances to the linked `irq_entry`, the actual ISR bit and EOI.
Check the timer is stopped before rearming edges. The final CR must
still lead to a separate full shutdown with IF clear, exact `!` within
five seconds, the expected halted PC and the independent device and
mapping checks. Run the standard invalid GO, takeover, RUN, BREAK,
LOAD, SAVE and reconnect scenarios in the [full comparison](../tools/qemu.md#full-comparison).

Two timing controls matter. Reopening edges before reading DATA let
a delivery overtake 13 of 200 reads despite all 20 correct markers.
Holding through DATA removed that observation on EFI `528e2fda`.
But leaving the routes masked at startup let an immediate `status`
report zero COM1 interrupts on all four Q35 profiles. Arm the routes
before the prompt. Trace the first `status` in `billy-patch` and check
delivery and EOI before the first data read.

On EFI `913d1624` that startup check passed on all four profiles.
The 20 GO traces showed 27 CPU acceptances and 27 EOIs. Seven of
200 reads began with a latched request. On QEMU 10 with UTM firmware
and `moved-3-4`, one of those reads was CR. IRR bank 2 held `0x10`
under both masks, then the CPU took vector `0x44`. The ISR bit, EOI
and empty banks preceded the read. No delivery remained outstanding
at any of the 200 data reads. On four separate boots send the address,
confirm the CPU halted with empty banks, then send only CR. All four
showed a delivery, handler and EOI between the last digit and the CR
read. No count establishes which byte raised a request.

On that link an editor wait used at most 560 bytes and a frame wait
784. One interrupt including alignment and hardware saves adds 311.
The interrupt gate keeps IF clear. Successive entries reuse those
bytes. The first handler holds both pins before EOI, allowing at most
one additional latched request per bound pin. An excess entry stops.
The kernel peak was 2,135 of 16,384 bytes. The tagged slot uses eight
bytes within the stack allowance. The phase, three counters or bitmaps
and timing flag occupy 17 bytes of static fields before alignment.

The ordinary handover uses the idle [masked local countdown](../../hal/board/q35/interrupt/apic.c)
once, from first input service through slot capture and the final scan.
Require a decreasing, nonzero count within 16,777,216 ticks at divide
16. The 200 traced turns consumed 75,187 to 472,562 ticks. The user timer
retains its own countdown during RUN. This bounds accepted service
in APIC ticks on a progressing machine. A masked timer cannot rescue
a wedged CPU or provide a host wall-clock guarantee. Idle sleep may
last indefinitely. For already latched work the CPU must be eligible
to take it on the next normal wait. Keep the operator deadline and
report missing replies even if a separate control passes.

Keep the QEMU 10 reference upload timeout on `528e2fda` open. The BOOT
upload recorded 24 acknowledgements including the header, then none
for record 23 within five seconds. The guest state at expiry is
unknown. In a new disposable guest, enable UART reads for that record
only. All 1,556 bytes on the wire matched and the 95,744-byte file
round-tripped. That control cannot explain the first missing reply.

## Change the NVMe register placement

Run `make test-windows` for synthetic [BAR masks](../../hal/test/board/q35/test_bar.c),
[capabilities](../../hal/test/board/q35/test_msix.c) and [translation conflicts](../../hal/test/cpu/x86_64/test_window.c).
The last PCI run in `make test` sets `opt/ovmf/X-PciMmio64Mb` to 16384
and `nvme.msix_qsize` to 513. Check the `BAR` line against the preceding
runs. The assigned address must move, the size must grow and the
[QMP checks](../../test/q35/storage/check_driver_dma.py) must still find just two device
pages in the driver window. Read the [grant rules](../../hal/docs/driver-dma.md)
before changing the supported hardware.

## How to check DMA isolation

Run `make dma` from Core. `make test` includes cold isolation, a live root change, five capability refusal scenarios, and the alternate-serial storage scenario.
Use the [normal firmware and toolchain](../README.md#run-the-monitor).
The reference run used QEMU 10.0.12 with its text trace backend,
`pc-q35-10.0`, TCG, one Nehalem CPU, 128 MiB RAM, Intel IOMMU and NVMe
at `00:01.0`. The runner prints the version and hashes of the image,
disk and firmware. Every boot uses a private disk snapshot.

QEMU may print a permission error and a message about fault compression.
Each denied 4 KiB write can produce many smaller faults. Expect two
denied commands. Check the [saved records](../../hal/docs/dma.md) for
their pages and requester. An emulator warning alone cannot pass the test.

Run `make test-console` for the [firmware resource cases](../../hal/test/board/q35/test_resources.c)
and a [scripted UART](../../hal/test/board/q35/test_uart_io.c). A stuck transmitter
must time out. On Q35 the [host adapter](../../tools/qemu/q35.py) verifies the serial
I/O range in QMP before using the scratch register. A checksummed SPCR
pointing at COM2 must stop the guest before the first prompt.

Run `make test-cpu` and `make test-windows` for
[processor refusals](../../hal/test/cpu/x86_64/test_capabilities.c) and narrow
[physical windows](../../hal/test/cpu/x86_64/test_window.c). These fixtures
supply register values. Q35 executes the real instructions and the
[guest checks](../../test/q35/startup/check_guest.py) read CR0, CR4 and EFER through QMP.
Alongside Nehalem, Westmere runs the protected exit, fault and timer
tests. The five capability refusal scenarios separately hide NX, CLFLUSH, SEP, SYSCALL
and SSE2. Each trace must show firmware Identify and no native NVMe
retirement, VT-d register writes, translations or faults.

Run `make test-apic` for [alternate wiring](../../hal/test/board/q35/test_madt.c)
and [controller checks](../../hal/test/board/q35/test_apic.c). The [QMP checks](../../test/q35/startup/check_apic.py)
compare the firmware records with the guest page tables and the controllers
at the prompt. Watch the active timer during a spinner, then check that `go`
leaves every input masked with no pending vectors or countdown. The
[stale tick check](../../hal/test/cpu/x86_64/test_switch.py) also tests the assembly guard. In
long mode, five hardware words, worst-case alignment and one saved RAX
cost at most 63 bytes on the interrupted kernel stack.

Run `make test-remapping` for [DMAR routing](../../hal/test/board/q35/test_dmar.c)
and [register layout](../../hal/test/board/q35/test_vtd.c) fixtures. These cover
relocation, reservations, ambiguous scopes and unsafe offsets. Live
machines can agree on one address while the host tests exercise others.

The [host check](../../test/q35/storage/check_dma.py) compares three observations.

1. Read `status` over COM1 and compare the framebuffer with that transcript.
   See `scenarios/dma-isolation/dma.png`.
2. Through QMP, [find the remapper](../../test/q35/startup/check_guest.py) by its
   `intel_iommu` memory region. Derive the two offsets from its registers
   and compare all three numbers with the guest's report. Inspect the
   retired queue entries, both marker pages,
   the controller, the root table and invalidation results. The device
   must be offline with bus mastering off and translation still enabled.
3. Open `scenarios/dma-isolation/dma.trace` at `vtd_dmar_enable enable 1`. Earlier Identify
   commands belong to OVMF. Check which translations QEMU used, the
   three Identify commands, each fault and its acknowledgement, and the invalidation
   between the second and third commands. The parser expects the pinned
   QEMU event names and text format.

For [the live takeover](../../hal/docs/dma.md#change-roots-after-a-read)
compare `scenarios/dma-takeover/takeover.trace` with COM1 and QMP. Require
an exact sector read, idle controller and empty old root. Check the ordered
global drains around the root write and set-root command, with translation
enabled throughout. The new root has to support the three Identify commands.
Compare both fault destinations and all 8,192 marker bytes. Check both
empty root pages and the retired CPU and device views after the halt.
The [host refusals](../../hal/test/board/q35/test_takeover.c) use simulated
registers for bad requester, root and transition observations.

Then boot without the IOMMU, with `dma-translation=off`, with a device
translation cache and with scalable mode. The
[version-specific checks](../tools/qemu.md#compare-qemu-10-and-11) add
`dma-drain=off` on QEMU 10 or `caching-mode=on` on QEMU 11. Each must
report its specific `STOP` over COM1 and reset without a monitor banner or
prompt. The runner treats a timeout or emulator startup failure as a failed
test.

Changing the serial by itself is valid. The alternate storage boot repeats
all three DMA checks with a 20-byte serial. The [storage checks](../../test/q35/storage/check_storage.py)
then compare reads against the host and replace the running default
guest's backing with a changed disk GUID and a corrupted GPT entry array
in turn. Each replacement must name the conflict (disk GUID or invalid primary GPT) with no
data, writes or discards.

## How to check the display

`make test` removes COM1 twice. With VGA, the [pixel check](../../test/q35/monitor/check_screen.py)
requires the complete missing-console message on the dark red screen
in `scenarios/no-com1-vga/no-serial.png`. Without VGA, the CPU must still stop. Both
tests check for a masked halt in the actual EFI image through QMP and
reject a reset, timeout or firmware wait.

Run `make display` to attach the standard VGA device in slot 2.
[The runner](../../tools/qemu/q35.py) reads COM1 until the native prompt, then
[`capture`](../../tools/console/screen.py) asks QEMU for a screen dump on the private
socket. It saves the RGB pixels as `.build/live.png` at every prompt.
Reopen the image after a command if your viewer caches it. The emulator
stays headless. `make run` keeps the original serial-only fixture.

`make test` boots the same disk with several hardware configurations. The serial boot still takes
a deliberate NMI. An unexpected USB controller still stops startup.
The standard-VGA scenario adds 16 MiB VGA. The unsupported-window scenario gives the same adapter an
8 MiB window. For these two scenarios the
[page-table walk](../../test/q35/startup/check_guest.py) gets the device address from QEMU
and checks exactly which pages the CPU can reach.

On the supported boot, [check_screen.py](../../test/q35/monitor/check_screen.py) reconstructs
the text from the serial replies plus the submitted commands. It uses
the same glyph definitions and independently computes positions, colors,
scrolling and the cursor. Every RGB pixel must match at the initial prompt,
before `map`, after it scrolls and after another `help`. The test saves all
four captures in `scenarios/vga-startup/` and checks the [first lit dot](../../executive/docs/README.md#how-do-you-draw-a-star)
directly in video memory. Both 1280 × 800 and 800 × 600 have independent
[worked layouts](../../executive/docs/README.md#how-do-you-draw-a-star).
The test reads depth, stride and dimensions from the Bochs VGA interface
via QMP. It cross-checks the PCI windows against the QEMU memory tree.
To run with UTM's installed pair, use the `fw` path in [QEMU host preparation](../tools/qemu.md#prepare-the-host)
and run `make test Q35_ARGS="--code $fw/edk2-x86_64-code.fd --vars $fw/edk2-i386-vars.fd"`.

## How to keep the demo guest on COM1

Run `make artifacts Q35_ARGS=--serial` or `make recovery Q35_ARGS=--serial`.
The checks still use the headless framebuffer. Once they pass, the runner
requests `buffers` over COM1 and leaves the same guest at the prompt.
No graphical desktop is needed. Type `:quit` to exit.
For a fresh serial guest with an empty inventory, run `make run`.

The framebuffer captures test the guest's pixels. They cannot tell you
whether a separate host window successfully displayed those pixels.

## How the framebuffer reaches the Mac

The guest writes pixels into video RAM. [`capture`](../../tools/console/screen.py) asks
QEMU over QMP for a screen dump in a temporary file. The PPM header gives
the dimensions. Each pixel follows as three bytes, red, green and blue.
There are no character codes, fonts or cursor instructions in that data.

On macOS, [`MacView`](../../tools/console/window.py) uses the host Clang to build
[`mac_view.m`](../../tools/console/mac_view.m) as `.build/md-screen`. The viewer is a
separate AppKit process. Its two pipes are private to the host.

- Python sends `F`, two big-endian 32-bit dimensions (width then height)
  and exactly three bytes per pixel. Between images, `B` and `R` switch
  the title between a busy transfer and the normal ready state.
- A background reader assembles a full frame before handing it to
  AppKit's main thread. The view keeps that image for redraws. Nearest
  neighbor scaling keeps the guest's bitmap font sharp on Retina.
- AppKit sends ASCII keys back to Python. Only Python talks to QEMU,
  so the [PS/2 path](../../tools/console/keyboard.py) is shared with the headless tests.

To check presentation, run `make keyboard` and look for the banner in
the actual window. Type `help` there, then `status` in the terminal.
Both replies should appear in both places. A successful headless pixel
comparison alone cannot detect a blank host window.

## How to try the keyboard

`make keyboard` opens a [desktop window](../../tools/console/window.py). On macOS it uses
AppKit. Other hosts use Python's `tkinter`. The emulator still uses
`-display none`. The window sends [key events](../../tools/console/keyboard.py) to
QEMU over the same private socket and reads the actual screen pixels
back. It never draws a letter of its own. The terminal remains available
for COM1 commands and the host controls `:break` and `:quit`.

In the window, type `HeLp`. The draft should show exactly those letters.
Return gives `Unknown command or arguments. Try help`. Now type `helx`,
Backspace, `p` and Return to get the command list.
The host maps each printable character to a US key and optional Shift.
QEMU's [input-send-event](https://www.qemu.org/docs/master/interop/qemu-qmp-ref.html#command-input-send-event)
delivers presses and releases. The guest must handle the resulting
[PS/2 interrupts](../../hal/docs/README.md#how-the-keyboard-wakes-the-cpu),
select the right line buffer, erase the `x` and paint the `p`.

`make test` runs the [keyboard checks](../../test/q35/monitor/check_keyboard.py)
without opening a window. Look at `scenarios/keyboard-manual/case-draft.png` for `HeLp`.
Compare `scenarios/keyboard-manual/typo.png` and `scenarios/keyboard-manual/edited.png`
to see the change before Return. The test waits for the expected pixels
because an unfinished line produces no serial reply. See `draft-scroll.png`
for the local draft after `map` and `shared-replies.png` for the reverse
case with a serial draft interrupted by local `help`. It also tries to
assemble a scratch write from two different devices and reads guest
memory directly to check the result. The [buffer checks](#how-to-check-buffer-storage) follow on fresh boots.

Run `make test-keys` for the [scan-code checks](../../hal/test/input/test_keys.c)
alone. These exercise modifier releases, extended keys, Pause and errors
using host arrays.

## How to check buffer storage

Run `make test-buffers` for the [host tests](../../monitor/test/test_buffers.c).
They keep one page live while reusing every other page, read back the
bytes and try an expired ID after reusing its name and storage.

`make test` [operates the buffers](../../test/q35/monitor/check_buffers.py) from the keyboard
and COM1. `make regression` repeats the exercise with both OVMF pairs.
Look for the `CASE` lines in `.build/regression/<run>/q35/console.log` and
`.build/regression/<run>/q35-utm/console.log`. The screen capture is `scenarios/named-buffers/buffers.png`.

| Input | Observation |
| --- | --- |
| Keyboard `create source 64K`, COM1 `create SOURCE 1M` | `buffers` lists two empty slots with capacities 65,536 and 1,048,576. Free RAM falls from 2,097,152 to 983,040 bytes. |
| Keyboard `put source 42494c4c59`, COM1 `load SOURCE` with bytes `00` through `FF` | Both are `COMPLETE`. Keyboard `peek SOURCE fF` gives `SOURCE +FF  FF`. The five bytes in `source` still spell `BILLY`. |
| `create source 64K` again, then `create bad 17592186044417M` | `Buffer already exists`, then `Invalid buffer capacity`. After each refusal the entire `buffers` reply matches, including free RAM. |
| `DROP source`, `DrOp SOURCE`, `load source FRAMES`, `drop Source` | The first three fail as unknown commands or arguments. The last reports `No such buffer`. Neither reservation changes. |
| COM1 `save source frames`, then `save SOURCE frames` | Host files match `BILLY` and all 256 byte values respectively. The host uses a fresh temporary directory for each export so its own case rules cannot merge them. |
| `drop source`, `peek SOURCE FF`, `peek source 0` | Free RAM rises to 1,048,576 bytes. The first read still gives `FF`. The second reports `No such buffer`. |

A temporary QEMU memory snapshot locates the five-byte result inside the image.
The test checks that physical writes to that address fail, then drops
the buffer and reads the released pages back as zeroes. It leaves another
buffer live when QEMU exits. The next boot starts a fresh guest
without the i8042 controller and verifies an empty inventory, the full
2 MiB pool, serial control and VGA output.

### How to check `exam`

The buffer boot also compares [`exam`](../../monitor/docs/operator.md#examine-memory)
with known bytes and saves `scenarios/named-buffers/exam-scratch.png`. It checks the final
scratch byte and both invalid neighboring addresses. The [artifact
boot](../../test/q35/monitor/check_artifacts.py) saves `scenarios/com1-artifacts/exam.png` after displaying
a page crossing, an interrupted prefix and the boot image. Both compare
the text on COM1 and the actual framebuffer. Look for the literal star
in `exam ALL 2A` and the separate prompt after the last row.

## How to replace a broken connection

Run `make recovery` for just the connection recovery scenario. The [test](../../test/q35/monitor/check_recovery.py)
cuts an upload after five bytes, damages a frame delimiter, sends a wrong
checksum and attempts ten bytes into nine. It also submits a bad first
byte on a replacement link. Every failed upload must remain incomplete.
Compare `.build/interrupted.png` with `.build/recovery.png`. In a full
suite, find those files under `scenarios/com1-recovery/`. The host
checks scratch memory before and after the same `poke` on either side of
recovery. It also checks a payload containing all 256 values in RAM.

Follow [`Console.reset_link`](../../tools/qemu/q35.py). The sender stops and the
[UART scratch register](../../hal/docs/README.md#why-a-fifo-flush-isnt-enough)
shows that the guest is discarding traffic. The host creates a new
private pair of connected sockets. QEMU runs in a separate process.
Passing the number of our file descriptor would tell QEMU to look up an
unrelated entry in its own table. Instead, Unix `SCM_RIGHTS` transfers
the open socket through the existing QMP connection. QEMU names its end
`fresh` with [`getfd`](https://github.com/qemu/qemu/blob/v10.0.0/qapi/misc.json#L237-L256).

[`chardev-change`](https://github.com/qemu/qemu/blob/v10.0.0/chardev/char.c#L1058-L1141)
attaches that socket to COM1. The host closes its old endpoints, clears
its read buffer, signals the guest and waits for the UART flush. Only
then does `recover` send ENQ and require precisely ACK and a star.
No VM reboot, network listener or shared socket file is involved.
A failed switch or handshake stops the runner. Never resume sending
command text over an uncertain link.

Run `make test-transfer` for the [C checks](../../monitor/test/test_transfer.c)
and [host file protocol checks](../../monitor/test/test_artifacts.py).
The C checks inject BREAK and the UART framing-error bit at each cut in the
24-byte example. The live QEMU test sends a real line BREAK through QMP
and corrupts ETX on the wire. A bad frame delimiter tests the protocol
parser. The bit injection separately tests the UART status decoder.

## How to check file transfers

`make artifacts` runs just the file transfer scenario. [The test](../../test/q35/monitor/check_artifacts.py)
loads the same EFI file the disk builder received, then compares its bytes
with a fresh export. It also checks literal control bytes, zero length,
excess capacity requests, a skipped index and a swap of two blocks whose
individual checksums still match. Two [pixel checks](../../test/q35/monitor/check_screen.py)
save `.build/round-trip.png` and `.build/artifacts.png`. In a full suite,
open those files under `scenarios/com1-artifacts/`.

Follow [`file_command`](../../monitor/tools/artifacts.py) from the [operator example](../../monitor/docs/operator.md#transfer-host-files).
The host checks the name and handles paths itself. Its largest input is
the guest's entire 2 MiB pool. Reading one extra byte detects an oversized
file before issuing `load`. The [guest](../../monitor/docs/README.md#follow-a-file-through-com1)
also checks the exact reservation. The Python client and guest implement
the checksums independently.

On export, the readiness line and the first bytes of a frame may arrive
in one read. [`Console.take`](../../tools/qemu/q35.py) consumes exactly the requested
count and saves any excess. The client verifies the result, writes it
inside a temporary directory next to the destination and acknowledges
it. After the guest prompts, `os.link` publishes that same file under the
requested name. This requires a host filesystem supporting hard links.
A collision leaves the existing destination alone. Any failed delivery
can be retried from the original buffer.

In [the keyboard window](../../tools/console/window.py), one worker owns both serial I/O
and QMP while moving files. The UI keeps handling window events and terminal
`:break`, but suspends keyboard injection and screenshots. A cancellation
request reaches the worker between records while the guest is waiting.
It sends a real BREAK, replaces COM1 and verifies the handshake before
handing the connection back to the window.

[The documentation test](../../test/host/test_docs.py) follows local links and checks
heading fragments as part of `make test`. Run it alone with
`PYTHONPATH=. python3 -B test/host/test_docs.py` when editing the reading guides.

Next, [trace the first and last firmware calls](../../hal/docs/uefi.md).
