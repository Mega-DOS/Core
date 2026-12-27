"""tools/build/host.py  |  Compile each side of a host test separately.

Use the same header visibility as the guest, even for combined checks.
Only host compiler and linker settings apply. See ../../docs/tools/build.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

import argparse
import os
from pathlib import Path
import subprocess
import tempfile

from tools.build.headers import checked_flags


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-o", type=Path, required=True)
    parser.add_argument("-D", action="append", default=[])
    parser.add_argument("sources", nargs="+", type=Path)
    args = parser.parse_args()
    args.o.parent.mkdir(parents=True, exist_ok=True)
    clang = os.getenv("CLANG", "clang")
    command = [clang, "-std=c23", "-Wall", "-Wextra", "-Werror", "-DMD_STACK_BYTES=16384",
               *["-D" + macro for macro in args.D]]
    objects = []
    with tempfile.TemporaryDirectory(dir=args.o.parent) as work:
        for source in args.sources:
            arch = "aarch64" if "virt" in source.parts else "x86_64"
            flags = checked_flags(source, arch, command)
            obj = Path(work) / f"{len(objects)}.o"
            subprocess.run(command + flags + ["-c", source, "-o", obj], check=True)
            objects.append(obj)
        subprocess.run([clang, *objects, "-o", args.o], check=True)


if __name__ == "__main__":
    main()
