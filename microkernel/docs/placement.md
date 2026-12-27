# Plan replacement placement

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

[Startup checklist](README.md) · [Glossary](GLOSSARY.md)

[Reference machine M3](https://github.com/Mega-DOS/MD-Design/blob/main/docs/specs/02-reference-machine.md#m3--physical-accounting)
counts every installed frame. [Execution ABI A3 and A4](https://github.com/Mega-DOS/MD-Design/blob/main/docs/specs/04-execution-abi.md#a3--disk-loader-entry-and-kernel-entry)
require keeping the live path and backing safe through its last use. The
[public placement calculation](../include/public/md/microkernel/placement.h)
operates on physical ranges. Its output supplies addresses and frame
counts for preparing a replacement. The existing QMD0 startup and raw
monitor `go` keep their current entry paths.

## Supply the physical map

The board supplies sorted installed banks, strict holes inside those banks,
and device windows outside RAM. The caller supplies sorted, disjoint
ownership regions covering the other installed frames. Page boundaries
are 4 KiB and the installed sum must be 32,768 frames. A hole is charged
even when absent from the ownership regions. An external device window
contributes zero frames. The caller must establish the physical facts
from its current platform information.

Each ownership region is available, retained, or transient. Retained
RAM includes firmware reservations and any backing that must remain
reserved throughout the plan. Mark a region transient only when the
caller can account for every current owner. Each live claim covers
whole frames, has permissions and begins at phase zero. Its last phase
is inclusive. Live claims may overlay retained RAM and may share physical
frames. Simultaneous writable and executable mappings of the same
backing are rejected. ACPI tables referenced by the handoff keep their
original physical reservations.

## Place each destination

Each request names an inclusive first and last phase and a contiguous
physical extent in bytes, aligned to whole frames. A fixed request names its physical address. A
floating request uses zero for the unused address field. Fixed requests
get priority even when they start in a later phase. Each floating
request takes the first available run within one bank in request order.
A shortage can mean unavailable contiguous space even when the total
free count is greater. The current interface supports up to 64 requests
and eight phases.

Each new table needs its own backing and is counted at its physical size.
The planner charges a shared live frame once and charges the permanent
reservations once in every phase. `retained` includes holes. `used[phase]`
includes retained RAM, live backing and destinations occupied in that
phase. Subtract it from `installed` for the phase's free count. `peak` is
the highest `used` value. The caller supplies independent scratch space
for a one-bit-per-frame bitmap and staged addresses, and must charge that
space along with any other live metadata and stack backing. On failure
the planner publishes no addresses or counts. Scratch may have been used.

The HAL and transfer code must establish the stated lifetimes and
permissions before acting on a plan. In particular, leaving boot
services, changing mappings and stopping device access are separate
events. The calculation performs no copies, reclaim, mappings or device
operations. The scratch plan cannot establish ownership. A live system must
also preserve frame-pool reservations, uploaded-program stack backing and
every other current claim before using a plan.

## Repeat the two Q35 cases

Run `make test-placement`. The [host fixture](../test/test_placement.c)
normalizes both serial maps and calls the same planner. It treats a
conventional descriptor as available only when its attributes equal `0xF`
and its base is at or above 1 MiB. Lower conventional pages, every
boot-services descriptor and every other nonconventional RAM descriptor
stay retained. The 96-frame hole at `0xA0000–0x100000` remains charged. The
EFI image occupies 642 of the retained frames. The externally decoded ECAM
and flash extents stay outside the calculation.

| Captured layout | UEFI descriptors | ECAM base | Available conventional frames | Other retained plus hole | Image frames | Cold plan peak | Warm plan peak |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| [Q35](../test/fixtures/q35.map) | 90 | `0xE0000000` | 19,688 | 12,438 | 642 | 13,101 | 13,107 |
| [Q35 UTM](../test/fixtures/q35-utm.map) | 110 | `0xB0000000` | 22,754 | 9,372 | 642 | 10,035 | 10,041 |

The cold example starts its floating module at `0x382000`. The fixed kernel
destination and planner workspace are at `0x390000` and `0x3A0000`. It adds
21 frames, including three distinct table frames and two fixed frames for
planner scratch and output. The model uses
the retained loader image for its existing stack, code and input
descriptors. The new four-frame bootstrap stack is charged separately.
The two-frame workspace limit is checked at compile time.
The warm case takes a different conventional range on each layout and
assigns 13 frames to live transfer code, source bytes, stack, tables,
exception state, handoff, device-reachable backing and planner storage.
Two users share one handoff frame. The fixture exercises two ACPI frames
inside the already retained ACPI range. Fresh directory and sample payload
frames are selected above 1 MiB, from `0x39C000` on Q35 and `0x389000` on
Q35 UTM, through device retirement while the previous handoff is still live.
Across copy, transfer, kernel takeover, device retirement and steady
phases, the warm plan adds
22, 27, 26, 21 and 18 occupied frames above the captured reservations.
It can reuse the source once its copy ends and the handoff once its
final reader retires.

The fixture refuses fixed placement at `0x7000`, inside conventional RAM
below the floor. It also refuses a fixed kernel destination with a live frame
in its middle. It tries an omitted map frame, a transient frame lacking
an owner, overlapping and wrapping ranges, a writable/executable alias,
a strict hole, device windows, firmware-retained backing and insufficient
RAM. Every refusal checks that the result object is unchanged.

### Capture provenance

The files contain the four hexadecimal descriptor columns from
`boots.serial.map` in the two passing reports from regression run
`run-8tp19idq`. Both ran MD-Core revision
`0f0e074f61183155b3f4cee71ef580a4c6040c60` on QEMU 10.0.12,
`pc-q35-10.0`, TCG, one Nehalem CPU and 128 MiB. The shared EFI image
SHA-256 was `c6318be0e3bea54a6b4699a26e68fb16a584099ac3e0c72716caaf7a3c6c23be`.

| Report directory | OVMF code SHA-256 | Source report SHA-256 |
| --- | --- | --- |
| `q35` | `3c50ff1f61152d1d859c091714b2eb491fcaba53aefdb6449714de12cc31dfae` | `33ed47b5f3495e6539996797dfe6ffbca409c4a8e43fe6fa1a1e3701a14706c6` |
| `q35-utm` | `d23e35c96cbf47468e5c7c2ce82cfa0c825d4e916bb6bacbf3d8d81556350fe3` | `1285baa3278d9cda0009b3704336e26366d0cacc4c52eebff37b81a439d76c4b` |

Use the [combined runner](../../docs/tools/qemu.md#check-both-uefi-guests)
to collect fresh reports. In each target directory, extract the original
descriptors and compare the counts to the matching `boots.serial.status`.

```sh
jq -r '.boots.serial.map' report.json |
    tr -d '\r' | sed '1,/^UEFI type/d; /^\*$/d'
jq -r '.boots.serial.status' report.json
```
