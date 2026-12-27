"""hal/test/cpu/x86_64/test_x86_stack.py  |  Check call graphs before spending time booting a guest.

Small compiler excerpts exercise the assumptions in x86_stack.py. The build
also inspects our real C and assembly on every run. See ../../../../docs/tools/README.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

import unittest

from hal.tools.x86_stack import bounds, calls, check_handoff
from tools.build.ports import ROOT


class StackChecks(unittest.TestCase):
    def test_shared_leaf_and_return_addresses(self):
        graph = {"start": {"one", "two"}, "one": {"leaf"}, "two": {"leaf"}, "leaf": set()}
        frames = {"start": 32, "one": 16, "two": 32, "leaf": 16}
        self.assertEqual(bounds(graph, frames)["start"], (96, "start -> two -> leaf"))

    def test_fault_budget_includes_vector_and_rounded_error_frame(self):
        from hal.tools.x86_stack import ASM, check_kernel_stack
        graph = {name: targets for name, (_, targets) in ASM.items()}
        frames = {name: size for name, (size, _) in ASM.items()}
        graph.update(efi_main={"enter"}, kernel_entry=set(), raw_handoff=set(),
                     console_interrupt=set(), stop=set())
        frames.update(efi_main=0, kernel_entry=0, raw_handoff=0, console_interrupt=0, stop=184)
        # 56 tagged bytes round to 64. Another eight precede the C frame.
        check_kernel_stack(256, graph, frames)
        with self.assertRaisesRegex(ValueError, "fault_entry"):
            check_kernel_stack(255, graph, frames)

    def test_cycle_before_inlining(self):
        graph = calls("define void @a() {\n  call void @b()\n}\n"
                      "define void @b() {\n  call void @a()\n}", True)
        with self.assertRaisesRegex(ValueError, "Cycle"):
            bounds(graph, dict.fromkeys(graph, 0))

    def test_font_label_has_no_stack_frame(self):
        code = ".text\na: # @a\n\tcallq\tdraw\n.section\t.rdata,\"dr\"\nfont: # @font\n\t.zero 9"
        self.assertEqual(calls(code, False), {"a": {"draw"}})

    def test_unknown_helper(self):
        graph = calls("a: # @a\n\tcallq\tmissing", False)
        with self.assertRaisesRegex(ValueError, "missing"):
            bounds(graph, {"a": 32})

    def test_handoff_has_one_terminal_jump(self):
        source = (ROOT / "hal/cpu/x86_64/handoff.S").read_text()
        check_handoff(source)
        for edit in ("call *%rdi", "jmp *%rdx", "push %rax\n    jmp *%rdi", ".byte 0xc3"):
            with self.assertRaisesRegex(ValueError, "raw handoff"):
                check_handoff(source.replace("jmp *%rdi", edit))

    def test_unknown_target(self):
        for code in ("\tcallq\t*%rax", "\tjmp\t*%rdx", "\tjmp\ttail"):
            with self.assertRaises(ValueError):
                calls("a: # @a\n" + code, False)
        with self.assertRaises(ValueError):
            calls("define void @a() {\n  call void %0()\n}", True)


if __name__ == "__main__":
    unittest.main()
