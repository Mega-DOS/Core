"""test/host/test_tui.py  |  Link two C clients and present one through the bitmap renderer.

The host library uses the guest header boundaries. Clients see one installed
public header. Only a separate process needs the renderer. See tui/docs/README.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from hashlib import sha256
import os
from pathlib import Path
import re
import shlex
import shutil
from struct import unpack_from
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from tools.build.headers import TUI_HEADER, TUI_SECOND, checked_flags
from tools.build.linkage import TUI_API, TUI_PRIVATE
from tools.console.screen import save_screen
from tui.tools.build import archive, install

OUT = Path(".build/tui")
ARCHIVE = Path(".build/libmdtui.a")
HEADER = Path("md/executive/tui.h")
CC = os.getenv("CLANG", "clang")
FLAGS = [CC, "-std=c23", "-Os", "-Wall", "-Wextra", "-Werror"]
# Raw RGB of the five frames in presentation order, independent of PNG encoding.
FRAMES = {
    80: "297630d1f9c743b613d57d7ddae90e6e0399f5c5eeaac1c975d4b72dd849429c",
    100: "15013609c3bc438358788766d32057f0ae47ea19c12346e026ea3bfaf0273b51",
}
# Seven native cell records on each little-endian host, including metadata.
CELLS = {
    80: "25b7a4777ad3a5aea42df4649e0f890db33ab9866facd405311afac5b781c905",
    100: "a20c1cd0d45b8fad87ce33f695b6fd59e8f951438702c407875b751cb844ba39",
}
# Keep the original five RGB checks above unchanged. Escape must restore
# the exact menu frame, so only the new draft needs a separate reference.
DRAFT = {
    80: "aed2017a3140fe99a4425f775ad62ec0aa1725a917a467f665b680d5a069c373",
    100: "a9b4f8e061bf12a8681c9fe535c10731f249cf72cb85e6fa369bdfb62fcd0575",
}
GUARDS = {"__stack_chk_fail", "__stack_chk_guard"}
HOSTED = {"__assert_rtn", "__assert_fail", "__memcpy_chk", "__stderrp", "__stdoutp",
          "stdout", "stderr", "ferror", "fflush", "fprintf", "fwrite", "snprintf",
          "memcmp", "memcpy", "memset", "bcmp", "_GLOBAL_OFFSET_TABLE_"}


def imports(obj):
    names = subprocess.check_output(["nm", "-u", obj], text=True)
    prefix = "_" if sys.platform == "darwin" else ""
    return {line.split()[-1].removeprefix(prefix) for line in names.splitlines()
            if line.strip() and not line.endswith(":")}


def foreign_archive(work):
    host = subprocess.check_output([CC, "-dumpmachine"], text=True).split("-")[0]
    if sys.platform == "darwin":
        target = ["-arch", "x86_64" if host == "arm64" else "arm64"]
    else:
        cpu = "aarch64" if host == "x86_64" else "x86_64"
        target = [f"--target={cpu}-unknown-linux-gnu"]
        if sys.platform == "linux":
            # Keep host libc headers out of the foreign dependency scan.
            target.append("-nostdlibinc")
    return archive(work, target)


def names_archive(line, path):
    # Linkers quote the archive or follow its name with a member or colon.
    name = re.escape(str(path))
    return re.search(rf"""(?:^|[\s:'"]){name}(?=$|[\s:'"(])""", line) is not None


class PublicClients(unittest.TestCase):
    installed_by_make = False

    @classmethod
    def setUpClass(cls):
        # Discovery can run on a clean tree or after a different build.
        # Only the Makefile's explicit prerequisite supplies a fresh pair.
        if not cls.installed_by_make:
            install()
        OUT.mkdir(parents=True, exist_ok=True)
        temp = TemporaryDirectory(dir=OUT)
        cls.addClassCleanup(temp.cleanup)
        work = Path(temp.name).resolve()
        installed = Path(".build/include") / HEADER
        if installed.read_bytes() != TUI_HEADER.read_bytes():
            raise ValueError("Installed TUI header differs from the standalone distribution")
        unexpected = imports(ARCHIVE) - TUI_PRIVATE - GUARDS
        if unexpected:
            raise ValueError(f"Unexpected TUI archive imports {unexpected}")
        # Recreate only the public compatibility path in the scratch tree
        # so the normal compiler boundary also catches inherited system paths.
        include = work / "executive/include/public"
        (include / HEADER).parent.mkdir(parents=True)
        shutil.copyfile(installed, include / HEADER)
        for client in (Path("tui/test/tui_client.c"), TUI_SECOND):
            name = client.stem
            source = work / client
            source.parent.mkdir(parents=True)
            shutil.copyfile(client, source)
            command = FLAGS.copy()
            if name == "tui_second":
                builtins = subprocess.check_output([CC, "-print-resource-dir"], text=True).strip()
                command.extend(["-ffreestanding", "-nostdinc", "-isystem", str(Path(builtins) / "include")])
            command.extend(checked_flags(source, "x86_64", command, work))
            # Check even relative includes. No other project header can
            # be needed to compile either client or the public header.
            deps = subprocess.check_output([*command, "-MM", "-MT", "client", source], text=True)
            inputs = shlex.split(deps.replace("\\\n", " "))
            # Apple Clang also names the SDK settings before the source.
            if len(inputs) > 1 and inputs[1].endswith(".sdk/SDKSettings.json"):
                inputs.pop(1)
            if inputs != ["client:", str(source), str(include / HEADER)]:
                raise ValueError(f"Unexpected client dependencies {inputs}")
            obj = OUT / (name + ".o")
            subprocess.run([*command, "-c", source, "-o", obj], check=True)
            used = imports(obj) - GUARDS
            if client != TUI_SECOND:
                used -= HOSTED
            if used != TUI_API:
                raise ValueError(f"{client}: unexpected import differences {used ^ TUI_API}")
            subprocess.run([CC, obj, ARCHIVE, "-o", OUT / name], check=True)

    def test_second_client(self):
        subprocess.run([OUT / "tui_second"], check=True)

    def test_archive_identity(self):
        path = Path(".build/tui/damaged.a")
        for spelling in (f"'{path}'", f"ld:{path}: error", f"{path}(tui.o)"):
            self.assertTrue(names_archive(spelling, path))
        for spelling in (f"'{path}.old'", f"other/{path}: error", f"'{path}x'"):
            self.assertFalse(names_archive(spelling, path))

    def test_refused_archives(self):
        saved = OUT / "tui_second"
        before = saved.read_bytes()
        with TemporaryDirectory(dir=OUT) as directory:
            work = Path(directory)
            damaged = work / "damaged.a"
            damaged.write_bytes(ARCHIVE.read_bytes()[:24])
            other = foreign_archive(work)
            link = [CC, OUT / "tui_second.o"]
            wrong_cpu = "found architecture|file in wrong format|incompatible|machine type"
            for name, libs, reason in (("missing", [], "undefined (?:symbols?|reference)"),
                                       ("damaged", [damaged], "malformed archive|file format not recognized"),
                                       ("wrong-cpu", [other], wrong_cpu)):
                with self.subTest(reason=name):
                    trial = work / name
                    result = subprocess.run([*link, *libs, "-o", trial],
                                            text=True, capture_output=True)
                    (OUT / (name + ".log")).write_text(result.stderr)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertFalse(trial.exists(), trial)
                    diagnostic = result.stderr
                    if libs:
                        # Require the cause on a line naming this exact archive.
                        diagnostic = "\n".join(line for line in diagnostic.splitlines()
                                               if names_archive(line, libs[0]))
                    else:
                        self.assertIn("tui_init", diagnostic)
                        self.assertNotRegex(diagnostic.lower(), wrong_cpu)
                    self.assertRegex(diagnostic.lower(), reason, result.stderr)
                    self.assertEqual(saved.read_bytes(), before)
                    subprocess.run([saved], check=True)
            subprocess.run([*link, ARCHIVE, "-o", work / "retry"], check=True)
            subprocess.run([work / "retry"], check=True)

    def test_presentation(self):
        presenter = OUT / "bitmap"
        subprocess.run([sys.executable, "-B", "-m", "tools.build.host", "-o", presenter,
                        "executive/test/cell_bitmap.c", "executive/lib/display/bitmap.c",
                        "executive/lib/display/workstation.c"], check=True)
        cells = subprocess.check_output([OUT / "tui_client"])
        pixels = subprocess.check_output([presenter], input=cells)
        pos = offset = 0
        for cols, rows, width, height in ((80, 25, 640, 400), (100, 37, 800, 600)):
            frames = {}
            start_cells = pos
            for name in ("list", "menu", "draft", "cancelled", "dialog", "redraw", "restored"):
                header = unpack_from("=5i", cells, pos)
                visible = name in ("draft", "dialog", "redraw")
                x = (cols-42)//2 + (13 if name == "draft" else 15)
                y = (rows-9)//2 + 3
                cursor = (x, y) if visible else (0, 0)
                if name == "draft":
                    scalar = unpack_from("=I", cells, pos + 20 + 12*(y*cols + x - 1))[0]
                    self.assertEqual(scalar, 0x1f642)
                self.assertEqual(header, (cols, rows, int(visible), *cursor))
                pos += 20 + cols * rows * 12
                length = width * height * 3
                rgb = pixels[offset:offset+length]
                self.assertEqual(len(rgb), length)
                frames[name] = rgb
                offset += length
                save_screen(OUT / f"{cols}-{name}.png", width, height, rgb)
            self.assertEqual(sha256(cells[start_cells:pos]).hexdigest(), CELLS[cols])
            self.assertEqual(sha256(frames.pop("draft")).hexdigest(), DRAFT[cols])
            self.assertEqual(frames.pop("cancelled"), frames["menu"])
            self.assertNotEqual(frames["menu"], frames["list"])
            self.assertNotEqual(frames["menu"], frames["dialog"])
            self.assertEqual(frames["redraw"], frames["dialog"])
            # Only the accepted label row changes. Its four-pixel top
            # margin on the larger surface is outside the cell grid.
            top = (height - rows * 16) // 2
            start = (top + 7 * 16) * width * 3
            stop = start + 16 * width * 3
            before, after = frames["list"], frames["restored"]
            self.assertEqual(before[:start], after[:start])
            self.assertNotEqual(before[start:stop], after[start:stop])
            self.assertEqual(before[stop:], after[stop:])
            # The presenter inverts the blank insertion cell.
            x, y = (cols-42)//2+15, (rows-9)//2+3
            pixel = ((top + 16*y) * width + 8*x) * 3
            self.assertEqual(frames["dialog"][pixel:pixel+3], b"\xff\xff\xff")
            self.assertEqual(sha256(b"".join(frames.values())).hexdigest(), FRAMES[cols])
        self.assertEqual((pos, offset), (len(cells), len(pixels)))


if __name__ == "__main__":
    if sys.argv[1:] == ["--installed"]:
        PublicClients.installed_by_make = True
        sys.argv.pop()
    unittest.main()
