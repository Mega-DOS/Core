"""test/host/test_kernel_image.py | Compare the three A2 descriptions without execution.

Use the published #49 identities, not a golden file made by this writer.
See docs/tools/build.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import shutil
from struct import pack, unpack_from
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from hal.tools.x86_stack import check_budget
from tools.build import _locate_protocol as probe
from tools.build import kernel_evidence as evidence
from tools.build import kernel_image as writer
from tools.build.inspect_kernel import inspect
from tools.build.kernel_fixture import compile_reader, read_kernel, publish_example
from tools.build.ports import ROOT
from tools.build.program import executable, EXIT


def change(data, offset, replacement):
    return data[:offset] + replacement + data[offset + len(replacement):]


class LocateProtocol(unittest.TestCase):
    def fit(self, closed, entry, expected):
        required, path = closed[entry]
        self.assertEqual(required, expected)
        sizes = {entry: (required, " -> ".join(map(hex, path)))}
        # Reuse the host comparison, without choosing a service budget.
        with redirect_stdout(StringIO()):
            check_budget(sizes, entry, 0, expected)
            with self.assertRaisesRegex(ValueError, "budget exceeded"):
                check_budget(sizes, entry, 0, expected - 1)

    def test_transfer_coverage(self):
        # Independent of installed firmware or LLVM. Exercise both arms,
        # two sequential calls to one leaf and a tail JMP with no new slot.
        code = {0: (1, "pushq", "%rbx"), 1: (2, "je", "0x3"),
                2: (3, "callq", "0x8"), 3: (4, "callq", "0x8"),
                4: (5, "popq", "%rbx"), 5: (6, "retq", ""),
                8: (9, "jmp", "0xa"), 10: (11, "subq", "$0x28, %rsp"),
                11: (12, "addq", "$0x28, %rsp"), 12: (13, "retq", "")}
        frames = probe.trace(code, 0)
        self.assertEqual(frames, {0: (8, {2: (8, 16), 3: (8, 16)}), 8: (40, {})})
        self.fit(probe.closed_paths(frames), 0, 56)
        self.assertFalse(probe.closed_paths({0: frames[0]}))
        for op, arg in (("callq", "*%rax"), ("jmpq", "*%rax"), ("callq", "0")):
            with self.subTest(op=op, arg=arg):
                altered = probe.trace({**code, 2: (3, op, arg)}, 0)
                self.assertNotIn(0, probe.closed_paths(altered))
        for pc, instruction in ((1, ("je", "0x7")), (1, ("je", "0x5")),
                                (3, ("callq", "0xff")), (10, ("movq", "%rax, %rsp")),
                                (11, ("retq", "")), (12, ("unknown", "")),
                                (2, ("rep", "retq")), (2, ("jother", "0x5"))):
            with self.subTest(pc=pc, instruction=instruction), self.assertRaises(ValueError):
                probe.trace({**code, pc: (pc+1, *instruction)}, 0)

    def test_missing_and_wrong_input(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with self.assertRaises(FileNotFoundError):
                probe.selected_core("q35", root)
            (root / "edk2-x86_64-code.fd").write_bytes(b"BOOTSERV")
            with self.assertRaisesRegex(ValueError, "q35 code mismatch"):
                probe.selected_core("q35", root)

    def test_installed_pairs(self):
        # These are fixed independent readbacks. Without local pins the
        # command must still refuse and explain the unavailable evidence.
        for pair, table, entry, restore, count, helper, cost, event, indirect, reloc in (
                ("q35", 0x26ec0, 0x40fc, 0xd952, 100, 0x121a1, 32, 0xdb74, 2168, 0x32300),
                ("q35-utm", 0x15500, 0xbe01, 0x80a4, 72, 0xb192, 176, 0x8183, 2184, 0x18b74)):
            with self.subTest(pair=pair):
                folder = probe.FOLDERS[pair]
                code = folder / "edk2-x86_64-code.fd"
                if not code.exists() or not (folder / "edk2-i386-vars.fd").exists():
                    self.skipTest(f"{pair} firmware pair absent")
                with tempfile.TemporaryDirectory() as tmp:
                    staged = Path(tmp)
                    shutil.copyfile(code, staged / code.name)
                    (staged / "edk2-i386-vars.fd").write_bytes(b"wrong template")
                    with self.assertRaisesRegex(ValueError, "vars mismatch"):
                        probe.selected_core(pair, staged)
                core = probe.selected_core(pair, folder)
                system = 0x27500 if pair == "q35" else 0x16100
                self.assertEqual(probe.initial_slots(core), (system, table, entry, restore))
                with self.assertRaisesRegex(ValueError, "boot table"):
                    probe.initial_slots(change(core, system+96, pack("<Q", table+8)))
                with self.assertRaisesRegex(ValueError, "slot relocation"):
                    probe.initial_slots(change(core, reloc, b"\0\0"))
                if not (shutil.which("llvm-objdump") or shutil.which("xcrun")):
                    self.skipTest("host LLVM disassembler absent")
                decoded = probe.disassemble(core)
                frames = probe.trace(decoded, entry)
                self.assertEqual(len(frames), count)
                self.assertEqual(frames[restore][1][event], (None, indirect - 1896 - 160))
                closed = probe.closed_paths(frames)
                self.fit(closed, helper, cost)
                self.assertNotIn(entry, closed)
                self.assertNotIn(restore, closed)
                with patch.object(probe, "disassemble", return_value=decoded), redirect_stdout(StringIO()) as out:
                    probe.report(pair, folder, 1896)
                self.assertIn(f"-> {hex(restore)} (2232 live bytes)", out.getvalue())
                self.assertIn(f"-> ? ({indirect} live bytes)", out.getvalue())
                self.assertIn("LocateProtocol HOLD", out.getvalue())
                del decoded[event]
                with self.assertRaisesRegex(ValueError, "missing DXE instruction"):
                    probe.trace(decoded, entry)


class KernelImage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.work.cleanup)
        cls.reader = compile_reader(Path(cls.work.name))
        cls.image, cls.description, cls.pages = writer.example()

    def compare(self, build):
        image, description, pages = build
        self.assertEqual(inspect(image), (description, pages))
        self.assertEqual(read_kernel(self.reader, image), (description, pages))

    def reject(self, image):
        # Give each parser the actual bytes without a selection digest.
        with self.assertRaises(ValueError):
            inspect(image)
        with self.assertRaisesRegex(ValueError, "^(?!placement)"):
            read_kernel(self.reader, image)

    def test_real_combined_link_stays_outside_the_kernel_path(self):
        evidence.BUILD.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=evidence.BUILD) as folder:
            work = Path(folder)
            image, inputs, graph, frames = evidence.control(work)
            selected = evidence.identity(image)
            evidence.check_producer(image, selected)
            pe, = unpack_from("<I", image, 60)
            self.assertEqual(unpack_from("<H", image, pe + 92), (10,))
            self.reject(image)
            driver = (work / "driver/driver.exe").read_bytes()
            self.reject(driver)
            symbols = (work / "control.map").read_text()
            for symbol in ("kernel_start", "driver_code", "efi_entry", "efi_main", "enter",
                           "boot_services", "runtime_services", *evidence.SERVICES):
                with self.subTest(symbol=symbol), self.assertRaises(ValueError):
                    evidence.check_linked_bytes(image, driver, symbols.replace(symbol, "missing"))
            # Another valid executable RVA is not the firmware entry.
            rvas = evidence.check_linked_bytes(image, driver, symbols)
            _, _, text, _, offset, _ = next(section for section in evidence.link_sections(image)
                                            if section[0] == ".text")
            self.check_adapters(image, driver, symbols, rvas, offset - text)
            obj = inputs[Path("hal/firmware/uefi/loader.c")]
            self.check_loader(image, obj.read_bytes(), obj.with_suffix(".s").read_text(), rvas, offset - text)
            wrong = change(image, pe + 40, pack("<I", rvas["kernel_start"]))
            with self.assertRaisesRegex(ValueError, "EFI entry"):
                evidence.check_linked_bytes(wrong, driver, symbols)
            with self.assertRaises(ValueError):
                evidence.check_linked_bytes(image, change(driver, 512, b"\0"), symbols)
            for stale in ((len(image) - 1, selected[1]), (len(image), "0" * 64)):
                with self.assertRaisesRegex(ValueError, "stale EFI"):
                    evidence.check_producer(image, stale)
            with self.assertRaisesRegex(ValueError, "C6/N3"):
                evidence.refuse_critical()

            self.check_loader_paths(graph, frames)
            self.check_command_refusal(image)

    def check_adapters(self, image, driver, symbols, rvas, delta):
        # Independent lengths include the final RET. Exercise every byte,
        # including saves, all stack slots, table displacements and calls.
        lengths = {"efi_entry": 157, "firmware_locate": 34, "firmware_read": 29,
                   "firmware_blt": 74, "firmware_protocol": 34, "firmware_locate_protocol": 34,
                   "firmware_variable": 36, "firmware_map": 36, "firmware_exit": 34}
        self.assertEqual(lengths.keys(), {"efi_entry", *evidence.SERVICES})
        for name, length in lengths.items():
            begin = delta + rvas[name]
            self.assertEqual(image[begin + length - 1], 0xc3)
            for at in range(begin, begin + length):
                with self.subTest(name=name, at=at-begin), self.assertRaisesRegex(ValueError, name):
                    wrong = change(image, at, bytes([image[at] ^ 1]))
                    evidence.check_linked_bytes(wrong, driver, symbols)
        # A valid boot table is the wrong table for GetVariable.
        site = rvas["firmware_variable"] + 24
        wrong = change(image, delta + site, pack("<i", rvas["boot_services"] - site - 4))
        with self.assertRaisesRegex(ValueError, "GetVariable bridge"):
            evidence.check_linked_bytes(wrong, driver, symbols)
        for name in ("efi.obj", "loader.obj"):
            with self.assertRaisesRegex(ValueError, "wrong adapter provider"):
                evidence.check_linked_bytes(image, driver, symbols.replace(name, "other.obj"))

    def check_loader(self, image, obj, assembly, rvas, delta):
        calls = evidence.check_loader(image, rvas, obj, assembly)
        self.assertCountEqual([name for name, _ in calls],
                              [*evidence.SERVICES, "firmware_protocol", "firmware_protocol",
                               "firmware_blt", "enter"])
        for name, rva in calls:
            site = delta + rva
            self.assertEqual(image[site], 0xe8)
            self.assertEqual(rva + 5 + unpack_from("<i", image, site+1)[0], rvas[name])
            # Redirect to another valid bridge, keeping CALL and the
            # original (sometimes repeated) target elsewhere in the image.
            other = "firmware_map" if name == "firmware_exit" else "firmware_exit"
            wrong = change(image, site+1, pack("<i", rvas[other] - rva - 5))
            with self.subTest(target=name, rva=rva), self.assertRaisesRegex(ValueError, name):
                evidence.check_loader(wrong, rvas, obj, assembly)
        # Erase just one source call. A set of callees would still agree.
        with self.assertRaisesRegex(ValueError, "incomplete loader.obj"):
            evidence.check_loader(image, rvas, obj, assembly.replace("firmware_blt", "missing", 1))
        _, raw, rel, _, count = unpack_from("<IIIIH", obj, 20 + 16)
        field = calls[0][1] - rvas["efi_main"] + 1
        for wrong in (change(obj, raw+field, pack("<i", 1)),
                      change(obj, rel, pack("<I", field))):
            with self.assertRaisesRegex(ValueError, "loader.obj"):
                evidence.check_loader(image, rvas, wrong, assembly)
        # A previous REL32 field could cover the E8 byte without
        # overlapping the CALL's own displacement. Move a data reference
        # there, restore its old bytes and make the linked opcode a JMP.
        record = next(at for at in range(rel, rel + count*10, 10)
                      if unpack_from("<I", obj, at)[0] == field)
        previous, = unpack_from("<I", obj, record - 10)
        moved = change(obj, record - 10, pack("<I", field - 4))
        base = delta + rvas["efi_main"]
        wrong = change(image, base + previous, obj[raw+previous:raw+previous+4])
        wrong = change(wrong, base + field - 1, b"\xe9")
        with self.assertRaisesRegex(ValueError, "unverified loader.obj " + calls[0][0]):
            evidence.check_loader(wrong, rvas, moved, assembly)

    def check_loader_paths(self, graph, frames):
        prefixes = evidence.firmware_prefixes(graph, frames)
        self.assertEqual(set(prefixes), set(evidence.SERVICES))
        for service in evidence.SERVICES:
            with self.subTest(bridge=service):
                lost = {name: calls - {service} for name, calls in graph.items()}
                with self.assertRaisesRegex(ValueError, service):
                    evidence.firmware_prefixes(lost, frames)
                with self.assertRaisesRegex(ValueError, service):
                    evidence.firmware_prefixes(graph, {**frames, service: frames[service] - 8})
                with self.assertRaisesRegex(ValueError, service):
                    evidence.firmware_prefixes({**graph, service: {"efi_main"}}, frames)
        for root in ("kernel_entry", "irq_entry", "spurious_entry", "fault_entry", "raw_handoff"):
            with self.subTest(root=root), self.assertRaisesRegex(ValueError, "resident path"):
                evidence.firmware_prefixes({**graph, root: graph[root] | {"efi_main"}}, frames)
        with self.assertRaisesRegex(ValueError, "across stack switch"):
            calls = graph["efi_main"] | {"kernel_entry"}
            evidence.firmware_prefixes({**graph, "efi_main": calls}, frames)

    def test_shared_firmware_lookup(self):
        # Model two paths to the same service independently of Clang inlining.
        graph = {n: calls for n, (_, calls) in evidence.ASM.items()}
        graph.update(efi_main={"enter", "display", "failure", *evidence.SERVICES},
                     display={"lookup"}, failure={"lookup"}, lookup={"firmware_locate_protocol"},
                     kernel_entry=set(), raw_handoff=set(), console_interrupt=set(), stop=set())
        frames = {n: evidence.ASM[n][0] if n in evidence.ASM else 0 for n in graph}
        frames.update(efi_main=88, lookup=24)
        for bigger, other in (("failure", "display"), ("display", "failure")):
            with self.subTest(biggest=bigger):
                frames[bigger], frames[other] = 128, 64
                used, path = evidence.firmware_prefixes(graph, frames)["firmware_locate_protocol"]
                self.assertEqual(path, ("efi_entry", "efi_main", bigger, "lookup", "firmware_locate_protocol"))
                # Incoming home + return, entry save, four local CALLs,
                # bridge reservation + outbound return, each exactly once.
                self.assertEqual(used, 40 + 184 + 4 * 8 + 88 + 128 + 24 + 40 + 8)
        with self.assertRaisesRegex(ValueError, "lookup"):
            evidence.firmware_prefixes(graph, {**frames, "lookup": -1})
        with self.assertRaisesRegex(ValueError, "fault_entry"):
            evidence.firmware_prefixes({k: v for k, v in graph.items() if k != "fault_entry"}, frames)

    def check_command_refusal(self, image):
        # Exercise the actual module entry point against the successful control
        # link. Give it its own source and output tree, even on a clean checkout.
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ("tools", "hal", "drivers", "microkernel", "executive", "monitor"):
                shutil.copytree(ROOT / name, root / name)
            build = root / ".build"
            efi = build / "x86_64-q35/monitor.efi"
            efi.parent.mkdir(parents=True)
            efi.write_bytes(image)
            archive = build / "kernel-example.zip"
            publish_example(self.reader, archive)
            prior = archive.read_bytes()
            # The local Zig fallback may be installed only in the original tree.
            env = os.environ.copy()
            env["PATH"] = str(evidence.BUILD / "tools/ziglang") + os.pathsep + env["PATH"]
            run = subprocess.run([sys.executable, "-B", "-m", "tools.build.kernel_evidence"],
                                 cwd=root, env=env, capture_output=True, text=True)
            self.assertNotEqual(run.returncode, 0)
            self.assertIn("Independent kernel refused: C6/N3 proof missing", run.stderr)
            self.assertIn(sha256(image).hexdigest(), run.stdout)
            for service in evidence.SERVICES:
                self.assertIn("EFI boundary " + service + " ", run.stdout)
            for gap in ("system and service table validation", "exclusion of bootstrap callbacks",
                        "live backing", "exit and switch", "A3 kernel_start", "resident HAL",
                        "emergency nesting", "driver roles", "simultaneous stack bounds"):
                self.assertIn(gap, run.stderr)
            self.assertNotIn("EFI target frames", run.stderr)
            self.assertEqual(run.stdout.count("loader.obj CALL "), 12)
            self.assertIn("q35 LocateProtocol HOLD, missing evidence", run.stdout)
            self.assertIn("q35-utm LocateProtocol HOLD", run.stdout)
            self.assertEqual(efi.read_bytes(), image)
            self.assertEqual(archive.read_bytes(), prior)
            self.assertEqual({p for p in build.rglob("*") if p.is_file()}, {efi, archive})

            # Wrong member at the table source. The stubs and call graph
            # are unchanged. Refuse on the actual binding before the stale
            # producer comparison and keep both previous outputs intact.
            loader = root / "hal/firmware/uefi/loader.c"
            source = loader.read_text()
            loader.write_text(source.replace("boot_services = system->boot;",
                                             "boot_services = system->count;"))
            bad = subprocess.run(run.args, cwd=root, env=env, capture_output=True, text=True)
            self.assertNotEqual(bad.returncode, 0)
            self.assertIn("Independent kernel refused: unverified loader.obj boot_services", bad.stderr)
            self.assertEqual(efi.read_bytes(), image)
            self.assertEqual(archive.read_bytes(), prior)
            self.assertEqual({p for p in build.rglob("*") if p.is_file()}, {efi, archive})

    def test_published_bytes(self):
        self.assertEqual(len(self.image), 2560)
        self.assertEqual(sha256(self.image).hexdigest(),
                         "eb9761271869cb425ca852cf637f2cd3b72f81b5f57a023f02b03ecb3b0800ac")
        self.assertEqual(len(self.pages), 515 * 4096)
        self.assertEqual(sha256(self.pages).hexdigest(),
                         "6403ee141fd1e0af0a8ad11f15a12e84c89be1093bb4214e9cad27edec86805f")
        self.assertEqual(self.pages[0], 0xe8)
        self.assertEqual(5 + unpack_from("<i", self.pages, 1)[0], 7)
        self.assertEqual(self.pages[5:9], b"\x0f\x0b" * 2)
        self.assertEqual(self.pages[4096+18], 4)  # Inert driver role in constants.
        self.compare(writer.example())

    def test_six_independent_corruptions(self):
        base = self.image
        for problem, bad in {
            "stale": change(base, 0xac, b"\1"),
            "role": change(base, 0xb2, b"\1"),
            "decoy": change(change(base, 0x600, base[160:192]), 160, bytes(32)),
            "wx": change(base, 0x1ef, b"\xe0"),
            "padding": change(base, 0xe8, b"\x09"),
            "fixup": change(change(base, 0x144, pack("<I", 6)), 0x170, pack("<II", 8192, 12)),
        }.items():
            with self.subTest(problem=problem):
                self.reject(bad)

    def test_wrong_identity_or_layout(self):
        self.reject(executable(EXIT))
        self.reject(change(self.image, 128, self.image[160:192]))
        self.reject(self.image + b"\0")
        for length in (0, 63, 159, 191, 216, 455, 495, 615, 1023, 2559):
            with self.subTest(length=length):
                self.reject(self.image[:length])
        # Stub, schema, model, convention, role, masks, PE and COFF, sizes,
        # alignment, stack, reserved bytes, section names, range walks and flags.
        for offset in (0, 2, 0x24, 60, 64, 90, 159, 160, 168, 170, 174, 176, 177, 178,
                       179, 180, 184, 188, 192, 196, 198, 200, 204, 212, 214, 216, 218,
                       220, 224, 228, 236, 240, 248, 252, 272, 276, 284, 288, 296, 312,
                       455, 456, 463, 468, 472, 476, 480, 492, 496, 536, 576, 592, 596, 616):
            with self.subTest(offset=offset):
                self.reject(change(self.image, offset, bytes([self.image[offset] ^ 1])))
        for offset, value in ((232, 0), (232, 0x4000), (232, 0xffffffff), (464, 0xffffffff),
                              (472, 0xfffffe00), (476, 0xfffffe00), (556, 0x600),
                              (584, 0xfffff000), (284, 10), (284, 3)):
            with self.subTest(offset=offset, value=value):
                self.reject(change(self.image, offset, pack("<I", value)))
        for budget in (0, 16385, 1 << 40, (1 << 64) - 4096):
            self.reject(change(self.image, 288, pack("<QQ", budget, budget)))

    def test_alignment_fold_and_private_padding(self):
        for alignment in (512, 4096):
            separate = writer.example(alignment=alignment)
            folded = writer.example(alignment=alignment, folded=True)
            for build in (separate, folded):
                self.compare(build)
                raw, description, pages = build
                padded = raw
                for row in description["sections"]:
                    if row["raw"] > row["initialized"]:
                        padded = change(padded, row["offset"] + row["initialized"], b"\x90")
                for report, mapped in (inspect(padded), read_kernel(self.reader, padded)):
                    self.assertEqual(mapped, pages)
                    self.assertNotEqual(report["sha256"], description["sha256"])
            self.assertEqual(separate[2], folded[2])

    def test_limits_and_omitted_sections(self):
        self.compare(writer.image(b"\xcc"))
        self.compare(writer.image(b"\xcc", zero=1))
        self.compare(writer.image(bytes(2**21 - 512)))
        self.compare(writer.image(b"\xcc", zero=0x3fe000))
        with self.assertRaises(ValueError):
            writer.image(bytes(2**21 - 511))
        with self.assertRaises(ValueError):
            writer.image(b"\xcc", zero=0x3fe001)
        self.reject(bytes(2**21 + 1))
        # Keep all other totals consistent for a one-sector file overflow.
        big = writer.image(bytes(2**21 - 512))[0] + bytes(512)
        for offset in (220, 464, 472):
            big = change(big, offset, pack("<I", 2**21))
        self.reject(big)
        large = writer.image(b"\xcc", zero=0x3fe000)[0]
        self.reject(change(change(change(large, 504, pack("<I", 0x3fe001)),
                                  228, pack("<I", 0x3fe001)), 272, pack("<I", 0x401000)))

    def test_placement_and_resident_copy(self):
        for layout in ("q35", "q35-utm"):
            full = writer.image(b"\xcc", zero=0x3fe000)[0]
            self.assertEqual(read_kernel(self.reader, self.image, layout, "end")[1], self.pages)
            for conflict in ("middle", "source", "alias", "resident", "stack", "virtual",
                             "header", "writable"):
                with self.subTest(layout=layout, conflict=conflict), self.assertRaisesRegex(
                        ValueError, "placement"):
                    read_kernel(self.reader, self.image, layout, conflict)
            with self.assertRaisesRegex(ValueError, "placement"):
                read_kernel(self.reader, full, layout, "end")
            read_kernel(self.reader, full, layout)

    def test_preserve_the_working_set(self):
        path = Path(self.work.name) / "fixture.zip"
        publish_example(self.reader, path)
        prior = path.read_bytes()
        with ZipFile(path) as files:
            self.assertEqual(files.read("example.pe"), self.image)
            self.assertEqual(json.loads(files.read("layout.json")), self.description)
        for offset, value in ((1024 + 9, b"\xcc"), (1536, b"!"), (232, b"\1"),
                              (288, pack("<QQ", 8192, 8192))):
            altered = change(self.image, offset, value)
            description, pages = inspect(altered)
            with patch.object(writer, "example", return_value=(altered, description, pages)):
                with self.assertRaises(ValueError):
                    publish_example(self.reader, path)
            self.assertEqual(path.read_bytes(), prior)
        for reader in ("inspect", "read_kernel"):
            for report, mapped in ((dict(self.description, entry=0), self.pages),
                                   (self.description, change(self.pages, len(self.pages)-10, b"\1"))):
                with patch("tools.build.kernel_fixture." + reader, return_value=(report, mapped)):
                    with self.assertRaises(ValueError):
                        publish_example(self.reader, path)
                self.assertEqual(path.read_bytes(), prior)
        with patch.object(Path, "replace", side_effect=OSError("rename failed")):
            with self.assertRaisesRegex(OSError, "rename failed"):
                publish_example(self.reader, path)
        self.assertEqual(path.read_bytes(), prior)


if __name__ == "__main__":
    unittest.main()
