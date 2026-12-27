"""hal/tools/x86_stack.py  |  Bound the x64 boot and interrupt stacks.

Check the exact preprocessed stubs, Clang call graph and frame reports
before accepting an image. See ../../docs/tools/build.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

import re

# Maximum extra bytes on entry, exclusive of the caller's return address.
# enter switches stacks before using any slots. Hardware pushes up to six
# qwords after aligning the stack. Exception entries use independent ISTs.
ASM = {
    "firmware_locate_protocol": (0, set()), "firmware_blt": (0, set()),
    "firmware_locate": (0, set()), "firmware_read": (0, set()),
    "firmware_exit": (0, set()), "firmware_map": (0, set()),
    "firmware_protocol": (0, set()), "firmware_variable": (0, set()),
    "user_enter": (64, set()), "raw_enter": (0, set()),
    "enter": (32, {"kernel_entry"}), "load_descriptors": (16, set()),
    "irq_entry": (7 * 8 + 32, {"console_interrupt"}),
    "fault_entry": (15 + 32, {"stop"}), "spurious_entry": (0, set()),
}


IRQ_HARDWARE = 15 + 5 * 8  # alignment, SS, RSP, RFLAGS, CS, RIP
TICK_SAVE = 8  # check_switch verifies the single RAX push


def check_switch(path, stack, *, kernel_stack=None):
    """Check the two straight-line stack changes separately from CALL stubs."""
    # One active caller saves 8 nonvolatiles. A user trap uses the kernel
    # stack for 5 hardware words + 2 tags + 15 registers (176 bytes). The
    # stale kernel tick stays on the interrupted kernel stack: 5 hardware
    # words, saved RAX, and up to 15 bytes of alignment slack (63 bytes).
    lines = [s.partition("//")[0].strip() for s in path.read_text().splitlines()]
    code = [s for s in lines if s and (not s.startswith(".") or s.endswith(":"))]
    saved = "rbx rbp rsi rdi r12 r13 r14 r15".split()
    user = "rax rbx rcx rdx rbp rsi rdi r8 r9 r10 r11 r12 r13 r14 r15".split()
    traps = []
    for vector in (0, 1, 3, 4, 5, 6, 7, 10, 11, 12, 13, 14, 16, 17, 19):
        traps.append(f"trap{vector}:")
        if vector not in (10, 11, 12, 13, 14, 17):
            traps.append("pushq $0")
        traps.extend([f"pushq ${vector}", "jmp .Lcapture"])
    expected = [
        "parked:", "user_enter:", *("push %" + r for r in saved),
        "mov %rsp, parked(%rip)",
        *(f"movw user_cpu+{176+2*i}(%rip), %{s}" for i, s in enumerate(("ds", "es", "fs", "gs"))),
        "lea user_cpu(%rip), %rsp",
        *("pop %" + r for r in user), "add $16, %rsp", "iretq",
        *traps, "timer_entry:", "testb $3, 8(%rsp)", "jnz .Luser_tick",
        "push %rax", "mov apic_eoi(%rip), %rax", "movl $0, (%rax)", "pop %rax",
        "iretq", ".Luser_tick:", "pushq $0", "pushq $80", "jmp .Lcapture",
        "stream_entry:", "pushq $0", "pushq $129", "jmp .Lcapture",
        "exit_entry:", "pushq $0", "pushq $128",
        ".Lcapture:", "testb $3, 24(%rsp)", "jz fault_entry",
        *("push %" + r for r in reversed(user)), "cld", "mov %rsp, %rsi",
        "lea user_cpu(%rip), %rdi", "mov $22, %ecx", "rep movsq",
        *(f"movw %{s}, {2*i}(%rdi)" for i, s in enumerate(("ds", "es", "fs", "gs"))),
        "xor %eax, %eax", "mov %ax, %fs", "mov %ax, %gs", "mov $16, %eax",
        "mov %ax, %ss", "mov %ax, %ds", "mov %ax, %es", "mov parked(%rip), %rsp",
        *("pop %" + r for r in reversed(saved)), "ret",
    ]
    if kernel_stack is None:
        kernel_stack = stack
    if code != expected or 22 * 8 > stack or IRQ_HARDWARE + TICK_SAVE > kernel_stack:
        raise ValueError("Unchecked ring transition or interrupt stack usage")


def check_takeover(source):
    # The x64 third argument is the fresh stack. The only outgoing call
    # requires four home slots and has no legitimate return path.
    code = [line.partition("//")[0].strip() for line in source.splitlines()]
    if [s for s in code if s] != [".text", ".globl enter", "enter:", "cli", "cld",
                                 "mov %r8, %rsp", "sub $32, %rsp", "call kernel_entry", "ud2"]:
        raise ValueError("Unexpected x64 stack entry")


def check_handoff(source):
    # Exactly one terminal jump after discarding the monitor stack.
    # Include directives so extra machine bytes cannot hide in a .byte.
    lines = (line.partition("//")[0].strip() for line in source.splitlines())
    if [s for s in lines if s] != [".text", ".globl raw_enter", "raw_enter:",
                                   "cli", "cld", "mov %rdx, %rsp", "jmp *%rcx"]:
        raise ValueError("Unexpected raw handoff")


def check_assembly(sources, stack):
    """Only these straight-line x64 stubs may supply manual frame data."""
    seen = {}
    # Each UEFI adapter must preserve the firmware caller's exact stack.
    # No stack instructions, additional calls or alternate table slots.
    adapters = {"firmware_locate": "184(%rax)", "firmware_read": "24(%rcx)",
                "firmware_blt": "16(%rcx)",
                "firmware_protocol": "152(%rax)", "firmware_locate_protocol": "320(%rax)",
                "firmware_variable": "72(%rax)", "firmware_map": "56(%rax)",
                "firmware_exit": "232(%rax)"}
    for path in sources:
        if path.stem == "efi":
            expected = [".text"]
            for name, operand in adapters.items():
                expected.extend([".globl " + name, name + ":"])
                if name not in ("firmware_read", "firmware_blt"):
                    table = "runtime_services" if name == "firmware_variable" else "boot_services"
                    expected.append(f"mov {table}(%rip), %rax")
                expected.append(f"jmp *{operand}")
                seen[name] = ASM[name]
            if [s.strip() for s in path.read_text().splitlines() if s.strip()] != expected:
                raise ValueError("Unexpected UEFI adapter or stack adjustment")
            continue
        if path.stem == "takeover":
            check_takeover(path.read_text())
            seen["enter"] = ASM["enter"]
            continue
        if path.stem == "handoff":
            check_handoff(path.read_text())
            seen["raw_enter"] = ASM["raw_enter"]
            continue
        if path.stem == "switch":
            check_switch(path, stack)
            seen["user_enter"] = ASM["user_enter"]
            continue
        for line in path.read_text().splitlines():
            line = line.partition("//")[0].strip()
            if not line or line.startswith("."):
                continue
            if line.endswith(":"):
                name = line[:-1]
                seen[name] = [0, set()]
                continue
            if line.startswith("push"):
                seen[name][0] += 8
            elif line.startswith("call "):
                seen[name][1].add(line.split()[1])
            elif line.startswith("sub $") and line.endswith(", %rsp"):
                seen[name][0] += int(line.split("$")[1].split(",")[0])
            elif line == "and $-16, %rsp":
                seen[name][0] += 15
            elif (line.startswith(("mov ", "lea ")) and "%rsp" not in line
                  or line.startswith(("pop %", "lgdt ", "lidt ", "ltr "))
                  or line in ("cli", "cld", "ret", "lretq", "iretq", "ud2", "add $32, %rsp")):
                continue
            else:
                raise ValueError(f"Unaccounted assembly in {path}: {line}")
    if {k: tuple(v) for k, v in seen.items()} != ASM:
        raise ValueError(f"Assembly contract changed: {seen}")


def calls(code, ir):
    """Read direct edges before inlining and from the assembler's actual input."""
    edges = {}
    in_text = True
    for line in code.splitlines():
        # Clang annotates both functions and read-only objects with
        # "# @name". Only labels in the code section can start a frame.
        # Keep checking every call and matching against the .su records.
        if not ir and line.strip().startswith((".text", ".data", ".bss", ".section")):
            in_text = line.strip().startswith(".text")
        entry = re.match(r"define .*?@(\w+)\(" if ir else r"^(\w+):\s+#", line)
        if entry and in_text:
            name = entry[1]
            edges[name] = set()
        if ir:
            if not re.search(r"\bcall\b", line) or " asm " in line:
                continue
            target = re.search(r"\bcall [^(@]*@([\w.]+)\(", line)
            if target and target[1].startswith("llvm."):
                continue
        else:
            if re.match(r"\s+j\w+\s+(?!\.L)\S", line):
                raise ValueError(f"Unexpected tail transfer: {line}")
            if not re.match(r"\s+call", line):
                continue
            target = re.match(r"\s+callq?\s+(\w+)\s*(?:#.*)?$", line)
        if not target:
            raise ValueError(f"Unresolved call: {line}")
        edges[name].add(target[1])
    return edges


