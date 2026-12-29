"""test/host/test_ld_trial.py | Check the LD trial observer without external tools.

See docs/test/ld-trial.md for the distinction between an extract and a rebuild.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from pathlib import Path
import re
import unittest

from test.q35.execution.check_ld_trial import check_calls
from test.compiler import COPY_AS, COPY_CC, COPY_LD
from test.ld_trial import BUILDCHAIN, TINYCC, TOOLS, VECTORS, constant, examples


class LDTrial(unittest.TestCase):
    def test_trial_guide_matches_driver(self):
        guide = Path(__file__).resolve().parents[2] / "docs/test/ld-trial.md"
        text = guide.read_text()
        pins = re.findall(r"^git -C (\S+) switch --detach ([0-9a-f]+)$", text, re.M)
        self.assertEqual(pins, [("../Core-cc65", TOOLS["CC"]["core"]),
                                ("../Buildchain-ld", BUILDCHAIN), ("../tinycc", TINYCC)])
        rows = re.findall(r"^\| `([a-z-]+)` \| `([^`]+)` \| (\d+) \|", text, re.M)
        self.assertEqual([(name, args, int(result)) for name, args, result in rows], list(VECTORS))

    def test_both_compilers_must_exercise_the_call(self):
        asm = b"align:\n retq\nprogram_main:\n call align\n retq\n"
        check_calls(asm, 1)
        for bad in (asm.replace(b"call align", b"# call align"), b".globl align\n" + asm,
                    asm + b" call align\n", asm.replace(b"align:", b"other:")):
            with self.assertRaisesRegex(RuntimeError, "Expected calls"):
                check_calls(bad, 1)

    def test_clang_result_must_be_unambiguous(self):
        entry = b"define hidden noundef i64 @program_main() local_unnamed_addr #0 {\n  ret i64 4294967295\n}\n"
        self.assertEqual(constant(entry), 4294967295)
        helper = entry.replace(b"program_main", b"other")
        self.assertEqual(constant(helper + entry), 4294967295)
        for bad in (helper, entry * 2, entry.replace(b"ret i64", b"ret i32"),
                    entry.replace(b"4294967295", b"%0"), entry.replace(b"ret", b"call void @f()\nret")):
            with self.assertRaises(ValueError):
                constant(bad)

    def test_ld_pin_and_copy_pins_are_distinct(self):
        with self.assertRaisesRegex(ValueError, "Unexpected LD source"):
            list(examples(b"static unsigned align(unsigned n, unsigned step) {return 0;}\n"))
        for name, old in [("CC", COPY_CC), ("AS", COPY_AS), ("LD", COPY_LD)]:
            self.assertNotEqual(TOOLS[name]["buildchain"], old["buildchain"])
            self.assertFalse(TOOLS[name]["dirty"])
            self.assertEqual(TOOLS[name]["sha256"] == old["sha256"], name == "LD")

    def test_worked_examples_cover_unsigned_wrap_and_widening(self):
        values = {args: result for _, args, result in VECTORS}
        self.assertEqual(values["-1, 512"], 0)
        self.assertEqual(values["-1, 1"], 2**32 - 1)
        self.assertEqual(len({name for name, _, _ in VECTORS}), len(VECTORS))


if __name__ == "__main__":
    unittest.main()
