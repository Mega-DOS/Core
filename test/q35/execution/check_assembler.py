"""test/q35/execution/check_assembler.py  |  Supervise CC and AS in one Q35 boot.

The intermediate stays in the monitor. Only the guest creates output.obj.
Check its bytes before the host link. See docs/test/assembler.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from hashlib import sha256
import json
import time

from test.q35.execution.assembler_output import DATA, HAND, verify_object
from test.q35.execution.check_arena import mapped_bytes
from test.q35.execution.check_compiler import (ABORT, CHARGE, ERROR, INVALID, OK, POOL, diagnostics,
                                               elapsed, get, interrupt, interrupt_export, present, put,
                                               run_proof)
from test.q35.execution.check_multipage import Layout, retired
from test.q35.execution.check_stack import PAGE, frames
from test.q35.execution.check_streams import command, image_memory
from test.q35.execution.compiler_output import Example, examples, increments, link_proof
from test.q35.monitor.check_buffers import inventory, ram
from test.q35.startup.check_frames import pressure
from test.q35.startup.check_guest import require

COMPILE = "run CC SOURCE ASSEMBLY CCLOG"
ASSEMBLE = "run AS ASSEMBLY OBJECT ASLOG"
# Pinned AS has two code pages, one constant page, 70 writable pages,
# one read-only launch record and 64 stack pages above the absent guard.
AS = Layout(0x40003000, 0x4004a000, 0x4008c000, 138, 1)
AS_CHARGE = AS.users + AS.tables


def digest(data):
    return sha256(data).hexdigest()


def wide_locals():
    # Exercise a displacement below -128, two loop-label pairs and negq.
    # The compiler-only text filter covers a smaller set of examples.
    source = (b"long program_main(void) {\n" +
              b"".join(f"long x{i} = {i};\n".encode() for i in range(17)) +
              b"while (x0 < 3) { x0 = x0 + 1; }\nwhile (x1 < 4) { x1 = x1 + 1; }\n"
              b"return -(x16 + x0 + x1);\n}\n")
    return Example(source, -(16 + 3 + 4), "proof-locals")


def reservations(port, folder, rows):
    used = sum((capacity + PAGE - 1) // PAGE * PAGE for _, _, capacity, _ in rows)
    actual = port.line(b"buffers")
    (folder / "buffers.txt").write_bytes(actual)
    require(actual.decode() == inventory(POOL - used, *rows), f"Wrong handoff {actual!r}")
    return used, actual


def run_as(port, folder, assembler, asm, result, *, baseline, action, error):
    start = time.monotonic()
    if action:
        mapping, root = interrupt(port, folder, assembler, baseline, frames(port), result,
                                  run=ASSEMBLE, layout=AS, destination="OBJECT")
        start_rw = AS.constants + PAGE
        workspace = mapped_bytes(port, mapping, start_rw, AS.record - start_rw)
        offset = workspace.find(asm + b"\0")
        require(offset >= 0, "AS did not retain the compiler output")
        result["source_address"] = start_rw + offset
        if action == "abort":
            # Hold every spare frame before teardown. CC and AS must
            # then run again in only the pages this abort returns.
            held = result["live"]["free"]
            pressure(port, b"frames", held)
            require(not frames(port).free, "Pressure left spare backing")
            result["held"] = held
        result["reply"] = command(port, action, ABORT if action == "abort" else OK)
        retired(port, mapping, root, AS)
    else:
        result["reply"] = command(port, ASSEMBLE, ERROR if error else OK)
    result["as_ms"] = elapsed(start)


def output(port, folder, result, *, baseline, action, error):
    aborted = action == "abort"
    start = time.monotonic()
    obj = get(port, "OBJECT", folder / "output.obj", aborted or bool(error))
    log = get(port, "ASLOG", folder / "as.log", aborted)
    result.update(export_ms=elapsed(start), object_bytes=len(obj), object_sha256=digest(obj),
                  log=log.decode("ascii"), log_sha256=digest(log))
    if aborted:
        require(obj == baseline[:result["progress"]] and not log, "Changed aborted prefix or log")
    elif error:
        require(log == error + b"\r\n", f"Unexpected AS error {log!r}")
        expected = baseline[:-1] if error.endswith(b"output full") else b""
        require(obj == expected, "Unexpected object bytes on failure")
    else:
        require(log == b"assembled\r\n", f"Unexpected AS diagnostic {log!r}")
    return obj, log


def prove(port, folder, result, obj, program):
    result["relocations"] = verify_object(obj, program.image)
    if program.image == "data":
        return  # Deliberately unresolved, checked at the object boundary.
    image = link_proof(folder, program.image)
    require((folder / "output.obj").read_bytes() == obj, "Host changed the guest object")
    run_proof(port, image, program.result, result)


class Boot:
    """Keep the two uploaded tools and one frame ledger across retries."""

    def __init__(self, port, out, compiler, assembler):
        self.port, self.out, self.assembler = port, out, assembler
        self.initial = frames(port)
        require(self.initial.owned == self.initial.peak == 0, "Expected a fresh boot")
        self.report = dict(initial=self.initial._asdict(), cc_upload_ms=put(port, "CC", compiler),
                           as_upload_ms=put(port, "AS", assembler), cases={})
        self.tools = [("CC", len(compiler), len(compiler), "COMPLETE"),
                      ("AS", len(assembler), len(assembler), "COMPLETE")]
        self.before = port.line(b"buffers")
        self.memory = image_memory(port)
        self.peak = 0
        self.held = 0

    def balanced(self, charge):
        self.peak = max(self.peak, charge)
        after = frames(self.port)
        expected = self.initial._replace(peak=self.peak, owned=self.held, free=self.initial.free - self.held)
        require(after == expected, f"Changed frame ledger {after}")
        return after._asdict()

    def compile(self, folder, source, result):
        port = self.port
        (folder / "source.c").write_bytes(source)
        result.update(source_sha256=digest(source), source_bytes=len(source),
                      upload_ms=put(port, "SOURCE", source))
        command(port, "create ASSEMBLY 110000")
        command(port, "create CCLOG 512")
        start = time.monotonic()
        result["cc_reply"] = command(port, COMPILE, OK)
        result.update(cc_ms=elapsed(start), after_cc=self.balanced(CHARGE))
        assembly = get(port, "ASSEMBLY", folder / "output.s")
        log = get(port, "CCLOG", folder / "cc.log")
        require(assembly.startswith(b".text\n"), "Failed translation")
        result["assembly_bytes"] = len(assembly)
        diagnostics(log, b"", result)
        result["cc_log_sha256"] = digest(log)
        return assembly, [("SOURCE", len(source), len(source), "COMPLETE"),
                          ("ASSEMBLY", len(assembly), 110000, "COMPLETE"),
                          ("CCLOG", len(log), 512, "COMPLETE")]

    def case(self, name, program, *, hand=False, error=b"", capacity=32000,
             baseline=b"", action=None, retry_export=False):
        port = self.port
        folder = self.out / name
        folder.mkdir()
        result = dict(case=name, capacity=capacity)
        if hand:
            asm = program.source
            result["upload_ms"] = put(port, "ASSEMBLY", asm)
            (folder / "output.s").write_bytes(asm)
            rows = [("ASSEMBLY", len(asm), len(asm), "COMPLETE")]
        else:
            asm, rows = self.compile(folder, program.source, result)
        command(port, f"create OBJECT {capacity}")
        command(port, "create ASLOG 512")
        rows.extend([("OBJECT", 0, capacity, "EMPTY"), ("ASLOG", 0, 512, "EMPTY")])
        reserved, _ = reservations(port, folder, self.tools + rows)
        result.update(assembly_bytes=len(asm), assembly_sha256=digest(asm), pool_bytes=reserved)
        # SAVE is observational. No host operation writes to CC's
        # ASSEMBLY between the two launches, even on the retry path.
        require(present(ram(port, *self.memory), asm), "Assembly differs from guest memory")
        run_as(port, folder, self.assembler, asm, result, baseline=baseline, action=action, error=error)
        if action == "abort":
            self.held = result["held"]
            self.report["tool_peak"] = self.peak
            self.peak = self.initial.free
        result["after_as"] = self.balanced(AS_CHARGE)
        if retry_export:
            interrupt_export(port, baseline, "OBJECT")
            result["interrupted_export"] = True
        snapshot = ram(port, *self.memory)
        obj, log = output(port, folder, result, baseline=baseline, action=action, error=error)
        require(all(present(snapshot, data) for data in (obj, log) if data), "Changed AS export")
        require(get(port, "ASSEMBLY", folder / "retained.s") == asm, "AS changed input")
        if not hand:
            require(get(port, "SOURCE", folder / "retained.c") == program.source, "Changed C source")
        for label, *_ in rows:
            command(port, "drop " + label)
        if not error and action != "abort":
            prove(port, folder, result, obj, program)
        require(port.line(b"buffers") == self.before, f"Leaked buffers after {name}")
        result["after"] = self.balanced(AS_CHARGE)
        self.report["cases"][name] = result
        (folder / "result.json").write_text(json.dumps(result, indent=2) + "\n")
        print(name, len(asm), "assembly bytes,", len(obj), "object bytes,", result["as_ms"], "ms")
        return obj, log, asm

    def release(self):
        require(self.held == self.initial.free - AS_CHARGE, "Retry had alternative backing")
        pressure(self.port, b"release", self.held)
        self.held = 0
        self.balanced(AS_CHARGE)

    def failed_compilation(self):
        port = self.port
        put(port, "SOURCE", INVALID)
        for name in ("ASSEMBLY", "CCLOG", "OBJECT", "ASLOG"):
            command(port, f"create {name} 512")
        command(port, COMPILE, ERROR)
        asm = get(port, "ASSEMBLY", self.out / "invalid.s", incomplete=True)
        log = get(port, "CCLOG", self.out / "invalid.log")
        require(not asm, "Invalid input left assembly")
        diagnostics(log, b"expected expression", {})
        rows = [("SOURCE", len(INVALID), len(INVALID), "COMPLETE"),
                ("ASSEMBLY", 0, 512, "INCOMPLETE"), ("CCLOG", len(log), 512, "COMPLETE"),
                ("OBJECT", 0, 512, "EMPTY"), ("ASLOG", 0, 512, "EMPTY")]
        _, before = reservations(port, self.out, self.tools + rows)
        self.report["refusal"] = command(port, ASSEMBLE, "RUN refused Input requires a complete buffer")
        require(port.line(b"buffers") == before, "Refusal consumed AS destinations")
        require(get(port, "SOURCE", self.out / "invalid.c") == INVALID, "Lost rejected input")
        for name in ("SOURCE", "ASSEMBLY", "CCLOG", "OBJECT", "ASLOG"):
            command(port, "drop " + name)
        require(port.line(b"buffers") == self.before, "Refusal leaked buffers")
        self.balanced(CHARGE)


def check_assembler(port, out, compiler, assembler, parameters):
    boot = Boot(port, out, compiler, assembler)
    linear, square = examples(*parameters)
    first = boot.case("linear", linear)
    other = boot.case("square", square)
    require(first[0] != other[0], "Same object for changed computations")
    boot.case("locals", wide_locals())
    hand = Example(HAND, 42, "proof-hand")
    boot.case("hand", hand, hand=True)
    boot.case("data", Example(DATA, 0, "data"), hand=True)
    boot.failed_compilation()
    for name, source, error in (
        ("bad-op", HAND.replace(b"retq", b"invalid"), b"line 5, column 2: unknown instruction"),
        ("missing", HAND.replace(b"retq", b"jmp .L9"), b"line 5, column 6: undefined symbol"),
        ("exhaust", b".text\n" + b"".join(f"sym{i}:\n retq\n".encode() for i in range(257)),
         b"line 514, column 1: symbol limit"),
        ("too-large", b".data\n.globl x\nx:\n.zero 130935\n", b"line 5, column 1: object limit"),
    ):
        boot.case(name, hand._replace(source=source), hand=True, error=error)
    end = first[2].count(b"\n") + 1
    boot.case("short", linear, capacity=len(first[0]) - 1, baseline=first[0],
              error=f"line {end}, column 1: output full".encode())
    long = increments(560)
    baseline = boot.case("long", long)
    resumed = boot.case("continue", long, baseline=baseline[0], action="cont")
    require(resumed == baseline, "Changed object or diagnostics after BREAK")
    boot.case("abort", long, baseline=baseline[0], action="abort")
    retry = boot.case("retry", linear, capacity=len(first[0]), baseline=first[0], retry_export=True)
    require(retry == first, "Changed exact-fit retry")
    boot.release()
    for name, image in (("CC", compiler), ("AS", assembler)):
        require(get(port, name, out / (name + ".EXE")) == image, "Changed " + name)
        command(port, "drop " + name)
    require(port.line(b"buffers").decode() == inventory(POOL), "Monitor pool not restored")
    boot.report["final"] = boot.balanced(AS_CHARGE)
    return boot.report
