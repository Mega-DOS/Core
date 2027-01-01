"""test/virt/entry.py | Follow one ArmVirt boot across firmware exit.

The disposable disk carries the linked Stage 0 PE at its preferred base.
Decode the actual call sites before filtering TCG. See docs/tools/qemu.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from hashlib import sha256
import json
import re
from struct import unpack_from
import time

from tools.build.ports import CPUS, check_efi


def entry_points(image, protected=False):
    """Map the firmware and native PCs in this particular linked image."""
    check_efi(image, CPUS["aarch64"], "Arm boot trace")
    pe, = unpack_from("<I", image, 60)
    opt = pe + 24
    base, = unpack_from("<Q", image, opt + 24)
    entry, = unpack_from("<I", image, opt + 16)
    points = dict(efi=base + entry)
    table = opt + unpack_from("<H", image, pe + 20)[0]
    count, = unpack_from("<H", image, pe + 6)
    for sh in range(table, table + count * 40, 40):
        size, rva, raw, offset = unpack_from("<IIII", image, sh + 8)
        flags, = unpack_from("<I", image, sh + 36)
        if (rva <= entry and entry + 4 <= rva + min(size, raw)
                and flags & 0xa0000000 == 0x20000000 and offset + raw <= len(image)):
            code = image[offset:offset + min(size, raw)]
            break
    else:
        raise ValueError("Missing initialized Arm entry section")

    def call(at):
        # BL sign-extends imm26 and scales it by four from this PC.
        op, = unpack_from("<I", code, at)
        if op >> 26 == 0b100101:
            return at + 4 * ((op & 0x1ffffff) - (op & 0x2000000))

    # The service shim in hal/firmware/uefi/aarch64/efi.S ends with
    # LDR X16,[X16,#232] and BR X16. Its first two instructions locate
    # the service table. Firmware therefore returns to the loader's BL + 4.
    service = bytes.fromhex("107640f9 00021fd6")
    if code.count(service) == 1:
        shim = code.index(service) - 8
        calls = [i for i in range(0, len(code) - 3, 4) if call(i) == shim]
        if len(calls) == 1 and shim >= 0 and calls[0] + 8 <= len(code):
            points["exit_return"] = base + rva + calls[0] + 4

    # hal/cpu/aarch64/takeover.S masks interrupts, moves X2 into SP,
    # then calls kernel_entry. Never guess a missing PC from another build.
    switch = bytes.fromhex("df4f03d5 5f000091")
    at = code.find(switch)
    if code.count(switch) == 1 and at % 4 == 0 and at + 12 <= len(code):
        target = call(at + 8)
        if target is not None and 0 <= target <= len(code) - 4:
            points.update(enter=base + rva + at, native=base + rva + target)
    # The full good boot must additionally enter the probe, take the
    # current-EL SP0 vector and execute the SVC continuation after ERET.
    probe = bytes.fromhex("000080d2 611200d4 c0035fd6")
    if protected and code.count(probe) == 1 and code.index(probe) % 4 == 0:
        pc = base + rva + code.index(probe)
        points.update(probe=pc, vector=(pc + 12 + 2047) & -2048, resumed=pc + 8)
    if protected:
        # Observe all four AT results before the first STP. Also follow
        # the byte loop to its exit, before MOV replaces the slot pointer.
        for name, pattern in (
                ("access", "0d7438d5 01000014 2a2c00a9 2c3401a9"),
                ("compared", "5f0540f1 63ffff54 e0030baa c0035fd6")):
            signature = bytes.fromhex(pattern)
            if code.count(signature) == 1 and code.index(signature) % 4 == 0:
                points[name] = base + rva + code.index(signature) + 8
    return points


STAGES = ("disk-loading", "disk-starting", "efi-entry", "firmware-exit", "switch-entry", "native-el1")
PROTECTED = ("probe-el1t", "vector-el1h", "returned-el1t")
WINDOW = (("access", "frame-before"), ("access", "frame-open"),
          ("compared", "frame-dirty"), ("compared", "frame-preserved"),
          ("compared", "frame-cleared"), ("access", "frame-closed"))


def program_stages():
    # The same two checked PCs recur. Preserve the full order so an
    # earlier attempt or a missing probe cannot complete a later one.
    for view, comparisons in (("fill", ("clear", "preserved", "rollback-zero")),
                              ("rollback", ()), ("retry", ("retry-zero",)),
                              ("sealed", ("contents",)), ("scrub", ("final-zero",)),
                              ("release", ())):
        for probe in ("window", "descriptors", "table", "code", "record", "guard", "stack"):
            yield "access", f"{view}-{probe}"
        for comparison in comparisons:
            for part in ("code", "record", "stack"):
                yield "compared", f"{comparison}-{part}"


WINDOW += tuple(program_stages())
DISK = re.compile(rb'BdsDxe: (loading|starting) (Boot[0-9A-F]{4}) "UEFI QEMU NVMe Ctrl MD0001 1" '
                  rb'from PciRoot\(0x0\)/Pci\(0x1,0x0\)/NVMe\(0x1,00-00-00-00-00-00-00-00\)\r\n')
REGISTERS = [b"PC", *(f"X{i:02}".encode() for i in range(31)), b"SP"]


def frames(trace):
    # End the frame at its own PSTATE newline. Waiting for the following
    # PC header would lose the last complete frame on a partial write.
    start = 0
    for match in re.finditer(rb"^PSTATE=[^\n]*\n", trace, re.M):
        yield trace[start:match.end()]
        start = match.end()
    if start < len(trace):
        yield trace[start:]


def stages(serial, trace, points):
    """Keep the confirmed prefix, even when the last frame is truncated."""
    seen, errors = [], []
    problem = None
    disk = DISK.findall(serial)
    if disk and disk[0][0] == b"loading":
        seen.append("disk-loading")
        if len(disk) >= 2 and disk[1] == (b"starting", disk[0][1]):
            seen.append("disk-starting")
    if len(disk) != len(seen):
        problem = "Unexpected firmware disk selection"

    # The traces are separate streams. A complete CPU frame can confirm
    # entry even when the UART lost a line. Keep the gap in missing[].
    expected = "efi"
    required = STAGES
    if "probe" in points:
        required += PROTECTED + tuple(name for _, name in WINDOW)
    step = 0
    previous = None
    repeated = []
    for block in frames(trace):
        # As on Q35, TCG can dump the same CPU state twice. Only a
        # byte-identical adjacent snapshot of a confirmed step counts once.
        if block == previous:
            repeated.append(seen[-1])
            continue
        words = block.split()
        if (len(words) != len(REGISTERS) + 3 or not block.endswith(b"\n")
                or not re.fullmatch(rb"PSTATE=(?:[a-f0-9]{8}){1,2}", words[-3])
                or not re.fullmatch(rb"[N-][Z-][C-][V-]", words[-2])
                or any(not re.fullmatch(key + rb"=[a-f0-9]{16}", word)
                       for key, word in zip(REGISTERS, words))):
            problem = "Incomplete or malformed CPU frame"
            break
        frame = {key: int(word.split(b"=")[1], 16) for key, word in zip(REGISTERS, words)}
        if frame[b"PC"] != points.get(expected):
            problem = "Unexpected CPU trace order"
            break
        sp0 = expected in ("probe", "resumed", "access", "compared")
        state = int(words[-3].split(b"=")[1], 16)
        if words[-1] != (b"EL1t" if sp0 else b"EL1h") or state & 15 != (4 if sp0 else 5):
            problem = "Expected EL1t CPU state" if sp0 else "Expected EL1h CPU state"
            break
        if (sp0 or expected == "vector") and state & 0x3c0 != 0x3c0:
            problem = "Unmasked exception at protected checkpoint"
            break
        if expected == "efi":
            seen.append("efi-entry")
            expected = "exit_return"
        elif expected == "exit_return":
            # X0 reports the actual result. EFI_INVALID_PARAMETER can
            # lead to a new map and a retry, at most three calls in all.
            if frame[b"X00"]:
                previous = None  # Count every failed call against the retry limit.
                errors.append(hex(frame[b"X00"]))
                if frame[b"X00"] != 0x8000000000000002 or len(errors) >= 3:
                    problem = "ExitBootServices returned an error"
                    break
                continue
            seen.append("firmware-exit")
            expected = "enter"
        elif expected == "enter":
            switch = frame
            seen.append("switch-entry")
            expected = "native"
        elif expected == "native":
            # Only the first C frame proves the stack switch completed.
            if (not frame[b"SP"] or frame[b"SP"] % 16 or frame[b"SP"] != switch[b"X02"]
                    or frame[b"SP"] == switch[b"SP"] or frame[b"X30"] != points["enter"] + 12
                    or any(not frame[k] or frame[k] != switch[k] for k in (b"X00", b"X01"))):
                problem = "Unexpected native stack or handoff"
                break
            seen.append("native-el1")
            expected = "probe" if "probe" in points else None
        elif expected == "probe":
            probe = frame
            seen.append("probe-el1t")
            expected = "vector"
        elif expected == "vector":
            if frame[b"SP"] == probe[b"SP"] or frame[b"X00"] or frame[b"X30"] != probe[b"X30"]:
                problem = "Unexpected SVC entry"
                break
            seen.append("vector-el1h")
            expected = "resumed"
        elif expected == "resumed":
            if frame[b"X00"] != 0x93 or any(frame[k] != probe[k] for k in REGISTERS[2:]):
                problem = "Invalid SVC return"
                break
            seen.append("returned-el1t")
            expected = WINDOW[0][0]
        else:
            seen.append(WINDOW[step][1])
            step += 1
            expected = WINDOW[step][0] if step < len(WINDOW) else None
        previous = block
    return dict(last_confirmed=seen[-1] if seen else None, observed=seen,
                missing=[name for name in required if name not in seen],
                exit_errors=errors, repeated_frames=repeated, problem=problem)


class BootTrace:
    """Private evidence for one attempt. Only a checked guest can pass."""

    def __init__(self, folder, points, timeout, snapshot=None, **inputs):
        self.folder = folder
        self.trace = folder / "entry.trace"
        self.progress = folder / "progress.json"
        self.points = points
        self.snapshot = snapshot
        self.record = dict(pcs=points, timeout_seconds=timeout, observed_seconds={}, outcome="pending", **inputs)
        self.serial = self.cpu = b""

    def __enter__(self):
        self.trace.touch(exist_ok=False)
        self.progress.touch(exist_ok=False)
        self.started = time.monotonic()
        self.sample(b"")
        return self

    def options(self):
        filters = ",".join(f"{pc:#x}+1" for pc in self.points.values())
        # Direct block chaining can skip the second and third visits to
        # a probe. Keep the same PC filter, including on the refusal boot.
        logging = "cpu,nochain" if "access" in self.points else "cpu"
        return ["-d", logging, "-dfilter", filters, "-D", str(self.trace)]

    def save(self):
        # A supervisor timeout can kill the observer too. Leave the last
        # complete sample readable while replacing the pending report.
        staged = self.folder / "progress.tmp"
        self.record.update(seconds=round(time.monotonic() - self.started, 6),
                           serial_sha256=sha256(self.serial).hexdigest(), trace_sha256=sha256(self.cpu).hexdigest())
        with staged.open("x") as stream:
            json.dump(self.record, stream, indent=2)
        staged.replace(self.progress)

    def sample(self, serial):
        with self.trace.open("rb") as stream:
            cpu = stream.read(65537)
        if len(cpu) > 65536:
            raise ValueError("Excessive Arm CPU trace")
        if not serial.startswith(self.serial) or not cpu.startswith(self.cpu):
            raise ValueError("Arm evidence changed after observation")
        if self.serial == serial and self.cpu == cpu and "observed" in self.record:
            return
        self.serial, self.cpu = serial, cpu
        # A retry, an error or a repeated frame can change the evidence
        # without advancing the confirmed stage. Persist it before shutdown.
        current = stages(serial, cpu, self.points)
        if all(self.record.get(key) == value for key, value in current.items()):
            return
        self.record.update(current)
        now = round(time.monotonic() - self.started, 6)
        for stage in self.record["observed"]:
            self.record["observed_seconds"].setdefault(stage, now)
        self.save()

    def require_complete(self):
        required = 9 if self.snapshot is not None else 4
        if self.record["problem"] or self.record["missing"] or len(set(self.points.values())) != required:
            raise ValueError(f"Incomplete Arm boot trace: {self.record['problem']}, missing {self.record['missing']}")

    def __exit__(self, kind, error, traceback):
        timed_out = isinstance(error, TimeoutError)
        if timed_out:
            for name, data in (("serial.log", self.serial), ("entry.trace", self.cpu)):
                with (self.folder / ("timeout-" + name)).open("xb") as stream:
                    stream.write(data)
        if error is not None:
            self.record["error"] = str(error)
            self.record["outcome"] = "timeout" if timed_out else "failed"
        self.save()
        print("Arm last confirmed", self.record["last_confirmed"], self.record["outcome"],
              self.record["seconds"], "s", flush=True)
