"""test/q35/execution/check_toolchain.py | Observe three tool generations.

The serial monitor moves sources and complete images across boots. Every
intermediate used by a tool stays in that boot. See docs/test/toolchain.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

import re
from struct import unpack_from

from monitor.tools.artifacts import export
from test.assembly_frames import check_frames
from test.guest.probes.toolchain import ASSEMBLY, PROGRAMS
from test.q35.execution.check_compiler import ABORT, ERROR, OK, get, put
from test.q35.execution.check_native_copy import check_abi
from test.q35.execution.check_stack import frames
from test.q35.execution.check_streams import command
from test.q35.execution.compiler_output import proof_reply
from test.q35.execution.toolchain import (balanced, checked, compiler_measurements,
                                          drop, identity, program_stack, run_tool)
from test.q35.startup.check_guest import require
from tools.build.ports import CPUS, check_program


def check_witness(assembly, expected, row):
    """Check the direct calls in execution order as well as the fixed frames."""
    graph = {name: [] for name in expected}
    graph[b"program_main"] = expected
    row["static_stack_bytes"] = check_frames(assembly, graph)
    calls = re.findall(rb"(?m)^[ \t]*callq?[ \t]+(\w+)", assembly)
    require(calls == expected and not re.search(rb"(?m)^[ \t]*j", assembly),
            "Unexpected control flow in straight-line witness")
    row["aligned_calls"] = [target.decode() for target in calls]


def inventory(port, row, sample=None):
    """Count the monitor's allocated pages, separately from Process frames."""
    listing = port.line(b"buffers")
    free = re.search(rb"Buffer RAM (\d+) / (\d+) bytes free", listing)
    require(free, f"Missing buffer RAM accounting {listing!r}")
    used = int(free[2]) - int(free[1])
    row["peak_buffer_bytes"] = max(used, row.get("peak_buffer_bytes", 0))
    if sample is not None:
        sample["buffer_bytes"] = used
    return listing


def reservation_peak(port, boot_peak):
    """Read only after confirmed execution. A refusal keeps the previous value."""
    match = re.search(rb"Last reservation peak (\d+)\r\n", port.line(b"status"))
    require(match and 0 < int(match[1]) <= boot_peak, "Missing or invalid reservation peak")
    return int(match[1])


def incomplete(port, name, path, compiler):
    command(port, "save " + name, "Incomplete output. Use dump")
    command(port, f"run {compiler} {name}", "RUN refused Input requires a complete buffer")
    file, size = export(port, name, path, diagnostic=True)
    data = file.read_bytes()
    require(len(data) == size, f"Short export of {name}")
    return data


