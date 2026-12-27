"""test/host/test_ports.py  |  Exercise build selection without booting a guest.

Negative requests must fail before the runner reads any image. Use a
private checkout for those requests. See ../../docs/tools/README.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

from tools.build.build import ROOT
from tools.build.ports import CPUS, Port


class PortSelection(unittest.TestCase):
    def test_crossed_pair_and_unsupported_programs_cannot_reuse_an_image(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copyfile(ROOT / "Makefile", root / "Makefile")
            for folder in ("tools", "drivers/tools", "hal/tools", "monitor/tools", "test"):
                shutil.copytree(ROOT / folder, root / folder)
            previous = root / ".build/monitor.efi"
            previous.parent.mkdir()
            previous.write_bytes(b"previous x64 image")
            for arch, platform, action, message in (
                    ("x86_64", "virt", "build", "Unsupported"),
                    ("aarch64", "q35", "programs", "Unsupported"),
                    ("aarch64", "virt", "programs", "Q35 only"),
                    ("aarch64", "virt", "runner", "Q35 only")):
                with self.subTest(arch=arch, platform=platform, action=action):
                    command = ["python3", "-B", "tools/qemu/q35.py"] if action == "runner" else [
                        "make", action, f"ARCH={arch}", f"PLATFORM={platform}"]
                    result = subprocess.run(command, env=dict(os.environ, ARCH=arch, PLATFORM=platform),
                                            cwd=root, text=True, capture_output=True, timeout=10)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(message, result.stderr)
                    self.assertIn(f"{arch}/{platform}", result.stderr)
                    self.assertEqual(previous.read_bytes(), b"previous x64 image")
                    self.assertEqual(list(previous.parent.iterdir()), [previous])

    def test_failed_abi_build_preserves_all_working_outputs(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for folder in ("tools", "test/guest", "drivers", "hal", "microkernel", "executive", "monitor"):
                shutil.copytree(ROOT / folder, root / folder)
            shutil.copyfile(ROOT / "Makefile", root / "Makefile")
            build = root / ".build"
            output = build / "x86_64-q35"
            output.mkdir(parents=True)
            if (ROOT / ".build/tools").exists():
                (build / "tools").symlink_to(ROOT / ".build/tools")
            previous = output / "monitor.efi"
            previous.write_bytes(b"working EFI")
            first = output / "copy.exe"
            first.write_bytes(b"working copy")

            def reject(action, reason):
                result = subprocess.run(["make", action], cwd=root, capture_output=True, text=True, timeout=60)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(reason, result.stderr)
                self.assertEqual(previous.read_bytes(), b"working EFI")
                self.assertEqual(first.read_bytes(), b"working copy")
                self.assertEqual(set(output.iterdir()), {previous, first})

            entry = root / "hal/cpu/x86_64/entry.S"
            entry.write_text(entry.read_text().replace("push %rdi", "push %rax"))
            reject("build", "interrupt entry")
            # COUNT follows COPY. A late failure must leave both images alone.
            target = root / "test/guest/examples/count.c"
            target.write_text("long program_main(long x) { volatile char area[4096]; "
                              "area[x & 4095] = 1; return area[x & 4095]; }")
            reject("programs", "Stack budget exceeded")
            target.write_text("__attribute__((ms_abi)) long program_main(long x) {return x;}")
            reject("programs", "calling convention")

    def test_arm_has_its_own_efi_and_only_the_shared_startup(self):
        arm = Port(CPUS["aarch64"], "virt")
        sources = arm.sources()
        for name in ("hal/firmware/uefi/aarch64/efi.S", "hal/cpu/aarch64/takeover.S", "hal/board/virt/start.c",
                     "hal/board/virt/binding.c", "hal/board/virt/tree.c",
                     "hal/firmware/uefi/loader.c", "hal/firmware/uefi/map.c", "microkernel/memory.c"):
            self.assertIn(Path(name), sources)
        self.assertFalse(any("x86_64" in str(p) or "q35" in str(p)
                             or p.parts[0] in ("drivers", "monitor") for p in sources))

    def test_efi_requires_an_initialized_aligned_entry_and_firmware_subsystem(self):
        from tools.build.program import executable
        from tools.build.ports import check_efi
        from struct import pack_into
        # Reuse the one-section PE builder. No instruction is executed.
        image = bytearray(executable(bytes(8)))
        stale = bytearray(image)
        pack_into("<H", stale, 0x98 + 68, 10)
        check_efi(stale, CPUS["x86_64"], "fixture")
        stale[0x24:0x34] = bytes(16)
        with self.assertRaisesRegex(ValueError, "native ABI"):
            check_efi(stale, CPUS["x86_64"], "fixture")
        pack_into("<H", image, 0x84, 0xaa64)
        opt = 0x98
        with self.assertRaisesRegex(ValueError, "EFI application"):
            check_efi(image, CPUS["aarch64"], "fixture")
        pack_into("<H", image, opt + 68, 10)
        check_efi(image, CPUS["aarch64"], "fixture")
        with self.assertRaisesRegex(ValueError, "x86_64"):
            check_efi(image, CPUS["x86_64"], "fixture")
        for entry in (0, 0x1001, 0x1008):
            pack_into("<I", image, opt + 16, entry)
            with self.assertRaisesRegex(ValueError, "EFI entry"):
                check_efi(image, CPUS["aarch64"], "fixture")

        # The entry is aligned, but a five-byte .text leaves only one
        # byte at +4. A64 requires a whole four-byte instruction.
        pack_into("<I", image, opt + 16, 0x1004)
        pack_into("<I", image, opt + 240 + 8, 5)
        with self.assertRaisesRegex(ValueError, "EFI entry"):
            check_efi(image, CPUS["aarch64"], "fixture")

    def test_common_kernel_sources_have_declared_image_membership(self):
        from tools.build.guest_sources import PORTABLE, UNLINKED_PORTABLE
        sources = Port(CPUS["x86_64"], "q35").sources()
        # Compiling on two CPUs never gives an upload or driver permission
        # to join the privileged link. Require explicit membership there.
        arm_sources = Port(CPUS["aarch64"], "virt").sources()
        for unit in PORTABLE:
            if unit in UNLINKED_PORTABLE:
                self.assertNotIn(Path(unit), sources)
                self.assertNotIn(Path(unit), arm_sources)
            elif Path(unit).parts[0] in ("executive", "hal", "microkernel", "monitor"):
                self.assertIn(Path(unit), sources)
        # The monitor needs only the pure parser after retirement. No
        # driver entry point, queue operations or uploads may be linked.
        self.assertEqual([p for p in sources if p.parts[0] in ("drivers", "test")],
                         [Path("drivers/gpt/gpt.c")])

    def test_selected_stubs_include_the_actual_boot_entry(self):
        from tools.build.build import prepare_assembly
        port = Port(CPUS["x86_64"], "q35")
        with TemporaryDirectory() as tmp:
            sources = [p for p in port.sources() if p.name != "efi.S"]
            with self.assertRaisesRegex(ValueError, "Assembly contract"):
                prepare_assembly(port, Path(tmp), sources)

    def test_missing_interrupt_save_cannot_pass(self):
        from tools.build.build import prepare_assembly
        port = Port(CPUS["x86_64"], "q35")
        with TemporaryDirectory() as tmp:
            work = Path(tmp)
            entry = work / "entry.S"
            original = (ROOT / "hal/cpu/x86_64/entry.S").read_text()
            for register in ("rdi", "rsi"):
                entry.write_text(original.replace("push %" + register, "push %rax"))
                with self.assertRaisesRegex(ValueError, "interrupt"):
                    prepare_assembly(port, work, [entry if p.name == "entry.S" else p for p in port.sources()])

    def test_firmware_bridge_cannot_move_the_callers_stack(self):
        from tools.build.build import prepare_assembly
        port = Port(CPUS["x86_64"], "q35")
        with TemporaryDirectory() as tmp:
            work = Path(tmp)
            adapter = work / "hal/firmware/uefi/x86_64/efi.S"
            adapter.parent.mkdir(parents=True)
            source = (ROOT / "hal/firmware/uefi/x86_64/efi.S").read_text()
            selected = [p if p.name != "efi.S" else adapter for p in port.sources()]
            for edit in ("pop %rax", "add $32, %rsp"):
                adapter.write_text(source.replace("firmware_exit:", "firmware_exit:\n    " + edit))
                with self.assertRaisesRegex(ValueError, "UEFI adapter"):
                    prepare_assembly(port, work, selected)

    def test_wrong_boot_stack_register_is_not_a_verified_stub(self):
        from hal.tools.x86_stack import check_takeover
        source = (ROOT / "hal/cpu/x86_64/takeover.S").read_text()
        check_takeover(source)
        with self.assertRaisesRegex(ValueError, "stack entry"):
            check_takeover(source.replace("mov %rdx", "mov %r8"))

    def test_reject_wrong_machine_before_running(self):
        from tools.build.program import EXIT, executable
        from tools.build.ports import check_pe
        data = executable(EXIT)
        check_pe(data, CPUS["x86_64"], "fixture")
        with self.assertRaisesRegex(ValueError, "fixture.*aarch64"):
            check_pe(data, CPUS["aarch64"], "fixture")


if __name__ == "__main__":
    unittest.main()
