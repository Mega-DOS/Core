# Check a boot handoff directory

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

[A4 of the execution ABI](https://github.com/Mega-DOS/MD-Design/blob/5a7abb44a58a19a755c9bf0dc9bc912613f1e160/docs/specs/04-execution-abi.md#a4--handoff-directory)
defines the proposed `MDBH` bytes shared by the disk loader, machine monitor
and kernel. [The microkernel interface](../include/public/md/microkernel/handoff.h)
takes the exact mapped byte span and its physical address separately. Supply
the CPU's page size and the board's authoritative, sorted RAM spans,
including reserved frames within RAM and excluding device apertures.
Touching spans can describe continuous RAM. Each physical page in that
inventory must appear exactly once in the directory. Supply the selected
path and the complete set of module IDs and roles independently. The
decoder compares the set without depending on module order.

## Read the startup inventory

`md_boot_decode` reads little-endian fields only within the supplied record,
limited to 65,536 bytes. It checks the selected path before applying its
inventory rules. Path 5 is the explicit temporary kernel-only selection.
It has one identified kernel, one bootstrap stack, an armed monitor and
zero boot-policy references. Paths 1–4 and 6 require an initial process
alongside their kernel. Path 6 also requires each selected user's recipe
extent.

Module segments belong to unique module IDs. Their entries must be inside
an executable segment of the named module. Kernel segments start with
identity mappings. A virtual page can be reused across distinct user
modules. Within each module the mappings must be disjoint. The directory
begins on an eight-byte boundary. It and the opaque platform description
and recipes must occupy disjoint byte ranges inside handoff data. Keep the backing record mapped and immutable while reading
entries through the bounded accessors.

The decoder checks locations and lengths. Interpretation of the platform
description, module build identities and user recipes belongs to the
pending [payload layouts](https://github.com/Mega-DOS/MD-Design/issues/13)
and their consumers. The boot loader and monitor still have to verify
the actual loaded images against the stated identities and placement. The kernel must ensure
that the decoded inventory agrees with live ownership before freeing
memory. The current Stage 0 startup uses [the private QMD0 record](../../hal/docs/uefi.md)
and the decoder builds separately for both guest targets.

## Compare the wire examples

Run `make test-handoff` on the host. [C](../test/test_handoff.c) writes the
fields using explicit little-endian stores.
[Assembly](../test/handoff_examples.S) emits the same examples in read-only
data and asserts their exact sizes. The host compares all 480 bytes of the
synthetic trial directory and all 80 bytes of the assembler's launch
record. The separately encoded temporary kernel directory checks path 5
with a hole between two RAM banks. Mutations exercise truncation,
unknown roles, nonzero reserved fields, table counts, missing startup
components, map coverage, ownership, entry points and handoff ranges.

The [A5 launch record](https://github.com/Mega-DOS/MD-Design/blob/5a7abb44a58a19a755c9bf0dc9bc912613f1e160/docs/specs/04-execution-abi.md#launch-record)
example has two grants and zero arguments. The companion validator checks
the three possible standard stream roles and their proposed [interface
views](GLOSSARY.md). Separate cases exercise length-prefixed UTF-8 arguments. The launch
service remains responsible for checking the job guarantees and each
actual grant. The fixtures perform byte inspection without entering a
kernel, returning pages or installing any grants.
