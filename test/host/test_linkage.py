"""test/host/test_linkage.py  |  Check link boundaries with real Clang COFF.

These fixtures need no guest or link tool. See ../../docs/tools/build.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from tools.build.linkage import TUI_API, TUI_PRIVATE, check_link, check_tui, extract_member
from tools.build.ports import CPUS


class LinkageTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.work = Path(directory.name)

    def object(self, name, code, arch="x86_64", language="c"):
        obj = self.work / (name + ".obj")
        obj.parent.mkdir(exist_ok=True)
        if arch == "x86_64" and "#pragma comment" not in code:
            from tools.build.x86_native import assemble, coff_source
            cpu = CPUS[arch]
            if language == "c":
                code = coff_source(subprocess.check_output(
                    cpu.compiler() + cpu.flags() + ["-S", "-x", "c", "-", "-o", "-"],
                    input=code, text=True))
            assemble(cpu.compiler()[0], code, obj)
            return obj
        flags = ["-ffreestanding", "-fno-stack-protector"] if language == "c" else []
        subprocess.run([os.environ.get("CLANG", "clang"), f"--target={arch}-pc-windows-msvc",
                        *flags, "-x", language,
                        "-c", "-", "-o", obj], input=code, text=True, check=True)
        return obj

    def port(self, sources=(), arch="x86_64", platform="q35"):
        cpu = SimpleNamespace(arch=arch, machine={"x86_64": 0x8664, "aarch64": 0xaa64}[arch])
        return SimpleNamespace(cpu=cpu, platform=platform, sources=lambda: sources)

    def driver(self):
        protocol = self.object("nvme", "extern void driver_order(void); void nvme_main(void) { driver_order(); }")
        support = self.object("support", "void driver_order(void) {} void driver_relax(void) {} void driver_exit(void) {}")
        start = self.object("driver_start", "extern void nvme_main(void); void driver_start(void) { nvme_main(); }")
        return [(Path("drivers/nvme/cpu/x86_64/driver_start.S"), start),
                (Path("drivers/nvme/nvme.c"), protocol),
                (Path("drivers/nvme/cpu/x86_64/support.c"), support)]

    def test_tui_rejects_privileged_calls_without_headers(self):
        for cpu in CPUS.values():
            for caller in ("tui", "field"):
                with self.subTest(cpu=cpu.arch, caller=caller):
                    for name, exports in (("tui", TUI_API), ("field", TUI_PRIVATE)):
                        body = "console_read();" if name == caller else ""
                        code = "extern void console_read(void);\n"
                        code += "".join(f"void {sym}(void) {{ {body} }}\n" for sym in sorted(exports))
                        self.object(name, code, arch=cpu.arch)
                    with self.assertRaisesRegex(ValueError, "forbidden references.*console_read"):
                        check_tui(cpu, self.work)

    def test_efi_excludes_the_tui_and_its_field(self):
        loader = Path("hal/firmware/uefi/loader.c")
        for cpu, board in (("x86_64", "q35"), ("aarch64", "virt")):
            for unit, name in (("tui", "tui_init"), ("field", "field_begin")):
                with self.subTest(cpu=cpu, unit=unit):
                    src = Path("tui/lib") / (unit + ".c")
                    with self.assertRaisesRegex(ValueError, "invalid privileged source"):
                        check_link(self.port([loader, src], cpu, board), "efi", [])
                    code = "void efi_main(void) {} void " + name + "(void) {}"
                    obj = self.object("loader", code, arch=cpu)
                    with self.assertRaisesRegex(ValueError, "forbidden provider for " + name):
                        check_link(self.port([loader], cpu, board), "efi", [(loader, obj)])

    def efi(self, call):
        loader = self.object("loader", "void efi_main(void) {}")
        process = self.object("process", f"extern void {call}(void); void process_run(void) {{ {call}(); }}")
        buffers = self.object("buffers", "void stage0_stream_append(void) {} void buffer_drop(void) {}")
        return [(Path("hal/firmware/uefi/loader.c"), loader), (Path("microkernel/process.c"), process),
                (Path("monitor/buffers/buffers.c"), buffers)]

    def test_experimental_boot_units_cannot_enter_a_live_image(self):
        for arch, platform in (("x86_64", "q35"), ("aarch64", "virt")):
            for source in ("microkernel/handoff.c", "microkernel/placement.c"):
                port = self.port([Path(source)], arch=arch, platform=platform)
                with self.assertRaisesRegex(ValueError, "invalid privileged source inventory"):
                    check_link(port, "efi", [])

    def test_decoder_cannot_link_against_board_internals(self):
        inputs = [
            (Path("hal/firmware/uefi/loader.c"), self.object("loader", "void efi_main(void) {}")),
            (Path("hal/input/keys.c"), self.object("keys", "extern void local(void); void key(void) { local(); }")),
            (Path("hal/board/q35/devices.c"), self.object("board", "void local(void) {}")),
        ]
        with self.assertRaisesRegex(ValueError, "forbidden reference to local"):
            check_link(self.port([src for src, _ in inputs]), "efi", inputs)

    def test_microkernel_can_call_stage0_stream_adapter(self):
        inputs = self.efi("stage0_stream_append")
        check_link(self.port([source for source, _ in inputs]), "efi", inputs)

    def test_handwritten_extern_to_resolvable_monitor_private_symbol_fails(self):
        inputs = self.efi("buffer_drop")
        with self.assertRaisesRegex(ValueError, r"microkernel/process.c: forbidden reference to buffer_drop from monitor/buffers/buffers.c"):
            check_link(self.port([source for source, _ in inputs]), "efi", inputs)

    def program(self):
        start = self.object("start", ".text\n.globl start\nstart: jmp program_main\n", language="assembler")
        main = self.object("count", "void program_main(void) {}")
        return [(Path("test/guest/x86_64/start.S"), start), (Path("test/guest/examples/count.c"), main)]

    def test_uploaded_program_uses_only_its_start_and_source(self):
        inputs = self.program()
        check_link(self.port(), "count", inputs)
        with self.assertRaisesRegex(ValueError, "wrong image membership.*count.c"):
            check_link(self.port(), "copy", inputs)

    def test_compiler_output_uses_only_its_declared_functions(self):
        generated = self.object("output", ".text\n.globl program_main\nprogram_main: call scale\n"
                                "retq\n.globl scale\nscale: retq\n", language="assembler")
        inputs = [self.program()[0], (Path("output.s"), generated)]
        check_link(self.port(), "proof-scale", inputs)
        for image in ("proof-shift", "proof-increments"):
            with self.assertRaisesRegex(ValueError, "forbidden provider for scale"):
                check_link(self.port(), image, inputs)
        with self.assertRaisesRegex(ValueError, "wrong image membership"):
            check_link(self.port(), "proof-scale", self.program())

    def test_renamed_object_still_carries_its_source_identity(self):
        inputs = self.program()
        src = self.work / "copy.c"
        src.write_text("void program_main(void) {}")
        subprocess.run([os.environ.get("CLANG", "clang"), "--target=x86_64-pc-windows-msvc",
                        "-c", src, "-o", inputs[1][1]], check=True)
        with self.assertRaisesRegex(ValueError, "wrong COFF source"):
            check_link(self.port(), "count", inputs)

    def test_program_object_cannot_borrow_another_program_name(self):
        from tools.build.build import link
        inputs = self.program()
        copy = self.object("copy", "void program_main(void) {}")
        with self.assertRaisesRegex(ValueError, "expected count.obj"):
            link(self.port(), "count", [s for s, _ in inputs], [inputs[0][1], copy],
                 ["/out:" + str(self.work / "wrong.exe")])

    def test_privileged_input_cannot_enter_driver_image(self):
        inputs = self.driver()
        inputs.append((Path("hal/firmware/uefi/loader.c"), self.object("loader", "void efi_main(void) {}")))
        with self.assertRaisesRegex(ValueError, "wrong image membership.*hal/firmware/uefi/loader.c"):
            check_link(self.port(), "nvme", inputs)

    def archive(self, *members):
        archive = self.work / "fixtures.a"
        # No archive index is needed when checking and linking selected objects.
        subprocess.run(["ar", "-qcS", archive, *members], check=True)
        return archive

    def test_only_checked_selected_archive_member_can_enter_link(self):
        start, protocol, (source, support) = self.driver()
        wrong_image = self.object("foreign", "void program_main(void) {}")
        archive = self.archive(support, wrong_image)
        out = extract_member(archive, "support.obj", self.work / "extracted.obj")
        check_link(self.port(), "nvme", [start, protocol, (source, out)])
        with self.assertRaisesRegex(ValueError, "link selected archive members"):
            check_link(self.port(), "nvme", [start, protocol, (source, archive)])

    def test_wrong_image_in_selected_archive_member_fails(self):
        start, protocol, (source, _) = self.driver()
        foreign = self.object("foreign", "void program_main(void) {}")
        archive = self.archive(foreign)
        extracted = extract_member(archive, "foreign.obj", self.work / "foreign-extracted.obj")
        with self.assertRaisesRegex(ValueError, "forbidden provider for program_main"):
            check_link(self.port(), "nvme", [start, protocol, (source, extracted)])

    def test_ambiguous_and_missing_archive_members_fail(self):
        _, _, (_, support) = self.driver()
        duplicate = self.object("extra/support", "void driver_order(void) {}")
        archive = self.archive(support, duplicate)
        with self.assertRaisesRegex(ValueError, "ambiguous archive member support.obj"):
            extract_member(archive, "support.obj", self.work / "extracted.obj")
        with self.assertRaisesRegex(ValueError, "missing archive member missing.obj"):
            extract_member(archive, "missing.obj", self.work / "extracted.obj")

    def test_same_machine_foreign_abi_is_rejected(self):
        for annotation in ("", "__attribute__((sysv_abi)) "):
            inputs = self.program()
            # Both have 32-bit long. Only the second passes its first argument in RDI.
            subprocess.run([os.environ.get("CLANG", "clang"), "--target=x86_64-pc-windows-msvc",
                            "-fno-asynchronous-unwind-tables", "-x", "c", "-c", "-", "-o", inputs[1][1]],
                           input=annotation + "long program_main(long x) {return x;}", text=True, check=True)
            with self.assertRaisesRegex(ValueError, "native ABI"):
                check_link(self.port(), "count", inputs)

    def test_machine_must_match_selected_image(self):
        start, protocol, (source, _) = self.driver()
        arm_object = self.object("arm", "void driver_order(void) {}", arch="aarch64")
        with self.assertRaisesRegex(ValueError, r"COFF machine 0xaa64, expected 0x8664"):
            check_link(self.port(), "nvme", [start, protocol, (source, arm_object)])

    def test_armvirt_has_its_own_kernel_entry(self):
        loader = self.object("loader", "void efi_main(void) {}", arch="aarch64")
        arm_entry = self.object("entry", "void kernel_entry(void) {}", arch="aarch64")
        inputs = [(Path("hal/firmware/uefi/loader.c"), loader), (Path("hal/board/virt/start.c"), arm_entry)]
        check_link(self.port([src for src, _ in inputs], arch="aarch64", platform="virt"), "efi", inputs)

    def test_wrong_board_source_list_cannot_authorize_itself(self):
        loader = self.object("loader", "void efi_main(void) {}", arch="aarch64")
        keys = self.object("keys", "void decode(void) {}", arch="aarch64")
        inputs = [(Path("hal/firmware/uefi/loader.c"), loader), (Path("hal/input/keys.c"), keys)]
        port = self.port([src for src, _ in inputs], arch="aarch64", platform="virt")
        with self.assertRaisesRegex(ValueError, "invalid privileged source"):
            check_link(port, "efi", inputs)

    def test_driver_is_unsupported_on_armvirt(self):
        with self.assertRaisesRegex(ValueError, "unsupported link image nvme on aarch64/virt"):
            check_link(self.port(arch="aarch64", platform="virt"), "nvme", [])

    def test_stale_or_repeated_link_entries_fail(self):
        start, protocol, support = self.driver()
        with self.assertRaisesRegex(ValueError, "wrong image membership.*support.c"):
            check_link(self.port(), "nvme", [protocol])
        with self.assertRaisesRegex(ValueError, "duplicate source"):
            check_link(self.port(), "nvme", [start, protocol, support, support])
        alias = self.work / "alias.obj"
        alias.symlink_to(protocol[1])
        with self.assertRaisesRegex(ValueError, "duplicate object input"):
            check_link(self.port(), "nvme", [start, protocol, (support[0], alias)])

    def test_undeclared_library_dependency_fails(self):
        inputs = self.efi("unavailable_api")
        with self.assertRaisesRegex(ValueError, "missing provider for unavailable_api"):
            check_link(self.port([source for source, _ in inputs]), "efi", inputs)

    def test_public_symbol_cannot_move_to_other_provider(self):
        inputs = self.efi("stage0_stream_append")
        source = Path("microkernel/start.c")
        inputs[-1] = (source, self.object("imposter", "void stage0_stream_append(void) {}"))
        with self.assertRaisesRegex(ValueError, "forbidden provider for stage0_stream_append"):
            check_link(self.port([src for src, _ in inputs]), "efi", inputs)

    def test_ambiguous_strong_provider_fails(self):
        start, protocol, (source, _) = self.driver()
        duplicate = self.object("duplicate", "void nvme_main(void) {}")
        with self.assertRaisesRegex(ValueError, "duplicate provider for nvme_main"):
            check_link(self.port(), "nvme", [start, protocol, (source, duplicate)])

    def test_image_base_only_available_to_the_q35_protector(self):
        loader = (Path("hal/firmware/uefi/loader.c"), self.object("loader", "void efi_main(void) {}"))
        use_base = self.object("protection", "extern char __ImageBase; void *base(void) { return &__ImageBase; }")
        for source, allowed in [(Path("hal/cpu/x86_64/protection.c"), True), (Path("monitor/monitor.c"), False)]:
            inputs = [loader, (source, use_base)]
            port = self.port([src for src, _ in inputs])
            if allowed:
                check_link(port, "efi", inputs)
            else:
                with self.assertRaisesRegex(ValueError, "missing provider for __ImageBase"):
                    check_link(port, "efi", inputs)

    def test_compiler_can_pool_identical_readonly_literals(self):
        loader = self.object("loader", 'const char *efi_main(void) { return "shared"; }')
        process = self.object("process", 'const char *process_run(void) { return "shared"; }')
        inputs = [(Path("hal/firmware/uefi/loader.c"), loader), (Path("microkernel/process.c"), process)]
        check_link(self.port([source for source, _ in inputs]), "efi", inputs)

    def test_linker_directives_cannot_supply_hidden_inputs(self):
        source = Path("hal/firmware/uefi/loader.c")
        obj = self.object("loader", '#pragma comment(linker, "/defaultlib:foreign.lib")\nvoid efi_main(void) {}')
        with self.assertRaisesRegex(ValueError, "linker directives are forbidden"):
            check_link(self.port([source]), "efi", [(source, obj)])

    def test_nvme_native_operations_resolve_inside_driver(self):
        check_link(self.port(), "nvme", self.driver())


if __name__ == "__main__":
    unittest.main()
