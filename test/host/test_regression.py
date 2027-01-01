"""test/host/test_regression.py  |  Fail closed at the combined command boundary.

Keep the real runners and replace compilation and QEMU in a disposable
checkout. No firmware, display or guest is needed. See ../../docs/tools/README.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
from struct import pack_into
import subprocess
import sys
import textwrap
import time
from tempfile import TemporaryDirectory
import unittest

from tools.build.ports import ROOT
from tools.build.program import PE_OFFSET, executable
from tools.build.x86_native import ABI
from test.host.test_virt import MACHINE_MAP, REFUSAL, REPORT


class Regression(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.history = self.root / ".build/regression"
        self.history.mkdir(parents=True)
        for board in ("q35", "q35-utm", "virt"):
            (self.history / f"{board}.json").write_text('{"outcome":"passed"}')
        for name in ("tools", "test", "monitor/tools"):
            shutil.copytree(ROOT / name, self.root / name)
        (self.root / "Makefile").write_text("test-host:\n\t@echo host fixture\n")
        # Substitute a small PE for the compiler output. The runners
        # must still inspect it before launching any emulator.
        (self.root / "tools/build/build.py").write_text("")
        (self.root / "tools/build/build_programs.py").write_text("")
        self.image = bytearray(executable(bytes(8)))
        self.image[PE_OFFSET-32:PE_OFFSET] = bytes(32)
        self.image[0x24:0x34] = ABI
        pack_into("<H", self.image, PE_OFFSET + 24 + 68, 10)  # PE32+ EFI application
        self.arm = self.root / ".build/aarch64-virt"
        self.arm.mkdir()
        self.engine = self.root / "test engine"
        self.engine.write_text("#!/bin/sh\necho fixture\n")
        self.engine.chmod(0o700)

    def boot(self, *args):
        before = set(self.history.iterdir())
        result = subprocess.run([sys.executable, "-Bm", "test.regression", *args],
                                env={k: v for k, v in os.environ.items() if k != "PYTHONPATH"},
                                cwd=self.root, capture_output=True, text=True, timeout=12)
        created = set(self.history.iterdir()) - before
        self.assertEqual(len(created), 1, result.stdout + result.stderr)
        self.reports = created.pop()
        self.assertIn(str(self.reports.relative_to(self.root)), result.stdout + result.stderr)
        self.assertNotEqual(result.returncode, 0)
        return result.stdout + result.stderr

    def outcome(self, board):
        return json.loads((self.reports / board / "report.json").read_text())["outcome"]

    def boot_arm(self, script, *, timeout=None):
        for name in ("checkpoint.efi", "invalid.efi"):
            (self.arm / name).write_bytes(self.image)
        self.engine.write_text("#!/bin/sh\n"
                               'if [ "$1" = --version ]; then echo "QEMU emulator version fixture"; exit; fi\n'
                               + script)
        limit = ("--timeout", timeout) if timeout else ("--virt-timeout", "0.3")
        return self.boot(*self.pc_inputs(), "--arm-first", "--virt-qemu", str(self.engine),
                         "--virt-code", "Makefile", "--virt-vars", "Makefile", *limit)

    def test_wrong_machine_never_reaches_emulator(self):
        error = self.boot_arm("echo launched; exit 1")
        self.assertIn("aarch64", error)
        self.assertNotIn("launched", error)
        self.assertEqual(self.outcome("virt"), "failed")
        self.assertEqual(self.outcome("q35"), "pending")

    def substitute_runner(self, program):
        runner = self.root / "tools/qemu/virt.py"
        runner.write_text("if __name__ == '__main__':\n"
                          + textwrap.indent(program, "    "))

    def test_zero_exit_without_a_guest_report_cannot_pass(self):
        self.substitute_runner("print('MD-CORE ARM POST-UEFI OK')")
        error = self.boot_arm("exit 0")
        self.assertIn("virt failed", error)
        self.assertEqual(self.outcome("virt"), "failed")
        self.assertEqual(self.outcome("q35"), "pending")

    def test_combined_run_checks_both_qemu_maps_against_their_markers(self):
        proof = dict(markers=[REPORT.decode(), REPORT.decode(), REFUSAL.decode()],
                     machine_maps=[MACHINE_MAP, MACHINE_MAP])

        def run_proof(proof):
            self.substitute_runner(f"""
