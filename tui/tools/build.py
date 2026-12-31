"""tui/tools/build.py  |  Install the standalone host TUI header and archive.

Run from Core with make tui. Only the two library objects belong in the
archive. See ../docs/README.md for client storage and input ownership.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from tools.build.headers import TUI_HEADER, checked_flags

ARCHIVE = Path(".build/libmdtui.a")
HEADER = Path(".build/include/md/executive/tui.h")


def archive(work, target=()):
    clang = os.getenv("CLANG", "clang")
    command = [clang, *target, "-std=c23", "-Os", "-Wall", "-Wextra", "-Werror", "-ffreestanding"]
    objects = []
    for name in ("tui", "field"):
        source = Path("tui/lib") / (name + ".c")
        obj = work / (name + ".o")
        flags = checked_flags(source, "x86_64", command)
        subprocess.run([*command, *flags, "-c", source, "-o", obj], check=True)
        objects.append(obj)
    # Always create a new archive so that stale members cannot survive.
    output = work / ARCHIVE.name
    subprocess.run([os.getenv("AR", "ar"), "rcs", output, *objects], check=True)
    return output


def install():
    HEADER.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=ARCHIVE.parent) as directory:
        work = Path(directory)
        header = work / HEADER.name
        shutil.copyfile(TUI_HEADER, header)
        library = archive(work)
        header.replace(HEADER)
        library.replace(ARCHIVE)
    print("Installed", HEADER, "and", ARCHIVE, ARCHIVE.stat().st_size, "bytes")


if __name__ == "__main__":
    install()
