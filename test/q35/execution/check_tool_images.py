"""test/q35/execution/check_tool_images.py  |  Exercise guest-built tool images.

Keep the previous executable while AS and LD prepare its replacement.
COM1 drives the handoff. QMP observes the live guest independently.
See docs/test/tool-images.md. Mega-DOS contributors and OpenAI Codex. MIT.
"""

from test.q35.execution.check_arena import mapped_bytes
from test.q35.execution.check_assembler import AS_CHARGE, ASSEMBLE, digest, reservations
from test.q35.execution.check_compiler import ABORT, ERROR, OK, get, interrupt, put
from test.q35.execution.check_linker import LD, LD_CHARGE, LINK, Assembly, LinkBoot, launch
from test.q35.execution.check_multipage import retired, walk
from test.q35.execution.check_stack import PAGE, TEXT, frames, live_process, register
from test.q35.execution.check_streams import command
from test.q35.execution.compiler_output import examples, proof_reply
from test.q35.execution.tool_image import (BSS, CODE, ENTRY, LIMIT, STACK, expected_image,
                                           expected_object, layout, source, verify)
from test.q35.startup.check_frames import inventory, pressure
from test.q35.startup.check_guest import require


def charge(size):
    plan = layout(size)
    return plan.users + plan.tables


def parked(port, name, size):
    """One read grant selects the loop after the last write. Inspect it before BREAK."""
    plan = layout(size)
    ordinary, released = inventory(port.line(b"map").decode(), port.line(b"status").decode())
    pool = {i * PAGE for i in ordinary | released}
    root = register(port.hmp("info registers"), "CR3")
    loop = TEXT + len(ENTRY) + len(CODE) - 5
    port.write(f"run {name} ASSEMBLY\r\n".encode())
    port.expect(b"Running\r\n")
    regs = live_process(port, loop)
    bottom = plan.top - STACK
    require(register(regs, "RIP") == loop and register(regs, "RSP") == bottom
            and register(regs, "RAX") == 1, "Probe missed last word or stack base")
    # walk checks permissions, ownership, page-table charges and the absent
    # guard immediately below RSP. The spin loop never writes again.
    mapping = walk(port, regs, pool, plan)
    require(port.send_break() == b"BREAK  suspended\r\n*", "Could not suspend tool probe")
    retired(port, mapping, root, plan)
    tag = b"\xff" * 8
    require(mapped_bytes(port, mapping, BSS, size) == bytes(size-8) + tag,
            "Wrong zero fill or final .bss word")
    require(mapped_bytes(port, mapping, bottom, PAGE) == tag.ljust(PAGE, b"\0"),
            "Wrong first stack page")
    return frames(port)