import json, sys
from pathlib import Path
Path(sys.argv[sys.argv.index('--record') + 1]).write_text(json.dumps({proof!r}))
""")
            return self.boot_arm("exit 0")

        # Even two correct maps and markers cannot replace the live
        # entry, exception and page-table evidence from these launches.
        error = run_proof(proof)
        self.assertEqual(self.outcome("virt"), "failed", error)
        self.assertIn("Missing Arm attempt evidence", error)
        self.assertEqual(self.outcome("q35"), "pending")
        for maps, message in (([MACHINE_MAP], "Expected two QEMU memory maps"),
                              ([MACHINE_MAP, ""], "Missing QEMU memory map"),
                              ([MACHINE_MAP, MACHINE_MAP.replace("0000000009a00fff", "0000000009a01fff")],
                               "PL011 does not match")):
            with self.subTest(message=message):
                error = run_proof(dict(proof, machine_maps=maps))
                self.assertIn(message, error)
                self.assertEqual(self.outcome("virt"), "failed")
                self.assertEqual(self.outcome("q35"), "pending")

    def test_missing_marker_and_unexpected_exit(self):
        pack_into("<H", self.image, PE_OFFSET + 4, 0xaa64)  # COFF machine is now AArch64
        for script, expected in (("echo ArmVirt > serial.log; exec sleep 5", "Timed out"),
                                 ("exit 0", "QEMU exited")):
            with self.subTest(expected=expected):
                error = self.boot_arm(script)
                self.assertIn(expected, error)
                self.assertIn("virt failed", error)
                self.assertEqual(self.outcome("virt"), "failed")
                self.assertEqual(self.outcome("q35"), "pending")

    def test_missed_marker_retains_the_failing_guest_inputs(self):
        pack_into("<H", self.image, PE_OFFSET + 4, 0xaa64)
        self.boot_arm("exit 0")
        details = json.loads((self.reports / "virt/report.json").read_text())
        self.assertEqual(details["outcome"], "failed")
        self.assertTrue((self.reports / "virt/checkpoint-1/serial.log").is_file())
        self.assertIn("QEMU exited", details["error"])
        self.assertEqual(details["machine"].split(",")[0], "virt-10.0")
        self.assertEqual(details["code"], str(self.root / "Makefile"))
        self.assertEqual(len(details["efi_sha256"]), 64)
        self.assertFalse(details.get("markers"))

    def test_signal_killing_runner_also_stops_the_guest(self):
        # The runner cannot execute its finally block after a fatal signal.
        # Leave a sleeping child in its group for the supervisor to reap.
        self.substitute_runner("""
