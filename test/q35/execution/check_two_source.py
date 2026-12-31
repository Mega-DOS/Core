"""test/q35/execution/check_two_source.py | Compile, collect, link and retry on Q35.

Read the program products only after the guest run. See docs/test/two-source.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from unittest.mock import patch

from monitor.tools.artifacts import frame
from test.guest.probes.two_source import REFUSALS, SOURCES
from test.q35.execution.check_compiler import ERROR, OK, get, put
from test.q35.execution.check_streams import command
from test.q35.execution.check_toolchain import Boot, incomplete, inventory
from test.q35.execution.compiler_output import proof_reply
from test.q35.execution.object_output import check_collection
from test.q35.execution.toolchain import balanced, drop, identity
from test.q35.execution.two_source_output import assembly, check_image, check_unit, object_bytes
from test.q35.startup.check_guest import require


def compile_steps(name, source):
    return [f"create {name}.S {len(assembly(source))}", f"create {name}.CL 512",
            f"create {name}.O {len(object_bytes(source))}", f"create {name}.AL 512",
            f"run NATIVE {source}.C {name}.S {name}.CL", f"run AS {name}.S {name}.O {name}.AL"]


def link_steps(order, image):
    # Only the capacity travels over COM1. The Monitor counts the actual
    # guest objects and builds the stream in the reserved pages.
    size = 8 + sum(4 + len(object_bytes("A" if k == "R" else k)) for k in order)
    return [f"create PACK {size}", "objects PACK " + " ".join(k+".O" for k in order),
            f"create {image} 1024", "create LOG 512", f"run LD PACK {image} LOG"]


# Each window has a closed list of uploads and commands. No SAVE, DUMP,
# additional LOAD or object readback can intervene before execution.
WINDOWS = {
    "first": ("AH", compile_steps("A", "A") + compile_steps("H", "H")
              + link_steps("AH", "GOOD") + ["run GOOD"]),
    "edit": ("D", compile_steps("D", "D") + link_steps("AD", "EDIT") + ["run EDIT", "run GOOD"]),
    "U": ("U", compile_steps("U", "U")),
    "L": ("L", compile_steps("L", "L")),
    "role": ("X", ["create BAD 4096", "create LOG 512", "run NATIVE X.C BAD LOG",
                   "run GOOD", "run EDIT"]),
    "short": ("", ["create BAD 263", "create LOG 512", "run NATIVE A.C BAD LOG",
                   "run GOOD", "run EDIT"]),
    "recompile": ("", compile_steps("R", "A")),
    "retry": ("", link_steps("HR", "RETRY") + ["run RETRY"]),
    "retry-edit": ("", link_steps("DA", "RETRY") + ["run RETRY"]),
}
for label, order, _ in REFUSALS:
    WINDOWS[label] = ("", link_steps(order, "FAIL") + ["run GOOD", "run EDIT"])


def check_transcript(label, data):
    inputs, commands = WINDOWS[label]
    expected = bytearray()
    for k in inputs:
        expected += f"create {k}.C {len(SOURCES[k])}\r\nload {k}.C\r\n".encode() + frame(SOURCES[k])
    for line in commands:
        # Boot.run reads inventory first and both frame counts afterwards.
        if line.startswith("run "):
            expected += f"buffers\r\n{line}\r\nstatus\r\nstatus\r\n".encode()
        else:
            expected += line.encode() + b"\r\n"
    require(data == expected, f"Unexpected COM1 writes during {label}")


def execute(boot, label):
    inputs, commands = WINDOWS[label]
    replies = {"run GOOD": proof_reply(42), "run EDIT": proof_reply(43),
               "run RETRY": proof_reply(43 if label == "retry-edit" else 42),
               "run LD PACK FAIL LOG": ERROR, "run NATIVE X.C BAD LOG": ERROR,
               "run NATIVE A.C BAD LOG": ERROR}
    port = boot.port
    path = boot.folder / (label + ".tx")
    send = port.write
    with path.open("xb") as out:
        def forward(data):
            send(data)
            out.write(data)
        with patch.object(port, "write", forward):
            for k in inputs:
                put(port, k+".C", SOURCES[k])
            for line in commands:
                if line.startswith("run "):
                    boot.run(line, replies.get(line, OK))
                else:
                    command(port, line)
    data = path.read_bytes()
    check_transcript(label, data)
    boot.record["handoffs"][label] = dict(trace=identity(data), uploads=list(inputs), steps=commands)


def inspect_unit(boot, name):
    port, folder = boot.port, boot.folder
    unit = "A" if name == "R" else name
    source = get(port, unit+".C", folder/(name+".c"))
    text = get(port, name+".S", folder/(name+".s"))
    obj = get(port, name+".O", folder/(name+".obj"))
    log = get(port, name+".CL", folder/(name+".cc.log"))
    require(get(port, name+".AL", folder/(name+".as.log")) == b"assembled\r\n", "Wrong AS log")
    check_unit(unit, source, text, obj, log)
    boot.record["units"][name] = dict(source=identity(source), assembly=identity(text),
                                     obj=identity(obj), log=log.decode())
    drop(port, name+".CL", name+".AL", name+".S")


def inspect_link(boot, label, order, image, increment=None, reason=None):
    port, folder = boot.port, boot.folder
    stream = get(port, "PACK", folder/(label+".mdl"))
    check_collection(stream, [(folder/(k+".obj")).read_bytes() for k in order])
    log = get(port, "LOG", folder/(label+".ld.log"))
    row = boot.record["links"][label] = dict(order=order, stream=identity(stream), log=log.decode())
    if reason:
        require(log == (reason+"\r\n").encode(), f"{label} attributed incorrectly {log!r}")
        require(not incomplete(port, image, folder/(label+".exe"), "LD"), "LD published bytes")
        drop(port, image)
    else:
        require(log == b"linked\r\n", f"Wrong LD result {log!r}")
        data = get(port, image, folder/(label+".exe"))
        row.update(check_image(data, increment), image=identity(data), exit=1+40+increment)
    drop(port, "PACK", "LOG")


def refusals(boot):
    port, folder = boot.port, boot.folder
    stable = port.line(b"buffers")
    for k in ("U", "L"):
        execute(boot, k)
        inspect_unit(boot, k)
        drop(port, k+".C")
        kept = port.line(b"buffers")
        for label, order, why in REFUSALS:
            if ("L" in order) != (k == "L"):
                continue
            execute(boot, label)
            inspect_link(boot, label, order, "FAIL", reason=why)
            require(port.line(b"buffers") == kept, f"Changed reservations after {label}")
        require(get(port, k+".O", folder/(k+".retained")) == (folder/(k+".obj")).read_bytes(),
                f"Lost rejected input {k}")
        drop(port, k+".O")
        require(port.line(b"buffers") == stable, "Leaked an LD buffer")

    # Translation refused before output, then a delivery failure after 263 bytes.
    for label, reason in (("role", b"byte 21 - expected #pragma megados role program\r\n"),
                          ("short", b"byte 99 - output full\r\n")):
        execute(boot, label)
        prefix = incomplete(port, "BAD", folder/(label+".s"), "AS")
        require(prefix == (b"" if label == "role" else assembly("A")[:-1]), "Wrong CC prefix")
        require(get(port, "LOG", folder/(label+".cc.log")) == reason, "Wrong CC refusal")
        if label == "role":
            require(get(port, "X.C", folder/"bad-role.c") == SOURCES["X"], "Changed input")
            drop(port, "X.C")
        drop(port, "BAD", "LOG")
        require(port.line(b"buffers") == stable, f"Changed reservations after {label}")


def observe(port, folder, record, seeds, tools, source, pins):
    boot = Boot(port, folder, record)
    require(b"Buffer RAM 2097152 / 2097152 bytes free" in boot.empty, "Expected a free 2 MiB pool")
    # A new name in the live inventory distinguishes a fresh reply from
    # an earlier successful boot, even with the same disk and firmware.
    name = record["challenge"]
    command(port, f"create {name} 1")
    listing = port.line(b"buffers")
    require(b"\r\n" + name.encode() + b" " in listing, "Stale guest inventory")
    drop(port, name)
    require(port.line(b"buffers") == boot.empty, "Challenge leaked a buffer")
    for name, data in seeds.items():
        put(port, name, data)
    boot.build("compiler", source, {k: k for k in seeds}, "NATIVE", pins)
    drop(port, *seeds)
    for name, data in tools.items():
        put(port, name, data)
    record.update(handoffs={}, units={}, links={})
    execute(boot, "first")
    inspect_unit(boot, "A")
    inspect_unit(boot, "H")
    inspect_link(boot, "first", "AH", "GOOD", 1)
    execute(boot, "edit")
    inspect_unit(boot, "D")
    inspect_link(boot, "edit", "AD", "EDIT", 2)
    drop(port, "D.C")
    require(get(port, "A.O", folder/"A.after-edit") == (folder/"A.obj").read_bytes(),
            "Editing the helper changed the caller")
    stable = port.line(b"buffers")
    refusals(boot)

    # Read the original caller source again in CC, then reverse both links.
    execute(boot, "recompile")
    inspect_unit(boot, "R")
    for suffix in (".s", ".obj", ".cc.log"):
        require((folder/("R"+suffix)).read_bytes() == (folder/("A"+suffix)).read_bytes(),
                f"Changed caller {suffix} on retry")
    for label, order, increment in (("retry", "HR", 1), ("retry-edit", "DA", 2)):
        execute(boot, label)
        inspect_link(boot, label, order, "RETRY", increment)
        original = "first.exe" if increment == 1 else "edit.exe"
        require((folder/(label+".exe")).read_bytes() == (folder/original).read_bytes(),
                f"Different image after {label}")
        drop(port, "RETRY")
    drop(port, "R.O")
    require(port.line(b"buffers") == stable, "Retry leaked buffers")
    boot.run("run GOOD", proof_reply(42))
    boot.run("run EDIT", proof_reply(43))
    for name, original in (("A.C", "A.c"), ("H.C", "H.c"), ("A.O", "A.obj"), ("H.O", "H.obj"),
                           ("D.O", "D.obj"), ("GOOD", "first.exe"), ("EDIT", "edit.exe")):
        data = get(port, name, folder/(name+".retained"))
        require(data == (folder/original).read_bytes(), f"Lost original {name}")
    drop(port, "NATIVE", "AS", "LD", "A.C", "H.C", "A.O", "H.O", "D.O", "GOOD", "EDIT")
    record["final"] = balanced(port, boot.initial, "CC, AS, objects, LD")
    require(inventory(port, record) == boot.empty, "Leaked monitor buffers")
    record["empty"] = boot.empty.decode()
    record["direct_buffer_bytes"] = max(row["buffer_bytes"] for row in record["commands"][3:])
