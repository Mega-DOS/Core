"""test/host/test_tool_images.py  |  Check the Q35 tool image expectations.

Only the guest qualifies AS and LD. See docs/test/tool-images.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from struct import unpack_from
import unittest

from test.q35.execution.tool_image import LIMIT, expected_image, expected_object, layout, verify
from tools.build.x86_native import ABI


class ToolImages(unittest.TestCase):
    def test_storage_is_virtual(self):
        lengths = set()
        for size, pages in ((131072, 32), (131073, 33), (284736, 70), (LIMIT-4096, 127), (LIMIT, 128)):
            obj, image = expected_object(size), expected_image(size)
            lengths.add((len(obj), len(image)))
            verify(size, obj, image)
            # Six COFF sections, four PE sections. The last mapped word
            # spans the old page boundary when size is 131073.
            self.assertEqual(unpack_from("<H", obj, 2), (6,))
            self.assertIn(ABI, obj)
            self.assertEqual(unpack_from("<II", obj, 156), (size, 0))
            self.assertEqual(unpack_from("<H", image, 198), (4,))
            self.assertEqual(unpack_from("<QQ", image, 288), (262144, 262144))
            self.assertEqual(unpack_from("<IIII", image, 584), (size, 0x9000, 0, 0))
            self.assertEqual(unpack_from("<Q", image, 1536), (0x40009000 + size - 8,))
            self.assertEqual(layout(size).users, pages + 73)
            self.assertEqual(layout(size).top, 0x4004b000 + pages*4096)
        self.assertEqual(len(lengths), 1)

    def test_corrupt_handoffs(self):
        obj, image = expected_object(LIMIT), expected_image(LIMIT)
        # .bss file data, .mdstack payload, ABI and relocation site.
        stack, = unpack_from("<I", obj, 200)
        for i in (160, stack+7, stack+8, stack+24):
            changed = bytearray(obj)
            changed[i] ^= 1
            with self.subTest(object_offset=i), self.assertRaisesRegex(ValueError, "object"):
                verify(LIMIT, changed, image)
        # Program record, stack reserve and commit, .bss and resolved pointer.
        for i in (160, 289, 298, 584, 592, 1536, len(image)-1):
            changed = bytearray(image)
            changed[i] ^= 1
            with self.subTest(program_offset=i), self.assertRaises(ValueError):
                verify(LIMIT, obj, changed)


if __name__ == "__main__":
    unittest.main()