import os
from pathlib import Path
import signal
import subprocess
child = subprocess.Popen(["sleep", "5"])
Path("guest").write_text(str(child.pid))
os.kill(os.getpid(), signal.SIGKILL)
""")
        error = self.boot_arm("exit 0")
        self.assertIn("virt failed", error)
        self.assert_guest_stopped(int((self.root / "guest").read_text()))

    def test_command_timeout_reaps_guest_and_removes_private_flash(self):
        pack_into("<H", self.image, PE_OFFSET + 4, 0xaa64)
        child = self.root / "guest"
        error = self.boot_arm('echo "$$ $PWD" > "$(dirname "$0")/guest"\nexec sleep 10\n',
                              timeout="2")
        self.assertIn("virt failed", error)
        self.assertIn("timed out", error)
        pid, directory = child.read_text().strip().split(" ", 1)
        self.assertFalse(Path(directory).exists())
        self.assert_guest_stopped(int(pid))

    def assert_guest_stopped(self, pid):
        deadline = time.monotonic() + 1
        while time.monotonic() < deadline:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                break
            time.sleep(0.02)
        else:
            self.fail("guest survived runner failure")

    def pc_inputs(self):
        # Give this disposable checkout its own known firmware identities.
        # The real manifest stays pinned and needs no host firmware here.
        path = self.root / "tools/qemu/ovmf.json"
        manifest = json.loads(path.read_text())
        for name, prefix in (("q35", "pc"), ("q35-utm", "utm")):
            for field in ("code", "vars"):
                data = (prefix + field).encode()
                (self.root / (prefix + field)).write_bytes(data)
                manifest[name][field + "_sha256"] = sha256(data).hexdigest()
        path.write_text(json.dumps(manifest))
        pc = self.root / ".build/x86_64-q35"
        pc.mkdir(exist_ok=True)
        (pc / "monitor.efi").write_bytes(self.image)
        return ["--q35-qemu", str(self.engine), "--q35-code", "pccode", "--q35-vars", "pcvars",
                "--utm-code", "utmcode", "--utm-vars", "utmvars"]

    def test_clean_qemu_exit_after_stop_is_a_named_boot_failure(self):
        args = self.pc_inputs()
        # Negotiate QMP, then reproduce the clean reset that motivated
        # this regression. There is no command prompt in the transcript.
        self.engine.write_text("#!" + sys.executable + "\n" + r"""
import os, re, sys
if "--version" in sys.argv:
    print("QEMU emulator version fixture")
    sys.exit(0)
fd = int(re.search(r"id=qmp,fd=(\d+)", " ".join(sys.argv))[1])
os.write(fd, b'{"QMP":{}}\n')
os.read(fd, 1024)
os.write(fd, b'{"return":{}}\n')
assert b"info mtree" in os.read(fd, 1024)
os.write(fd, b'{"return":"address-space: I/O\\n  0-ffff (prio 0, i/o): io\\n'
             b'    03f8-03ff (prio 0, i/o): serial\\n"}\n')
sys.stdout.buffer.write(b'\r\nSTOP  memory map\r\n')
""")
        error = self.boot(*args)
        self.assertIn("STOP  memory map", error)
        self.assertIn("billy-place", error)
        self.assertIn("q35 failed", error)
        self.assertIn("mode=vga", error)
        self.assertEqual(self.outcome("q35-utm"), "pending")

    def test_lone_banner_cannot_replace_vga_and_command_evidence(self):
        args = self.pc_inputs()
        (self.root / "tools/qemu/q35.py").write_text(r"""
import json, sys
from pathlib import Path
proof = Path(sys.argv[sys.argv.index("--record") + 1])
proof.write_text(json.dumps(dict(markers=["\r\nMEGA-DOS MACHINE MONITOR 0.1"])))
""")
        self.assertIn("serial and VGA", self.boot(*args))
        self.assertEqual(self.outcome("q35"), "failed")
        self.assertEqual(self.outcome("q35-utm"), "pending")

    def test_missing_mode_is_distinct_from_the_last_vga_launch(self):
        args = self.pc_inputs()
        for missing, present in (("serial", "vga"), ("vga", "serial")):
            with self.subTest(missing=missing):
                (self.root / "tools/qemu/q35.py").write_text(f"""
import json, sys
from pathlib import Path
print("Q35 mode=vga []")
proof = Path(sys.argv[sys.argv.index("--record") + 1])
proof.write_text(json.dumps(dict(markers=["{present}"], boots=dict({present}=dict(prompt="ok")))))
""")
                self.assertIn(f"missing mode={missing}", self.boot(*args))
                self.assertEqual(self.outcome("q35"), "failed")

    def test_template_changed_during_guest_run(self):
        args = self.pc_inputs()
        (self.root / "tools/qemu/q35.py").write_text("""
