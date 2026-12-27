# Release Q35 frames only after the last inherited user retires

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

After firmware exit the CPU can still walk old page tables and a device
can still reach its old queues. On the single-CPU Q35 cold path the HAL
therefore withholds the [frame inventory](../../microkernel/docs/frames.md)
until discovery, device containment, DMA retirement and the native root
switch have succeeded. The microkernel keeps the original map intact and
charges a separate ownership ledger so that returning a frame cannot
erase evidence of its origin or restore a retired mapping.
