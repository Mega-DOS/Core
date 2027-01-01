"""hal/tools/x86_efi.py | Check the linked Q35 firmware adapter.

Match the straight-line stubs selected by x86_stack.check_firmware.
Inputs are fresh link products. No service is called. See hal/docs/uefi.md
and docs/tools/build.md. Mega-DOS contributors and OpenAI Codex. MIT.
"""

from struct import unpack_from

from hal.tools.x86_stack import SERVICES, firmware_frame


# Each slot belongs to a specific table or receiver. A different service
# with the same arity cannot stand in for an allowed bootstrap operation.
# FF 90 uses a 32-bit displacement off RAX. FF 50 and FF 51 use an
# eight-bit displacement off RAX (table) and RCX (receiver) respectively.
BRIDGES = {
    "firmware_locate": ("LocateDevicePath", "boot_services", "ff90 b8000000"),
    "firmware_read": ("ReadBlocks", None, "ff51 18"),
    "firmware_blt": ("Blt", None, "ff51 10"),
    "firmware_protocol": ("HandleProtocol", "boot_services", "ff90 98000000"),
    "firmware_locate_protocol": ("LocateProtocol", "boot_services", "ff90 40010000"),
    "firmware_variable": ("GetVariable", "runtime_services", "ff50 48"),
    "firmware_map": ("GetMemoryMap", "boot_services", "ff50 38"),
    "firmware_exit": ("ExitBootServices", "boot_services", "ff90 e8000000"),
}


def entry_bytes():
    # RDI, RSI and XMM6..15 survive a return to the EFI caller. MOVAPS
    # uses 16-byte slots at RSP+0..144. The last two need disp32.
    # Finally move RCX/RDX to RDI/RSI and clear DF before CALL efi_main.
    save = bytes.fromhex("""
        57 56 4881ec a8000000
        0f293424 0f297c2410 440f29442420 440f294c2430
        440f29542440 440f295c2450 440f29642460 440f296c2470
        440f29b42480000000 440f29bc2490000000
        4889cf 4889d6 fc e8
    """)
    # The reverse MOVAPS sequence and two pops leave EFI_STATUS in RAX.
    restore = bytes.fromhex("""
        0f283424 0f287c2410 440f28442420 440f284c2430
        440f28542440 440f285c2450 440f28642460 440f286c2470
        440f28b42480000000 440f28bc2490000000
        4881c4 a8000000 5e 5f c3
    """)
    return save, restore


def bridge_bytes(name, table, call):
    count, _ = SERVICES[name]
    frame = firmware_frame(count)
    # SUB before copying the fifth argument from R8. For Blt preserve
    # R9 too, then copy old RSP+8..32 above the 32-byte EFI home area.
    before = bytes.fromhex("4883ec") + bytes([frame])
    if count >= 5:
        before += bytes.fromhex("4c89442420")
    if count == 10:
        before += bytes.fromhex("""
            4c894c2428
            488b442460 4889442430 488b442468 4889442438
            488b442470 4889442440 488b442478 4889442448
        """)
    # Move RCX, RDX, RSI and RDI in that order before reusing them.
    before += bytes.fromhex("4989c9 4989d0 4889f2 4889f9")
    if table:
        before += bytes.fromhex("488b05")  # MOV table(%rip), %rax
    return before, bytes.fromhex(call + " 4883c4") + bytes([frame, 0xc3])


def check_adapters(symbols, read):
    """Require one direct native entry and exactly the named EFI bridges."""
    if BRIDGES.keys() != SERVICES.keys():
        raise ValueError("unreviewed EFI service inventory")

    def check(name, label, target, before, after):
        # The only link-dependent bytes are signed REL32 fields. CALL
        # and the table load both count from the end of their field.
        end = len(before) + (4 if target else 0)
        code = read(name, end + len(after))
        if (code[:len(before)] != before or code[end:] != after
                or (target and symbols[name] + end + unpack_from("<i", code, len(before))[0]
                    != symbols[target])):
            raise ValueError(f"unverified linked {label} at {name} RVA {symbols[name]:#x}")
        return symbols[name] + len(code)

    cursor = check("efi_entry", "EFI entry", "efi_main", *entry_bytes())
    for name, (operation, table, call) in BRIDGES.items():
        if symbols[name] != cursor:
            raise ValueError(f"unexpected {operation} bridge location at {name}")
        cursor = check(name, operation + " bridge", table, *bridge_bytes(name, table, call))
