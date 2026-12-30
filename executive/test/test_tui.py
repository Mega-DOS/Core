"""executive/test/test_tui.py  |  Link two C clients and present one through the bitmap renderer.

The host library uses the guest header boundaries. Clients see one installed
public header. Only a separate process needs the renderer. See executive/docs/README.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from hashlib import sha256
import os
from pathlib import Path
import shlex
import shutil
from struct import unpack_from
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from tools.build.headers import checked_flags
from tools.console.screen import save_screen

OUT = Path(".build/tui")
ARCHIVE = OUT.parent / "libmdtui.a"
HEADER = Path("md/executive/tui.h")
CC = os.getenv("CLANG", "clang")
FLAGS = [CC, "-std=c23", "-Os", "-Wall", "-Wextra", "-Werror"]
# Raw RGB of the five frames in presentation order, independent of PNG encoding.
FRAMES = {
    80: "297630d1f9c743b613d57d7ddae90e6e0399f5c5eeaac1c975d4b72dd849429c",
    100: "15013609c3bc438358788766d32057f0ae47ea19c12346e026ea3bfaf0273b51",
}


def library(work):
    objects = []
    for name in ("tui", "field"):
        source = Path("executive/lib/display") / (name + ".c")
        obj = work / (name + ".o")
        command = [*FLAGS, "-ffreestanding"]
        flags = checked_flags(source, "x86_64", command)
        subprocess.run([*command, *flags, "-c", source, "-o", obj], check=True)
        objects.append(obj)
    # A fresh archive cannot retain members from an earlier build.
    archive = work / ARCHIVE.name
    subprocess.run([os.getenv("AR", "ar"), "rcs", archive, *objects], check=True)
    archive.replace(ARCHIVE)
    print("Built", ARCHIVE, ARCHIVE.stat().st_size, "bytes")


class PublicClients(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        OUT.mkdir(parents=True, exist_ok=True)
        temp = TemporaryDirectory(dir=OUT)
        cls.addClassCleanup(temp.cleanup)
        work = Path(temp.name)
        library(work)
        include = work / "include"
        (include / HEADER).parent.mkdir(parents=True)
        shutil.copyfile(Path("executive/include/public") / HEADER, include / HEADER)
        for name in ("tui_client", "tui_second"):
            source = work / (name + ".c")
            shutil.copyfile(Path("executive/test") / source.name, source)
            command = [*FLAGS, "-I", include]
            if name == "tui_second":
                builtins = subprocess.check_output([CC, "-print-resource-dir"], text=True).strip()
                command.extend(["-ffreestanding", "-nostdinc", "-isystem", Path(builtins) / "include"])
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
            subprocess.run([CC, obj, ARCHIVE, "-o", OUT / name], check=True)

    def test_second_client(self):
        subprocess.run([OUT / "tui_second"], check=True)

    def test_presentation(self):
        presenter = OUT / "bitmap"
        subprocess.run([sys.executable, "-B", "-m", "tools.build.host", "-o", presenter,
                        "executive/test/tui_bitmap.c", "executive/lib/display/bitmap.c",
                        "executive/lib/display/workstation.c"], check=True)
        cells = subprocess.check_output([OUT / "tui_client"])
        pixels = subprocess.check_output([presenter], input=cells)
        pos = offset = 0
        for cols, rows, width, height in ((80, 25, 640, 400), (100, 37, 800, 600)):
            frames = {}
            for name in ("list", "menu", "dialog", "redraw", "restored"):
                header = unpack_from("=5i", cells, pos)
                visible = name in ("dialog", "redraw")
                cursor = ((cols-42)//2+15, (rows-9)//2+3) if visible else (0, 0)
                self.assertEqual(header, (cols, rows, int(visible), *cursor))
                pos += 20 + cols * rows * 12
                length = width * height * 3
                rgb = pixels[offset:offset+length]
                self.assertEqual(len(rgb), length)
                frames[name] = rgb
                offset += length
                save_screen(OUT / f"{cols}-{name}.png", width, height, rgb)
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
    if sys.argv[1:] == ["--library"]:
        OUT.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=OUT) as directory:
            library(Path(directory))
    else:
        unittest.main()
