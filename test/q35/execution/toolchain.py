"""test/q35/execution/toolchain.py | Verify guest tool handoffs and resource samples.

Use the same bounded transfers for historical and repeated builds. See
docs/test/toolchain.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from hashlib import sha256
import re
from struct import unpack_from
from time import monotonic

from test.q35.execution.check_compiler import elapsed
from test.q35.execution.check_stack import frames
from test.q35.execution.check_streams import command
from test.q35.startup.check_guest import require
from tools.qemu.q35 import READY


def drop(port, *names):
    for name in names:
        command(port, "drop " + name)


def identity(data):
    return {"bytes": len(data), "sha256": sha256(data).hexdigest()}


def checked(data, expected, name):
    actual = identity(data)
    require(actual == expected, f"Unexpected {name} identity {actual!r}")
    return actual


def balanced(port, initial, label):
    current = frames(port)
    require(current == initial._replace(peak=current.peak),
            f"{label} leaked frames: {current!r}")
    return current._asdict()


def run_tool(port, line, expected, row, key):
    start = monotonic()
    port.write(line.encode() + b"\r\n")
    reply = port.until(b"*", timeout=15, alternate=READY).decode()
    require(reply == expected + "\r\n*",
            f"{line} returned {reply!r}, expected {expected!r}")
    row[key + "_reply"] = reply
    row[key + "_ms"] = elapsed(start)


def compiler_measurements(log, source, assembly, row):
    match = re.fullmatch(rb"arena=(\d+) stack_sample=(\d+)\r\n", log)
    require(match, f"Unexpected CC measurements {log!r}")
    arena, stack_sample = map(int, match.groups())
    require(arena == len(source) + len(assembly) and 0 <= stack_sample <= 256*1024,
            f"Wrong CC measurements {log!r}")
    row.update(arena=arena, stack_sample=stack_sample, cc_log=log.decode().strip())


def program_stack(image, row, name):
    # LD uses PE at 192, then the four-byte signature and 20-byte COFF
    # header. Stack reserve and commit begin at PE32+ optional offset 72.
    reserve, commit = unpack_from("<QQ", image, 192 + 4 + 20 + 72)
    require(reserve == commit == 16384, f"Unexpected rebuilt {name} stack request")
    row["stack_bytes"] = reserve