class ToolBoot(LinkBoot):
    def reject_source(self, name, asm, error):
        folder = self.out / name
        folder.mkdir()
        result = {}
        put(self.port, "ASSEMBLY", asm)
        command(self.port, "create OBJECT 32000")
        command(self.port, "create ASLOG 512")
        launch(self.port, ASSEMBLE, ERROR, result, "as")
        require(not get(self.port, "OBJECT", folder / "bad.obj", incomplete=True), "Partial object")
        log = get(self.port, "ASLOG", folder / "as.log")
        require(log.endswith(b": " + error + b"\r\n"), f"Wrong diagnostic {log!r}")
        require(get(self.port, "ASSEMBLY", folder / "input.s") == asm, "Changed rejected input")
        for label in ("ASSEMBLY", "OBJECT", "ASLOG"):
            command(self.port, "drop " + label)
        require(self.port.line(b"buffers") == self.idle, "AS leaked buffers")
        result.update(log=log.decode(), log_sha256=digest(log), after=self.balance(AS_CHARGE))
        self.report["cases"][name] = result

    def interrupt_replacement(self, folder, result, expected):
        port = self.port
        # The header includes the new virtual extent. A match on only
        # the leading DOS stub would also find the previous executable.
        mapping, root = interrupt(port, folder, self.linker, expected, frames(port), result,
                                  run=LINK, layout=LD, destination="PROGRAM", prefix_bytes=640)
        command(port, "abort", ABORT)
        retired(port, mapping, root, LD)
        result["after_abort"] = self.balance(LD_CHARGE)
        command(port, "run PROGRAM", "RUN refused Incomplete output. Use dump")
        prefix = get(port, "PROGRAM", folder / "incomplete.exe", incomplete=True)
        require(prefix == expected[:result["progress"]], "Aborted the wrong link")
        require(not get(port, "LDLOG", folder / "aborted.log", incomplete=True), "Early LD log")
        command(port, "run GOOD", proof_reply(1))
        for label in ("PROGRAM", "LDLOG"):
            command(port, "drop " + label)

    def build_image(self, name, size, dest="PROGRAM", *, previous=None):
        port = self.port
        folder = self.out / name
        folder.mkdir()
        asm = source(size)
        result = dict(bss_bytes=size, stack_bytes=STACK, frames=charge(size))
        self.prepare(folder, result, Assembly(asm, 1, name))
        expected = expected_image(size)

        def reserve():
            command(port, f"create {dest} {len(expected)}")
            command(port, "create LDLOG 512")

        reserve()
        if previous is not None:
            self.interrupt_replacement(folder, result, expected)
            reserve()
        # Retry with the same OBJECT. No successful object or executable
        # leaves the guest until the monitor has launched that destination.
        launch(port, f"run LD OBJECT {dest} LDLOG", OK, result, "ld")
        result["after_ld"] = self.balance(LD_CHARGE)
        launch(port, "run " + dest, proof_reply(1), result, "program")
        result["after_run"] = self.balance(charge(size))
        obj = get(port, "OBJECT", folder / "output.obj")
        image = get(port, dest, folder / "program.exe")
        verify(size, obj, image)
        require(get(port, "ASSEMBLY", folder / "input.s") == asm, "Changed assembly")
        require(get(port, "ASLOG", folder / "as.log") == b"assembled\r\n", "Wrong AS log")
        require(get(port, "LDLOG", folder / "ld.log") == b"linked\r\n", "Wrong LD log")
        result.update(object_sha256=digest(obj), program_sha256=digest(image),
                      object_bytes=len(obj), program_bytes=len(image))
        rows = [("ASSEMBLY", len(asm), len(asm), "COMPLETE"), ("OBJECT", len(obj), 32000, "COMPLETE"),
                ("ASLOG", 11, 512, "COMPLETE"), (dest, len(image), len(image), "COMPLETE"),
                ("LDLOG", 8, 512, "COMPLETE")]
        if previous is not None:
            # Recreating the inputs reused the three free slots before GOOD.
            rows.insert(3, ("GOOD", len(previous), len(previous), "COMPLETE"))
        result["pool_bytes"], _ = reservations(port, folder, self.rows + rows)
        self.report["cases"][name] = result
        print(name, size, "zero bytes,", len(image), "file bytes,", charge(size), "frames")
        return image

    def release_buffers(self, keep=False):
        for name in ("ASSEMBLY", "OBJECT", "ASLOG", "LDLOG"):
            command(self.port, "drop " + name)
        if not keep:
            command(self.port, "drop PROGRAM")
            require(self.port.line(b"buffers") == self.idle, "Unexpected buffer reservation")

    def check_pressure(self, previous):
        # The two files have equal lengths. The newer one needs one
        # additional resident page. Keep only the old image's charge.
        port = self.port
        before = port.line(b"buffers")
        old = charge(LIMIT-PAGE)
        active = parked(port, "GOOD", LIMIT-PAGE)
        require(active == self.initial._replace(free=self.initial.free-old, owned=old, peak=self.peak),
                "Wrong working set for GOOD")
        pressure(port, b"frames", active.free)
        self.held, self.peak = active.free, self.initial.free
        command(port, "abort", "Aborted")
        result = {"old": active._asdict(), "available": self.balance(old)}
        result["refusal"] = command(port, "run PROGRAM", "Running\r\nLaunch refused")
        require(self.balance(old) == result["available"] and port.line(b"buffers") == before,
                "Refusal lost a buffer or a frame")
        command(port, "run GOOD", proof_reply(1))
        self.balance(old)
        pressure(port, b"release", self.held)
        self.held = 0
        active = parked(port, "PROGRAM", LIMIT)
        cost = charge(LIMIT)
        require(active == self.initial._replace(free=self.initial.free-cost, owned=cost, peak=self.peak),
                "Wrong working set for PROGRAM")
        result["new"] = active._asdict()
        command(port, "abort", "Aborted")
        command(port, "run PROGRAM", proof_reply(1))
        result["restored"] = self.balance(cost)
        require(port.line(b"buffers") == before, "Pressure changed buffer states")
        require(get(port, "GOOD", self.out / "retained.exe") == previous, "Lost old program")
        require(get(port, "PROGRAM", self.out / "retried.exe") == expected_image(LIMIT),
                "Pressure changed the replacement")
        self.report["pressure"] = result


def check_tool_images(port, out, compiler, assembler, linker, parameters):
    boot = ToolBoot(port, out, compiler, assembler, linker)
    # Preserve the CC -> AS -> LD handoff without a stack declaration.
    boot.case("linear", examples(*parameters)[0])
    boot.reject_source("over", source(LIMIT+1), b"section limit")
    boot.reject_source("unaligned", source(LIMIT).replace(b"262144", b"262143"), b"stack size")
    boot.reject_source("duplicate", source(LIMIT) + b".stack 4096\n", b"duplicate stack")
    boot.case("object-over", expected_object(LIMIT+1), error=b"section fields")
    boot.case("stack-high", expected_object(LIMIT, (1 << 32) + STACK), error=b"stack size")
    boot.case("abi", expected_object(LIMIT, marker=bytes(16)), error=b"ABI marker")
    for name, size in (("old-limit", 131072), ("cross-page", 131073), ("assembler", 284736)):
        boot.build_image(name, size)
        boot.release_buffers()
    previous = boot.build_image("previous", LIMIT-PAGE, "GOOD")
    boot.release_buffers(keep=True)
    boot.build_image("maximum", LIMIT, previous=previous)
    boot.check_pressure(previous)
    command(port, "drop GOOD")
    boot.release_buffers()
    return boot.finish()
