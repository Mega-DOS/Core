"""tools/check_manual.py  |  Replay the site's examples at a live prompt.

See ../docs/test/regression.md for the companion artifact and host tests.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from check_buffers import examination, inventory
from check_guest import HELP, require
from keyboard import type_keys
from ports import BUILD

UNKNOWN = "Unknown command or arguments. Try help"
OUTSIDE = "Outside buffer length"
EXIT = "Running\r\nUser CS 33  exit 0"
QUICK_START = (
    ("help", HELP[:-3]),
    ("test fail", "FAIL  expected test failure"),
    ("test FAIL", UNKNOWN),
    ("HELP", UNKNOWN),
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
)
BOOT_HEADER, PREFIX, TRUNCATED = "exam BOOT 40", "exam CUT FF0", "exam CUT 1000"


def examples():
    # The boot and artifact scenarios supply their own status and bytes.
    accepted = ["status", BOOT_HEADER, PREFIX]
    refused = [TRUNCATED]
    for line, want in QUICK_START + PROGRAMS:
        (refused if want in (UNKNOWN, OUTSIDE) else accepted).append(line)
    return dict(accepted=accepted, refused=refused)


def check_manual(port):
    for keyboard, steps in ((True, QUICK_START), (False, QUICK_START + PROGRAMS)):
        for line, expected in steps:
            if keyboard:
                type_keys(port, line + "\r")
                reply = port.until(b"*")
            elif line.startswith(":load "):
                _, name, filename = line.split()
                size = (BUILD / filename.split("/")[-1]).stat().st_size
                expected = f"Loaded {size} bytes into {name}"
                reply = port.operator(line)
            else:
                reply = port.line(line.encode())
            require(reply == (expected + "\r\n*").encode(), f"Manual {line!r} returned {reply!r}")
    print("Manual quick start, refusals, COPY and COUNT passed")
