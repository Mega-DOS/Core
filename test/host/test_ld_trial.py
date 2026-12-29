"""test/host/test_ld_trial.py | Check the LD trial observer without external tools.

See docs/test/ld-trial.md for the distinction between an extract and a rebuild.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from pathlib import Path
import re
from struct import pack_into, unpack_from
import unittest

from test import (coff_reader as reader, ld_layout as layout, ld_sections as sections,
                  link_object as link, read_sections as parser)
from test.q35.execution.check_ld_trial import check_calls
from test.q35.execution.check_native_copy import check_abi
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

    def test_reader_guide_matches_driver(self):
        guide = Path(__file__).resolve().parents[2] / "docs/test/coff-reader.md"
        text = guide.read_text()
        self.assertIn("git -C ../Buildchain-coff switch --detach " + reader.BUILDCHAIN, text)
        self.assertIn("LD_TRIAL_ARGS=--coff-reader", text)
        rows = re.findall(r"^\| `([a-z]+)` \| (\d+) \| (\d+) \| (\d+) \|", text, re.M)
        self.assertEqual({case: (int(w), int(i), int(n)) for case, w, i, n in rows}, reader.VECTORS)
        self.assertEqual(TOOLS["LD"]["sha256"], reader.TOOLS["LD"]["sha256"])
        for name, pin in reader.TOOLS.items():
            self.assertEqual(pin["buildchain"], reader.BUILDCHAIN)
            self.assertNotEqual(pin["buildchain"], BUILDCHAIN)
            self.assertFalse(pin["dirty"])
            if name != "LD":
                self.assertNotEqual(pin["sha256"], TOOLS[name]["sha256"])

    def test_coff_fields_and_bit_63(self):
        check_abi(reader.OBJECT)
        self.assertEqual(len(reader.OBJECT), 256)
        self.assertEqual(unpack_from("<I", reader.OBJECT, 120)[0], reader.VECTORS["stack"][1])
        for case, (width, pos, value) in reader.VECTORS.items():
            fmt = {16: "<H", 32: "<I", 64: "<Q"}[width]
            self.assertEqual(unpack_from(fmt, reader.payload(case), pos)[0], value)
        self.assertEqual([i for i, (a, b) in enumerate(zip(reader.OBJECT, reader.DAMAGED)) if a != b], [35])
        self.assertEqual(reader.VECTORS["damaged"][2], 2**63)
        self.assertEqual(reader.VECTORS["unaligned"][2], 0xfedcba9876543210)

    def test_reader_call_and_stack_checks(self):
        frame = b" pushq %rbp\n movq %rsp, %rbp\n subq $16, %rsp\n"
        end = b" leave\n retq\n"
        load = b" leaq obj(%rip), %rcx\n movzbq (%rcx), %rax\n"
        asm = (b".rdata\nobj:\n .byte 0\n.text\nu16:\n" + frame + load * 2 + end
               + b".globl program_main\nprogram_main:\n" + frame + b" call u16\n" + end)
        self.assertEqual(reader.check_calls("machine", asm), 64)
        for bad in (asm.replace(b"call u16", b"call u32"), asm.replace(b"$16", b"$8"),
                    b".globl u16\n" + asm, b".globl obj\n" + asm, asm.replace(load, b"", 1),
                    asm.replace(b"call u16", b"jmp u16"), asm.replace(b"$16", b"$16384"),
                    asm.replace(b"call u16", b"movq %rax, -24(%rbp)\n call u16")):
            with self.assertRaises(ValueError):
                reader.check_calls("machine", bad)

    def test_section_guide_and_layout(self):
        guide = Path(__file__).resolve().parents[2] / "docs/test/sections.md"
        text = guide.read_text()
        self.assertIn("git -C ../Buildchain-sections switch --detach " + sections.BUILDCHAIN, text)
        self.assertIn("LD_TRIAL_ARGS=--sections", text)
        exits = re.findall(r"^\| `([a-z-]+)` \| (\d+) \|", text, re.M)
        self.assertEqual(dict(exits), {k: str(v[-1]) for k, v in sections.VECTORS.items()})
        self.assertEqual(sections.TOOLS["LD"]["sha256"], reader.TOOLS["LD"]["sha256"])
        self.assertNotEqual(sections.BUILDCHAIN, reader.BUILDCHAIN)
        self.assertEqual(len(sections.TABLE), 240)
        self.assertEqual(sections.TABLE[160:172], b".mdstack" + bytes(4))
        self.assertEqual(unpack_from("<I", sections.TABLE, 92)[0], 0xc0400040)
        self.assertEqual(sections.payload("after-nul"), sections.payload("prefix"))
        self.assertEqual(sections.payload("after-nul")[20:28], b".text\0\0\x80")

    def test_section_comparison_has_a_real_loop(self):
        prologue = b" pushq %rbp\n movq %rsp, %rbp\n subq $16, %rsp\n"
        asm = (b"equal:\n" + prologue + b" movq %rdx, -8(%rbp)\n.L0:\n"
               b" movzbq (%rax), %rax\n movzbq (%rcx), %rcx\n je .L1\n jmp .L0\n.L1:\n"
               b" leave\n retq\n.globl program_main\nprogram_main:\n" + prologue +
               b" call equal\n leave\n retq\n")
        self.assertEqual(sections.check_calls(asm), 64)
        for bad in (asm.replace(b"jmp .L0", b"jmp .L1"), asm.replace(b"call equal", b"call other"),
                    asm.replace(b"$16", b"$24"), asm.replace(b"-8", b"-32"),
                    asm.replace(b"%rdx", b"%rdi"), b".globl equal\n" + asm):
            with self.assertRaises(ValueError):
                sections.check_calls(bad)

    @staticmethod
    def section_object(data):
        obj = bytearray(220) + data + sections.TABLE
        pack_into("<HHIIIHH", obj, 0, 0x8664, 5, 0, len(obj), 0, 0, 0)
        for i, (key, size, raw) in enumerate((("CODE", 0, 0), ("CONST", len(data), 220),
                                              ("DATA", 240, 220+len(data)), ("ZERO", 56, 0), ("ABI", 0, 0))):
            name, flags = sections.ROWS[key]
            pack_into("<8s8xII12xI", obj, 20+i*40, name, size, raw, flags)
        return obj

    def test_section_object_checks_storage_and_padding(self):
        obj = self.section_object(reader.OBJECT)
        sections.check_object("match", obj)
        for index in (2, 140+16, 140+20, 220+27, 476+9, 476+12, 476+39, 476+239):
            bad = obj.copy()
            bad[index] ^= 1
            with self.assertRaises(ValueError):
                sections.check_object("match", bad)

    def test_parser_guide_and_inputs(self):
        guide = Path(__file__).resolve().parents[2] / "docs/test/read-sections.md"
        text = guide.read_text()
        self.assertIn("git -C ../Buildchain-parser switch --detach " + parser.BUILDCHAIN, text)
        self.assertIn("LD_TRIAL_ARGS=--read-sections", text)
        self.assertEqual(parser.TOOLS["LD"]["sha256"], TOOLS["LD"]["sha256"])
        self.assertEqual(len(parser.RELOCATED), 315)
        check_abi(parser.RELOCATED)
        self.assertEqual(unpack_from("<I", parser.RELOCATED, 8)[0], 280)
        self.assertEqual(parser.RELOCATED[260:280], (bytes(8) + b"\1\0") * 2)
        for case, (data, diagnostic) in parser.VECTORS.items():
            self.assertIn(f"| `{case}` |", text)
            if diagnostic:
                self.assertIn(diagnostic, text)
                original = parser.CONTROL if len(data) == 256 else parser.RELOCATED
                self.assertEqual(len(data), len(original))
                self.assertEqual(sum(a != b for a, b in zip(original, data)), 1)
                caller = parser.caller(case, diagnostic)
                self.assertIn(f'"{diagnostic}", {len(diagnostic)+1})'.encode(), caller)

    def test_parser_checks_both_diagnostic_copies(self):
        data = (reader.DAMAGED + b"truncated sections\0unexpected section\0section fields\0"
                b"BSS payload\0section extent\0MD0-SYSV-LP64-NR\0ABI marker\0stack size\0"
                b"relocation extent\0unexpected COFF bytes\0section fields\0")
        obj = self.section_object(data)
        parser.check_object("fields", obj)
        self.assertEqual(obj.count(b"section fields"), 2)
        with self.assertRaises(ValueError):
            parser.check_object("fields", obj.replace(b"section fields", b"section fieLds"))

    def test_parser_calls_returns_and_peak(self):
        frame = b":\n pushq %rbp\n movq %rsp, %rbp\n subq $16, %rsp\n"
        end = b" leave\n retq\n"
        asm = (b"equal" + frame + end + b"u16" + frame + end +
               b"u32" + frame + 2*b" call u16\n" + end +
               b"u64" + frame + 2*b" call u32\n" + end +
               b"read_sections" + frame + 2*b" call equal\n" + 2*b" call u16\n" +
               5*b" call u32\n" + b" call u64\n" + end + end +
               b".globl program_main\nprogram_main" + frame +
               b" call u16\n call u32\n call read_sections\n" + end)
        self.assertEqual(parser.check_calls("sections", asm), 160)
        for bad in (asm.replace(b"$16", b"$16384", 1), asm.replace(end+end, b" retq\n"+end),
                    asm.replace(b"call u64", b"call u32"), asm.replace(b"call equal", b"call unknown"),
                    asm.replace(b"call u16", b"movq %rax, -24(%rbp)\n call u16", 1)):
            with self.assertRaises(ValueError):
                parser.check_calls("sections", bad)

    def test_layout_pin_and_call_graph(self):
        guide = Path(__file__).resolve().parents[2] / "docs/test/layout.md"
        text = guide.read_text()
        self.assertIn("git -C ../Buildchain-layout switch --detach " + layout.BUILDCHAIN, text)
        self.assertIn("LD_TRIAL_ARGS=--layout", text)
        self.assertEqual(layout.TOOLS["LD"]["source_sha256"], parser.TOOLS["LD"]["source_sha256"])
        self.assertNotEqual(layout.BUILDCHAIN, parser.BUILDCHAIN)

        def function(name, calls):
            return (name + b":\n pushq %rbp\n movq %rsp, %rbp\n subq $16, %rsp\n" +
                    b"".join(b" call " + target + b"\n" for target in calls) +
                    b" leave\n retq\n")

        layout_function = function(b"layout", [b"align"]*3 + [b"copy"]*6 + [b"write_le"]*20)
        layout_function = layout_function.replace(
            b" leave\n retq\n", b" movb %al, (%rcx)\n shrq %cl, %rax\n leave\n retq\n")
        asm = (b".rdata\nobj:\n .byte 17\ndos:\n .byte 77\nmessage:\n .byte 0\n"
               b".data\nsections:\n .zero 240\n.bss\nimage:\n .zero 135168\n"
               b"output:\n .zero 4\nby_index:\n .zero 56\n.text\n" +
               function(b"align", []) + function(b"write_le", []) + function(b"copy", []) +
               layout_function + b".globl program_main\n" + function(b"program_main", [b"layout"]))
        self.assertEqual(layout.check_calls(asm), 96)
        for bad in (asm.replace(b"call layout", b"call align", 1),
                    asm.replace(b"movb %al, (%rcx)", b"movq %rax, (%rcx)"),
                    asm.replace(b"message:", b"other:"), b".globl layout\n" + asm):
            with self.assertRaises(ValueError):
                layout.check_calls(bad)

    def test_link_object_pin_and_call_graph(self):
        guide = Path(__file__).resolve().parents[2] / "docs/test/link-object.md"
        text = guide.read_text()
        self.assertIn("git -C ../Buildchain-link switch --detach " + link.BUILDCHAIN, text)
        self.assertIn("LD_TRIAL_ARGS=--link-object", text)
        self.assertEqual(link.TOOLS["LD"]["source_sha256"], layout.TOOLS["LD"]["source_sha256"])
        self.assertNotEqual(link.BUILDCHAIN, layout.BUILDCHAIN)

        def function(name, calls):
            return (name + b":\n pushq %rbp\n movq %rsp, %rbp\n subq $16, %rsp\n" +
                    b"".join(b" call " + target + b"\n" for target in calls) +
                    b" leave\n retq\n")

        storage = (b".bss\n" + b"".join(label + b":\n .zero 8\n" for label in
                   (b"obj", b"image", b"length", b"output", b"sections", b"by_index",
                    b"symbols", b"culprit", b"where", b"site", b"range", b"value", b"input")))
        bodies = []
        for name, calls in link.CALLS.items():
            if name == b"program_main":
                bodies.append(b".globl program_main\n")
            bodies.append(function(name, calls))
        asm = storage + b".text\n" + b"".join(bodies)
        self.assertEqual(link.check_calls(asm), 192)
        for bad in (asm.replace(b"call link_object", b"call patch", 1),
                    asm.replace(b"culprit:", b"other:", 1),
                    asm.replace(b"subq $16, %rsp", b"subq $8, %rsp", 1),
                    b".globl resolve\n" + asm):
            with self.assertRaises(ValueError):
                link.check_calls(bad)

    def test_reader_object_requires_two_local_rel32_sites(self):
        # A tiny independent object with two LEAs and a local data symbol.
        code = bytes.fromhex("488d0d00000000 488d1500000000")
        table = 140 + len(code) + len(reader.OBJECT) + 16 + 20
        obj = bytearray(table + 36)
        pack_into("<HHIIIHH", obj, 0, 0x8664, 3, 0, table, 2, 0, 0)
        pack_into("<8s8xIII4xH2xI", obj, 20, b".text", len(code), 140, table-20, 2, 0x60300020)
        pack_into("<8s8xII12xI", obj, 60, b".rdata", 256, 154, 0x40400040)
        obj[140:410] = code + reader.OBJECT
        pack_into("<IIHIIH", obj, table-20, 3, 1, 4, 10, 1, 4)
        pack_into("<8sIhHBB", obj, table+18, b"obj", 0, 2, 0, 3, 0)
        reader.check_object("count", obj)
        for at in (140, 143, 154, table-20, table-16, table-12, table-2, table+18, table+34):
            bad = obj.copy()
            bad[at] ^= 1
            with self.assertRaises(ValueError):
                reader.check_object("count", bad)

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
