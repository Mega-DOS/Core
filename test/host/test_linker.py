"""test/host/test_linker.py  |  Reject changed link results without a guest.

Use independently laid out entry bytes and section expectations for the
small hand-written example. See docs/test/linker.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from pathlib import Path
from struct import pack, unpack_from
from tempfile import TemporaryDirectory
import unittest

from test.host.test_assembler import handwritten
from test.q35.execution.linker_output import check_link, pointer_object, pointer_program
from tools.build.program import _image


class GuestLink(unittest.TestCase):
    def test_link_matches_all_bytes(self):
        # CALL +7 skips the exit trap, UD2 and three alignment bytes.
        code = bytes.fromhex("e8 07000000 cd80 0f0b cccccc 48c7c0 2a000000 c3")
        image = _image([(b".text", code, len(code), 0x60000020)], 4096, 16384)
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            self.assertEqual(check_link(path, handwritten(), image, "proof-hand"), 0)
            self.assertFalse((path / "output.s").exists())
            self.assertEqual((path / "reference/output.obj").read_bytes(), handwritten())
            # Even a change to padding, outside the executed bytes, matters.
            with self.assertRaisesRegex(ValueError, "differs"):
                check_link(path, handwritten(), image[:-1]+b"\x01", "proof-hand")

    def test_pointer_placements_and_rejections(self):
        obj = pointer_object()
        image = pointer_program()
        self.assertEqual(len(obj), 379)
        self.assertEqual(len(image), 2560)
        # Headers take two sectors. Code, .rdata and .data take one each.
        self.assertEqual(unpack_from("<Q", image, 1536), (0x40004008,))
        self.assertEqual(unpack_from("<Q", image, 2048), (0x40003ffc,))
        self.assertIn(pack("<8sIIII", b".bss", 16, 0x4000, 0, 0), image)
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            self.assertEqual(check_link(path, obj, image, "pointers"), 2)
            # ABI, entry RVA, stack, BSS raw size, entry displacement and both pointers.
            for pos in (160, 232, 288, 592, 1025, 1536, 2048):
                changed = bytearray(image)
                changed[pos] ^= 1
                with self.subTest(pos=pos), self.assertRaises(ValueError):
                    check_link(path, obj, bytes(changed), "pointers")
            # The first pointer relocation follows the marker. Change its target.
            changed = bytearray(obj)
            changed[310] ^= 1
            with self.assertRaisesRegex(ValueError, "object"):
                check_link(path, bytes(changed), image, "pointers")


if __name__ == "__main__":
    unittest.main()
