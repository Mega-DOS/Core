"""test/host/test_headers.py  |  Exercise the real compiler boundary.

Use disposable include trees on both supported targets. See
../../docs/tools/build.md for the public contract.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.build.headers import check_headers, checked_flags
from tools.build.ports import CPUS


class CompilerBoundary(unittest.TestCase):
    def setUp(self):
        tree = tempfile.TemporaryDirectory()
        self.addCleanup(tree.cleanup)
        self.root = Path(tree.name).resolve()
        self.public = self.file("monitor/include/public/md/monitor/client.h", "int query(void);\n")
        self.private = self.file("monitor/include/private/state.h", "int erase(void);\n")
        self.caller = self.file("microkernel/client.c", "#include <md/monitor/client.h>\n"
                                "int answer(void) { return query(); }\n")

    def file(self, path, text):
        file = self.root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)
        return file

    def check(self, cpu):
        import subprocess
        cmd = cpu.compiler() + cpu.flags()
        flags = checked_flags(self.caller, cpu.arch, cmd, self.root)
        subprocess.run(cmd + flags + ["-fsyntax-only", self.caller], check=True)

    def test_public_client_and_private_bypasses(self):
        original = self.caller.read_text()
        for cpu in CPUS.values():
            self.caller.write_text(original)
            self.check(cpu)
            for include in ("state.h", "../monitor/include/private/state.h",
                            "../monitor/include/public/md/monitor/client.h", "missing.h"):
                with self.subTest(cpu=cpu.arch, include=include), self.assertRaises(ValueError):
                    self.caller.write_text(f'#include "{include}"\n')
                    self.check(cpu)

    def test_tui_compatibility_header_is_an_isolated_interface(self):
        base = "executive/include/public/md/executive/"
        header = self.file(base + "tui.h", "int draw(void);\n")
        self.file(base + "display.h", "int paint(void);\n")
        self.file("tui/include/private/field.h", "int edit(void);\n")
        include = "#include <md/executive/tui.h>\n"
        for cpu in CPUS.values():
            header.write_text("int draw(void);\n")
            self.caller = self.file("tui/lib/tui.c", include + '#include "field.h"\n')
            self.check(cpu)
            self.caller = self.file("executive/test/tui_second.c", include)
            self.check(cpu)
            for name, text in (("tui/lib/tui.c", "#include <md/executive/display.h>\n"),
                               ("executive/lib/display/text.c", include),
                               ("monitor/monitor.c", include),
                               ("hal/input/keys.c", include),
                               ("tui/test/tui_client.c", '#include "field.h"\n'),
                               ("executive/test/tui_second.c", '#include "field.h"\n')):
                self.caller = self.file(name, text)
                with self.subTest(cpu=cpu.arch, source=name), self.assertRaises(ValueError):
                    self.check(cpu)
            header.write_text("#include <md/executive/display.h>\n")
            with self.assertRaisesRegex(ValueError, "forbidden header"):
                check_headers(self.root, cpu)

    def test_native_model_cannot_hide_a_private_dependency(self):
        # The forced model includes stdint.h before guest C is parsed.
        self.caller.write_text('#ifdef UINTPTR_MAX\n#include "../monitor/include/private/state.h"\n#endif\n')
        with self.assertRaisesRegex(ValueError, "forbidden header"):
            self.check(CPUS["x86_64"])

    def test_private_machine_headers_follow_the_port(self):
        for name in ("q35/machine.h", "virt/tree.h", "cpu/aarch64/cpu.h"):
            self.file("hal/include/private/" + name, "struct machine;\n")
        for cpu, source, header in (
                ("aarch64", "board/virt/tree.c", "q35/machine.h"),
                ("x86_64", "board/q35/discovery.c", "virt/tree.h"),
                ("x86_64", "cpu/x86_64/window.c", "cpu/aarch64/cpu.h"),
                ("x86_64", "input/keys.c", "q35/machine.h"),
                ("x86_64", "firmware/uefi/map.c", "q35/machine.h")):
            with self.subTest(source=source, header=header):
                self.caller = self.file("hal/" + source, f'#include "{header}"\n')
                with self.assertRaises(ValueError):
                    self.check(CPUS[cpu])

    def test_inherited_system_path_does_not_hide_an_import(self):
        self.caller.write_text("#include <state.h>\n")
        with patch.dict("os.environ", {"C_INCLUDE_PATH": str(self.private.parent)}):
            for cpu in CPUS.values():
                with self.subTest(cpu=cpu.arch), self.assertRaises(ValueError):
                    self.check(cpu)

    def test_transitive_public_leak_and_symlink(self):
        alias = self.public.with_name("alias.h")
        alias.symlink_to(self.private)
        for include in ('"../../../private/state.h"', '"alias.h"'):
            self.public.write_text(f"#include {include}\n")
            for cpu in CPUS.values():
                with self.assertRaises(ValueError):
                    self.check(cpu)
                with self.assertRaises(ValueError):
                    check_headers(self.root, cpu)

    def test_header_cannot_rely_on_the_previous_include(self):
        self.public.write_text("missing_type read_reply(void);\n")
        for cpu in CPUS.values():
            with self.assertRaises(ValueError):
                check_headers(self.root, cpu)


if __name__ == "__main__":
    unittest.main()
