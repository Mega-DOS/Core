"""test/host/test_manual.py  |  Verify the offline manual against the operator UI.

The keyboard and serial scenarios replay these requests in a real guest.
See ../../docs/test/regression.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from contextlib import redirect_stdout
from io import StringIO
import json
import unittest
from unittest.mock import patch

from test.q35.startup.check_guest import HELP
from tools.build.ports import ROOT
from tools.qemu.q35 import Console, interactive


class Manual(unittest.TestCase):
    def setUp(self):
        self.evidence = json.loads((ROOT / "docs/test/monitor.json").read_text())

    def test_requests_match_the_guest_scenarios(self):
        from test.q35.monitor.check_manual import examples
        self.assertEqual(self.evidence["help"], HELP)
        self.assertEqual(self.evidence["examples"], examples())

    def test_native_copy_walkthrough(self):
        guide = (ROOT / "docs/test/native-copy.md").read_text()
        lesson = guide.partition("## Try four bytes at the prompt\n")[2].split("\n## ")[0]
        session = lesson.partition("```text\n")[2].partition("\n```")[0]
        self.assertEqual(self.evidence["examples"]["lessons"]["native-copy"], session.splitlines())

    def test_host_controls(self):
        # Use the interactive reader and Console dispatcher. Only the
        # serial line and physical BREAK are replaced here.
        port = Console.__new__(Console)
        dispatched = []
        port.line = lambda data: dispatched.append(data) or b"*"
        port.send_break = lambda: b"BREAK sent\r\n*"
        requests = [line.split()[0] for line in self.evidence["host"]]
        output = StringIO()
        with patch("builtins.input", side_effect=[":UNKNOWN", *requests]), redirect_stdout(output):
            interactive(port, b"*")
        self.assertEqual(dispatched, [])
        text = output.getvalue()
        self.assertEqual(text.count("Unknown host command"), 1)
        self.assertIn("BREAK sent", text)
        self.assertCountEqual(self.evidence["host"], [
            ":load name path", ":save name path", ":dump name path", ":break", ":quit"])
        for control in self.evidence["host"]:
            if " " in control:
                self.assertIn("Use " + control.split()[0] + " NAME PATH", text)


if __name__ == "__main__":
    unittest.main()
