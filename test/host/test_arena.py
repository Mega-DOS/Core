"""test/host/test_arena.py  |  Inspect an ordinary recursive upload independently.

Check linked bytes and build policies without running a Q35 process.
See ../../docs/test/guest-programs.md for the separate guest milestone.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

import os
from pathlib import Path
import subprocess
from struct import pack_into, unpack_from
from tempfile import TemporaryDirectory
import unittest

from tools.build import build_programs
from tools.build.build import checked_objects, user_start
from tools.build.ports import CPUS, Port
from tools.build.program import linked_arena

SOURCE = Path("test/guest/probes/arena.c")
PORT = Port(CPUS["x86_64"], "q35")


class Arena(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)

    def inspect_upload(self, data, size):
        self.assertEqual(data[:2], b"MZ")
        pe, = unpack_from("<I", data, 60)
        self.assertEqual(pe, 192)
        self.assertEqual(data[pe-32:pe], b"Mega-DOS" + bytes.fromhex(
            "0100 2000 0000 6486 01 01 01 00") + bytes(12))
        self.assertEqual(unpack_from("<4sHH12xHH", data, pe), (b"PE\0\0", 0x8664, 3, 240, 0x22))
        opt = pe + 24
        self.assertEqual(unpack_from("<H", data, opt), (0x20b,))
        self.assertEqual(unpack_from("<IIQII", data, opt + 16),
                         (4096, 4096, 0x40000000, 4096, 512))
        self.assertEqual(unpack_from("<II", data, opt + 56), (0x6000 + size, 1024))
        self.assertEqual(unpack_from("<HHQQ", data, opt + 68), (0x444d, 0, 262144, 262144))
        self.assertFalse(any(data[opt+88:opt+240]))

        # Check the raw file independently of both PE writers. Each
        # section starts exactly where the previous aligned range ends.
        offset = 1024
        for i, (name, rva, flags) in enumerate(((b".text", 0x1000, 0x60000020),
                                                (b".rdata", 0x4000, 0x40000040),
                                                (b".data", 0x5000, 0xc0000040))):
            label, extent, at, raw, start, access = unpack_from("<8sIIII12xI", data, 456 + 40 * i)
            self.assertEqual((label.rstrip(b"\0"), at, start, access), (name, rva, offset, flags))
            self.assertEqual(raw % 512, 0)
            content = data[start:start+raw]
            self.assertEqual(len(content), raw)
            if i == 0:
                # The original stub on page one calls user C on page
                # two. Recursive C occupies page three.
                self.assertTrue(8192 < extent <= raw <= 12288)
                self.assertEqual(content[:9], bytes.fromhex("e8 fb0f0000 cd80 0f0b"))
            elif i == 1:
                self.assertTrue(0 < extent <= raw <= 4096)
                self.assertIn(b"0123456789ABCDEF", content[:extent])
            else:
                self.assertEqual(extent, 4096 + size)
                self.assertLessEqual(raw, 4096)
                self.assertEqual(content, size.to_bytes(4, "little") + bytes(raw - 4))
            offset += raw
        self.assertEqual(offset, len(data))
        self.assertLessEqual(len(data), 12288)  # the guide's upload reservation

    def test_linked_uploads_and_instruction_requirements(self):
        user_start(PORT, build_programs.ENTRY, self.work / "start.obj", "start", "program_main")
        for tiny, size in ((False, 16777216), (True, 4096)):
            with self.subTest(tiny=tiny):
                data = build_programs.build_arena(PORT, self.work, tiny=tiny).read_bytes()
                self.inspect_upload(data, size)
                # Inspect the actual compiler output. Local frame sizes
                # are observations, never a whole-graph proof for C6.
                asm = (self.work / "arena.s").read_text()
                self.assertNotRegex(asm, r"%(?:[xyz]?mm\d+|st\b)")
                self.assertRegex(asm.split("\nreverse:", 1)[1], r"callq?\s+reverse\b")
                sizes = (self.work / "arena.su").read_text().splitlines()
                frame, = [int(line.split("\t")[1]) for line in sizes if ":reverse\t" in line]
                self.assertGreater(frame * 16, 4096)

    def test_repack_rejects_link_requirements_and_moved_sections(self):
        user_start(PORT, build_programs.ENTRY, self.work / "start.obj", "start", "program_main")
        build_programs.build_arena(PORT, self.work, tiny=False)
        linked = (self.work / "linked.exe").read_bytes()
        opt = unpack_from("<I", linked, 60)[0] + 24
        for offset, value in ((24, 0x50000000), (80, 4096), (108, 17), (120, 4096),
                              (240+36, 0xe0000020), (280+12, 0x5000), (320+16, 0x1000000)):
            with self.subTest(offset=offset):
                broken = bytearray(linked)
                pack_into("<I", broken, opt + offset, value)
                with self.assertRaises(ValueError):
                    linked_arena(broken, 262144, 16777216)

    def test_same_recursive_source_fails_restricted_build(self):
        with self.assertRaisesRegex(ValueError, "Cycle .*reverse"):
            checked_objects(PORT.cpu, self.work, [SOURCE], PORT.cpu.flags(), "-Os", {})

    def test_stream_results(self):
        # Exercise the actual fixture in a hosted build. Only the stream
        # trap is replaced. Q35 execution is a separate integration check.
        target = self.work / "host"
        data = bytes((17*i + 31*(i//256)) % 256 for i in range(8192))
        for pages in (4096, 1):
            subprocess.run([os.getenv("CLANG", "clang"), "-std=c23", "-Wall", "-Wextra", "-Werror",
                            "-Os", f"-DARENA_PAGES={pages}", "-iquote", "test/guest/x86_64",
                            SOURCE, "test/host/arena_io.c", "-o", target], check=True)
            for source in (b"", b"\x00\x0d\xff", data[:4096], data[:4097], data, data + b"!"):
                with self.subTest(pages=pages, length=len(source)):
                    r = subprocess.run([target], input=source, capture_output=True, timeout=5)
                    expected = ((4, b"", b"arena full\r\n") if len(source) > pages * 4096
                                else (0, source[::-1].hex().upper().encode(), b"done\r\n"))
                    self.assertEqual((r.returncode, r.stdout, r.stderr), expected)


if __name__ == "__main__":
    unittest.main()
