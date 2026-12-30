"""test/host/test_toolchain.py | Regression checks for the Q35 qualification CLI.

These use real rejected inputs without launching a VM. See docs/test/toolchain.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


class Admission(unittest.TestCase):
    def test_exact_engine_qualification(self):
        from test.self_host import check_engine
        check_engine("QEMU emulator version 10.0.12 (local build)")
        check_engine("QEMU emulator version 11.2.0", "qemu11")
        for version in ("10.0.12", "11.2.00", "11.2.0x", "11.1.4", "11.2.1"):
            with self.subTest(version=version), self.assertRaises(ValueError):
                check_engine("QEMU emulator version " + version, "qemu11")
        for wrong in ("QEMU emulator version 11.2.0", "10.0.12", "QEMU emulator version 10.0.120",
                      "QEMU emulator version 11.0.0", "QEMU emulator version 10.0.11"):
            with self.subTest(version=wrong), self.assertRaises(ValueError):
                check_engine(wrong)

    def test_bad_checkout_never_reports_a_rebuild_or_execution(self):
        for driver in ("self_host_ld", "self_host_as", "self_host_cc", "toolchain", "toolchain_capacity"):
            with self.subTest(driver=driver), TemporaryDirectory() as tmp:
                # The Core repo is a real checkout but cannot supply a Buildchain pin.
                proc = subprocess.run([sys.executable, "-B", "-m", "test." + driver,
                                       "--buildchain", ".", "--evidence-root", tmp],
                                      capture_output=True, timeout=15)
                self.assertNotEqual(proc.returncode, 0)
                report, = Path(tmp).glob("*/report.json")
                row = json.loads(report.read_text())
                self.assertEqual(row["outcome"], "failed")
                self.assertIn("Expected clean Buildchain", row["error"])
                for field in ("compiler_rebuilt", "assembler_rebuilt", "linker_rebuilt",
                              "full_linker_rebuilt", "seeds_removed", "second_program_result"):
                    self.assertNotIn(field, row, field)


class ToolchainCases(unittest.TestCase):
    def test_inputs_and_tool_budgets(self):
        from test.guest.probes.toolchain import PROGRAMS
        from test.q35.execution.toolchain import identity
        from test.toolchain import LOCK
        self.assertEqual(LOCK["programs"], {name: identity(source)
                                           for name, (source, _) in PROGRAMS.items()})
        for group in ("seeds", "sources", "products"):
            self.assertEqual(set(LOCK[group]), {"CC", "AS", "LD"})
        for name, stages in LOCK["products"].items():
            with self.subTest(tool=name):
                source = LOCK["sources"][name]["bytes"]
                free = 496 * 1024 - source - stages["CC"]["bytes"]
                self.assertGreaterEqual(free, 24 * 1024)
                for kind, kib in (("CC", 448), ("AS", 128), ("LD", 96)):
                    self.assertGreater(stages[kind]["bytes"], 0)
                    self.assertLessEqual(stages[kind]["bytes"], kib * 1024)

    def test_capacity_changes_only_admitted_input_copies(self):
        from unittest.mock import patch
        from test.toolchain import LOCK, identity
        from test.toolchain_capacity import padded_sources
        data = {key: b"sample" for key in LOCK["sources"]}
        pins = {key: identity(value) for key, value in data.items()}
        record = {"sources": pins}
        with patch("test.toolchain_capacity.load", return_value=data) as admit:
            padded = padded_sources(Path("."), record)
            admit.assert_called_once_with(Path("."), record)
            self.assertEqual(record["original_sources"], pins)
            self.assertEqual(record["sources"], {k: identity(v) for k, v in padded.items()})
            for key, size in (("CC", 73728), ("AS", 32769), ("LD", 16385)):
                self.assertEqual(padded[key], b" " * (size - 6) + b"sample")
                free = 496 * 1024 - size - LOCK["products"][key]["CC"]["bytes"]
                self.assertGreaterEqual(free, 24 * 1024)
            data["CC"] = padded["CC"]
            with self.assertRaisesRegex(ValueError, "CC no longer fits"):
                padded_sources(Path("."), record)

    def test_c23_answers_against_clang(self):
        from test.guest.probes.toolchain import PROGRAMS
        for name, (source, answer) in PROGRAMS.items():
            with self.subTest(name=name):
                ir = subprocess.check_output(
                    [os.environ.get("CLANG", "clang"), "-target", "x86_64-unknown-none-elf",
                     "-std=c23", "-ffreestanding", "-O2", "-S", "-emit-llvm",
                     "-x", "c", "-", "-o", "-"], input=source)
                self.assertRegex(ir, rb"(?m)^ +ret i64 " + str(answer).encode() + rb"$")

    def test_call_requires_aligned_stack_with_a_live_operand(self):
        from test.q35.execution.check_toolchain import check_witness
        asm = (b".text\nf:\n pushq %rbp\n movq %rsp, %rbp\n subq $16, %rsp\n leave\n retq\n"
               b".globl program_main\nprogram_main:\n pushq %rbp\n movq %rsp, %rbp\n"
               b" subq $16, %rsp\n movq %rax, -8(%rbp)\n call f\n leave\n retq\n")
        row = {}
        check_witness(asm, [b"f"], row)
        self.assertEqual(row, {"aligned_calls": ["f"], "static_stack_bytes": 64})
        for change in (b"pushq %rax", b"subq $8, %rsp", b"movq %rax, %rsp", b"jmp f"):
            with self.subTest(change=change), self.assertRaises((RuntimeError, ValueError)):
                check_witness(asm.replace(b"call f", change + b"\n callq f"), [b"f"], {})


if __name__ == "__main__":
    unittest.main()