def bounds(graph, frames):
    # Start at leaves whose callees are all accounted for. A caller keeps
    # its own frame throughout a call, but its sibling calls do not overlap.
    # Each x64 CALL pushes an extra eight-byte return address.
    pending = set(graph)
    done = {}
    while pending:
        ready = {name for name in pending if graph[name] <= done.keys()}
        if not ready:
            raise ValueError(f"Cycle or unresolved call: {[(n, graph[n]-done.keys()) for n in pending]}")
        for name in sorted(ready):
            size, path = max(((8 + done[n][0], " -> " + done[n][1]) for n in graph[name]),
                             default=(0, ""))
            done[name] = size + frames[name], name + path
        pending -= ready
    return done


def check_budget(sizes, entry, extra, budget):
    count, chain = sizes[entry]
    print(f"{count+extra:5d} / {budget:5d} bytes  {chain}")
    if count + extra > budget:
        raise ValueError(f"Stack budget exceeded for {entry}")


def check_kernel_stack(stack, final, frames):
    # The one-way switch starts a new stack. Reserve for one non-nesting IRQ
    # while the kernel waits. IRQs arriving from ring 3 switch stacks.
    # The loader calls enter, but the first stack allocation in enter is
    # already on the kernel stack. Charge it to that separate root.
    final["efi_main"].remove("enter")
    sizes = bounds(final, frames)
    irq = IRQ_HARDWARE + max(sizes["irq_entry"][0], sizes["spurious_entry"][0], TICK_SAVE)
    for entry, extra, budget in (("efi_main", 8, 4096), ("enter", irq, stack),
                                 ("raw_handoff", 8, stack),
                                 ("irq_entry", IRQ_HARDWARE, stack), ("fault_entry", 48, stack)):
        check_budget(sizes, entry, extra, budget)
