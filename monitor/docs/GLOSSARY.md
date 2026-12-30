# Machine monitor

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

**Machine monitor**

The microkernel’s privileged developer interface for examining and changing the running machine.

**Developer console**

The console whose possession authorizes control of the **machine monitor** while armed.

**Monitor buffer**

A named, bounded region of volatile memory owned by the **machine monitor**. Names match exact ASCII spelling. It can outlive a [process](../../microkernel/docs/GLOSSARY.md) that uses it.

**Monitor-entry grant**

A [grant](../../microkernel/docs/GLOSSARY.md) that lets a caller request entry to an armed **machine monitor**. It confers no right to operate the **developer console**.

**save**

Export a complete artifact from a **monitor buffer**.

**dump**

Extract an explicitly incomplete result from a **monitor buffer** for diagnosis. Successful transfer leaves that result incomplete.

**Program image**

A [linked executable](program.md#accepted-image) in a complete monitor
buffer. Its sections describe which bytes to copy, which bytes to clear
and which pages a process may read, write or execute.

**run**

Launch a supervised program in an isolated process. A serial [BREAK](../../hal/docs/GLOSSARY.md) can suspend the test.

**cont**

Resume suspended work when its saved execution context can be restored safely.

**abort**

Terminate a suspended **run** test while retaining the **monitor buffers**.

**objects**

Collect two or three complete **monitor buffers** in caller order into
one empty reservation for the [experimental linker](operator.md#collect-guest-objects-for-ld).
The original buffers remain available.

**place**

Copy the produced bytes of a complete monitor buffer to a contiguous
scratch range for inspection. Control stays with the monitor.

**go**

Hand privileged control directly to code at an operator-selected address. The operator assumes responsibility for what happens next.
