"""test/host/test_portable.py  |  Exercise the guest compiler on a host alone.

Use real temporary C files and object headers. Never replace a bootable
image to test a failure. See ../../docs/tools/README.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tools.build import portable


class PortableBuild(unittest.TestCase):
    def test_common_source_produces_two_real_objects(self):
        with TemporaryDirectory() as tmp:
            for cpu, expected in (("x86_64", b"\x64\x86"), ("aarch64", b"\x64\xaa")):
                obj = Path(tmp) / (cpu + ".obj")
                portable.compile_unit(Path("executive/lib/display/text.c"), cpu, obj)
                self.assertEqual(obj.read_bytes()[:2], expected)

    def test_x64_native_model_and_convention(self):
        with TemporaryDirectory() as tmp:
            source = Path(tmp) / "exchange.c"
            obj = source.with_suffix(".obj")
            source.write_text("""
                #include <stdint.h>
                #include <stddef.h>
                static_assert(sizeof(long) == 8 && sizeof(void *) == 8);
                static_assert(_Generic((uint64_t)0, unsigned long: 1, default: 0));
                static_assert(_Generic((intptr_t)0, long: 1, default: 0));
                static_assert(sizeof(wchar_t) == 4 && (char)-1 < 0);
                long exchange(long x) { return x; }
            """)
            portable.compile_unit(source, "x86_64", obj)
            # MOV RAX,RDI in the actual COFF, with no Windows home area.
            self.assertIn(bytes.fromhex("4889f8c3"), obj.read_bytes())
            source.write_text("#ifdef __OPTIMIZE__\n__attribute__((ms_abi))\n#endif\n"
                              "long exchange(long x) { return x; }")
            with self.assertRaisesRegex(ValueError, "convention"):
                portable.compile_unit(source, "x86_64", obj)

    def test_reject_an_absolute_text_relocation_with_a_valid_marker(self):
        from struct import pack_into, unpack_from
        with TemporaryDirectory() as tmp:
            source = Path(tmp) / "call.c"
            obj = source.with_suffix(".obj")
            source.write_text("extern void f(void); void caller(void) {f();}")
            portable.compile_unit(source, "x86_64", obj)
            data = bytearray(obj.read_bytes())
            self.assertEqual(data[20:25], b".text")
            rel, = unpack_from("<I", data, 20 + 24)
            self.assertEqual(unpack_from("<H", data, rel + 8), (4,))
            pack_into("<H", data, rel + 8, 2)  # AMD64 ADDR32 instead of REL32.
            obj.write_bytes(data)
            with self.assertRaisesRegex(ValueError, "relocation 2"):
                portable.check_object(source, portable.CPUS["x86_64"], obj)

    def test_reject_an_x64_object_in_the_arm_set(self):
        with TemporaryDirectory() as tmp:
            source = Path("monitor/io/stream.c")
            obj = Path(tmp) / "stream.obj"
            portable.compile_unit(source, "x86_64", obj)
            with self.assertRaisesRegex(ValueError, "monitor/io/stream.c.*aarch64.*8664"):
                portable.check_object(source, portable.CPUS["aarch64"], obj)

    def test_machine_dependency_names_source_and_target(self):
        with TemporaryDirectory() as tmp:
            source = Path(tmp) / "common.c"
            source.write_text('void pause_here(void) { __asm__ volatile("mfence"); }')
            portable.compile_unit(source, "x86_64", Path(tmp) / "good.obj")
            with self.assertRaisesRegex(ValueError, "common.c.*aarch64"):
                portable.compile_unit(source, "aarch64", Path(tmp) / "bad.obj")

    def test_inventory_reports_new_and_retired_units(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("port/new.S", "test/guest/probes/tool.c", "drivers/test/host.c",
                         "tools/host.c", ".build/tools/ignored.c"):
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            retired = {"old.c": ("HAL", "old timer", "replace timer")}
            with self.assertRaisesRegex(ValueError, "port/new.S.*test/guest/probes/tool.c.*old.c"):
                portable.check_inventory(root, (), retired)
            portable.check_inventory(root, ("test/guest/probes/tool.c",),
                                     {"port/new.S": ("CPU", "entry", "per CPU")})


if __name__ == "__main__":
    unittest.main()
