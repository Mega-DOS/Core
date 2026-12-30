"""test/host/test_suite.py  |  Require Q35 coverage earned on the current run.

Reject an incomplete suite and isolated group omissions. Require prior
trace bytes to survive a new launch. See docs/test/regression.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from test.q35 import suite
from test.q35.monitor import check_screen
from test.q35.coverage import BILLY, DMA, NATIVE, REQUIRED, validate_completed
from test.q35.storage.check_dma import trace_options
from test.q35.storage import check_driver_dma


class Coverage(unittest.TestCase):
    def test_unexpected_display_keeps_the_captured_frame(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "monitor.png"
            with patch.object(check_screen, "capture", return_value=(640, 480, bytes(640 * 480 * 3))):
                with self.assertRaisesRegex(ValueError, "Unexpected OVMF mode"):
                    check_screen.compare(None, path, "*")
            self.assertEqual(path.read_bytes()[16:24], bytes.fromhex("00000280000001e0"))

    def test_driver_dma_rejects_an_extra_branch_or_large_page(self):
        for slot in (0, 256):
            entries = [0] * 512
            entries[slot] = 0x1003
            with patch.object(check_driver_dma, "physical", return_value=entries):
                self.assertEqual(check_driver_dma.only_dma_branch(None, 0x2000, slot), 0x1000)
                entries[1] = 0x3003
                with self.assertRaises(RuntimeError):
                    check_driver_dma.only_dma_branch(None, 0x2000, slot)
                entries[1] = 0
                entries[slot] |= 0x80
                with self.assertRaises(RuntimeError):
                    check_driver_dma.only_dma_branch(None, 0x2000, slot)

    def test_every_required_name_must_complete(self):
        validate_completed(REQUIRED)
        for name in REQUIRED:
            with self.subTest(missing=name), self.assertRaisesRegex(RuntimeError, name):
                validate_completed([completed for completed in REQUIRED if completed != name])
        with self.assertRaisesRegex(RuntimeError, "coverage incomplete"):
            validate_completed((*REQUIRED, REQUIRED[0]))

    def test_arena_cont_observes_the_first_partial_write_without_delay(self):
        from test.q35.execution import check_streams
        port = Mock()
        port.send_break.return_value = b"BREAK  suspended\r\n*"
        step = b"B09F8E7D6C5B4A39"
        with patch.object(check_streams, "time") as clock, \
             patch.object(check_streams, "ram", side_effect=[step[:8], step]) as read:
            clock.monotonic.side_effect = [0, 1]
            check_streams.interrupt_after(port, "cont", step, (0, 4096))
            clock.sleep.assert_not_called()
            self.assertEqual(read.call_count, 2)
            port.send_break.assert_called_once()

    def test_pause_cont_observes_progress_without_continuous_guest_reads(self):
        from test.q35.execution import check_streams
        port = Mock()
        port.send_break.return_value = b"BREAK  suspended\r\n*"
        step = b"abcdefghijklmnop"
        with patch.object(check_streams, "time") as clock, \
             patch.object(check_streams, "ram", side_effect=[step[:8], step]) as read:
            clock.monotonic.side_effect = [0, 1]
            check_streams.interrupt_after(port, "cont", step, (0, 4096), poll_interval=0.01)
            clock.sleep.assert_called_once_with(0.01)
            self.assertEqual(read.call_count, 2)
            port.send_break.assert_called_once()
        # A partial prefix, even after three seconds, cannot trigger BREAK.
        port.reset_mock()
        with patch.object(check_streams, "time") as clock, \
             patch.object(check_streams, "ram", return_value=step[:8]):
            clock.monotonic.side_effect = [0, 3]
            with self.assertRaisesRegex(RuntimeError, "never produced"):
                check_streams.interrupt_after(port, "cont", step, (0, 4096), poll_interval=0.01)
            port.send_break.assert_not_called()

    def test_qemu11_never_credits_the_removed_drain_fixture(self):
        from test.q35.coverage import inventory_for
        legacy = inventory_for("qemu10")
        current = inventory_for("qemu11")
        self.assertEqual(legacy, REQUIRED)
        self.assertEqual(set(legacy) - set(current), {"iommu-no-dma-drain"})
        self.assertEqual(set(current) - set(legacy), {"iommu-caching-mode"})
        for required, wrong in ((legacy, current), (current, legacy)):
            with self.assertRaises(RuntimeError):
                validate_completed(wrong, required)
            with self.assertRaises(RuntimeError):
                validate_completed(set(current) & set(legacy), required)

    def test_isolated_group_checks_its_inventory(self):
        for group, checker, required in (("billy", "check_billy", BILLY),
                                         ("native", "check_native", NATIVE),
                                         ("dma", "check_dma", DMA)):
            def fake(guest, base, vga, scenario, **options):
                for name in required[1:]:
                    with scenario(name):
                        pass

            with self.subTest(group=group), patch.object(suite, checker, fake):
                with redirect_stdout(StringIO()), self.assertRaisesRegex(RuntimeError, required[0]):
                    suite.run(None, (), None, (), None, {}, group, None)

    def test_interrupted_scenario_preserves_its_own_partial_evidence(self):
        def stop(guest, base, vga, scenario):
            for name in ("billy-place", "billy-patch"):
                with scenario(name) as output:
                    (output / "capture.txt").write_text(name)
                    if name == "billy-patch":
                        raise KeyboardInterrupt()

        with TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "q35"
            output.mkdir()
            proof = root / "boot.json"
            with patch.object(suite, "check_billy", stop), redirect_stdout(StringIO()):
                with self.assertRaises(KeyboardInterrupt):
                    suite.run(None, (), None, (), root, {"code_sha256": "fixture"}, "full", proof,
                              evidence_dir=output)
            self.assertEqual(json.loads(proof.read_text()),
                             {"scenarios": [], "markers": [], "code_sha256": "fixture"})
            for name, outcome in (("billy-place", "passed"), ("billy-patch", "interrupted")):
                path = output / "scenarios" / name
                self.assertEqual((path / "capture.txt").read_text(), name)
                self.assertEqual(json.loads((path / "start.json").read_text())["scenario"], name)
                self.assertEqual(json.loads((path / "result.json").read_text())["outcome"], outcome)

    def test_cli_refuses_stale_success_and_existing_scenarios(self):
        with TemporaryDirectory() as directory:
            output = Path(directory)
            proof = output / "boot.json"
            stale = b'{"scenarios":["old"],"markers":["old"]}\n'
            proof.write_bytes(stale)
            args = [sys.executable, "-B", "tools/qemu/q35.py", "--test",
                    "--evidence-dir", str(output)]
            env = dict(os.environ, PYTHONPATH=".")
            result = subprocess.run([*args, "--record", str(proof)], env=env,
                                    capture_output=True, text=True, timeout=5)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Report already exists", result.stderr)
            self.assertEqual(proof.read_bytes(), stale)
            self.assertFalse((output / "scenarios").exists())

            scenarios = output / "scenarios"
            scenarios.mkdir()
            sentinel = scenarios / "prior-capture.txt"
            sentinel.write_bytes(b"prior capture")
            result = subprocess.run(args, env=env, capture_output=True, text=True, timeout=5)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Scenario evidence already exists", result.stderr)
            self.assertEqual(sentinel.read_bytes(), b"prior capture")

    def test_trace_options_preserve_previous_guest_output(self):
        with TemporaryDirectory() as directory:
            trace = Path(directory) / "guest.trace"
            trace.write_text("pci_nvme_identify_ctrl\n")
            with self.assertRaises(FileExistsError):
                trace_options(trace, ("pci_nvme_identify_ctrl",))
            self.assertEqual(trace.read_text(), "pci_nvme_identify_ctrl\n")
            current = trace.with_name("current.trace")
            self.assertEqual(trace_options(current, ("pci_nvme_identify_ctrl",)),
                             ("-D", str(current), "-trace", "pci_nvme_identify_ctrl"))


if __name__ == "__main__":
    unittest.main()