class Boot:
    """Keep the guest buffer names distinct from the host inspection files."""

    def __init__(self, port, folder, record):
        self.port, self.folder, self.record = port, folder, record
        (folder / "boot.txt").write_bytes(port.ready())
        self.initial = frames(port)
        self.empty = inventory(port, record)
        require(b" COMPLETE" not in self.empty and not self.initial.owned, "Dirty boot")
        record.update(initial=self.initial._asdict(), commands=[], builds={})

    def run(self, line, reply=OK):
        row = {"command": line}
        self.record["commands"].append(row)
        inventory(self.port, self.record, row)
        run_tool(self.port, line, reply, row, "run")
        row["after"] = balanced(self.port, self.initial, line)
        if reply.startswith("Running\r\n"):
            row["reservation_peak"] = reservation_peak(self.port, row["after"]["peak"])
        return row

    def interrupt(self, compiler):
        """Abort during a real rebuild, while the old CC is the only usable CC."""
        port = self.port
        command(port, "create PARTIAL 448K")
        command(port, "create ABORTLOG 512")
        row = self.record["interruption"] = {}
        inventory(port, self.record, row)
        line = f"run {compiler} INPUT PARTIAL ABORTLOG"
        port.write(line.encode() + b"\r\n")
        port.expect(b"Running\r\n")
        require(port.send_break() == b"BREAK  suspended\r\n*", "Missed BREAK")
        live = frames(port)
        require(live.owned > 0, "BREAK missed compiler execution")
        peak = reservation_peak(port, live.peak)
        require(peak == live.owned, "Suspended compiler lost part of its reservation")
        command(port, "abort", ABORT)
        prefix = incomplete(port, "PARTIAL", self.folder / "abort.s", compiler)
        log = incomplete(port, "ABORTLOG", self.folder / "abort.log", compiler)
        row.update(command=line, suspended=live._asdict(), reservation_peak=peak,
                   after=balanced(port, self.initial, "abort"), assembly=identity(prefix),
                   diagnostic=identity(log))
        drop(port, "PARTIAL", "ABORTLOG")
        return prefix

    def short(self, tool, operand, capacity, compiler):
        port = self.port
        command(port, f"create SHORT {capacity}")
        command(port, "create SHORTLOG 512")
        row = self.run(f"run {tool} {operand} SHORT SHORTLOG", ERROR)
        prefix = incomplete(port, "SHORT", self.folder / (tool + ".short"), compiler)
        log = get(port, "SHORTLOG", self.folder / (tool + ".short.log"))
        require(len(prefix) == capacity and b"output full" in log,
                f"{tool} unexpected short output or diagnostic {len(prefix)}, {log!r}")
        row.update(prefix=identity(prefix), diagnostic=log.decode())
        drop(port, "SHORT", "SHORTLOG")
        return prefix

    def build(self, name, source, tools, output, pins=None, restore_as=None, calls=None):
        """Original input goes in once. Only the monitor passes bytes to the next tool."""
        port = self.port
        target = self.folder / name
        target.mkdir()
        (target / "source.c").write_bytes(source)
        row = self.record["builds"][name] = {"source": identity(source)}
        row["upload_ms"] = put(port, "INPUT", source)
        aborted = self.interrupt(tools["CC"]) if name == "CC" else None
        data = source
        for kind, operand, dest, limit, suffix in (
                ("CC", "INPUT", "TEXT", "448K", "s"),
                ("AS", "TEXT", "OBJECT", "128K", "obj"),
                ("LD", "OBJECT", output, "96K", "exe")):
            prefix = None
            tool = tools[kind]
            if name == "LD":
                # Exercise all three one-byte-short destinations during replacement.
                prefix = self.short(tool, operand, pins[kind]["bytes"] - 1, tools["CC"])
            command(port, f"create {dest} {limit}")
            command(port, "create LOG 512")
            line = f"run {tool} {operand} {dest} LOG"
            if kind == "AS" and restore_as is not None:
                self.run(line, "RUN refused No such buffer")
                put(port, tool, restore_as)
                self.record["missing_as_refused"] = True
            result = self.run(line)
            product = get(port, dest, target / ("unit." + suffix))
            log = get(port, "LOG", target / (kind + ".log"))
            if pins:
                checked(product, pins[kind], name + " " + kind)
            row[kind] = identity(product)
            if prefix is not None:
                require(product[:-1] == prefix, f"{tool} short output changed on retry")
            if kind == "CC":
                compiler_measurements(log, source, product, result)
                if aborted is not None:
                    require(len(aborted) < len(product) and product.startswith(aborted),
                            "Interrupted assembly disagrees with retry")
                if calls is not None:
                    check_witness(product, calls, row)
            elif kind == "AS":
                require(log == b"assembled\r\n", f"Unexpected AS log {log!r}")
                check_abi(product)
            else:
                require(log == b"linked\r\n", f"Unexpected LD log {log!r}")
                check_program(product, CPUS["x86_64"], name)
                program_stack(product, row, name)
            if prefix is not None or (kind == "CC" and aborted is not None):
                require(get(port, operand, target / (kind + ".retained")) == data,
                        f"{tool} changed the original input")
            drop(port, "LOG", operand)
            data = product
        return data

    def operands(self, tools, label):
        port = self.port
        for case, (source, answer) in ASSEMBLY.items():
            target = self.folder / (label + "-" + case)
            target.mkdir()
            put(port, "OPERAND", source)
            command(port, "create COFF 4K")
            command(port, "create LOG 512")
            row = self.run(f"run {tools['AS']} OPERAND COFF LOG", OK if answer else ERROR)
            log = get(port, "LOG", target / "as.log")
            if answer:
                obj = get(port, "COFF", target / "unit.obj")
                check_abi(obj)
                # First section starts after the 20-byte COFF header.
                # Its raw size and file pointer are at offsets 16 and 20.
                length, raw = unpack_from("<II", obj, 20 + 16)
                require(log == b"assembled\r\n" and obj[raw:raw+length] == answer + b"\xc3",
                        f"Wrong bytes for {case}")
            else:
                obj = incomplete(port, "COFF", target / "rejected.obj", tools["CC"])
                require(not obj and b"invalid operand" in log, f"Accepted {case} or wrong log")
            row.update(source=identity(source), object=identity(obj), diagnostic=log.decode())
            drop(port, "OPERAND", "COFF", "LOG")

    def programs(self, tools, label):
        self.operands(tools, label)
        witnesses = {"nested": [b"f"], "arguments": [b"f", b"f", b"mix"]}
        for name, (source, expected) in PROGRAMS.items():
            key = label + "-" + name
            self.build(key, source, tools, "PROGRAM", calls=witnesses.get(name))
            self.run("run PROGRAM", proof_reply(expected))
            self.record["builds"][key]["result"] = expected
            drop(self.port, "PROGRAM")


def observe(port, folder, generation, inputs, sources, pins, record):
    """First replace tools progressively. Then repeat with just the previous trio."""
    boot = Boot(port, folder, record)
    previous = {k: ("SEED" if generation == 1 else "OLD") + k for k in inputs}
    current = {k: "NEW" + k for k in inputs}
    for key, blob in inputs.items():
        if generation == 1 or key != "AS":
            put(port, previous[key], blob)
    record["start"] = inventory(port, record).decode()
    if generation == 1:
        boot.programs(previous, "seed")
    next_tools = {}
    tools = previous.copy()
    for key in ("CC", "AS", "LD"):
        omitted = inputs["AS"] if key == "CC" and generation > 1 else None
        next_tools[key] = boot.build(key, sources[key], tools, current[key],
                                     pins[key], omitted)
        if generation == 1:
            tools[key] = current[key]

    # Successful retry must leave the complete working tools available.
    for key, name in previous.items():
        require(get(port, name, folder / (name + ".exe")) == inputs[key],
                f"{name} changed during replacement")
        drop(port, name)
    listing = inventory(port, record)
    names = re.findall(rb"^(\w+) +\d+ +\d+ +\w+", listing, re.M)
    require(sorted(names) == sorted(n.encode() for n in current.values()),
            f"Unexpected surviving buffers {listing!r}")
    record["before_programs"] = listing.decode()
    boot.programs(current, "replacement")
    drop(port, *current.values())
    record["final"] = balanced(port, boot.initial, "toolchain")
    require(port.line(b"buffers") == boot.empty, "Toolchain leaked buffers")
    return next_tools
