"""tools/build/build_programs.py  |  Cross-build ordinary, uploadable Stage 0 images.

Keep these programs out of the boot image. Reuse the guest C stack checker
and the monitor examples' PE envelope. See ../../docs/test/guest-programs.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

import os
from pathlib import Path
from struct import unpack_from
from tempfile import TemporaryDirectory

from hal.tools.x86_stack import bounds, check_budget
from tools.build.build import checked_objects, link, user_start
from tools.build.ports import ROOT, check_pe, publish, selected
from tools.build.program import executable


ENTRY = Path("test/guest/x86_64/start.S")


def build(port, work, source):
    objects, graph, frames = checked_objects(port.cpu, work, [source], port.cpu.flags(), "-Os", {})
    # CALL pushes the return slot. Both traps use the kernel's interrupt stack.
    check_budget(bounds(graph, frames), "program_main", 8, 4096)
    image = work / "linked.exe"
    link(port, source.stem, [ENTRY, source], [work / "start.obj", *objects],
         ["/entry:start", "/nodefaultlib", "/fixed", "/base:0x40000000",
                               "/subsystem:native", "/timestamp:0", "/merge:.rdata=.text",
                               "/out:" + str(image)])
    data = image.read_bytes()
    check_pe(data, port.cpu, source)
    pe, = unpack_from("<I", data, 60)
    opt = pe + 24
    section = opt + 240
    entry, = unpack_from("<I", data, opt + 16)
    size, rva, raw, offset = unpack_from("<IIII", data, section + 8)
    flags, = unpack_from("<I", data, section + 36)
    # Repack only the single RX page at its linked address. An extra
    # section or a nonempty data directory would be silently lost here.
    if (unpack_from("<H", data, pe + 6)[0] != 1 or data[section:section+8] != b".text\0\0\0"
            or flags != 0x60000020 or entry != rva or rva != 4096
            or not 0 < size <= min(raw, 4096) or offset + raw > len(data)
            or any(data[opt+112:section])):
        raise ValueError(f"{source} needs more than a single static RX page")
    output = work / (source.stem + ".exe")
    output.write_bytes(executable(data[offset:offset+size]))
    return output


if __name__ == "__main__":
    port = selected(q35_only=True)
    os.chdir(ROOT)
    port.output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=port.output) as directory:
        work = Path(directory)
        user_start(port, ENTRY, work / "start.obj", "start", "program_main")
        sources = sorted(p for p in Path("test/guest").rglob("*.c") if "abi" not in p.parts)
        if len({ENTRY.stem, *(s.stem for s in sources)}) != len(sources) + 1:
            raise ValueError("Duplicate uploaded program object")
        # Verify the entire batch before replacing any working example.
        outputs = [build(port, work, source) for source in sources]
        for output in outputs:
            publish(port, output)