from pathlib import Path
Path("pcvars").write_bytes(b"changed")
""")
        self.assertIn("mismatched OVMF input", self.boot(*args))
        self.assertEqual(self.outcome("q35"), "failed")

    def test_pc_timeout_removes_guest_and_private_template(self):
        args = self.pc_inputs()
        self.engine.write_text("""#!/bin/sh
if [ "$1" = --version ]; then echo fixture; exit; fi
echo "$$ $PWD" > "$(dirname "$0")/guest"
exec sleep 10
""")
        error = self.boot(*args, "--timeout", "2")
        self.assertIn("mode=vga", error)
        self.assertIn("timed out", error)
        pid, work = (self.root / "guest").read_text().strip().split(" ", 1)
        self.assert_guest_stopped(int(pid))
        self.assertFalse(Path(work).exists())
        self.assertEqual((self.root / "pcvars").read_bytes(), b"pcvars")

    def test_early_com1_survives_missing_qmp_greeting(self):
        self.boot(*self.pc_inputs())
        self.assertEqual(self.outcome("q35"), "failed")
        first = self.reports / "q35/scenarios/billy-place"
        self.assertEqual((first / "com1.bin").read_bytes(), b"fixture\n")

    def test_second_pair_exits_after_writing_a_report(self):
        args = self.pc_inputs()
        self.write_boot_report()
        runner = self.root / "tools/qemu/q35.py"
        with runner.open("a") as script:
            script.write("""
if name == "q35-utm":
    out = Path(sys.argv[sys.argv.index("--evidence-dir") + 1])
    (out / "partial.trace").write_bytes(b"second")
    sys.exit(17)
""")
        self.boot(*args)
        self.assertEqual(self.outcome("q35"), "passed")
        self.assertEqual(self.outcome("q35-utm"), "failed")
        self.assertEqual(self.outcome("virt"), "pending")
        self.assertEqual((self.reports / "q35-utm/partial.trace").read_bytes(), b"second")
        self.assertIn("17", (self.reports / "q35-utm/report.json").read_text())

    def test_different_disks_fail_the_second_pair(self):
        args = self.pc_inputs()
        self.write_boot_report()
        self.assertIn("disk changed between firmware pairs", self.boot(*args))
        self.assertEqual(self.outcome("q35"), "passed")
        self.assertEqual(self.outcome("q35-utm"), "failed")
        self.assertEqual(self.outcome("virt"), "pending")

    def test_reverse_pairs_and_preserve_old_runs(self):
        args = self.pc_inputs()
        self.write_boot_report()
        inputs = [self.root / p for p in ("pcvars", "utmvars", "pccode", "utmcode")]
        inputs.extend([self.history / "q35.json", self.root / ".build/dma.trace"])
        inputs[-1].write_bytes(b"local experiment")
        before = {p: p.read_bytes() for p in inputs}
        self.boot(*args)
        first = self.reports
        self.assertEqual(self.outcome("q35"), "passed")
        before.update({p: p.read_bytes() for p in first.rglob("*") if p.is_file()})
        error = self.boot(*args, "--utm-first")
        self.assertIn("disk changed between firmware pairs", error)
        self.assertNotEqual(self.reports, first)
        self.assertEqual(self.outcome("q35-utm"), "passed")
        self.assertEqual(self.outcome("q35"), "failed")
        for p, expected in before.items():
            self.assertEqual(p.read_bytes(), expected, p)

    def test_interrupted_runner_retains_partial_evidence(self):
        args = self.pc_inputs()
        (self.root / "tools/qemu/q35.py").write_text("""
