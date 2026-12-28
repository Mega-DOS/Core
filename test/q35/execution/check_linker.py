"""test/q35/execution/check_linker.py  |  Run the guest's PROGRAM before export.

The monitor owns every intermediate. Host references are observations
after the run. See docs/test/linker.md for the boot and failure matrix.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

import json
import time
from typing import NamedTuple

from test.q35.execution.assembler_output import DATA, HAND, verify_object
from test.q35.execution.check_arena import mapped_bytes
from test.q35.execution.check_assembler import AS_CHARGE, ASSEMBLE, COMPILE, digest, reservations, wide_locals
from test.q35.execution.check_compiler import (ABORT, CHARGE, ERROR, OK, POOL, diagnostics, elapsed,
                                               get, interrupt, interrupt_export, present, put)
from test.q35.execution.check_multipage import Layout, retired
from test.q35.execution.check_stack import PAGE, frames
from test.q35.execution.check_streams import command, image_memory
from test.q35.execution.compiler_output import Example, examples, increments, proof_reply
from test.q35.execution.linker_output import POINTERS, check_link, invalid_objects, pointer_object
from test.q35.monitor.check_buffers import inventory, ram
from test.q35.startup.check_frames import pressure
from test.q35.startup.check_guest import require

LINK = "run LD OBJECT PROGRAM LDLOG"
# Two code pages, one constant page, 66 writable pages, one launch
# record and 64 stack pages. The lower guard needs no physical page.
LD = Layout(0x40003000, 0x40046000, 0x40088000, 134, 1)
LD_CHARGE = LD.users + LD.tables


class Assembly(Example):
    """Start at AS. Plain examples start at CC and raw bytes start at LD."""


class Product(NamedTuple):
    obj: bytes
    image: bytes
    log: bytes


def launch(port, line, reply, result, tool):
    start = time.monotonic()
    result[tool + "_reply"] = command(port, line, reply)
    result[tool + "_ms"] = elapsed(start)


def inspect_inputs(port, folder, result, program, obj, snapshot):
    """Read the intermediates only after the guest launch or refusal."""
    if isinstance(program, bytes):
        require(obj == program, "Rejected object changed")
        return [("OBJECT", len(obj), max(1, len(obj)), "COMPLETE")]

    def read(label, name):
        data = get(port, label, folder / name)
        require(not data or present(snapshot, data), f"{label} differs from RAM")
        return data

    rows = []
    asm = read("ASSEMBLY", "output.s")
    result.update(assembly_sha256=digest(asm), assembly_bytes=len(asm))
    if isinstance(program, Assembly):
        require(asm == program.source, "Hand-written input changed")
        rows.append(("ASSEMBLY", len(asm), len(asm), "COMPLETE"))
    else:
        source = read("SOURCE", "retained.c")
        require(source == program.source, "Changed C input")
        log = read("CCLOG", "cc.log")
        diagnostics(log, b"", result)
        result["cc_log_sha256"] = digest(log)
        rows.extend([("SOURCE", len(source), len(source), "COMPLETE"),
                     ("ASSEMBLY", len(asm), 110000, "COMPLETE"),
                     ("CCLOG", len(log), 512, "COMPLETE")])
    log = read("ASLOG", "as.log")
    require(log == b"assembled\r\n", "Unexpected AS log")
    result["as_log_sha256"] = digest(log)
    rows.extend([("OBJECT", len(obj), 32000, "COMPLETE"), ("ASLOG", len(log), 512, "COMPLETE")])
    return rows


def check_output(folder, result, program, product, baseline, error, aborted):
    obj, image, log = product
    if aborted:
        require(not log and image == baseline[:result["progress"]], "Unexpected abort prefix or log")
    elif error:
        require(log == error + b"\r\n", f"Unexpected LD error {log!r}")
        expected = baseline[:-1] if error == b"output full" else b""
        require(image == expected, "Unexpected program bytes after failure")
        if isinstance(program, Assembly) and program.image == "data":
            verify_object(obj, "data")
        if isinstance(program, Assembly) and program.image == "underflow":
            require(obj == pointer_object(-0x40004001), "Wrong negative pointer fixture")
    else:
        require(log == b"linked\r\n", f"Unexpected LD diagnostic {log!r}")
        result["relocations"] = check_link(folder, obj, image, program.image)
        if baseline:
            require(image == baseline, "Different program after restart")


class LinkBoot:
    """Track tool ownership and the frame ledger through one boot."""

    def __init__(self, port, out, compiler, assembler, linker):
        self.port, self.out, self.linker = port, out, linker
        self.initial = frames(port)
        require(self.initial.owned == self.initial.peak == 0, "Expected a fresh boot")
        self.peak = self.held = 0
        self.report = dict(initial=self.initial._asdict(), cases={})
        self.tools = {"CC": compiler, "AS": assembler, "LD": linker}
        self.rows = []
        for name, image in self.tools.items():
            self.report[name.lower() + "_upload_ms"] = put(port, name, image)
            self.rows.append((name, len(image), len(image), "COMPLETE"))
        self.idle = port.line(b"buffers")
        self.memory = image_memory(port)

    def balance(self, charge):
        self.peak = max(self.peak, charge)
        actual = frames(self.port)
        expected = self.initial._replace(peak=self.peak, owned=self.held, free=self.initial.free-self.held)
        require(actual == expected, f"Unexpected frame ledger {actual}")
        return actual._asdict()

    def prepare(self, folder, result, program):
        port = self.port
        if isinstance(program, bytes):
            # Only isolated invalid-object trials upload any object.
            if program:
                result["upload_ms"] = put(port, "OBJECT", program)
            else:
                command(port, "create OBJECT 1")
                command(port, "put OBJECT -")
            return
        if isinstance(program, Assembly):
            result["upload_ms"] = put(port, "ASSEMBLY", program.source)
        else:
            (folder / "source.c").write_bytes(program.source)
            result.update(source_bytes=len(program.source), source_sha256=digest(program.source),
                          upload_ms=put(port, "SOURCE", program.source))
            command(port, "create ASSEMBLY 110000")
            command(port, "create CCLOG 512")
            launch(port, COMPILE, OK, result, "cc")
            result["after_cc"] = self.balance(CHARGE)
        command(port, "create OBJECT 32000")
        command(port, "create ASLOG 512")
        launch(port, ASSEMBLE, OK, result, "as")
        result["after_as"] = self.balance(AS_CHARGE)

    def suspend(self, folder, result, baseline, action):
        port = self.port
        start = time.monotonic()
        # The prefix spans the first sector and 128 bytes of long-case
        # code. All three uploaded tools start with the same DOS stub.
        mapping, root = interrupt(port, folder, self.linker, baseline, frames(port), result,
                                  run=LINK, layout=LD, destination="PROGRAM", prefix_bytes=640)
        start_rw = LD.constants + PAGE
        workspace = mapped_bytes(port, mapping, start_rw, LD.record - start_rw)
        require(baseline in workspace, "Missing staged image in suspended LD")
        if action == "abort":
            # AS has a larger working set. Keep its OBJECT live and
            # retry only LD using exactly the frames returned by abort.
            self.held = result["live"]["free"]
            self.report.update(tool_peak=self.peak, held=self.held)
            pressure(port, b"frames", self.held)
            require(not frames(port).free, "Failed to hold spare frames")
            self.peak = self.initial.free
        result["ld_reply"] = command(port, action, ABORT if action == "abort" else OK)
        retired(port, mapping, root, LD)
        result["ld_ms"] = elapsed(start)
        return workspace

    def export(self, folder, result, program, before, workspace, aborted, incomplete):
        port, capacity = self.port, result["capacity"]
        snapshot = ram(port, *self.memory)
        start = time.monotonic()
        obj = get(port, "OBJECT", folder / "output.obj")
        image = get(port, "PROGRAM", folder / "program.exe", incomplete)
        log = get(port, "LDLOG", folder / "ld.log", aborted)
        result.update(export_ms=elapsed(start), object_bytes=len(obj), object_sha256=digest(obj),
                      program_bytes=len(image), program_sha256=digest(image),
                      log=log.decode("ascii"), log_sha256=digest(log))
        require(all(present(snapshot, b) for b in (obj, image, log) if b), "Export differs from RAM")
        if workspace is not None:
            require(obj in workspace, "LD did not retain AS's object")
        rows = inspect_inputs(port, folder, result, program, obj, snapshot)
        result["pool_bytes"], _ = reservations(port, folder, self.rows + rows + [
            ("PROGRAM", len(image), capacity, "INCOMPLETE" if incomplete else "COMPLETE"),
            ("LDLOG", len(log), 512, "INCOMPLETE" if aborted else "COMPLETE")])
        expected = self.rows + rows + [("PROGRAM", 0, capacity, "EMPTY"), ("LDLOG", 0, 512, "EMPTY")]
        require(before.decode() == inventory(POOL-result["pool_bytes"], *expected), "Bad LD handoff")
        product = Product(obj, image, log)
        return product, rows

    def case(self, name, program, *, error=b"",
             capacity=32000, baseline=b"", action=None):
        port = self.port
        folder = self.out / name
        folder.mkdir()
        result = dict(case=name, capacity=capacity)
        if self.held:
            require(name == "reuse" and self.initial.free-self.held == LD_CHARGE, "Unexpected retry")
            result.update(source_bytes=len(program.source), source_sha256=digest(program.source))
        else:
            self.prepare(folder, result, program)
        command(port, f"create PROGRAM {capacity}")
        command(port, "create LDLOG 512")
        before = port.line(b"buffers")
        (folder / "handoff.txt").write_bytes(before)
        workspace = None
        if action:
            workspace = self.suspend(folder, result, baseline, action)
        else:
            launch(port, LINK, ERROR if error else OK, result, "ld")
        result["after_ld"] = self.balance(LD_CHARGE)
        aborted = action == "abort"
        incomplete = aborted or bool(error)
        if incomplete:
            result["refusal"] = command(port, "run PROGRAM", "RUN refused Incomplete output. Use dump")
        else:
            result["expected"] = program.result
            launch(port, "run PROGRAM", proof_reply(program.result), result, "program")
        result["after_run"] = self.balance(LD_CHARGE)
        # The first SAVE on a successful path follows RUN PROGRAM.
        if self.held and not aborted:
            interrupt_export(port, baseline, "PROGRAM")
            result["interrupted_export"] = True
        product, rows = self.export(folder, result, program, before, workspace, aborted, incomplete)
        check_output(folder, result, program, product, baseline, error, aborted)
        for label in ("PROGRAM", "LDLOG"):
            command(port, "drop " + label)
        if not aborted:
            for label, *_ in rows:
                command(port, "drop " + label)
            if self.held:
                pressure(port, b"release", self.held)
                self.held = 0
            require(port.line(b"buffers") == self.idle, f"Leaked monitor space after {name}")
        result["after"] = self.balance(LD_CHARGE)
        self.report["cases"][name] = result
        (folder / "result.json").write_text(json.dumps(result, indent=2) + "\n")
        print(name, len(product.obj), "object bytes,", len(product.image), "program bytes,", result["ld_ms"], "ms")
        return product

    def refuse_incomplete(self):
        port = self.port
        bad = HAND.replace(b"retq", b"bad_opcode")
        put(port, "ASSEMBLY", bad)
        for label in ("OBJECT", "ASLOG", "PROGRAM", "LDLOG"):
            command(port, f"create {label} 512")
        command(port, ASSEMBLE, ERROR)
        obj = get(port, "OBJECT", self.out / "bad.obj", incomplete=True)
        log = get(port, "ASLOG", self.out / "bad.log")
        require(not obj and log == b"line 5, column 2: unknown instruction\r\n", "Wrong AS failure")
        rows = [("ASSEMBLY", len(bad), len(bad), "COMPLETE"), ("OBJECT", 0, 512, "INCOMPLETE"),
                ("ASLOG", len(log), 512, "COMPLETE"), ("PROGRAM", 0, 512, "EMPTY"),
                ("LDLOG", 0, 512, "EMPTY")]
        _, before = reservations(port, self.out, self.rows + rows)
        self.report["refusal"] = command(port, LINK, "RUN refused Input requires a complete buffer")
        require(port.line(b"buffers") == before, "Refused link consumed a buffer")
        require(get(port, "ASSEMBLY", self.out / "bad.s") == bad, "Changed rejected assembly")
        for name, *_ in rows:
            command(port, "drop " + name)
        require(port.line(b"buffers") == self.idle, "Refused link leaked buffers")
        self.balance(AS_CHARGE)

    def finish(self):
        for label, image in self.tools.items():
            require(get(self.port, label, self.out / (label + ".EXE")) == image, "Changed " + label)
            command(self.port, "drop " + label)
        require(self.port.line(b"buffers").decode() == inventory(POOL), "Monitor pool not restored")
        self.report["final"] = self.balance(LD_CHARGE)
        return self.report


def check_linker(port, out, compiler, assembler, linker, parameters):
    boot = LinkBoot(port, out, compiler, assembler, linker)
    linear, square = examples(*parameters)
    first = boot.case("linear", linear)
    other = boot.case("square", square)
    require(first.obj != other.obj and first.image != other.image, "Changed source gave the same program")
    boot.case("locals", wide_locals())
    boot.case("hand", Assembly(HAND, 42, "proof-hand"))
    boot.case("pointers", Assembly(POINTERS, 42, "pointers"))
    boot.case("undefined", Assembly(DATA, 0, "data"),
              error=b"unresolved symbol OBJECT .text+1 callee")
    boot.refuse_incomplete()
    for name, obj, error in invalid_objects(first.obj):
        boot.case(name, obj, error=error)
    # cell's VA is 0x40004000. Subtract one more and the pointer would be negative.
    bad = POINTERS.replace(b"cell-4", b"cell-1073758209")
    boot.case("addr64", Assembly(bad, 0, "underflow"),
              error=b"ADDR64 range OBJECT .data+0 cell [0,18446744073709551615] value=-1")
    short = boot.case("short", linear, capacity=len(first.image)-1, baseline=first.image, error=b"output full")
    require(short.obj == first.obj, "Short link changed the object")
    retry = boot.case("retry", linear, capacity=len(first.image), baseline=first.image)
    require(retry == first, "Changed exact-fit retry")
    long = increments(560)
    baseline = boot.case("long", long)
    resumed = boot.case("continue", long, action="cont", baseline=baseline.image)
    require(resumed == baseline, "Continuation changed the link")
    aborted = boot.case("abort", long, action="abort", baseline=baseline.image)
    require(aborted.obj == baseline.obj, "Abort changed the object")
    reused = boot.case("reuse", long, capacity=len(baseline.image), baseline=baseline.image)
    require(reused == baseline, "Relinking the retained object changed the program")
    return boot.finish()
