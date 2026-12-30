"""test/host/test_matrix.py | Refuse mixed or incomplete emulator evidence.

These fixtures need no emulator. See docs/tools/qemu.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from copy import deepcopy
import unittest

from test.matrix import check_traces, compare
from test.q35.storage.check_dma import EVENTS


class Matrix(unittest.TestCase):
    def test_every_trace_is_required_as_a_complete_name(self):
        self.assertEqual(len(set(EVENTS)), 7)
        check_traces("\n".join(EVENTS))
        for event in EVENTS:
            with self.subTest(event=event), self.assertRaisesRegex(ValueError, event):
                check_traces("\n".join(EVENTS).replace(event, event + "_extra"))

    def test_only_one_complete_same_revision_matrix_counts(self):
        rows = [dict(profile=p, target=t, revision="abc", run="run-A", outcome="passed",
                     efi_sha256="arm" if t == "virt" else "pc", disk_sha256="disk",
                     invalid_efi_sha256="bad-efi", invalid_disk_sha256="bad-disk",
                     alternate_disk_sha256="alternate", program_sha256={"unit": "hash"})
                for p in ("qemu10", "qemu11") for t in ("virt", "q35", "q35-utm")]
        compare(rows)
        for wrong in (rows[:-1], rows + rows[:1], rows[:-1] + rows[:1]):
            with self.assertRaises(ValueError):
                compare(wrong)
        for index, field in ((0, "revision"), (0, "invalid_disk_sha256"), (1, "efi_sha256"),
                             (2, "alternate_disk_sha256"), (3, "invalid_efi_sha256"), (3, "run"),
                             (4, "disk_sha256"), (4, "outcome"), (5, "program_sha256")):
            wrong = deepcopy(rows)
            wrong[index][field] = "different"
            with self.subTest(field=field), self.assertRaises(ValueError):
                compare(wrong)


if __name__ == "__main__":
    unittest.main()
