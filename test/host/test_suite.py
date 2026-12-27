"""test/host/test_suite.py  |  Require Q35 coverage earned on the current run.

Check an incomplete suite, isolated group omissions and the removal of
stale trace bytes before launch. See docs/test/regression.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from test.q35 import suite
from test.q35.coverage import BILLY, DMA, NATIVE, REQUIRED, validate_completed
from test.q35.storage.check_dma import trace_options


class Coverage(unittest.TestCase):
    def test_every_required_name_must_complete(self):
        validate_completed(REQUIRED)
        for name in REQUIRED:
            with self.subTest(missing=name), self.assertRaisesRegex(RuntimeError, name):
                validate_completed([completed for completed in REQUIRED if completed != name])
        with self.assertRaisesRegex(RuntimeError, "coverage incomplete"):
            validate_completed((*REQUIRED, REQUIRED[0]))

    def test_isolated_group_checks_its_inventory(self):
        for group, checker, required in (("billy", "check_billy", BILLY),
                                         ("native", "check_native", NATIVE),
                                         ("dma", "check_dma", DMA)):
            def fake(guest, base, vga, directory, scenario):
                for name in required[1:]:
                    with scenario(name):
                        pass

            with self.subTest(group=group), patch.object(suite, checker, fake):
                with redirect_stdout(StringIO()), self.assertRaisesRegex(RuntimeError, required[0]):
                    suite.run(None, (), None, (), None, {}, group, None)

    def test_failed_current_run_replaces_old_success_record(self):
        def fail(guest, base, vga, directory, scenario):
            with scenario("billy-place"):
                raise RuntimeError("fixture failed")

        with TemporaryDirectory() as directory:
            proof = Path(directory) / "q35.json"
            proof.write_text(json.dumps({"scenarios": REQUIRED, "markers": ["old serial", "old vga"]}))
            with patch.object(suite, "check_billy", fail), redirect_stdout(StringIO()):
                with self.assertRaisesRegex(RuntimeError, "billy-place: fixture failed"):
                    suite.run(None, (), None, (), None, {}, "full", proof)
            self.assertEqual(json.loads(proof.read_text()), {"scenarios": [], "markers": []})

    def test_trace_options_remove_the_previous_guest_output(self):
        with TemporaryDirectory() as directory:
            trace = Path(directory) / "guest.trace"
            trace.write_text("pci_nvme_identify_ctrl\n")
            self.assertEqual(trace_options(trace, ("pci_nvme_identify_ctrl",)),
                             ("-D", str(trace), "-trace", "pci_nvme_identify_ctrl"))
            self.assertFalse(trace.exists())


if __name__ == "__main__":
    unittest.main()
