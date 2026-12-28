"""test/host/test_native_copy.py  |  Check the inputs and observer for guest COPY.

These tests do not require the external seeds. See docs/test/native-copy.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

import unittest

from test.q35.execution.check_native_copy import charge, check_abi, complement, variant
from test.q35.execution.tool_image import expected_image, expected_object


class CopyInputs(unittest.TestCase):
    def test_transform_is_controlled_by_source(self):
        source = b"long transform(long byte) { return byte; }\n"
        self.assertEqual(variant(source), b"long transform(long byte) { return 255 - byte; }\n")
        for bad in (b"", source * 2, variant(source)):
            with self.assertRaises(ValueError):
                variant(bad)
        self.assertEqual(complement(bytes(range(256))), bytes(reversed(range(256))))
        self.assertEqual(complement(bytes.fromhex("2F 2F 00 1D")), bytes.fromhex("D0 D0 FF E2"))

    def test_page_charge_includes_one_leaf_table(self):
        self.assertEqual(charge(expected_image(520192)), 201)
        self.assertEqual(charge(expected_image(524288)), 202)

    def test_marker_must_belong_to_the_final_section(self):
        from tools.build.x86_native import ABI
        obj = expected_object(524288)
        check_abi(obj)
        # A stray copy of the marker cannot repair a missing or malformed row.
        for bad in (obj[:20], obj.replace(b".mdabi", b".wrong"),
                    obj.replace(ABI, bytes(16)) + ABI, obj.replace(b".text\0", b".mdabi")):
            with self.subTest(length=len(bad)), self.assertRaises(ValueError):
                check_abi(bad)


if __name__ == "__main__":
    unittest.main()