from pathlib import Path
import sys, time
out = Path(sys.argv[sys.argv.index("--evidence-dir") + 1])
(out / "partial.trace").write_bytes(b"partial")
time.sleep(20)
""")
        self.assertIn("timed out", self.boot(*args, "--timeout", "1"))
        self.assertEqual(self.outcome("q35"), "failed")
        self.assertEqual((self.reports / "q35/partial.trace").read_bytes(), b"partial")
        self.assertIn("commands", json.loads((self.reports / "q35/report.json").read_text()))

    def test_missing_scenario_cannot_borrow_an_old_report(self):
        args = self.pc_inputs()
        self.write_boot_report()
        runner = self.root / "tools/qemu/q35.py"
        runner.write_text(runner.read_text().replace("scenarios=REQUIRED", "scenarios=REQUIRED[:-1]"))
        self.assertIn("Q35 scenario coverage incomplete", self.boot(*args))
        self.assertEqual(self.outcome("q35"), "failed")

    def write_boot_report(self):
        # Substitute only the runner's report. The coordinator must still
        # reject two individually complete reports of different disks.
        (self.root / "tools/qemu/q35.py").write_text(r"""
from hashlib import sha256
import json, sys
from pathlib import Path
from test.q35.startup.check_guest import HELP
from test.q35.coverage import REQUIRED
name = "q35" if Path(sys.argv[sys.argv.index("--code")+1]).name == "pccode" else "q35-utm"
pair = json.loads(Path("tools/qemu/ovmf.json").read_text())[name]
prompt = "\r\nMEGA-DOS MACHINE MONITOR 0.1  x86-64  4 KiB conventional\r\n4 KiB scratch  COM1  BREAK armed\r\n*"
status = "Q35  RAM pages 32768  conventional 1  image 2  retained 32765\r\nPCIe ECAM D0000000  bytes 10000000\r\nNVMe BAR 800000000  CC 0\r\n"
common = dict(prompt=prompt, status=status, help=HELP, map="UEFI type", ecam=[0xd0000000, 1<<28],
              nvme=[0x800000000, 16384])
vga = dict(common, keyboard_help=HELP, framebuffer=[0x80000000, 1<<24],
           gop=dict(base=0x80000000, width=pair["width"], height=pair["height"]))
common["break"] = "BREAK\r\n*"
proof = dict(pair, scenarios=REQUIRED, code_format="raw", markers=[prompt]*2, boots=dict(serial=common, vga=vga),
             efi_sha256=sha256(Path(".build/x86_64-q35/monitor.efi").read_bytes()).hexdigest(),
             disk_sha256=sha256(name.encode()).hexdigest())
Path(sys.argv[sys.argv.index("--record")+1]).write_text(json.dumps(proof))
""")

    def test_duplicate_mixed_wrong_or_missing_second_pair(self):
        args = self.pc_inputs()
        for code, template in (("pccode", "pcvars"), ("utmcode", "pcvars"),
                               ("Makefile", "utmvars"), ("missing.fd", "utmvars")):
            with self.subTest(code=code, template=template):
                args[-3], args[-1] = code, template
                error = self.boot(*args)
                self.assertIn("q35-utm failed", error)
                self.assertEqual(self.outcome("q35"), "pending")
                self.assertEqual(self.outcome("q35-utm"), "failed")
                self.assertFalse((self.reports / "q35/console.log").read_text())

    def test_incomplete_pair_cannot_inherit_a_template_or_stale_result(self):
        error = self.boot("--q35-code", "Makefile")
        self.assertIn("supply both", error)
        self.assertEqual(self.outcome("q35"), "failed")
        self.assertEqual(self.outcome("q35-utm"), "pending")

    def test_missing_q35_firmware_clears_both_previous_passes(self):
        pc = self.root / ".build/x86_64-q35"
        pc.mkdir(exist_ok=True)
        (pc / "monitor.efi").write_bytes(self.image)
        error = self.boot("--q35-code", "missing.fd", "--q35-vars", "missing-vars.fd",
                          "--q35-qemu", str(self.engine))
        self.assertIn("q35", error)
        self.assertIn("missing.fd", error)
        self.assertEqual(self.outcome("q35"), "failed")
        self.assertEqual(self.outcome("virt"), "pending")


if __name__ == "__main__":
    unittest.main()
