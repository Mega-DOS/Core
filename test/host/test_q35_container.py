"""test/host/test_q35_container.py | Guard the four Linux observations.

Use disposable records, never firmware. See docs/tools/qemu.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools.qemu.container import compare as runner
from tools.qemu.container.compare import compare, recovered, verify_roms
from tools.qemu.q35 import Console


class LinuxComparison(unittest.TestCase):
    def test_scenario_needs_raw_evidence_even_after_live_success(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for serial in (True, False):
                case = root / ("serial-startup" if serial else "no-com1-headless")
                case.mkdir()
                (case / "start.json").write_text(json.dumps({"scenario": case.name}))
                launch = {"serial_present": serial, "command": ["qemu", "-machine", "pc-q35-10.0"]}
                (case / "launch.json").write_text(json.dumps(launch))
                (case / "result.json").write_text('{"outcome":"passed"}')
                (case / "com1.bin").write_bytes(b"COM1" if serial else b"")
                records = [{"received": {"QMP": {}}}, {"sent": {"execute": "qmp_capabilities"}},
                           {"received": {"return": {}}},
                           {"sent": {"execute": "human-monitor-command", "arguments": {"command-line": "info mtree"}}},
                           {"received": {"event": "STOP"}}, {"received": {"return": "address-space: I/O\n"}}]
                qmp = case / "qmp.jsonl"
                log = b"".join(json.dumps(row).encode() + b"\n" for row in records)
                qmp.write_bytes(log)
                runner.check_scenario(case)
                for name in ("start.json", "launch.json", "com1.bin", "qmp.jsonl", "result.json"):
                    path = case / name
                    saved = path.read_bytes()
                    path.unlink()
                    with self.subTest(missing=name, serial=serial), self.assertRaises((OSError, ValueError)):
                        runner.check_scenario(case)
                    path.write_bytes(saved)
                (case / "com1.bin").write_bytes(b"" if serial else b"unexpected")
                with self.assertRaises(ValueError):
                    runner.check_scenario(case)
                (case / "com1.bin").write_bytes(b"COM1" if serial else b"")
                for bad in (b"", b"{}\n", b"[]\n", log[:-3], log.splitlines(keepends=True)[0],
                            log[:log.rfind(b'{"received"')], log.replace(b'"return"', b'"error"'),
                            log.replace(b'info mtree', b'info registers'),
                            log.replace(b'"return":', b'"error": {}, "return":'),
                            log.replace(b'"event":', b'"return": {}, "event":'),
                            log.replace(b'"address-space: I/O\\n"', b'null'),
                            log.replace(b'"address-space: I/O\\n"', b'""'),
                            log + b'{"sent":{"execute":7}}\n{"received":{"return":{}}}\n'):
                    qmp.write_bytes(bad)
                    with self.subTest(bad=bad), self.assertRaises(ValueError):
                        runner.check_scenario(case)

    def test_producer_inventory_is_checked_before_comparing_runs(self):
        # Cover ordinary, failed, faulted, absent and zero-byte writes.
        plans = ("033 032 023 022 733 732 723 722 F33 F23 003 030 000 002 703 E33").split()
        lines = []
        for mode, out, log in plans:
            lines.append(f"Plan {mode}, capacities {out}/{log}\n")
            lines.append(f"*run PRODUCER PLAN {'BIN' if out != '0' else '-'} {'LOG' if log != '0' else '-'}\n")
            lines.append("Running\r\n")
            good = mode in "0E" and out == "3"
            logged = mode != "F" and log == "3"
            if out != "0" and not good:
                lines.append("Output incomplete\r\n")
            if log != "0" and not logged:
                lines.append("Diagnostics incomplete\r\n")
            end = {"0": "exit 0", "7": "exit 7", "E": "exit 0", "F": "fault 6  error 0"}[mode]
            lines.append(f"User CS 33  {end}\r\n*\n")
            for name, size, complete, data in (("BIN", out, good, b"\0\x80\xff"), ("LOG", log, logged, b"Run")):
                if size != "0":
                    value = "" if mode == "E" else data[:int(size)].hex(" ")
                    lines.append(f"{name} {'save' if complete else 'dump'} {value}\n")
        full = "".join(lines).encode()
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "completion.log"
            path.write_bytes(full)
            self.assertEqual(runner.producer_digest(path), sha256(full).hexdigest())
            for bad in (b"", full[:-1], full[:full.rfind(b"Plan ")], full + full,
                        full.replace(b"Plan E", b"Plan 0"), full.replace(b"LOG save", b"LOG dump")):
                path.write_bytes(bad)
                with self.subTest(length=len(bad)), self.assertRaises(ValueError):
                    runner.producer_digest(path)

    def test_a_failed_first_suite_does_not_suppress_the_other_three(self):
        def guest(args, folder, revision, profile, name, expected):
            failed = (profile, name) == ("qemu10", "q35-utm")
            return dict(profile=profile, target=name, outcome="failed" if failed else "passed",
                        seconds=1.25, error="injected")

        with patch.object(runner.matrix, "run_one", side_effect=guest) as launch:
            rows = runner.suites(None, None, "core", {"q35": 2, "q35-utm": 1})
        self.assertEqual(launch.call_count, 4)
        self.assertEqual([(r["profile"], r["target"]) for r in rows],
                         [("qemu10", "q35-utm"), ("qemu11", "q35-utm"),
                          ("qemu10", "q35"), ("qemu11", "q35")])
        self.assertEqual([r["seconds"] for r in rows], [1.25] * 4)
        self.assertEqual([r["outcome"] for r in rows], ["failed", "passed", "passed", "passed"])
        with self.assertRaisesRegex(ValueError, "suites failed"):
            compare(rows)

    def test_one_complete_run_with_the_same_build_and_exports(self):
        rows = [dict(profile=profile, target=target, outcome="passed", run="new", revision="core",
                     efi_sha256="efi", disk_sha256="disk", alternate_disk_sha256="alt",
                     program_sha256={"copy.exe": "copy"}, retained={"retry": "bytes"})
                for profile in ("qemu10", "qemu11") for target in ("q35", "q35-utm")]
        compare(rows)
        for key in ("run", "revision", "efi_sha256", "disk_sha256", "alternate_disk_sha256",
                    "program_sha256", "retained", "outcome", "target", "profile"):
            other = deepcopy(rows)
            other[-1][key] = "different"
            with self.subTest(key=key), self.assertRaises(ValueError):
                compare(other)
        for wrong in (rows[:-1], rows + rows[:1], rows[:-1] + rows[:1]):
            with self.assertRaises(ValueError):
                compare(wrong)

    def test_require_only_pinned_device_roms(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            expected = {"rom": sha256(b"test").hexdigest()}
            rom = root / "rom"
            rom.write_bytes(b"test")
            verify_roms(root, expected)
            rom.write_bytes(b"bad")
            with self.assertRaises(ValueError):
                verify_roms(root, expected)
            rom.write_bytes(b"test")
            (root / "extra").write_bytes(b"test")
            with self.assertRaises(ValueError):
                verify_roms(root, expected)

    def test_only_balanced_recovered_frames_count(self):
        line = b"Frames before 19000  released 4000  free 23000  owned 0  peak 23000  stack 0\r\n"
        self.assertEqual(recovered(line), 23000)
        for wrong in (line[:-1], line * 2, line.replace(b"free 23000", b"free 22999"),
                      line.replace(b"owned 0", b"owned 1"), line.replace(b"stack 0", b"stack 1"),
                      line.replace(b"peak 23000", b"peak 0")):
            with self.assertRaises(ValueError):
                recovered(wrong)

    def test_qmp_error_or_missing_greeting_cannot_confirm_a_uart(self):
        class Peer(BytesIO):
            def write(self, packet):
                return len(packet)

        for replies in (b'{"return":{}}\n', b'{"QMP":{}}\n{"event":"RESET"}\n{"error":"failed"}\n',
                        b'{"QMP":{}}\n{"return":{}}\n{"error":"no map"}\n'):
            with self.subTest(replies=replies), self.assertRaises(RuntimeError):
                Console(SimpleNamespace(stdout=None), Peer(replies), 0)
