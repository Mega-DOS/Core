"""hal/tools/x86_stack.py  |  Bound the x64 boot and interrupt stacks.

Check the exact preprocessed stubs, Clang call graph and frame reports
before accepting an image. See ../../docs/tools/build.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

import re

# Maximum extra bytes on entry, exclusive of the caller's return address.
# enter switches stacks before using any slots. Hardware pushes up to six
# qwords after aligning the stack. Exception entries use independent ISTs.
# Include the outgoing firmware return slot. Firmware's internal frames
# are outside the loader budget.
SERVICES = {
    "firmware_locate": (3, "184(%rax)"), "firmware_read": (5, "24(%rcx)"),
    "firmware_blt": (10, "16(%rcx)"), "firmware_protocol": (3, "152(%rax)"),
    "firmware_locate_protocol": (3, "320(%rax)"), "firmware_variable": (5, "72(%rax)"),
    "firmware_map": (5, "56(%rax)"), "firmware_exit": (2, "232(%rax)"),
}
VOLATILE = "rax rcx rdx rsi rdi r8 r9 r10 r11".split()


def firmware_frame(count):
    # At least four home slots and enough stack arguments, rounded
    # up to 8 mod 16 so the next CALL starts on a 16-byte boundary.
    return 16 * (max(count, 4) // 2) + 8


ASM = {
    **{name: (firmware_frame(count) + 8, set()) for name, (count, _) in SERVICES.items()},
    "efi_entry": (184, {"efi_main"}), "user_enter": (48, set()), "raw_enter": (0, set()),
    "enter": (0, set()), "kernel_start": (0, {"kernel_entry"}),
    "load_descriptors": (16, set()), "irq_entry": (len(VOLATILE) * 8, {"console_interrupt"}),
    # A fatal tagged trap arrives on its own aligned IST with seven
    # words (five hardware, error and vector). Rounding consumes eight.
    "fault_entry": (8, {"stop"}), "spurious_entry": (0, set()),
}

IRQ_HARDWARE = 15 + 5 * 8  # alignment, SS, RSP, RFLAGS, CS, RIP
TICK_SAVE = 8  # check_switch verifies the single RAX push


def check_switch(path, stack, *, kernel_stack=None):
    """Check the two straight-line stack changes separately from CALL stubs."""
    # One active caller saves 6 nonvolatiles. A user trap uses the kernel
    # stack for 5 hardware words + 2 tags + 15 registers (176 bytes). The
    # stale kernel tick stays on the interrupted kernel stack: 5 hardware
    # words, saved RAX, and up to 15 bytes of alignment slack (63 bytes).
    code = instructions(path.read_text())
    saved = "rbx rbp r12 r13 r14 r15".split()
    user = "rax rbx rcx rdx rbp rsi rdi r8 r9 r10 r11 r12 r13 r14 r15".split()
    traps = []
    for vector in (0, 1, 3, 4, 5, 6, 7, 10, 11, 12, 13, 14, 16, 17, 19):
        traps.extend([f".globl trap{vector}", f"trap{vector}:"])
        if vector not in (10, 11, 12, 13, 14, 17):
            traps.append("pushq $0")
        traps.extend([f"pushq ${vector}", "jmp .Lcapture"])
    expected = [
        ".bss", ".p2align 3", "parked:", ".quad 0", ".text", ".globl user_enter", "user_enter:", *("push %" + r for r in saved),
        "mov %rsp, parked(%rip)",
        *(f"movw user_cpu+{176+2*i}(%rip), %{s}" for i, s in enumerate(("ds", "es", "fs", "gs"))),
        "lea user_cpu(%rip), %rsp",
        *("pop %" + r for r in user), "add $16, %rsp", "iretq",
        *traps, ".globl timer_entry", "timer_entry:", "testb $3, 8(%rsp)", "jnz .Luser_tick",
        "push %rax", "mov apic_eoi(%rip), %rax", "movl $0, (%rax)", "pop %rax",
        "iretq", ".Luser_tick:", "pushq $0", "pushq $80", "jmp .Lcapture",
        ".globl stream_entry", "stream_entry:", "pushq $0", "pushq $129", "jmp .Lcapture",
        ".globl exit_entry", "exit_entry:", "pushq $0", "pushq $128",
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


def instructions(source):
    return [item.strip() for line in source.splitlines()
            for item in line.partition("//")[0].split(";") if item.strip()]


def check_takeover(source):
    clear = "eax ebx ecx edx ebp r8d r9d r10d r11d r12d r13d r14d r15d".split()
    if instructions(source) != [".text", ".globl enter", "enter:", "cli", "cld", "mov %rdx, %rsp",
                                *(f"xor %{r}, %{r}" for r in clear), "jmp kernel_start"]:
        raise ValueError("Unexpected x64 stack entry")


def check_handoff(source):
    if instructions(source) != [".text", ".globl raw_enter", "raw_enter:",
                                "cli", "cld", "mov %rsi, %rsp", "jmp *%rdi"]:
        raise ValueError("Unexpected raw handoff")


def check_start(source, name, target):
    exit_call = ["int $0x80"] if name == "start" else []
    if instructions(source) != [".text", ".globl " + name, name + ":", "call " + target, *exit_call, "ud2"]:
        raise ValueError(f"Unexpected {name} entry")


def check_interrupts(source):
    expected = [
        ".text", ".globl load_descriptors", "load_descriptors:", "lgdt (%rdi)", "pushq $8",
        "lea .Lreload(%rip), %rax", "push %rax", "lretq", ".Lreload:", "mov $16, %eax",
        "mov %ax, %ss", "mov %ax, %ds", "mov %ax, %es", "mov $24, %eax", "ltr %ax",
        "lidt (%rsi)", "ret", ".globl fault_entry", "fault_entry:", "cld", "and $-16, %rsp",
        "lea .Lfault(%rip), %rdi", "call stop", "ud2", ".Lfault:", '.asciz "processor exception"',
        ".globl irq_entry", "irq_entry:", *("push %" + r for r in VOLATILE),
        "cld", "call console_interrupt", *("pop %" + r for r in reversed(VOLATILE)),
        "iretq", ".globl spurious_entry", "spurious_entry:", "iretq",
    ]
    if instructions(source) != expected:
        raise ValueError("Unexpected interrupt entry or register save")


def check_firmware(source):
    expected = [
        ".text", ".globl efi_entry", "efi_entry:", "push %rdi", "push %rsi", "sub $168, %rsp",
        *(f"movaps %xmm{i+6}, {16*i}(%rsp)" for i in range(10)),
        "mov %rcx, %rdi", "mov %rdx, %rsi", "cld", "call efi_main",
        *(f"movaps {16*i}(%rsp), %xmm{i+6}" for i in range(10)),
        "add $168, %rsp", "pop %rsi", "pop %rdi", "ret",
    ]
    for name, (count, operand) in SERVICES.items():
        frame = firmware_frame(count)
        expected.extend([".globl " + name, name + ":", f"sub ${frame}, %rsp"])
        for i in range(4, count):
            if i >= 6:
                expected.append(f"mov {frame + 8*(i-5)}(%rsp), %rax")
            register = ("r8", "r9")[i-4] if i < 6 else "rax"
            expected.append(f"mov %{register}, {8*i}(%rsp)")
        expected.extend(["mov %rcx, %r9", "mov %rdx, %r8", "mov %rsi, %rdx", "mov %rdi, %rcx"])
        if "(%rax)" in operand:
            table = "runtime_services" if name == "firmware_variable" else "boot_services"
            expected.append(f"mov {table}(%rip), %rax")
        expected.extend(["call *" + operand, f"add ${frame}, %rsp", "ret"])
    if instructions(source) != expected:
        raise ValueError("Unexpected UEFI adapter or stack adjustment")


def check_assembly(sources, stack):
    """Only these exact preprocessed stubs may supply manual frame data."""
    seen = set()
    for path in sources:
        source = path.read_text()
        if path.stem == "efi":
            check_firmware(source)
            seen.update({"efi_entry", *SERVICES})
        elif path.stem == "takeover":
            check_takeover(source)
            seen.add("enter")
        elif path.stem == "kernel_start":
            check_start(source, "kernel_start", "kernel_entry")
            seen.add("kernel_start")
        elif path.stem == "handoff":
            check_handoff(source)
            seen.add("raw_enter")
        elif path.stem == "switch":
            check_switch(path, stack)
            seen.add("user_enter")
        elif path.stem == "entry":
            check_interrupts(source)
            seen.update({"load_descriptors", "fault_entry", "irq_entry", "spurious_entry"})
        else:
            raise ValueError(f"Unaccounted assembly in {path}")
    if seen != ASM.keys():
        raise ValueError(f"Assembly contract changed: {seen ^ ASM.keys()}")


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
    # enter consumes only the loader CALL slot. Its JMP begins a fresh
    # kernel root. The incoming EFI home area and return slot cost 40.
    if "enter" not in final["efi_main"]:
        raise ValueError("Missing native loader transfer")
    sizes = bounds(final, frames)
    irq = IRQ_HARDWARE + max(sizes["irq_entry"][0], sizes["spurious_entry"][0], TICK_SAVE)
    for entry, extra, budget in (("efi_entry", 40, 4096), ("kernel_start", irq, stack),
                                 ("raw_handoff", 8, stack), ("irq_entry", IRQ_HARDWARE, stack),
                                 ("fault_entry", 7 * 8, stack)):
        check_budget(sizes, entry, extra, budget)
