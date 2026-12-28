# Microkernel

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

**Job**

A unit of work with a shared memory guarantee and a lifetime that bounds delegated authority.

**Process**

A running program with its own address space inside a **job**.

**Grant**

An assignment of a capability to a recipient with a defined scope, rights and lifetime.

**Handle**

The name a **process** uses for one of its live **grants**.

**Kernel object kind**

The internal category of a kernel resource, such as a [monitor buffer](../../monitor/docs/GLOSSARY.md). A kind conveys no authority over an instance.

**Board memory profile**

The RAM banks, holes, board reservations and external device ranges supplied by a board for [startup accounting](README.md#read-a-line-of-map).

**Board reservation**

A range inside installed RAM that cannot become free. Firmware may omit it, own it or include it in conventional memory. A strict hole must be absent from the map.

**Page ledger**

A count of physical frames in the image, in conventional memory and retained by other owners or reserved holes. The conventional count excludes board reservations. This immutable snapshot describes the final firmware map.

**Frame inventory**

The disjoint sets of conventional and eligible boot frames remaining after
validation, reservations and live claims. See [the Q35 release rule](frames.md).

**Frame pool**

The live owner of each installed frame after takeover. The pool can issue
a free frame once, then accept its return only from the recorded owner.

**Process working set**

The [resident pages for a single Stage 0 launch](frames.md#reserve-a-process-working-set).
Count the process's pages and the additional kernel pages needed to map
them separately. Suspension preserves the reservation.

**Handoff directory**

The A4 `MDBH` record describing the selected startup path, physical memory
ownership and loaded modules. The [decoder](handoff.md) reads it against the
RAM inventory supplied by its caller.

**Startup recipe**

The description of a startup component's allowed bindings, resources and
initial connections. The [handoff directory](handoff.md) carries its
physical extent for later validation.

**Launch record (MDLP)**

A read-only description of the job guarantee, initial grants and arguments
given to a process at launch. Each grant identifies its handle, rights and
[interface view](https://github.com/Mega-DOS/Design/blob/5a7abb44a58a19a755c9bf0dc9bc912613f1e160/GLOSSARY.md#L257-L259),
the set of interface versions available through that grant.

**Transient backing**

Installed RAM with current users whose last-use phases are known. Every
frame in a transient region must have live ownership evidence before the
[placement planner](placement.md) can schedule its reuse.

**Placement phase**

A period over which current users and requested destinations have fixed
lifetimes for accounting. A frame remains occupied throughout its
last-use phase.
