"""hal/tools/arm_stack.py  |  Bound Core's Arm loader and native stacks.

The EL1t synchronous vector uses 32 bytes of its own guarded page. No
other checked stub allocates. Clang reports static frame sizes
for C, including any saved link register. Firmware internals lie outside
our call graph. See ../../docs/tools/README.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

import re
import subprocess

from tools.build.headers import checked_flags
from tools.build.ports import ROOT, check_object


SERVICES = {
    "firmware_locate": 184, "firmware_read": 24, "firmware_blt": 16, "firmware_protocol": 152,
    "firmware_locate_protocol": 320, "firmware_variable": 72,
    "firmware_map": 56, "firmware_exit": 232,
}

# Each procedure returns via its incoming X30, with no stack adjustment
# across a C call. The vector uses banked SP_EL1. It cannot reach C or
# re-enter itself (an exception on SP_EL1 parks in the SPx group).
LEAVES = ("arm_prepare", "arm_install", "arm_probe", "arm_order",
          "arm_switch", "arm_access", "arm_difference")
TRAP_BYTES = 32
PROTECT = [
    ".text", ".globl arm_prepare", "arm_prepare:",
    "mrs x9, DAIF", "and x9, x9, #0x3c0", "cmp x9, #0x3c0", "b.ne refused",
    "mrs x9, SPSel", "cbz x9, refused", "mrs x9, SCTLR_EL1", "mov x10, #0x1005",
    "and x9, x9, x10", "cmp x9, x10", "b.ne refused", "mrs x9, ID_AA64MMFR0_EL1",
    "ubfx x10, x9, #28, #4", "cbnz x10, refused", "and x9, x9, #15", "cmp x9, #2",
    "b.ne refused", "adr x9, vectors", "msr VBAR_EL1, x9", "isb", "mov x0, #1", "ret",
    "refused:", "mov x0, #0", "ret",
    ".globl arm_install", "arm_install:", "mrs x9, SCTLR_EL1", "bic x10, x9, #1",
    "dsb sy", "msr SCTLR_EL1, x10", "isb", "tlbi vmalle1", "dsb sy", "isb",
    "msr TTBR0_EL1, x0", "msr TTBR1_EL1, xzr", "mov x10, #0x3518",
    "movk x10, #0xb598, lsl #16", "movk x10, #2, lsl #32", "msr TCR_EL1, x10",
    "mov x10, #0xff00", "msr MAIR_EL1, x10", "isb", "orr x9, x9, #0x80000",
    "msr SCTLR_EL1, x9", "isb", "mov x9, sp", "msr SP_EL0, x9",
    "mov sp, x1", "msr SPSel, #0", "isb", "ret",
    ".globl arm_probe", "arm_probe:", "mov x0, #0", "svc #0x93", "resumed:", "ret",
    ".balign 2048", "vectors:", "b sync", ".rept 15", ".balign 128", "b fatal",
    ".endr", ".balign 128", "fatal:", "wfe", "b fatal", "sync:",
    f"stp x9, x10, [sp, #-{TRAP_BYTES}]!", "mrs x9, ESR_EL1", "mrs x10, ELR_EL1",
    "stp x9, x10, [sp, #16]", "mov x10, #0x93", "movk x10, #0x5600, lsl #16",
    "cmp x9, x10", "b.ne fatal", "mrs x10, ELR_EL1", "adr x9, resumed",
    "cmp x10, x9", "b.ne fatal", "mrs x9, SPSR_EL1", "and x9, x9, #0x3ff",
    "cmp x9, #0x3c4", "b.ne fatal", f"ldp x9, x10, [sp], #{TRAP_BYTES}",
    "mov x0, #0x93", "eret", ".globl arm_order", "arm_order:", "dsb sy", "ret",
    ".globl arm_switch", "arm_switch:", "dsb sy", "msr TTBR0_EL1, x0", "isb",
    "tlbi vmalle1", "dsb sy", "isb", "ret",
    ".globl arm_access", "arm_access:", "mrs x9, TTBR0_EL1",
    "at s1e1r, x0", "isb", "mrs x10, PAR_EL1", "at s1e1w, x0", "isb", "mrs x11, PAR_EL1",
    "at s1e0r, x0", "isb", "mrs x12, PAR_EL1", "at s1e0w, x0", "isb", "mrs x13, PAR_EL1",
    "b sampled", "sampled:", "stp x10, x11, [x1]", "stp x12, x13, [x1, #16]", "mov x0, x9", "ret",
    ".globl arm_difference", "arm_difference:", "cmp x2, #48", "b.hi bad_prefix", "ldr x9, [x0]",
    "ldp x3, x4, [x9]", "ldp x5, x6, [x9, #16]", "ldp x7, x8, [x9, #32]",
    "mov x10, x2", "mov x11, #0",
    "check_byte:", "ldrb w12, [x9, x10]", "eor x12, x12, x1", "orr x11, x11, x12",
    "add x10, x10, #1", "cmp x10, #4096", "b.lo check_byte", "mov x0, x11", "ret",
    "bad_prefix:", "mov x0, #1", "ret",
]


def check_stub(asm):
    # Keep directives in the comparison. An extra .word could encode an
    # instruction just as easily as a new line of symbolic assembly.
    if asm.stem == "takeover":
        expected = [".text", ".globl enter", "enter:", "msr DAIFSet, #15",
                    "mov sp, x2", "bl kernel_entry", "1:", "wfe", "b 1b"]
    elif asm.stem == "protect":
        expected = PROTECT
    elif asm.stem == "efi":
        expected = [".text"]
        for name, offset in SERVICES.items():
            expected.extend([".globl " + name, name + ":"])
            base = "x0"
            if name not in ("firmware_read", "firmware_blt"):
                base = "x16"
                table = "runtime_services" if name == "firmware_variable" else "boot_services"
                expected.extend([f"adrp x16, {table}", f"ldr x16, [x16, :lo12:{table}]"])
            expected.extend([f"ldr x16, [{base}, #{offset}]", "br x16"])
    else:
        raise ValueError(f"Unknown Arm stub {asm}")
    if [s.strip() for s in asm.read_text().splitlines() if s.strip()] != expected:
        raise ValueError(f"Unverified Arm stub {asm}")


def early_calls(ir, graph):
    # An indirect call or cycle can disappear during optimization. Inspect
    # the original calls too, including assembly that bypasses Clang's
    # frame accounting. Allow only the checked instructions in cpu.h.
    for line in ir.splitlines():
        if entry := re.match(r"define .*?@(\w+)\(", line):
            current = graph.setdefault(entry[1], set())
        if line.startswith("module asm") or re.search(r"\b(callbr|indirectbr|invoke)\s", line):
            raise ValueError(f"Unchecked Arm transfer: {line}")
        if not re.search(r"\bcall\s", line):
            continue
        if re.search(r'call (void asm sideeffect "wfe", "~\{memory\}"|'
                     r'i64 asm sideeffect "(mov \$0, sp|mrs \$0, CurrentEL)", "=r")\(\)', line):
            continue
        # A stage-one translation probe uses one register input/output,
        # synchronizes PAR_EL1 and never touches the stack or transfers control.
        if re.search(r'call i64 asm sideeffect "at s1e(?:[12][rw]|0r), \$1\\0Aisb\\0Amrs \$0, par_el1", '
                     r'"=r,r,~\{memory\}"\(i64 %\w+\)', line):
            continue
        # A symbol in a quoted assembly string is never a direct call.
        target = re.search(r'\bcall [^(@"%]*@([\w.]+)\(', line)
        if not target:
            raise ValueError(f"Unresolved Arm call: {line}")
        if not target[1].startswith("llvm."):
            current.add(target[1])


def compiled_calls(code):
    # Clang can introduce helper calls even for intrinsic operations.
    # Read every BL in the actual assembler input. Only intra-function
    # branches to compiler-local labels may bypass the call graph.
    graph = {}
    current = None
    for line in code.splitlines():
        if entry := re.match(r"^(\w+):\s+// @\1$", line):
            current = graph[entry[1]] = set()
        instruction = line.partition("//")[0].strip()
        if instruction.endswith(":"):
            continue
        if call := re.fullmatch(r"bl\s+(\w+)", instruction):
            if current is None:
                raise ValueError(f"Arm call outside a function: {line}")
            current.add(call[1])
        elif re.match(r"(?:b(?:\.\w+)?|[ct]bn?z)\s", instruction):
            if not re.search(r"\s\.LBB\d+_\d+$", instruction):
                raise ValueError(f"Unexpected Arm tail transfer: {line}")
        elif instruction != "ret" and re.match(r"(?:bl|br(?!k)|ret|eret)", instruction):
            raise ValueError(f"Unresolved Arm transfer: {line}")
    return graph


def bounds(graph, frames):
    # BL stores the return address in X30. Callees run one at a time,
    # while the caller's frame stays live throughout the deepest call.
    sizes = {}
    # A firmware dispatch is a known boundary only on the loader stack.
    # Follow every path, including shorter paths omitted from the report.
    firmware = {name: name for name in SERVICES}
    pending = set(graph)
    while pending:
        ready = {name for name in pending if graph[name] <= sizes.keys()}
        if not ready:
            raise ValueError(f"Cycle or unresolved Arm call: {[(n, graph[n]-sizes.keys()) for n in pending]}")
        for name in ready:
            for target in graph[name]:
                if target in firmware:
                    firmware[name] = firmware[target]
            count, path = max((sizes[target] for target in graph[name]), default=(0, ""))
            sizes[name] = frames[name] + count, name + (" -> " + path if path else "")
        pending -= ready
    if "enter" in firmware:
        raise ValueError(f"Native Arm stack reaches {firmware['enter']} after firmware exit")
    return sizes


def arm_objects(port, work, sources, flags):
    compiler = port.cpu.compiler()
    objects = []
    graph = {name: set() for name in SERVICES}
    graph.update({name: set() for name in LEAVES})
    graph["enter"] = {"kernel_entry"}
    early = {name: targets.copy() for name, targets in graph.items()}
    frames = dict.fromkeys(graph, 0)
    stubs = set()
    for source in sources:
        obj = work / (source.stem + ".obj")
        if obj in objects or source.suffix not in (".S", ".c"):
            raise ValueError(f"Unexpected or duplicate Arm source {source}")
        asm = obj.with_suffix(".s")
        if source.suffix == ".S":
            subprocess.run(compiler + port.assembly_flags(source) + ["-E", "-P", ROOT / source, "-o", asm], check=True)
            check_stub(asm)
            stubs.add(asm.stem)
        else:
            # Disable IR optimization passes while keeping the same
            # preprocessor choices (notably __OPTIMIZE__) as the .s pass.
            cmd = compiler + flags + ["-Os"]
            compile_c = cmd + checked_flags(source, port.cpu.arch, cmd) + ["-S", ROOT / source]
            ir = subprocess.check_output(compile_c + ["-Xclang", "-disable-llvm-passes",
                                                      "-emit-llvm", "-o", "-"], text=True)
            early_calls(ir, early)
            subprocess.run(compile_c + ["-fstack-usage", "-o", asm], check=True)
            compiled = compiled_calls(asm.read_text())
            graph.update(compiled)
            # A data-only object such as the font has no stack frames.
            report = asm.with_suffix(".su")
            rows = report.read_text().splitlines() if compiled or report.exists() else ()
            for line in rows:
                location, size, kind = line.split("\t")
                name = location.split(":")[-1]
                if kind != "static" or name in frames:
                    raise ValueError(f"Unverified Arm frame {line}")
                frames[name] = int(size)
        subprocess.run(compiler + ["-c", asm, "-o", obj], check=True)
        check_object(source, port.cpu, obj)
        objects.append(obj)
    if stubs != {"efi", "takeover", "protect"}:
        raise ValueError("Missing Arm stubs")
    if graph.keys() != frames.keys():
        raise ValueError(f"Arm frame mismatch: {graph.keys() ^ frames.keys()}")
    bounds(early, dict.fromkeys(early, 0))
    # Enter switches SP before making its first call. Charge that call
    # and all its descendants to the new stack alone.
    if "enter" not in graph.get("efi_main", set()):
        raise ValueError("Missing Arm stack switch in efi_main")
    graph["efi_main"].remove("enter")
    sizes = bounds(graph, frames)
    for entry, budget in (("efi_main", 4096), ("enter", port.cpu.stack)):
        count, path = sizes[entry]
        print(f"{count:5d} / {budget:5d} bytes  {path}")
        if count > budget:
            raise ValueError(f"Stack budget exceeded for {entry}")
    if TRAP_BYTES > 4096:
        raise ValueError("Arm exception stack exceeded")
    print(f"{TRAP_BYTES:5d} /  4096 bytes  SP_EL1 synchronous exception (separate)")
    return objects
