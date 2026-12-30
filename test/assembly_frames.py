"""test/assembly_frames.py | Check fixed AMD64 frames emitted by the trial compilers.

See docs/test/layout.md, docs/test/link-object.md and docs/test/toolchain.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

import re


def check_operands(op, args, size):
    """Reject stack register writes and check both ends of each direct slot."""
    operands = re.sub(rb"\s+", b"", args).split(b",")
    for i, operand in enumerate(operands):
        if not re.search(rb"%(?:[re][bs]p|[bs]pl)", operand):
            continue
        # Both compilers can read the frame pointer to take a local address.
        # Only a memory slot may be written, never RSP, RBP or their aliases.
        if op == b"movq" and i == 0 and len(operands) == 2 and operand in (b"%rbp", b"%rsp"):
            continue
        slot = re.fullmatch(rb"([+-]?\d+)?\(%(rsp|rbp)\)", operand)
        width = {b"movq": 8, b"movl": 4, b"movb": 1, b"movzbq": 1}.get(op)
        if not slot or not width:
            raise ValueError(f"Unsupported frame access {op!r} {operand!r}")
        # RSP is the low address. RBP points just beyond the slots, at the
        # saved frame pointer. No red zone is available below RSP.
        start = int(slot[1] or 0) + (size if slot[2] == b"rbp" else 0)
        if start < 0 or start + width > size:
            raise ValueError(f"Slot beyond {size}-byte frame: {op!r} {operand!r}")


def check_frames(assembly, graph, labels=()):
    """Validate both compilers' fixed-frame dialect in callee-first order."""
    lines = [line.partition(b"#")[0].strip() for line in assembly.split(b"\n")]
    exports = [line.split() for line in lines if line.startswith(b".globl")]
    if exports != [[b".globl", b"program_main"]]:
        raise ValueError("Only program_main may be exported")
    for label in labels:
        if lines.count(label) != 1:
            raise ValueError(f"Missing or duplicate object {label!r}")

    # CC interleaves data directives with code, even between two functions.
    bodies = {}
    for line in lines:
        if not line:
            continue
        if line.endswith(b":") and line[:-1] in graph:
            name = line[:-1]
            if name in bodies:
                raise ValueError(f"Duplicate function {name!r}")
            bodies[name] = []
        elif line.startswith(b".") or line.endswith(b":"):
            if bodies and bodies[name] and bodies[name][-1] == b"leave":
                raise ValueError(f"Interrupted frame teardown in {name!r}")
            continue
        elif bodies:
            bodies[name].append(line)
        else:
            raise ValueError(f"Instruction before first function: {line!r}")
    if list(bodies) != list(graph):
        raise ValueError("Missing or reordered functions")

    peaks = {}
    for name, body in bodies.items():
        frame = re.fullmatch(rb"subq \$(\d+), %rsp", body[2]) if len(body) >= 5 else None
        if (body[:2] != [b"pushq %rbp", b"movq %rsp, %rbp"] or not frame or int(frame[1]) % 16):
            raise ValueError(f"Unexpected frame for {name!r}")
        size = int(frame[1])
        calls = []
        previous = body[2]
        for line in body[3:]:
            if (previous == b"leave") != (line in (b"ret", b"retq")):
                raise ValueError(f"Incomplete frame teardown for {name!r}")
            previous = line
            instruction = re.fullmatch(rb"([a-z]+)\s*(.*)", line)
            if not instruction:
                raise ValueError(f"Unexpected instruction {line!r}")
            op, args = instruction.groups()
            if op.startswith((b"push", b"pop")):
                raise ValueError(f"Variable stack in {name!r}")
            elif op in (b"call", b"callq"):
                calls.append(args)
            elif b"%" in args:
                check_operands(op, args, size)
        if previous not in (b"ret", b"retq"):
            raise ValueError(f"Missing return for {name!r}")
        if sorted(calls) != sorted(graph[name]):
            raise ValueError(f"Unexpected calls from {name!r}: {calls!r}")
        # CALL saves the return address and PUSH saves RBP, eight bytes each.
        peaks[name] = 16 + size + max((peaks[target] for target in calls), default=0)
    if peaks[b"program_main"] > 16384:
        raise ValueError("Extract exceeds LD's default stack")
    return peaks[b"program_main"]
