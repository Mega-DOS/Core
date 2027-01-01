# Hardware abstraction layer

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

**HAL**

The machine-specific part of the bootstrap core that controls privileged processor operations and hardware protection.

**Native x64 ABI**

The register, type and stack rules for calls between native modules.
[System V AMD64 with LP64](../../docs/tools/build.md#native-x64-objects) gives
`long` and pointers eight bytes each. No code may rely on scratch space
below RSP. Only the [firmware adapter](uefi.md) uses Microsoft x64.

**Physical address width**

The number of address bits the CPU can put in a page-table entry for a physical frame. Installed RAM can occupy only part of that address space.

**Cache line**

The unit a CPU writes back and invalidates with one CLFLUSH.

**PCID**

A process-context identifier lets a CPU retain translations from different address spaces across a page-table switch.

**CPU event**

The reason user execution [returned to the kernel](../include/public/md/hal/execution.h). A call requests a service, preemption gives the kernel a scheduling choice, and an exit or fault ends execution. The HAL keeps the saved registers private.

**Firmware handoff**

The transfer of control from firmware and the boot program to the native system. The system assumes responsibility for resources and device activity inherited at handoff.

**Flattened device tree (FDT)**

The firmware's binary description of the Arm board. Each address or length uses one or more big-endian 32-bit cells. A bus can translate child addresses into its parent's address space.

**PL011**

The Arm UART selected by the device tree's standard output path. The checkpoint uses its inherited configuration for bounded [serial output](uefi.md#armvirt-serial-checkpoint).

**EL1**

The AArch64 exception level used by the privileged kernel. EL1t uses
SP_EL0 as its stack pointer. EL1h uses SP_EL1. Both execute with EL1
privilege. See the [controlled exception](arm.md).

**Boot route**

The [UEFI device path](uefi.md#which-controller-did-firmware-use) from the firmware root through a PCI function to the boot [namespace and partition](../../drivers/docs/GLOSSARY.md). The HAL matches the root and function to the hardware before granting DMA.

**ECAM**

The PCI Express enhanced configuration access mechanism. The host bridge decodes a physical window with one 4 KiB page per function. The ACPI MCFG table describes its base, segment and buses. [Board discovery](README.md#where-the-pcie-window-came-from) checks that description against the decoder.

**FADT**

The Fixed ACPI Description Table. Its boot architecture flags describe legacy hardware such as the keyboard controller. It can also describe a reset register and the value to write there.

**SPCR**

The Serial Port Console Redirection Table. It describes the firmware console, including how to access its serial registers and which interrupt it uses.

**Designated console**

The device authorized to carry developer commands. Being able to print an emergency diagnostic on a port is a separate capability.

**APIC**

An advanced programmable interrupt controller. The I/O APIC routes an external signal to the processor. The local APIC delivers it to the CPU and also supplies the one-shot timer.

**ISR (in-service register)**

The local APIC bitmap of interrupt vectors that the CPU has accepted and whose handlers have not yet sent an end-of-interrupt signal. One 32-bit bank covers 32 vectors.

**IRR (interrupt request register)**

The local APIC bitmap of interrupt vectors that have arrived but are still waiting for CPU service. Like the ISR, it has eight 32-vector banks.

**LVT (local vector table)**

The local APIC entries that assign vectors and delivery modes to local sources such as its timer, thermal sensor, performance counter and local interrupt pins. Masking an LVT entry prevents a new event from that source but cannot recall a vector already in the ISR or IRR.

**MADT**

The ACPI multiple APIC description table. It names the processors, interrupt controllers, nonmaskable interrupt inputs and any changes to legacy interrupt routing.

**Global system interrupt**

The firmware number of an interrupt input. Subtract the I/O APIC's first global system interrupt from that number to find the pin. The interrupt vector names the CPU handler and is chosen separately.

**BAR**

A PCI base address register. [The HAL](driver-dma.md#bind-before-dispatch) measures the full decoded range and grants selected pages inside it.

**MSI-X**

A PCI interrupt mechanism with a vector table and pending bits in device memory. Both stay private on the polled Q35 NVMe path.

**DMA requester**

The hardware identity attached to a direct memory access (DMA) request. The remapping unit uses it to select the device's permissions.

**DMAR**

The ACPI DMA remapping table. Each hardware unit definition (DRHD) describes an Intel VT-d register block and which devices it covers. The HAL [matches scopes to PCI functions](dma.md#which-unit-checks-this-requester) before accessing the unit.

**IOTLB**

The remapping unit's cache of translations for device addresses. Removing an entry from a page table requires a matching cache invalidation before the HAL can rely on that change.

**DMA mapping**

A translation from a device address to physical memory with read or write permission for a **DMA requester**. It is distinct from a [process grant](../../microkernel/docs/GLOSSARY.md).

**DMA isolation**

Hardware enforcement of the **DMA mappings** that limit which memory each **DMA requester** may read or write.

**Frame clearing window**

The supervisor-only, read/write, non-executable mapping the HAL uses under the kernel root to clear one physical frame. The HAL removes the mapping and invalidates its virtual address before reuse.

**BREAK**

A serial line condition distinct from all byte values. On an armed [developer console](../../monitor/docs/GLOSSARY.md), it requests entry to the machine monitor.

## Linear framebuffer

A region of display memory where software can draw pixels directly. Its stride is the distance between the starts of consecutive rows.

**VT-d takeover**

The [change of active DMA root](dma.md#change-roots-after-a-read) while
translation stays enabled. The Q35 experiment starts and ends with an
empty root and keeps both root frames reserved.
