"""test/host/test_assembler.py  |  Check the guest object boundary without AS.

Use independently worked AMD64 COFF examples. See docs/test/assembler.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from pathlib import Path
from struct import pack, pack_into
from tempfile import TemporaryDirectory
import unittest

from test.q35.execution.assembler_output import verify_object


def handwritten(text=bytes.fromhex("48 c7 c0 2a 00 00 00 c3")):
    # One long program name. The 16 marker bytes follow the code.
    return (pack("<HHIIIHH", 0x8664, 2, 0, 116 + len(text), 1, 0, 0)
            + pack("<8s8xII12xI", b".text", len(text), 100, 0x60300020)
            + pack("<8s8xII12xI", b".mdabi", 16, 100 + len(text), 0x100800)
            + text + b"MD0-SYSV-LP64-NR"
            + pack("<IIIhHBB", 0, 4, 0, 1, 0, 2, 0)
            + pack("<I", 17) + b"program_main\0")


def pointers():
    # Five headers end at 220. CALL + RET, two pointers and the ABI
    # occupy 38 bytes. Three relocations precede two external symbols.
    return (pack("<HHIIIHH", 0x8664, 5, 0, 288, 2, 0, 0)
            + pack("<8s8xIII4xH2xI", b".text", 6, 220, 258, 1, 0x60300020)
            + pack("<8s8xIII4xH2xI", b".rdata", 8, 226, 268, 1, 0x40400040)
            + pack("<8s8xIII4xH2xI", b".data", 8, 234, 278, 1, 0xc0400040)
            + pack("<8s8xI16xI", b".bss", 16, 0xc0400080)
            + pack("<8s8xII12xI", b".mdabi", 16, 242, 0x100800)
            + bytes.fromhex("e8 00000000 c3") + pack("<qq", 8, -4) + b"MD0-SYSV-LP64-NR"
            + pack("<IIH", 1, 0, 4) + pack("<IIH", 0, 0, 1)*2
            + pack("<8sIhHBB", b"callee", 0, 0, 0, 2, 0)
            + pack("<IIIhHBB", 0, 4, 0, 1, 0, 2, 0)
            + pack("<I", 17) + b"program_main\0")


class GuestObject(unittest.TestCase):
    def test_handwritten(self):
        data = handwritten()
        self.assertEqual(len(data), 159)
        self.assertEqual(verify_object(data, "proof-hand"), 0)
        for end in range(len(data)):
            with self.subTest(end=end), self.assertRaises(ValueError):
                verify_object(data[:end], "proof-hand")

    def test_wide_local_cannot_alias_an_unused_slot(self):
        # The return value alone misses a store and load both shifted to x15.
        text = bytes.fromhex("55 4889e5 4881ec 00010000 488985 78ffffff 488b85 78ffffff c9c3")
        self.assertEqual(verify_object(handwritten(text), "proof-locals"), 0)
        for offset in (14, 21, None):
            bad = bytearray(text)
            if offset is None:
                bad[14] = bad[21] = 0x80
            else:
                bad[offset] = 0x80
            with self.subTest(offset=offset), self.assertRaisesRegex(ValueError, "local"):
                verify_object(handwritten(bad), "proof-locals")

    def test_relocation_ownership_kind_addend_and_symbol(self):
        data = pointers()
        self.assertEqual(verify_object(data, "data"), 3)
        # Three packed ten-byte relocation rows after the 38 data bytes.
        # Change the site, target index or relocation kind one at a time.
        for site in (258, 268, 278):
            for field, value in ((0, 5), (4, 1), (4, 2), (8, 7)):
                bad = bytearray(data)
                pack_into("<H", bad, site + field, value)
                with self.subTest(site=site, field=field, value=value), self.assertRaises(ValueError):
                    verify_object(bytes(bad), "data")
        fixup_pointers = (44, 84, 124)  # Header + 24 for each initialized section.
        bss_size_and_pointer = (156, 160)
        call_and_addends = (220, 221, 230, 234, 241)
        callee_section = 300  # First symbol + 12.
        for pos in (*fixup_pointers, *bss_size_and_pointer, *call_and_addends, callee_section):
            bad = bytearray(data)
            bad[pos] ^= 1
            with self.subTest(pos=pos), self.assertRaises(ValueError):
                verify_object(bytes(bad), "data")

    def test_link_exact_object_without_assembly_source(self):
        from test.q35.execution.compiler_output import link_proof
        from tools.build.ports import CPUS, check_program
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            obj = folder / "output.obj"
            obj.write_bytes(handwritten())
            program = link_proof(folder, "proof-hand")
            check_program(program, CPUS["x86_64"], "proof-hand")
            self.assertEqual(obj.read_bytes(), handwritten())
            self.assertIn(bytes.fromhex("48 c7 c0 2a 00 00 00 c3"), program)
            self.assertFalse((folder / "output.s").exists())

    def test_wrong_bytes_or_layout(self):
        data = handwritten()
        header = (0, 2, 4, 8, 12, 16)
        text_header = (20, 36, 40, 44, 52, 56)
        marker_header = (60, 76, 80, 97)
        payload = (103, 108)  # Move immediate, then first marker byte.
        symbol = (128, 132, 136, 140, 141)
        strings = (142, 146, 158)  # Length, first character and terminator.
        for pos in (*header, *text_header, *marker_header, *payload, *symbol, *strings):
            bad = bytearray(data)
            bad[pos] ^= 1
            with self.subTest(pos=pos), self.assertRaises(ValueError):
                verify_object(bytes(bad), "proof-hand")
        for bad in (data + b"\0", data.replace(b".text", b".data")):
            with self.assertRaises(ValueError):
                verify_object(bad, "proof-hand")


if __name__ == "__main__":
    unittest.main()
