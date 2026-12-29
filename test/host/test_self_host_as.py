"""test/host/test_self_host_as.py | Check pins for focused Q35 AS rebuild.

No external checkout or guest is required. See docs/test/self-host-as.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from hashlib import sha256
from pathlib import Path
import re
import unittest

from test.self_host_as import (BUILDCHAIN, EXPECTED, LINKER_SOURCE, ORDINARY,
                               SECOND, SOURCE, TOOLS)
from test.q35.execution.check_self_host_as import checked, identity


class SelfHostedASInputs(unittest.TestCase):
    def test_all_inputs_share_one_clean_buildchain_revision(self):
        self.assertEqual({pin["buildchain"] for pin in TOOLS.values()}, {BUILDCHAIN})
        self.assertTrue(all(pin["dirty"] is False for pin in TOOLS.values()))
        self.assertEqual(ORDINARY["sha256"], TOOLS["AS"]["source_sha256"])
        self.assertEqual((SOURCE["bytes"], ORDINARY["bytes"], LINKER_SOURCE["bytes"]),
                         (27373, 24493, 15673))
        self.assertEqual(sha256(SECOND).hexdigest(),
                         "7e8c1d14fa1cfd33b721fa4f4ddb327c841c460adf5bc36f1bb0cfeb39a1d550")

    def test_artifacts_fit_the_documented_guest_reservations(self):
        limits = {"as_assembly": 256*1024, "as_object": 128*1024,
                  "new_as": 64*1024, "ld_assembly": 128*1024,
                  "ld_object": 32*1024, "new_ld": 32*1024,
                  "second_object": 16*1024, "second_image": 16*1024}
        for name, expected in EXPECTED.items():
            self.assertLessEqual(expected["bytes"], limits[name])
            self.assertRegex(expected["sha256"], r"^[0-9a-f]{64}$")
            self.assertEqual(identity(bytes(expected["bytes"]))["bytes"], expected["bytes"])
            with self.assertRaises(RuntimeError):
                checked(b"wrong", expected, name)

    def test_guide_matches_the_driver(self):
        guide = Path(__file__).resolve().parents[2] / "docs/test/self-host-as.md"
        text = guide.read_text()
        self.assertIn("git -C ../Buildchain switch --detach " + BUILDCHAIN, text)
        self.assertIn("make self-host-as BUILDCHAIN=../Buildchain", text)
        rows = re.findall(r"^\| ([A-Z]+) \| ([0-9]+) \| `([0-9a-f]+)` \|$", text, re.M)
        self.assertEqual([(name, int(size), digest) for name, size, digest in rows],
                         [(name, pin["bytes"], pin["sha256"]) for name, pin in TOOLS.items()])


if __name__ == "__main__":
    unittest.main()
