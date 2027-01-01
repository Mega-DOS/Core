"""hal/test/cpu/aarch64/test_arm_stack.py  |  Exercise the Arm build's two stack budgets.

Use the actual AArch64 compiler and stubs with small C call graphs.
See ../../../../docs/tools/README.md for the limits of static stack accounting.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from hal.tools.arm_stack import arm_objects
from tools.build.ports import CPUS, Port, ROOT


class ArmStack(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.port = Port(CPUS["aarch64"], "virt")
        self.efi = ROOT / "hal/firmware/uefi/aarch64/efi.S"
        self.takeover = ROOT / "hal/cpu/aarch64/takeover.S"
        self.protect = ROOT / "hal/cpu/aarch64/protect.S"

    def build(self, kernel="", loader="", flags=()):
        source = self.work / "fixture.c"
        source.write_text(f"""
            unsigned long long boot_services, runtime_services;
            void enter(void *, unsigned long long, void *);
            void noop(void) {{}}
            void efi_main(void *p) {{ {loader} enter(p, 0, p); }}
            void kernel_entry(void) {{ {kernel} }}
        """)
        with redirect_stdout(StringIO()) as report:
            objects = arm_objects(self.port, self.work, [self.efi, self.takeover, self.protect, source],
                                  self.port.cpu.flags() + list(flags))
        self.assertTrue(all(obj.is_file() for obj in objects))
        return report.getvalue()

    def test_unreviewed_stubs_are_rejected_after_preprocessing(self):
        folder = self.work / "input"
        folder.mkdir()
        efi, takeover = self.efi, self.takeover
        for original, before, after in (
            (efi, "#232", "#224"),
            (efi, "br x16", "blr x16"),
            (takeover, "mov sp, x2", "mov sp, x1"),
            (takeover, "bl kernel_entry", ".word 0xd10043ff\n    bl kernel_entry"),
        ):
            self.efi, self.takeover = efi, takeover
            altered = folder / original.name
            altered.write_text(original.read_text().replace(before, after))
            if original == efi:
                self.efi = altered
            else:
                self.takeover = altered
            with self.subTest(after=after), self.assertRaisesRegex(ValueError, "stub"):
                self.build()

    def test_reject_unbounded_calls_even_before_optimization(self):
        for snippet in ("void (*f)(void) = noop; f();", "if (boot_services) kernel_entry();",
                        "extern void helper(void); helper();", '__asm__("sub sp, sp, #16");',
                        '__asm__("sub sp, sp, #16 // @noop(");',
                        'volatile char *p=__builtin_alloca(boot_services); p[0]=1;'):
            with self.subTest(snippet=snippet), self.assertRaises(ValueError):
                self.build(kernel=snippet)

    def test_vector_frame_and_exception_return_are_checked(self):
        original = self.protect.read_text()
        folder = self.work / "vector"
        folder.mkdir()
        self.protect = folder / "protect.S"
        for before, after in (("#-32", "#-48"), ("#0x3c4", "#0x3c5"), ("eret", "ret"),
                              ("tlbi vmalle1", "nop"), ("b fatal", "b sync"),
                              ("msr TTBR0_EL1, x0\n    isb\n    tlbi vmalle1",
                               "msr TTBR0_EL1, x0\n    isb\n    nop"),
                              ("at s1e0w, x0", "at s1e1w, x0"),
                              ("cmp x10, #4096", "cmp x10, #4095"),
                              ("cmp x2, #48", "cmp x2, #49"),
                              ("ldp x7, x8, [x9, #32]", "ldp x7, x8, [x9, #40]")):
            self.protect.write_text(original.replace(before, after))
            with self.subTest(after=after), self.assertRaisesRegex(ValueError, "stub"):
                self.build()

    def test_check_optimized_output_too(self):
        for snippet in ('__asm__("sub sp, sp, #16");', '__asm__("b noop");',
                        'void (*volatile f)(void) = noop; f();'):
            with self.subTest(snippet=snippet), self.assertRaises(ValueError):
                self.build(kernel=f"\n#ifdef __OPTIMIZE__\n{snippet}\n#endif\n")

    def test_reject_optimized_tail_transfer(self):
        with self.assertRaisesRegex(ValueError, "transfer"):
            self.build(flags=["-foptimize-sibling-calls"])

    def test_only_loader_may_use_firmware_dispatch(self):
        call = "extern void firmware_map(void); firmware_map();"
        self.build(loader=call)
        with self.assertRaisesRegex(ValueError, "firmware_map"):
            self.build(kernel=call)

    def test_link_register_needs_no_stack_slot_for_native_leaf(self):
        lines = self.build().splitlines()
        self.assertRegex(lines[0], r"/\s+4096 bytes  efi_main$")
        self.assertRegex(lines[1], r"^\s*0 /\s+16384 bytes  enter -> kernel_entry$")


if __name__ == "__main__":
    unittest.main()
