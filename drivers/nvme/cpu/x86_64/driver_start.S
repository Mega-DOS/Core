// drivers/nvme/cpu/x86_64/driver_start.S  |  Enter the ring 3 NVMe driver.
//
// Process supplies an aligned stack and a local MDLP in RDI/RSI.
// See ../../../docs/README.md for the device grants.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

.text
.globl driver_start
driver_start:
    call nvme_main                    // first ordinary System V call
    ud2                               // the driver must exit through INT 80h
