# From the monitor into ring 3 and back

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

[Startup order](../../microkernel/docs/README.md) · [Context map](../../docs/CONTEXT-MAP.md)

Type `test user`. The guest prints `User CS 33  exit 51`. Both numbers
describe the same selector. The processor saves it in hex on entry to
the kernel. The five bytes in [the x64 fixture](../cpu/x86_64/execution.c)
copy CS into AX and ask to exit with that value in decimal. The bottom
two bits of `0x33` are both set. That means ring 3.

## What the CPU can reach

[protection.c](../cpu/x86_64/protection.c) selects a second page-table root through
CR3. It shares the kernel's supervisor-only branches and adds a user branch
at 1 GiB. The following pages belong to the test. All are 4 KiB.

| Virtual address | User access | Purpose |
| --- | --- | --- |
| `40001000` | Read and execute | Copy of the program, with its kernel alias write-protected |
| `40003000` | Read | [MDLP record](https://github.com/Mega-DOS/Design/blob/main/docs/specs/04-execution-abi.md#launch-record), 48 to 96 bytes with only explicitly granted streams |
| `40004000` | None | Unmapped guard |
| `40005000` | Read and write | Stack growing down from `40006000` |

These addresses stay fixed for a single code page and one stack page.
For a small upload,
the physical frame behind the stack page comes from the reclaimed Q35 frame
pool described in the [inventory guide](../../microkernel/docs/frames.md).
The driver and built-in fixtures keep their statically backed stacks. The HAL
installs the mapping with the existing user read/write permission. The stack
page is non-executable.

The kernel also reserves four translation pages. The CPU's privilege
transition stack lives in the image with its own guard. The TSS holds
its top at byte offset 4. The kernel refuses to proceed without NX, write
protection and the earlier [DMA check](dma.md). It disables fast system
calls and floating-point use. This is an integer-only prototype.

## Map a larger image

[Process](../../microkernel/process.c) starts with the [validated sections](../../microkernel/include/public/md/microkernel/image.h).
It gives the [CPU port](../cpu/x86_64/layout.c) the virtual bounds for
code, writable storage, the launch record and the usable stack. Each
leaf table covers 512 pages, or 2 MiB. Process reserves one extra frame
per table along with the user pages. Only physical backing can scatter.
The program sees its linked addresses.

Follow [PAGES](../../test/guest/x86_64/multipage.py) through `make native`.
The first page of the 1 GiB branch stays absent. The entry point is
`40002000`, on the second code page. Addresses below are hexadecimal.

| First address | Pages | Access | Contents |
| --- | ---: | --- | --- |
| `40001000` | 2 | RX | Code |
| `40003000` | 1 | R | Constant |
| `40004000` | 1 | RW | Initialized data |
| `40005000` | 1,536 | RW | Cleared arena |
| `40605000` | 1 | R | MDLP |
| `40606000` | 1 | None | Lower guard, no backing |
| `40607000` | 3 | RW | Stack, empty at `4060A000` |

The 1,544 user pages and four leaf tables cost 1,548 frames. Process
copies initialized bytes from the pinned file one page at a time.
Each write uses a supervisor-only, non-executable window. The CPU
restores and invalidates that window before any user entry. The idle
leaf from the small layout holds one table under construction. The
CPU copies it out and links each completed table into a detached
directory. A failed build removes every new link before returning.
Only the complete branch can become active through CR3.

PAGES writes eight bytes across `40200000`. The NVMe driver uses
that address for its controller in a separate run. The [QMP test](../../test/q35/execution/check_multipage.py)
walks the live root to check that the store reached private RAM.
It also compares every exposed byte, checks the stream write of
`ok` and observes timer progress with RSP at `40608FF0`.

For BREAK, exit or a fault, [switch back to the kernel root](adr/0001-untagged-translations.md)
before unlinking and clearing the leaf tables. Only then can Process
drop the CPU hold. BREAK keeps all frames, so `cont` can rebuild the
same translations even with no free memory. The port checks saved RIP
against initialized code, RSP against the usable stack including the
empty top, and the selectors and flags before restoring the frame.
A refused continuation preserves the stopped state for `abort`.

The [host tests](../test/cpu/x86_64/test_layout.c) separately cover
overlap, interrupted construction and return bounds. The Q35 check
reads the retired tables and forces clean reuse of the same frames.
It also checks writes to protected pages, a guard fault, execution
from writable data and a disabled SIMD instruction.

## Read the stack from the bottom up

In [switch.S](../cpu/x86_64/switch.S), `user_enter` parks the kernel caller's stack.
It restores integer registers from a supervisor-only frame. On first
entry RDI points to MDLP, RSI holds its byte length and the other
general registers start clear except RSP. `iretq` consumes RIP, CS,
flags, RSP and SS, enabling interrupts with DF clear. The empty user
stack is 16-byte aligned for both [programs](../../test/guest/x86_64/start.S)
and the [driver](../../drivers/nvme/cpu/x86_64/driver_start.S). Each stub
makes its own first System V call. The kernel supplies no return slot.
The driver exits through the gate. See the [Intel system programming manual, volume 3](https://www.intel.com/content/www/us/en/developer/articles/technical/intel-sdm.html).

Ring 3 can call two interrupt gates. `int 80h` exits, while
[`int 81h`](../../monitor/docs/program.md#counted-raw-transfers) requests a stream operation.
For both, the processor changes stacks and saves the five words.
The stub adds the error and vector words and saves 15 registers. This
gives 22 eight-byte words, or 176 bytes on the entry stack. The common
path checks the saved CS before returning to the parked kernel caller.
The processor leaves DS, ES, FS and GS out of its interrupt frame. The
stub saves their four 16-bit selectors in eight more bytes of the private
record. The kernel checks them against the flat user segments or the null
slot before restoring them. On the pinned Nehalem CPU a user cannot set
a separate FS or GS base. [The uploaded loop test](../../test/q35/execution/check_program_image.py)
marks all four selectors once, then reads them through QMP across ticks
and a BREAK followed by `cont`.
[The build](../../tools/build/build.py) checks the pushes and pops in both directions.

On return, [the x64 port](../cpu/x86_64/execution.c) translates the saved
vector into a [CPU event](../include/public/md/hal/execution.h). An exit carries the full RAX.
A stream call carries the operation, handle, packed bytes and count.
Process checks the request. The port writes the answer into RAX, the
count into R8 for counted calls and read bytes into RDX for reads. The
original byte write preserves R8. The next entry starts after `int 81h`.

Now type `test fault`. It asks the CPU to write a byte in the monitor's
scratch page. Fault 14 is a page fault. Error 7 combines protection,
write and user bits. The port reads CR2 only for this
vector. It marks the address as present even if CR2 is zero. The monitor keeps its
scratch byte and its reservations. A kernel fault still stops the machine.
[The guest test](../../test/q35/execution/check_process.py) repeats both commands,
checks the actual RAM and walks the original page tables after return.

## Take the CPU back

Run `test timer`. The loop increments RAX, compares a byte on its stack
and branches back. It pushes the stop flag and a marker, keeping both
at or above RSP. It makes no service call. [user_slice](../cpu/x86_64/protection.c)
asks the [Q35 timer](../board/q35/interrupt/timer.c) to arm the local APIC for one countdown before each entry. When it
expires, vector 0x50 saves the exact interrupted context on the privilege
stack. The kernel masks the timer and acknowledges the interrupt.

On each tick the x64 port checks RIP against the three instruction
boundaries in the loop, checks RDI, RSI, RSP and both copies of the marker and
requires RAX to advance. Resuming with saved flags also works between
the compare and the branch. After four good ticks [Process](../../microkernel/process.c)
asks the port to change just the compared byte. The program reaches UD2,
which deliberately raises fault 6. This fault carries no address.

The next launch gets a clean stack. Only the HAL can restore the live
frame. The Monitor [decodes a copy](../include/private/cpu/x86_64/diagnostics.h) for `regs`.
Try the [unsafe stack check](../../test/q35/execution/check_program_image.py) in
`make native`. It checks that a refused `cont` leaves the same registers
visible before `abort`.
