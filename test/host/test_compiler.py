"""test/host/test_compiler.py  |  Check external compiler admission without QEMU.

A missing artifact must never earn a translation pass. See docs/test/compiler.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from tools.build.ports import ROOT


class Admission(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)

    def invoke(self, *args):
        process = subprocess.run([sys.executable, "-B", "-m", "test.compiler",
                                  "--evidence-root", self.work, *args],
                                 cwd=ROOT, capture_output=True, text=True, timeout=10)
        self.assertIn("Compiler evidence ", process.stdout, process.stderr)
        run = Path(process.stdout.splitlines()[0].removeprefix("Compiler evidence "))
        return process.returncode, json.loads((run / "report.json").read_text())

    def test_absent_is_unexercised(self):
        status, report = self.invoke()
        self.assertEqual(status, 0)
        self.assertEqual(report["outcome"], "unexercised")
        status, report = self.invoke("--compiler-dir", self.work)
        self.assertNotEqual(status, 0)
        self.assertEqual(report["outcome"], "unexercised")

    def test_assembler_requires_both_tools(self):
        status, report = self.invoke("--with-assembler")
        self.assertEqual(status, 0)
        self.assertEqual(report["outcome"], "unexercised")
        self.assertIn("AS.EXE", report["reason"])
        (self.work / "CC.EXE").write_bytes(b"stub")
        status, report = self.invoke("--compiler-dir", self.work, "--assembler-dir", self.work)
        self.assertNotEqual(status, 0)
        self.assertEqual(report["outcome"], "unexercised")
        self.assertIn("AS.EXE", report["reason"])
        self.assertNotIn("boots", report)

    def test_assembler_identity_is_separate(self):
        from test.compiler import ASSEMBLER, REFERENCE, artifact
        image = bytes(ASSEMBLER["bytes"])
        (self.work / "AS.EXE").write_bytes(image)
        for metadata, field in [(REFERENCE, "experiment"), (dict(ASSEMBLER, dirty=True), "dirty"),
                                (dict(ASSEMBLER, buildchain=REFERENCE["buildchain"]), "buildchain"),
                                (dict(ASSEMBLER, source_sha256="0"*64), "source_sha256"),
                                (ASSEMBLER, "sha256")]:
            raw = dict(metadata, clang="test", lld="test")
            (self.work / "manifest.json").write_text(json.dumps(raw))
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, field):
                artifact(self.work, self.work / "evidence", ASSEMBLER)
            self.assertFalse((self.work / "evidence").exists())

    def test_incomplete_or_substituted_artifact_fails_before_boot(self):
        compiler = bytes(9216)
        (self.work / "CC.EXE").write_bytes(compiler)
        status, report = self.invoke("--compiler-dir", self.work)
        self.assertNotEqual(status, 0)
        self.assertEqual(report["outcome"], "failed")
        self.assertIn("manifest.json", report["error"])

        from test.compiler import REFERENCE
        for field, value in [("dirty", True), ("dirty", 0), ("target", "virt"),
                             ("core", "0" * 40), ("buildchain", "1" * 40),
                             ("source_sha256", "2" * 64), ("file", "OTHER.EXE"),
                             ("bytes", 1), ("clang", ""), ("sha256", sha256(compiler).hexdigest()),
                             ("sha256", REFERENCE["sha256"])]:
            with self.subTest(field=field, value=value):
                manifest = dict(REFERENCE, clang="test", lld="test")
                manifest[field] = value
                (self.work / "manifest.json").write_text(json.dumps(manifest))
                status, report = self.invoke("--compiler-dir", self.work)
                self.assertNotEqual(status, 0)
                self.assertEqual(report["outcome"], "failed")
                self.assertIn(field, report["error"])
                self.assertNotIn("boots", report)


class Translation(unittest.TestCase):
    def test_known_computations(self):
        from test.q35.execution.compiler_output import examples
        linear, square = examples(3, 6, 3, 2)
        self.assertEqual((linear.result, square.result), (29, 295))
        self.assertIn(b"x * 3 + 6", linear.source)
        self.assertIn(b"(x + 6) * (x + 3) - 2", square.source)

    def test_negative_long_exits_as_unsigned_rax(self):
        from test.q35.execution.compiler_output import examples, proof_reply
        square = examples(2, 2, 2, 9000)[1]
        self.assertEqual(square.result, -44901)
        self.assertEqual(proof_reply(square.result), "Running\r\nUser CS 33  exit 18446744073709506715")

    def test_only_expected_text_goes_to_the_assembler(self):
        from test.q35.execution.compiler_output import assembly_text
        good = b".text\n.globl program_main\nprogram_main:\n movq $29, %rax\n retq\n"
        self.assertEqual(assembly_text(good).encode(), good)
        for bad in (b"", good[:-1], good + b".include \"other.s\"\n", good + b"\x00\n",
                    good + b" retq; .text\n"):
            with self.assertRaises(ValueError):
                assembly_text(bad)


if __name__ == "__main__":
    unittest.main()
