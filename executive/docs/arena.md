# Pack two words in a client arena

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

Run `make test-client-arena` from Core. The [ordinary C client](../test/arena_client.c)
and [refusal tests](../test/test_client_arena.c) each link separately with the
[arena](../lib/client/arena.c). Their only project header is the
[client interface](../include/private/client/arena.h). Both programs run
on the host. `make portable` compiles the library for x86-64 and AArch64.
Neither boot image links it.

An arena lends ranges from one caller-owned byte array for one request.
Keep the array alive and the descriptor under one owner's control. Start
`used` at zero. Each successful `arena_take` advances it by the alignment
gap and the requested byte count. The last value before reset is the
request's high-water mark. No range has its own release or hidden header.

## Follow the bytes

The client aligns its 13-byte array to eight bytes. It records the number
of words, a pair of little-endian lengths and the text without terminators.

| Offset | Bytes in hex | Alignment | Used after reservation |
| --- | --- | --- | --- |
| 0 | `02` | 1 | 1 |
| 1–3 | `00 00 00` | Gap before lengths | Charged with lengths |
| 4–7 | `02 00 03 00` | 4 | 8 |
| 8–12 | `47 4f 52 55 4e` (GO, RUN) | 8 | 13 |

The client explicitly fills the gap before copying the record out.
A second request fails at its first byte. The earlier record stays
intact. All borrowed pointers leave scope when `pack` returns. Only
the recipient's copy survives reset. The client checks that `used`
returns to zero, changes the initial fill and reproduces all 13 bytes.
Reset does no erasure. The caller must initialize bytes before reading
or sharing them.

## Refuse before changing state

Use positive counts and widths, a nonzero power-of-two alignment and a
separate output slot. The address of the next free byte determines padding.
Try the test slice starting one byte past a 16-byte boundary. After three
live bytes, four bytes of padding leave nine of the original sixteen.
Ten fails and nine fits. Dividing the remaining space by element width
before multiplying also rejects a product that would wrap to two.
The tests compare the descriptor, slot, live bytes, unused space and guards
after each refusal.

## Account for storage

The host measured 10 bytes of fields and text, 3 bytes of padding and
24 bytes for the separate descriptor (one pointer and two sizes). That is
37 bytes of arena storage and state. The two 13-byte comparison copies,
13-byte refusal destination, expected bytes and call frames belong to the test program and lie outside
that figure. Reset releases ranges for reuse within the same 13 bytes.
It cannot change the job's [committed maximum](https://github.com/Mega-DOS/Design/blob/b64e2ea0348d17c81fe426dd982d58d93c4e01ef/docs/specs/01-jobs-and-memory.md#j5--admission-and-ordinary-allocation)
or request more backing. The local limit can stop a request even when the
job has spare memory.
