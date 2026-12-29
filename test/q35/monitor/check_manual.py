"""test/q35/monitor/check_manual.py  |  Replay the site's examples at a live prompt.

Start with an empty 2 MiB buffer pool, after the prompt check. COPY
and COUNT must already be built in this checkout. The separate native
COPY lesson runs only with the pinned Buildchain inputs. See docs/test/regression.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from hashlib import sha256

from monitor.tools.artifacts import upload
from test.q35.monitor.check_buffers import check_bytes, examination, inventory
from test.q35.startup.check_guest import HELP, require
from test.q35.startup.check_frames import FRAME_LESSON
from tools.console.keyboard import type_keys
from tools.build.ports import BUILD

UNKNOWN = "Unknown command or arguments. Try help"
OUTSIDE = "Outside buffer length"
EXIT = "Running\r\nUser CS 33  exit 0"
QUICK_START = (
    ("help", HELP[:-3]),
    ("test fail", "FAIL  expected test failure"),
    ("test FAIL", UNKNOWN),
    ("create NOTE 4K", "OK"),
    ("put NOTE 48454C4C4F", "OK"),
    ("exam NOTE 0", examination(0, b"HELLO")),
    ("buffers", inventory(2093056, ("NOTE", 5, 4096, "COMPLETE"))[:-3]),
    ("peek NOTE 4", "NOTE +4  4F"),
    ("peek NOTE 5", OUTSIDE),
    ("drop NOTE", "OK"),
)
PROGRAMS = (
    ("create COPY 4K", "OK"),
    (":load COPY .build/copy.exe", None),
    ("create COUNT 4K", "OK"),
    (":load COUNT .build/count.exe", None),
    ("create SOURCE 5", "OK"),
    ("put SOURCE 00 0D 0A 1A FF", "OK"),
    ("create DEST 5", "OK"),
    ("create LOG 32", "OK"),
    ("run COPY SOURCE DEST LOG", EXIT),
    ("create LENGTH 8", "OK"),
    ("run COUNT DEST LENGTH", EXIT),
    ("exam DEST 0", examination(0, bytes.fromhex("00 0D 0A 1A FF"))),
    ("exam LENGTH 0", examination(0, b"5")),
    ("buffers", None),
)
NATIVE_COPY = (
    ("create CC 16K", "OK"),
    (":load CC ../Buildchain/.build/ccstream/CC.EXE", None),
    ("create AS 16K", "OK"),
    (":load AS ../Buildchain/.build/as/AS.EXE", None),
    ("create LD 16K", "OK"),
    (":load LD ../Buildchain/.build/ld/LD.EXE", None),
    ("create SOURCE 4K", "OK"),
    (":load SOURCE ../Buildchain/experiments/ccstream/copy.c", None),
    ("create ASSEMBLY 32K", "OK"),
    ("create CCLOG 512", "OK"),
    ("run CC SOURCE ASSEMBLY CCLOG", EXIT),
    ("create OBJECT 16K", "OK"),
    ("create ASLOG 512", "OK"),
    ("run AS ASSEMBLY OBJECT ASLOG", EXIT),
    ("create COPY 16K", "OK"),
    ("create LDLOG 512", "OK"),
    ("run LD OBJECT COPY LDLOG", EXIT),
    ("create SRC 4", "OK"),
    ("put SRC 2F 2F 00 1D", "OK"),
    ("create DEST 4", "OK"),
    ("create LOG 32", "OK"),
    ("run COPY SRC DEST LOG", EXIT),
    ("exam DEST 0", examination(0, bytes.fromhex("2F 2F 00 1D"))),
)


def check_copy_lesson(port, inputs):
    before = port.line(b"buffers")
    created = []
    for line, expected in NATIVE_COPY:
        if line.startswith(":load "):
            # The test accepts arbitrary checkout paths. Send the same
            # verified bytes through the terminal's serial file client.
            name = line.split()[1]
            upload(port, name, inputs[name])
            continue
        reply = port.line(line.encode())
        require(reply == (expected + "\r\n*").encode(), f"Manual {line!r} returned {reply!r}")
        if line.startswith("create "):
            created.append(line.split()[1])
    check_bytes(port, "LOG", b"")
    for name in created:
        require(port.line(b"drop " + name.encode()) == b"OK\r\n*", f"Failed to drop {name}")
    require(port.line(b"buffers") == before, "Native COPY lesson leaked buffers")
    print("Manual built COPY and read back 2F 2F 00 1D")


def program_inventory(build_output):
    rows = [(name, (build_output / (name.lower() + ".exe")).stat().st_size, 4096, "COMPLETE")
            for name in ("COPY", "COUNT")]
    rows.extend((name, length, capacity, "COMPLETE") for name, length, capacity in
                (("SOURCE", 5, 5), ("DEST", 5, 5), ("LOG", 0, 32), ("LENGTH", 1, 8)))
    return inventory(2097152 - len(rows) * 4096, *rows)[:-3]
BOOT_HEADER, PREFIX, TRUNCATED = "exam BOOT 40", "exam CUT FF0", "exam CUT 1000"


def examples():
    # The boot and artifact scenarios supply their own status and bytes.
    lessons = {
        "quick-start": [line for line, _ in QUICK_START],
        "copy-and-count": [line for line, _ in PROGRAMS],
        "native-copy": [line for line, _ in NATIVE_COPY],
        "inspect-the-boot-image": [BOOT_HEADER, PREFIX, TRUNCATED],
        "display": ["help", "status"],
        "reclaimed-ram": FRAME_LESSON,
    }
    refused = ["test FAIL", "peek NOTE 5", TRUNCATED]
    accepted = sorted({line for steps in lessons.values() for line in steps} - set(refused))
    return dict(accepted=accepted, refused=refused, lessons=lessons)


def check_manual(port, build_output):
    for keyboard in (True, False):
        for line, expected in QUICK_START + PROGRAMS:
            if expected is None and line == "buffers":
                expected = program_inventory(build_output)
            if line.startswith(":load "):
                _, name, filename = line.split()
                built = build_output / filename.split("/")[-1]
                # Check the published alias, then replay the same host
                # command a reader types from the checkout root.
                require((BUILD / built.name).samefile(built), f"Wrong program at {filename}")
                expected = f"Loaded {built.stat().st_size} bytes into {name}"
                print("Upload SHA-256", built.name, sha256(built.read_bytes()).hexdigest(), flush=True)
                reply = port.operator(line)
            elif keyboard:
                type_keys(port, line + "\r")
                reply = port.until(b"*")
            else:
                reply = port.line(line.encode())
            require(reply == (expected + "\r\n*").encode(), f"Manual {line!r} returned {reply!r}")
        for name in ("COPY", "COUNT", "SOURCE", "DEST", "LOG", "LENGTH"):
            require(port.line(b"drop " + name.encode()) == b"OK\r\n*", f"Failed to drop {name}")
    print("Manual quick start, refusals, COPY and COUNT passed on both inputs")
