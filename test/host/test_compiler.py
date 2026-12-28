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

    def test_linker_needs_a_complete_chain(self):
        status, report = self.invoke("--with-linker")
        self.assertEqual(status, 0)
        self.assertEqual(report["target"], "cc65+as+ld")
        self.assertEqual(report["outcome"], "unexercised")
        for name in ("CC.EXE", "AS.EXE", "LD.EXE"):
            self.assertIn(name, report["reason"])
        for name in ("CC.EXE", "AS.EXE"):
            (self.work / name).write_bytes(b"stub")
        status, report = self.invoke("--with-linker", "--compiler-dir", self.work,
                                     "--assembler-dir", self.work)
        self.assertNotEqual(status, 0)
        self.assertIn("LD.EXE", report["reason"])
        self.assertNotIn("boots", report)

    def assert_identity(self, pin, other):
        from test.compiler import artifact
        (self.work / pin["file"]).write_bytes(bytes(pin["bytes"]))
        for metadata, field in [(other, "experiment"), (dict(pin, dirty=True), "dirty"),
                                (dict(pin, buildchain=other["buildchain"]), "buildchain"),
                                (dict(pin, source_sha256="0"*64), "source_sha256"),
                                (pin, "sha256")]:
            raw = dict(metadata, clang="test", lld="test")
            (self.work / "manifest.json").write_text(json.dumps(raw))
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, field):
                artifact(self.work, self.work / "evidence", pin)
            self.assertFalse((self.work / "evidence").exists())

    def test_linker_rejects_substitution_before_boot(self):
        from test.compiler import ASSEMBLER, LINKER
        self.assert_identity(LINKER, ASSEMBLER)

    def test_tool_images_need_the_new_pair(self):
        from test.compiler import ASSEMBLER, LINKER, TOOL_AS, TOOL_LD, artifact
        status, report = self.invoke("--tool-images")
        self.assertEqual((status, report["suite"], report["outcome"]), (0, "tool-images", "unexercised"))
        status, report = self.invoke("--tool-images", "--linker-dir", self.work)
        self.assertNotEqual(status, 0)
        for name in ("CC.EXE", "AS.EXE", "LD.EXE"):
            self.assertIn(name, report["reason"])
        self.assertNotIn("boots", report)
        for pin, old in ((TOOL_AS, ASSEMBLER), (TOOL_LD, LINKER)):
            with self.subTest(tool=pin["file"]):
                (self.work / "manifest.json").write_text(json.dumps(old))
                with self.assertRaisesRegex(ValueError, "buildchain"):
                    artifact(self.work, self.work / "evidence", pin)
        self.assert_identity(TOOL_AS, LINKER)
        self.assert_identity(TOOL_LD, ASSEMBLER)

    def test_native_copy_needs_matching_seeds_and_source(self):
        from test.compiler import COPY_AS, COPY_CC, COPY_LD, REFERENCE, TOOL_AS, TOOL_LD, artifact
        status, report = self.invoke("--native-copy")
        self.assertEqual((status, report["suite"], report["outcome"]), (0, "native-copy", "unexercised"))
        self.assertEqual(report["target"], "ccstream+as+ld")
        for name in ("CC.EXE", "AS.EXE", "LD.EXE", "COPY_SOURCE"):
            self.assertIn(name, report["reason"])
        for pin, old in ((COPY_CC, REFERENCE), (COPY_AS, TOOL_AS), (COPY_LD, TOOL_LD)):
            with self.subTest(tool=pin["file"]):
                (self.work / pin["file"]).write_bytes(b"stub")
                (self.work / "manifest.json").write_text(json.dumps(old))
                with self.assertRaisesRegex(ValueError, "experiment|buildchain"):
                    artifact(self.work, self.work / "evidence", pin)
        status, report = self.invoke("--native-copy", "--compiler-dir", self.work,
                                     "--assembler-dir", self.work, "--linker-dir", self.work)
        self.assertNotEqual(status, 0)
        self.assertIn("COPY_SOURCE", report["reason"])
        self.assertNotIn("boots", report)
        self.assert_identity(COPY_CC, TOOL_AS)
        self.assert_identity(COPY_AS, TOOL_LD)
        self.assert_identity(COPY_LD, REFERENCE)

    def test_assembler_identity_is_separate(self):
        from test.compiler import ASSEMBLER, REFERENCE
        self.assert_identity(ASSEMBLER, REFERENCE)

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
