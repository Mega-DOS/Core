"""test/host/test_matrix.py | Refuse mixed or incomplete emulator evidence.

These fixtures need no emulator. See docs/tools/qemu.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from contextlib import redirect_stdout
from copy import deepcopy
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from test import matrix, short_boot
from test.host.test_virt import MACHINE_MAP, REPORT
from test.matrix import check_traces, compare
from test.q35.startup.check_guest import HELP
from test.q35.storage.check_dma import EVENTS
from tools.qemu.engine import Engine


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


class ShortBoot(unittest.TestCase):
    prompt = ("\r\nMEGA-DOS MACHINE MONITOR 0.1  x86-64  8192 KiB conventional"
              "\r\n4 KiB scratch  COM1  BREAK armed\r\n*")

    def test_q35_needs_a_fresh_program_exit_and_monitor_reply(self):
        port = Mock(started=0)
        port.ready.return_value = self.prompt.encode()
        program = "P0123456789AB"
        replies = [b"OK\r\n*", b"Running\r\nUser CS 33  exit 42\r\n*",
                   HELP.encode(), short_boot.listing(program).encode()]
        with patch.object(short_boot, "upload") as upload, redirect_stdout(StringIO()):
            port.line.side_effect = replies
            result = short_boot.observe_pc(port, program)
            self.assertEqual(result["prompt"], self.prompt)
            upload.assert_called_once_with(port, program, short_boot.PROGRAM)
            for index, wrong in ((1, b"Running\r\n*"), (2, b""), (3, short_boot.listing("OLD").encode())):
                with self.subTest(index=index), self.assertRaises(RuntimeError):
                    port.line.side_effect = replies[:index] + [wrong] + replies[index + 1:]
                    short_boot.observe_pc(port, program)

    def test_arm_needs_this_launch_and_the_complete_live_checkpoint(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            reply = dict(attempt="current", marker=REPORT.decode(), machine_map=MACHINE_MAP)
            log = folder / "serial.log"
            log.write_bytes(REPORT)
            short_boot.check_reply("virt", folder, reply, "current")
            with self.assertRaisesRegex(ValueError, "Stale"):
                short_boot.check_reply("virt", folder, reply, "later")
            # The launcher must refuse a complete but pre-existing capture
            # before starting a new QEMU or reading its success marker.
            with self.assertRaises(FileExistsError):
                short_boot.virt.observe([], folder, 1, terminals=(REPORT,), log=log)
            log.write_bytes(b"firmware only")
            with self.assertRaisesRegex(ValueError, "PL011"):
                short_boot.check_reply("virt", folder, reply, "current")

    def test_short_comparison_still_rejects_mixed_images_and_runs(self):
        rows = [dict(profile=p, target=t, revision="abc", run="short-A", outcome="passed",
                     efi_sha256=t, disk_sha256=t, program_sha256="exit")
                for p in ("qemu10", "qemu11") for t in ("virt", "q35")]
        compare(rows, short=True)
        with self.assertRaises(ValueError):
            compare(rows)
        for wrong in (rows[:3], rows + rows[:1], rows[:3] + rows[:1]):
            with self.assertRaises(ValueError):
                compare(wrong, short=True)
        for i, field in ((0, "run"), (0, "disk_sha256"), (1, "efi_sha256"),
                         (1, "program_sha256"), (2, "revision"), (3, "outcome")):
            wrong = deepcopy(rows)
            wrong[i][field] = "other"
            with self.subTest(field=field), self.assertRaises(ValueError):
                compare(wrong, short=True)

    def test_wrong_engine_and_failed_launch_keep_all_four_timings(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture = root / "qemu"
            fixture.write_bytes(b"fixture")
            digest = sha256(b"fixture").hexdigest()
            pair = dict(code_sha256=digest, vars_sha256=digest)
            (root / "tools/qemu").mkdir(parents=True)
            (root / "tools/qemu/ovmf.json").write_text(json.dumps({"q35": pair}))
            engine = Engine(fixture, root, fixture, fixture)
            argv = ["matrix", "--short", "--resources", tmp, "--q35-qemu11", "11", "--virt-qemu11", "11"]

            def query(command, **kwargs):
                if command[0] == "git":
                    return "abc"
                if command[1] == "-trace":
                    return "\n".join(EVENTS)
                return "QEMU emulator version 11.2.0"

            def launch(command, env, log, timeout):
                if env["PLATFORM"] == "virt":
                    raise RuntimeError("launch failed")
                folder, name = Path(command[3]), command[4]
                inputs = dict(pair, version="QEMU emulator version 11.2.0", qemu_sha256=digest,
                              efi_sha256=digest, disk_sha256=digest,
                              program_sha256=sha256(short_boot.PROGRAM).hexdigest())
                reply = dict(prompt=self.prompt, attempt=name, result=short_boot.RETURN,
                             help=HELP, buffers=short_boot.listing(name))
                serial = self.prompt + reply["result"] + HELP + reply["buffers"]
                (folder / "inputs.json").write_text(json.dumps(inputs))
                (folder / "reply.json").write_text(json.dumps(reply))
                (folder / "com1.bin").write_bytes(serial.encode())

            with patch.object(matrix, "BUILD", root), patch.object(matrix, "ARM_FLASH", pair), \
                 patch.object(matrix, "resolve", return_value=engine), patch.object(matrix, "ROOT", root), \
                 patch.object(matrix.subprocess, "check_output", side_effect=query), \
                 patch.object(short_boot, "disk_image", return_value=b"fixture"), \
                 patch.object(short_boot, "image_path", return_value=fixture), \
                 patch.object(short_boot, "execute", side_effect=launch) as boots, \
                 patch.object(sys, "argv", argv), redirect_stdout(StringIO()), self.assertRaises(SystemExit):
                matrix.main()
            self.assertEqual(boots.call_count, 2)
            folder, = (root / "matrix").iterdir()
            summary = json.loads((folder / "report.json").read_text())
            self.assertEqual(summary["outcome"], "failed")
            expected = {("virt", "qemu10"): "requires QEMU 10", ("virt", "qemu11"): "launch failed",
                        ("q35", "qemu10"): "requires QEMU 10", ("q35", "qemu11"): None}
            for row in summary["results"]:
                board, profile = row["target"], row["profile"]
                error = expected.pop((board, profile))
                report = json.loads((folder / profile / board / "report.json").read_text())
                self.assertGreaterEqual(row["seconds"], 0)
                self.assertEqual(row["seconds"], report["seconds"])
                self.assertEqual(row["outcome"], "failed" if error else "passed", report.get("error"))
                if error:
                    self.assertIn(error, report["error"])
            self.assertFalse(expected)


if __name__ == "__main__":
    unittest.main()
