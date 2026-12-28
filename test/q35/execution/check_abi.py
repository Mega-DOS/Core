"""test/q35/execution/check_abi.py  |  Observe native entries and a returning kernel.

QEMU logs only the selected translation blocks. The final GO is a separate
one-page supervisor test. See ../../../docs/test/regression.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from pathlib import Path
import re
from struct import pack_into, unpack_from
import subprocess
from tempfile import TemporaryDirectory

from monitor.tools.artifacts import upload
from test.q35.execution.check_streams import command
from test.q35.monitor.check_billy import placed, raw_fixture
from test.q35.startup.check_guest import physical, require
from tools.build.ports import CPUS, check_program
from tools.build.program import PE_OFFSET, executable

USER = 0x40001000


def text_section(image):
    pe, = unpack_from("<I", image, 60)
    base, = unpack_from("<Q", image, pe + 24 + 24)
    section = pe + 24 + 240
    size, rva, raw, offset = unpack_from("<IIII", image, section + 8)
    require(image[section:section+8] == b".text\0\0\0" and size <= raw, "Expected initialized text")
    return base + rva, image[offset:offset+size]


def kernel_addresses(image):
    # Locate CLI, CLD, MOV RSP,RDX and the first two clears. Decode the
    # linked near JMP and CALL so link order cannot select the test PCs.
    base, code = text_section(image)
    prefix = bytes.fromhex("fafc4889d431c031db")
    require(code.count(prefix) == 1, "Cannot identify native stack switch")
    transfer = code.index(prefix)
    # CLI and CLD take one byte each, MOV takes three. Clearing five
    # low registers takes two bytes each, the eight REX forms take three.
    jump = transfer + 2 + 3 + 5*2 + 8*3
    stub = jump + 5 + unpack_from("<i", code, jump+1)[0]
    require(code[jump] == 0xe9 and code[stub] == 0xe8 and code[stub+5:stub+7] == b"\x0f\x0b",
            "Expected terminal jump to kernel CALL and UD2")
    body = stub + 5 + unpack_from("<i", code, stub+1)[0]
    return base + transfer, base + stub, base + body


def raw_probe(address, work):
    from tools.build.build import linker
    from tools.build.portable import compile_unit
    # This isolated test references synthetic tables in its own RX page.
    # Link at exactly the live scratch address. No test object enters EFI.
    cpu = CPUS["x86_64"]
    objects = []
    for path in ("test/guest/x86_64/abi/probe.S", "hal/firmware/uefi/x86_64/efi.S",
                 "hal/cpu/x86_64/takeover.S", "microkernel/cpu/x86_64/kernel_start.S"):
        obj = work / (Path(path).stem + ".obj")
        subprocess.run([cpu.compiler()[0], "--target=x86_64-pc-windows-msvc",
                        "-c", path, "-o", obj], check=True)
        objects.append(obj)
    exchange = work / "exchange.obj"
    compile_unit(Path("test/guest/x86_64/abi/exchange.c"), cpu.arch, exchange)
    exe = work / "probe.exe"
    subprocess.run(linker() + ["/entry:probe", "/nodefaultlib", "/fixed", "/timestamp:0",
                   f"/base:{address - 4096:#x}", "/subsystem:native", "/out:" + str(exe),
                   *objects, exchange], check=True)
    image = exe.read_bytes()
    base, code = text_section(image)
    pe, = unpack_from("<I", image, 60)
    require(base == address and len(code) <= 4096 and unpack_from("<H", image, pe+6)[0] == 1
            and unpack_from("<I", image, pe+40)[0] == 4096, "Probe exceeds one raw page")
    return code


def seed_context(port):
    # Fill every saved integer register except RSP, set DF, then exit
    # with 42 in RAX. The next launch must inherit none of this state.
    code = bytes.fromhex("b82a000000 4889c3 4889c1 4889c2 4889c5 4889c6 4889c7 "
                         "4989c0 4989c1 4989c2 4989c3 4989c4 4989c5 4989c6 4989c7 fd cd80")
    command(port, "create SEED 4K")
    # Use an offset entry so this setup never matches USER in the trace.
    image = bytearray(executable(b"\x90" + code))
    pack_into("<I", image, PE_OFFSET + 24 + 16, 0x1001)
    upload(port, "SEED", image)
    command(port, "run SEED", "Running\r\nUser CS 33  exit 42")
    command(port, "drop SEED")


def check_frames(trace, addresses, record):
    frames = []
    for dump in re.findall(r"^RAX=.*?CPL=\d", trace.read_text(), re.M | re.S):
        frames.append({reg: int(word, 16) for reg, word in re.findall(r"(\w+)\s*=([0-9a-f]+)", dump)})
    # TCG can log a block again when retrying translation. Keep one
    # copy only when the complete integer state is identical.
    unique = []
    for frame in frames:
        if not unique or frame != unique[-1]:
            unique.append(frame)
    require([r["RIP"] for r in unique] == [*addresses, USER, USER], "Missing or extra entry trace")
    transfer, stub, body, driver, program = unique
    for name, state, pointer, size, stack, ring in (
            ("kernel", stub, transfer["RDI"], record[2], transfer["RDX"], 0),
            ("driver", driver, 0x40003000, 48, 0x40006000, 3),
            ("program", program, 0x40003000, 64, 0x40006000, 3)):
        require((state["RDI"], state["RSI"], state["RSP"], state["CPL"]) == (pointer, size, stack, ring)
                and not stack % 16 and not state["RFL"] & 0x400, f"Invalid {name} launch")
        for reg in "RAX RBX RCX RDX RBP R8 R9 R10 R11 R12 R13 R14 R15".split():
            require(state[reg] == 0, f"{name} inherited {reg}")
        print(f"{name} RIP={state['RIP']:x} RDI={pointer:x} RSI={size} RSP={stack:x} CPL={ring}")
    require(stub["RSP"] != transfer["RSP"] and not stub["RFL"] & 0x200
            and body["RSP"] == stub["RSP"] - 8 and body["RDI"] == stub["RDI"]
            and body["RSI"] == stub["RSI"], "Bad kernel CALL frame")


def check_abi(guest, base, output, build_output):
    addresses = kernel_addresses((build_output / "monitor.efi").read_bytes())
    trace = (output / "entries.trace").resolve()
    trace.touch(exist_ok=False)
    ranges = ",".join(f"{pc:#x}+1" for pc in (*addresses, USER))
    with guest(*base, extra=("-d", "cpu,in_asm", "-dfilter", ranges, "-D", str(trace))) as port:
        image, pages, scratch = raw_fixture(port)
        require(image <= addresses[0] < image + pages*4096, "Unexpected firmware placement")
        seed_context(port)
        require(b"  CS 33\r\n*" in port.line(b"test nvme"), "Driver failed")
        seed_context(port)
        program = (build_output / "count.exe").read_bytes()
        check_program(program, CPUS["x86_64"], "count")
        command(port, "create COUNT 4K")
        upload(port, "COUNT", program)
        command(port, "create INPUT 1")
        command(port, "put INPUT 41")
        command(port, "run COUNT INPUT", "Running\r\nUser CS 33  exit 0")
        # QEMU flushes completed blocks to the trace. Read the actual
        # handoff address while QMP can still inspect physical memory.
        registers = re.findall(r"^RSI=.*?RDI=([0-9a-f]+)", trace.read_text(), re.M)
        require(registers, "No firmware transfer in QEMU log")
        pointer = int(registers[0], 16)
        record = physical(port, pointer, "w", 4)
        require(record[:2] == [0x30444d51, 3] and image <= pointer < pointer + record[2] <= image + pages*4096,
                "Missing retained QMD0 v3")
        with TemporaryDirectory() as tmp:
            code = raw_probe(scratch, Path(tmp))
        command(port, "create PROBE 4K")
        upload(port, "PROBE", code)
        command(port, "place PROBE", placed(scratch, len(code)))
        port.operator(f"go {scratch:x}")
        status, reply = port.finish(5)
        require(status == 0 and reply == b"A\r\nSTOP  processor exception\r\n",
                f"Native exchange or unexpected-return trap failed: {status}, {reply!r}")
    check_frames(trace, addresses, record)
    print("Nine LP64 arguments both ways, EFI callback, GetMemoryMap, Blt and kernel return trap passed")
