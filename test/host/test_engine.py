"""test/host/test_engine.py  |  Exercise host discovery without booting guests.

Use disposable PATH and firmware trees. See ../../docs/tools/README.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from contextlib import redirect_stdout
from io import StringIO
import os
from pathlib import Path
import plistlib
from types import SimpleNamespace
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools.qemu import engine


class AddressSpaces(unittest.TestCase):
    ROOT = "  0000000000000000-000000000000ffff (prio 0, i/o): io"
    UART = "    00000000000003f8-00000000000003ff (prio 0, i/o): serial"
    HEADER = "address-space: I/O"

    def connect(self, *rows, present=True):
        # Exercise the same QMP greeting and COM1 decision as a real boot.
        from tools.qemu.q35 import Console
        report = "\r\n".join(("address-space: memory", *rows, "address-space: other", self.UART))
        with patch.object(Console, "_qmp_reply", return_value={"QMP": {}}), \
             patch.object(Console, "execute", return_value=report):
            return Console(SimpleNamespace(stdout=None), None, 0, serial_present=present)

    def test_root_shapes_and_no_uart_fixture(self):
        for kind in ("i/o", "container"):
            root = self.ROOT.replace("i/o", kind)
            with self.subTest(kind=kind):
                self.assertEqual(self.connect(self.HEADER, root, self.UART).uart_base, 0x3f8)
                self.assertIsNone(self.connect(self.HEADER, root, present=False).uart_base)
                with self.assertRaises(RuntimeError):
                    self.connect(self.HEADER, root, self.UART, present=False)

    def test_memory_region_after_io_is_a_different_tree(self):
        pci = "  0000000000000000-ffffffffffffffff (prio 0, i/o): pci"
        port = self.connect(self.HEADER, self.ROOT, self.UART, "memory-region: pci", pci)
        self.assertEqual(port.uart_base, 0x3f8)
        with self.assertRaises(RuntimeError):
            self.connect(self.HEADER, self.ROOT, "memory-region: pci", self.UART)

    def test_legacy_pic_masks_are_full_bytes_on_both_engines(self):
        from test.q35.startup.check_apic import _pic
        def read(mask):
            report = ("ioapic0: id=0x00\n  pin 0 0x00010000 masked\n"
                      f"pic0: irr=0 imr={mask} isr=0\npic1: irr=0 imr={mask} isr=0\n")
            return _pic(SimpleNamespace(hmp=lambda command: report))

        for mask in ("ff", "0xff"):
            self.assertEqual(read(mask), (0, {0: 0x10000}))
        for mask in ("fe", "0xfe", "0xff0", "0x", "0xffZ", "0xff."):
            with self.subTest(mask=mask), self.assertRaises(RuntimeError):
                read(mask)

    def test_missing_duplicate_shifted_and_ambiguous_io(self):
        h, root, uart = self.HEADER, self.ROOT, self.UART
        container = root.replace("i/o", "container")
        for rows in ((root, uart), (h, uart), (h, root), (h, root, root, uart),
                     (h, root, uart, h, container, uart), (h, root, container, uart),
                     (h, root.replace("ffff", "fffe"), uart), (h, root.replace("0-", "1-"), uart),
                     (h, root.replace("prio 0", "prio 1"), uart), (h, root, uart, uart),
                     (h, root, uart.replace("03ff", "03fe")), (h, root, uart.replace("03f8", "03f9")),
                     (h, root, uart.replace("serial", "serial2")), (h, root, uart.replace("i/o", "container")),
                     (h, root, uart, uart.replace("serial", "other")), (h, root, uart, uart.replace("i/o", "container"))):
            with self.subTest(rows=rows), self.assertRaises(RuntimeError):
                self.connect(*rows)


class Discovery(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.local = self.root / "firmware"
        self.local.mkdir()
        self.utm = self.root / "UTM"
        self.resources = self.utm / "Resources/qemu"
        self.resources.mkdir(parents=True)
        for context in (patch.object(engine, "BUILD", self.root),
                        patch.object(engine, "UTM", self.utm),
                        patch.dict(os.environ, PATH=str(self.root), clear=True)):
            context.start()
            self.addCleanup(context.stop)

    def executable(self, name):
        path = self.root / name
        path.touch(mode=0o700)
        return path

    def test_standalone_uses_its_own_resources_and_local_firmware(self):
        for arch, store in (("x86_64", "i386"), ("aarch64", "aarch64")):
            qemu = self.executable("qemu-system-" + arch)
            code = self.local / f"edk2-{arch}-code.fd"
            variables = self.local / f"edk2-{store}-vars.fd"
            code.touch()
            variables.touch()
            self.assertEqual(engine.resolve(arch, self.root), (qemu, None, code, variables))

    def test_explicit_choices_override_environment_and_never_fall_back(self):
        os.environ["QEMU"] = "other"
        os.environ["QEMU_AARCH64"] = "arm"
        other = self.executable("other")
        arm = self.executable("arm")
        chosen = self.executable("chosen")
        options = dict(code=other, variables=arm, resources=self.local)
        self.assertEqual(engine.resolve("x86_64", self.root, **options)[0], other)
        self.assertEqual(engine.resolve("aarch64", self.root, **options)[0], arm)
        self.assertEqual(engine.resolve("aarch64", self.root, chosen, **options),
                         (chosen, self.local, other, arm))
        for key, invalid in (("qemu", "missing"), ("resources", chosen),
                             ("code", self.local), ("variables", self.root / "missing")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                engine.resolve("x86_64", self.root, **dict(options, **{key: invalid}))

    def test_utm_adapter_and_firmware_match_the_selected_cpu(self):
        (self.utm / "Info.plist").write_bytes(plistlib.dumps({"CFBundleShortVersionString": "1"}))
        # The compiler fixture records the framework linked into the adapter.
        self.executable("clang").write_text('#!/bin/sh\necho "$5" > "$8"\n/bin/chmod +x "$8"\n')
        for arch, store in (("x86_64", "i386"), ("aarch64", "arm")):
            name = f"qemu-{arch}-softmmu"
            library = self.utm / "Frameworks" / (name + ".framework") / name
            library.parent.mkdir(parents=True)
            library.touch()
            code = self.resources / f"edk2-{arch}-code.fd"
            variables = self.resources / f"edk2-{store}-vars.fd"
            code.touch()
            variables.touch()
            if arch == "x86_64":
                # Single-pair work defaults to the local reference kit.
                # The combined runner supplies UTM's pair explicitly.
                with self.assertRaisesRegex(ValueError, "firmware"):
                    engine.resolve(arch, self.root)
                code = self.local / code.name
                variables = self.local / variables.name
                code.touch()
                variables.touch()
            with redirect_stdout(StringIO()):
                wrapper, resources, firmware, template = engine.resolve(arch, self.root)
            self.assertEqual(wrapper.read_text().strip(), name)
            self.assertEqual((resources, firmware, template), (self.resources, code, variables))
            if arch == "x86_64":
                continue
            (self.local / code.name).touch()
            with self.assertRaisesRegex(ValueError, "vars"):
                engine.resolve(arch, self.root)

    def test_missing_engine_names_the_target_setting(self):
        self.resources.rmdir()
        firmware = self.root / "firmware.fd"
        firmware.touch()
        with self.assertRaisesRegex(ValueError, "QEMU_AARCH64"):
            engine.resolve("aarch64", self.root, code=firmware, variables=firmware)


if __name__ == "__main__":
    unittest.main()
