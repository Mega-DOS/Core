"""test/host/test_virt.py  |  Check Arm boot evidence without a guest.

Use PL011 transcripts and disposable host files. See ../../docs/tools/README.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
from struct import pack_into
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools.build.ports import CPUS
from tools.build.program import PE_OFFSET, executable
from tools.qemu import virt
from test.virt import suite
from test.virt.checkpoint import SUCCESS, report
from test.virt.entry import BootTrace, entry_points, stages

SUCCESS = b"MD-CORE ARM POST-UEFI OK\r\n"
REFUSAL = b"MD-CORE ARM HANDOFF REFUSED\r\n"
REPORT = (b"UEFI revision 131142 firmware 42\r\n"
          b"Native EL1  stack used 128\r\n"
          b"MD-CORE AArch64 virt-10.0 DT PL011 base 9A00000 bytes 4096\r\n"
          b"Boot NVMe GPT EFI/BOOT/BOOTAA64.EFI\r\n"
          b"RAM base 48000000 pages 32768 conventional 23000 image 8 retained 9760\r\n"
          b"EL1 SVC 93 returned  NVMe stopped  queues held 4F000000 4F001000\r\n"
          b"Boot pages held 6500  candidate 48000000 unmapped  lendable 0\r\n"
          b"EL1 conflict preserved  retry cleared 4096  native 1  remaining 22999\r\n"
          b"EL1 program code 48001000  record 48002000  guard 48003000  stack 48004000\r\n"
          b"Program charged 3  conflict preserved  rollback 3  retry sealed  released 3  owned 0\r\n"
          + SUCCESS)
MACHINE_MAP = ("FlatView #0\r\n"
               ' AS "memory", root: system\r\n'
               ' AS "cpu-memory-0", root: system\r\n'
               " Root memory region: system\r\n"
               "  0000000009a00000-0000000009a00fff (prio 0, i/o): pl011\r\n"
               "  0000000048000000-000000004fffffff (prio 0, ram): mach-virt.ram\r\n")


DISK = (b'Boot0002 "UEFI QEMU NVMe Ctrl MD0001 1" from '
        b'PciRoot(0x0)/Pci(0x1,0x0)/NVMe(0x1,00-00-00-00-00-00-00-00)\r\n')
LOADING = b"\x1b[40mBdsDxe: loading " + DISK
STARTING = LOADING + b"BdsDxe: starting " + DISK
POINTS = dict(efi=0x1000, exit_return=0x1080, enter=0x1100, native=0x1040)


def frame(name, *, x0=0x9000, sp=0x8000, level=1):
    registers = [x0, 64, 0x4000] + [0] * 27 + [0x110c]
    words = [f"PC={POINTS[name]:016x}"] + [f"X{i:02}={value:016x}" for i, value in enumerate(registers)]
    words.append(f"SP={sp:016x}")
    body = "\n".join(" ".join(words[i:i+3]) for i in range(0, len(words), 3))
    return f" {body}\nPSTATE={level*4+1:08x} ---- EL{level}h\n".encode()


EFI = frame("efi")
EXITED = EFI + frame("exit_return", x0=0)
ENTER = EXITED + frame("enter")
NATIVE = ENTER + frame("native", sp=0x4000)
PROTECTED = dict(POINTS, probe=0x1200, vector=0x1800, resumed=0x1208, access=0x2000, compared=0x2100)


def trap(name, x0, sp):
    with patch.dict(POINTS, PROTECTED):
        state = frame(name, x0=x0, sp=sp)
    if name == "vector":
        return state.replace(b"00000005 ----", b"000003c5 ----")
    return state.replace(b"00000005 ---- EL1h", b"000003c4 ---- EL1t")


PROBE = trap("probe", 11, 0x3f80)
VECTOR = trap("vector", 0, 0x9000)
RESUME = trap("resumed", 0x93, 0x3f80)
RETURNED = NATIVE + PROBE + VECTOR + RESUME
WINDOW = (trap("access", 1, 0x3f00), trap("access", 2, 0x3f00),
          trap("compared", 3, 0x3f80), trap("compared", 4, 0x3f80),
          trap("compared", 5, 0x3f80), trap("access", 1, 0x3f00))
# First fill, refuse, scrub, withdraw. Retry through sealing and teardown.
PROGRAM = ("access",) * 7 + ("compared",) * 9 + ("access",) * 7
PROGRAM += (("access",) * 7 + ("compared",) * 3) * 3 + ("access",) * 7
WINDOW += tuple(trap(name, i+10, 0x3f00) for i, name in enumerate(PROGRAM))


class BootEvidence(unittest.TestCase):
    def test_revisited_probes_cannot_skip_the_cpu_dump(self):
        with TemporaryDirectory() as folder:
            options = BootTrace(Path(folder), PROTECTED, 30).options()
            self.assertEqual(options[options.index("-d") + 1], "cpu,nochain")
            self.assertEqual(options[options.index("-dfilter") + 1],
                             ",".join(f"{pc:#x}+1" for pc in PROTECTED.values()))

    def test_clear_requires_one_persistent_charge_and_checked_retry(self):
        self.assertEqual(report(REPORT, mtree=MACHINE_MAP), REPORT)
        for old, new in ((b"preserved", b"ignored"), (b"4096  native", b"4095  native"),
                         (b"native 1", b"native 0"), (b"22999", b"23000"), (b"22999", b"22998"),
                         (b"48001000", b"48000000"), (b"48002000", b"48004000"),
                         (b"48003000", b"48003008"), (b"48004000", b"4F000000"),
                         (b"rollback 3", b"rollback 2"), (b"owned 0", b"owned 1")):
            with self.subTest(new=new), self.assertRaises(ValueError):
                report(REPORT.replace(old, new), mtree=MACHINE_MAP)

    def test_held_queue_can_share_the_guard_address_but_no_backing(self):
        for queue in (b"4F000000", b"4F001000"):
            # The stack guard is an unmapped VA. Only the native table,
            # code, record and stack consume physical frames.
            for page in (b"48000000", b"48001000", b"48002000", b"48004000"):
                with self.subTest(queue=queue, page=page), self.assertRaises(ValueError):
                    report(REPORT.replace(queue, page), mtree=MACHINE_MAP)
            shared = REPORT.replace(queue, b"48003000")
            with self.subTest(queue=queue):
                self.assertEqual(report(shared, mtree=MACHINE_MAP), shared)
        with self.assertRaises(ValueError):
            report(REPORT.replace(b"4F000000 4F001000", b"48003000 48003000"), mtree=MACHINE_MAP)

    def test_vector_requires_its_own_stack_and_checked_return(self):
        good = stages(STARTING, RETURNED + b"".join(WINDOW), PROTECTED)
        self.assertIsNone(good["problem"])
        self.assertFalse(good["missing"])
        self.assertEqual(good["last_confirmed"], "release-stack")
        self.assertLess(len(RETURNED + b"".join(WINDOW)), 65536)
        for i in range(len(WINDOW)):
            partial = stages(STARTING, RETURNED + b"".join(WINDOW[:i] + WINDOW[i+1:]), PROTECTED)
            self.assertTrue(partial["problem"] or partial["missing"])
        for late in (PROBE + RESUME, PROBE + trap("vector", 0, 0x3f80) + RESUME,
                     PROBE + VECTOR + trap("resumed", 0x92, 0x3f80),
                     PROBE + VECTOR + RESUME.replace(b"EL1t", b"EL1h"),
                     PROBE + VECTOR + RESUME.replace(b"03c4", b"0004")):
            with self.subTest(late=late[-50:]):
                self.assertTrue(stages(STARTING, NATIVE + late, PROTECTED)["problem"])

    def image(self):
        # A single synthetic .text containing a service call, the X16
        # dispatcher and the stack stub with a backward BL. Never booted.
        code = bytearray(0x120)
        pack_into("<I", code, 0x7c, 0x94000009)  # BL 0xa0, return to 0x80
        code[0xa0:0xb0] = bytes.fromhex("30000090 100240f9 107640f9 00021fd6")
        code[0x100:0x10c] = bytes.fromhex("df4f03d5 5f000091 ceffff97")  # BL 0x40
        image = bytearray(executable(code))
        pack_into("<H", image, PE_OFFSET + 4, 0xaa64)
        pack_into("<Q", image, PE_OFFSET + 24 + 24, 0)
        pack_into("<H", image, PE_OFFSET + 24 + 68, 10)
        return image

    def test_points_follow_the_linked_image_and_never_guess_a_missing_call(self):
        image = self.image()
        self.assertEqual(entry_points(image), POINTS)
        pack_into("<Q", image, PE_OFFSET + 24 + 24, 0x41000000)
        self.assertEqual(entry_points(image), {k: v + 0x41000000 for k, v in POINTS.items()})
        pack_into("<I", image, 512 + 0x108, 0)
        self.assertNotIn("native", entry_points(image))
        pack_into("<I", image, 512 + 0x7c, 0)
        self.assertNotIn("exit_return", entry_points(image))

    def test_injected_partial_frames_and_missing_serial_never_advance_a_boundary(self):
        for serial, trace, last in (
                (b"", b"", None), (LOADING[:-1], b"", None),
                (LOADING, b"", "disk-loading"), (STARTING, EFI[:-1], "disk-starting"),
                (STARTING, EXITED[:-1], "efi-entry"),
                (STARTING, ENTER[:-1], "firmware-exit"),
                (STARTING, NATIVE[:-1], "switch-entry"),
                (STARTING, NATIVE, "native-el1")):
            with self.subTest(last=last):
                result = stages(serial, trace, POINTS)
                self.assertEqual(result["last_confirmed"], last)
                self.assertFalse(result["exit_errors"])
                with self.assertRaises(ValueError):
                    report(serial, mtree=MACHINE_MAP)

    def test_every_truncated_cpu_prefix_keeps_the_last_complete_frame(self):
        # A short write can leave even the first space of the next
        # " PC=" line. It must not swallow the preceding PSTATE line.
        complete = [len(part) for part in (EFI, EXITED, ENTER, NATIVE)]
        stages_by_count = ("disk-starting", "efi-entry", "firmware-exit", "switch-entry", "native-el1")
        for stop in range(len(NATIVE) + 1):
            result = stages(STARTING, NATIVE[:stop], POINTS)
            count = sum(stop >= end for end in complete)
            self.assertEqual(result["last_confirmed"], stages_by_count[count], stop)
            self.assertEqual(bool(result["missing"]), stop < len(NATIVE), stop)

    def test_incomplete_firmware_pair_cannot_be_filled_in_by_native_output(self):
        missing = stages(LOADING + REPORT, NATIVE, POINTS)
        self.assertEqual(missing["missing"], ["disk-starting"])
        self.assertEqual(missing["last_confirmed"], "native-el1")
        for bad in (STARTING.replace(b"Boot0002", b"Boot0001", 1), STARTING + STARTING):
            self.assertTrue(stages(bad, NATIVE, POINTS)["problem"])

    def test_only_a_successful_exit_can_reach_the_native_stack(self):
        stale = frame("exit_return", x0=0x8000000000000002)
        failed = stages(STARTING, EFI + stale, POINTS)
        self.assertEqual(failed["last_confirmed"], "efi-entry")
        self.assertEqual(failed["exit_errors"], ["0x8000000000000002"])
        retry = stages(STARTING, EFI + stale + NATIVE[len(EFI):], POINTS)
        self.assertFalse(retry["missing"])
        self.assertFalse(retry["problem"])
        for bad in (NATIVE + EFI, NATIVE + NATIVE, EFI + frame("efi", x0=1) + NATIVE[len(EFI):],
                    EFI + stale + ENTER[len(EXITED):], EFI + stale * 3 + NATIVE[len(EFI):],
                    ENTER + frame("native", sp=0x8000), ENTER + frame("native", sp=0x4000, level=2),
                    ENTER + frame("native", sp=0x4000, x0=1), NATIVE[len(EFI):],
                    NATIVE.replace(b"EL1h", b"EL0t"), NATIVE + b" PC=0000"):
            with self.subTest(tail=bad[-35:]):
                self.assertTrue(stages(STARTING, bad, POINTS)["problem"])

    def test_adjacent_identical_cpu_dump_is_one_observation(self):
        # Both engines repeated the EFI entry dump under heavy host load.
        repeated = stages(STARTING, EFI + NATIVE, POINTS)
        self.assertEqual(repeated["repeated_frames"], ["efi-entry"])
        self.assertEqual(repeated["observed"], stages(STARTING, NATIVE, POINTS)["observed"])
        self.assertFalse(repeated["problem"])
        self.assertEqual(stages(STARTING, EFI + EFI, POINTS)["last_confirmed"], "efi-entry")
        self.assertTrue(stages(STARTING, EFI + EFI[:-1], POINTS)["problem"])
        self.assertTrue(stages(STARTING, EXITED + EFI + ENTER[len(EXITED):], POINTS)["problem"])

    def test_pending_report_keeps_diagnostics_without_advancing_the_stage(self):
        # Read before context exit. A supervisor may stop the observer here.
        with TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
            with BootTrace(Path(tmp), POINTS, 30) as watch:
                watch.trace.write_bytes(EFI)
                watch.sample(STARTING)
                first = json.loads(watch.progress.read_text())
                watch.trace.write_bytes(EFI + EFI)
                watch.sample(STARTING)
                repeated = json.loads(watch.progress.read_text())
                self.assertEqual(repeated["repeated_frames"], ["efi-entry"])
                watch.trace.write_bytes(EFI + EFI + frame("exit_return", x0=0x8000000000000003))
                watch.sample(STARTING)
                failed = json.loads(watch.progress.read_text())
                self.assertEqual(failed["outcome"], "pending")
                self.assertEqual(failed["last_confirmed"], "efi-entry")
                self.assertEqual(failed["observed_seconds"], first["observed_seconds"])
                self.assertEqual(failed["exit_errors"], ["0x8000000000000003"])
                self.assertEqual(failed["problem"], "ExitBootServices returned an error")

    def test_injected_timeouts_keep_the_first_transcript_at_each_boundary(self):
        for serial, trace, last in ((LOADING, b"", "disk-loading"),
                                    (STARTING, EFI, "efi-entry"),
                                    (STARTING, EXITED, "firmware-exit"),
                                    (STARTING + REPORT[:-1], NATIVE, "native-el1")):
            with self.subTest(last=last), TemporaryDirectory() as directory, redirect_stdout(StringIO()):
                folder = Path(directory)
                fixture = ("from pathlib import Path\nimport time\n"
                           f"Path('serial.log').write_bytes({serial!r})\n"
                           f"Path('entry.trace').write_bytes({trace!r})\n"
                           "time.sleep(5)\n")
                with self.assertRaisesRegex(TimeoutError, "PL011"), BootTrace(folder, POINTS, 0.4) as watch:
                    virt.observe([sys.executable, "-Bc", fixture], folder, 0.4,
                                 terminals=(SUCCESS, REFUSAL), watch=watch)
                saved = json.loads((folder / "progress.json").read_text())
                self.assertEqual(saved["outcome"], "timeout")
                self.assertEqual(saved["last_confirmed"], last)
                self.assertGreaterEqual(saved["seconds"], 0.39)
                self.assertEqual((folder / "timeout-serial.log").read_bytes(), serial)
                self.assertEqual((folder / "serial.log").read_bytes(), serial)
                self.assertFalse((folder / "checkpoint.json").exists())

    def test_previous_trace_cannot_complete_a_new_attempt(self):
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder / "entry.trace").write_bytes(NATIVE)
            with self.assertRaises(FileExistsError), BootTrace(folder, POINTS, 1):
                self.fail("reused existing CPU trace")
            self.assertEqual((folder / "entry.trace").read_bytes(), NATIVE)

    def test_second_boot_cannot_borrow_first_trace_or_pass_on_a_serial_replay(self):
        with TemporaryDirectory() as directory, redirect_stdout(StringIO()):
            root = Path(directory)
            (root / "checkpoint.efi").write_bytes(self.image())
            port = SimpleNamespace(output=root, cpu=CPUS["aarch64"])
            args = SimpleNamespace(evidence_dir=root, record=root / "record.json", negative=False,
                                   code=None, vars=None, qemu=None, resources=None, timeout=30)

            def guest(*args, terminals, evidence_dir, watch):
                # A full, plausible PL011 report and QMP reply, but the
                # second VM only has a fresh partial CPU trace.
                serial = STARTING + REPORT
                (evidence_dir / "serial.log").write_bytes(serial)
                watch.trace.write_bytes(RETURNED + b"".join(WINDOW) if evidence_dir.name == "checkpoint-1" else EFI)
                watch.sample(serial)
                return serial, MACHINE_MAP

            with patch.object(suite, "resolve", return_value=()), patch.object(suite, "describe", return_value={}), \
                 patch.object(suite, "entry_points", return_value=PROTECTED), \
                 patch.object(suite.Snapshot, "verify", return_value={}), \
                 patch.object(suite, "disk_image", return_value=b"disk"), self.assertRaisesRegex(ValueError, "trace"):
                suite.run(port, args, guest)
            proof = json.loads(args.record.read_text())
            self.assertEqual(proof["markers"], [])
            self.assertEqual([r["outcome"] for r in proof["attempts"]], ["passed", "failed"])
            self.assertEqual(proof["attempts"][1]["last_confirmed"], "efi-entry")
            self.assertEqual((root / "checkpoint-1/serial.log").read_bytes(), STARTING + REPORT)
            self.assertTrue((root / "checkpoint-1/checkpoint.json").is_file())
            self.assertFalse((root / "checkpoint-2/checkpoint.json").exists())


class ArmBoot(unittest.TestCase):
    def test_checkpoint_accepts_the_ram_and_uart_seen_by_the_cpu(self):
        self.assertEqual(report(REPORT, mtree=MACHINE_MAP), REPORT)

    def test_reject_missing_return_and_wrong_holds(self):
        for old, new in ((b"EL1 ", b"EL2 "), (b"SVC 93 returned", b""), (b"lendable 0", b"lendable 1"),
                         (b"4F001000", b"4F000000"), (b"6500", b"9761"), (b"4F001000", b"4F001010"),
                         (b"candidate 48000000", b"candidate 50000000")):
            with self.subTest(new=new), self.assertRaises(ValueError):
                report(REPORT.replace(old, new), mtree=MACHINE_MAP)

    def test_refuse_q35_before_opening_any_image(self):
        result = subprocess.run([sys.executable, "-B", virt.__file__],
                                env=dict(os.environ, ARCH="x86_64", PLATFORM="q35"),
                                capture_output=True, text=True, timeout=5)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("ARCH=aarch64 PLATFORM=virt", result.stderr)

    def test_each_boot_uses_a_private_variable_store(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            script = root / "fixture"
            code, variables = root / "code", root / "variables"
            code.write_bytes(b"firmware")
            qcow = b"QFI\xfb" + (3).to_bytes(4, "big") + bytes(96)
            for template, fmt in ((b"raw template", "raw"), (qcow, "qcow2")):
                variables.write_bytes(template)
                # Stand in for QEMU at the process boundary. Require a
                # pristine store, then simulate a firmware variable write.
                script.write_text(f"#!{sys.executable}\n" + fr'''
import json, re, socket, sys, time
from pathlib import Path

variables = Path('vars.fd')
assert variables.read_bytes() == Path(__file__).with_name('variables').read_bytes()
assert 'if=pflash,format={fmt},unit=1,file=vars.fd' in sys.argv
variables.write_bytes(b'changed')
Path('serial.log').write_bytes({REPORT!r})
fd = int(re.search(r'id=qmp,fd=(\d+)', ' '.join(sys.argv))[1])
with socket.socket(fileno=fd) as qmp, qmp.makefile('rb') as requests:
    qmp.sendall(b'{{"QMP":{{}}}}\n')
    assert json.loads(requests.readline())['execute'] == 'qmp_capabilities'
    qmp.sendall(b'{{"return":{{}}}}\n')
    assert json.loads(requests.readline()) == {{'execute': 'human-monitor-command',
                                                'arguments': {{'command-line': 'info mtree -f'}}}}
    qmp.sendall(b'{{"event":"RESUME"}}\n')
    qmp.sendall(json.dumps({{'return': {MACHINE_MAP!r}}}).encode() + b'\n')
    time.sleep(5)
''')
                script.chmod(0o700)
                for _ in range(2):
                    with redirect_stdout(StringIO()):
                        result = virt.boot(script, None, code, variables, b"disk", timeout=2, terminals=(SUCCESS, REFUSAL))
                    self.assertEqual(result, (REPORT, MACHINE_MAP))
                    self.assertEqual(variables.read_bytes(), template)

    def test_variable_copy_must_not_reference_other_files(self):
        with TemporaryDirectory() as folder:
            template = Path(folder) / "vars"
            for field in (15, 79):  # backing file offset or external data file flag
                header = bytearray(b"QFI\xfb" + (3).to_bytes(4, "big") + bytes(96))
                header[field] = 4
                template.write_bytes(header)
                with self.subTest(field=field), self.assertRaisesRegex(ValueError, "self-contained"):
                    virt.boot("false", None, template, template, b"disk", timeout=2, terminals=(SUCCESS, REFUSAL))

    def test_checkpoint_must_stay_halted_until_the_host_stops_qemu(self):
        for delay in (0.08, 0.25):
            with self.subTest(delay=delay):
                self.exiting_guest(delay)

    def exiting_guest(self, delay):
        with TemporaryDirectory() as folder:
            # A reset exits QEMU with -no-reboot. Exercise both sides
            # of the 150 ms grace period, including EOF during QMP.
            script = Path(folder) / "fixture"
            script.write_text(f"#!/bin/sh\nprintf '{REPORT.decode()}' > serial.log\nsleep {delay}\n")
            script.chmod(0o700)
            with self.assertRaisesRegex(RuntimeError, "QEMU exited"):
                virt.observe([script], Path(folder), timeout=1, terminals=(SUCCESS, REFUSAL))

    def test_firmware_only_times_out(self):
        with TemporaryDirectory() as folder:
            script = Path(folder) / "fixture"
            script.write_text("#!/bin/sh\necho ArmVirt > serial.log\nexec sleep 5\n")
            script.chmod(0o700)
            with self.assertRaisesRegex(TimeoutError, "PL011"):
                virt.observe([script], Path(folder), timeout=0.1, terminals=(SUCCESS, REFUSAL))

    def test_serial_and_stdout_cannot_replace_a_live_qemu_map(self):
        with TemporaryDirectory() as folder:
            script = Path(folder) / "fixture"
            script.write_text(f"#!/bin/sh\nprintf '{REPORT.decode()}' > serial.log\n"
                              f"printf '{MACHINE_MAP}'\nexec sleep 5\n")
            script.chmod(0o700)
            with self.assertRaisesRegex(TimeoutError, "QEMU memory map"):
                virt.observe([script], Path(folder), timeout=0.5, terminals=(SUCCESS, REFUSAL))

    def test_invalid_handoff_must_refuse_unambiguously(self):
        self.assertEqual(report(REFUSAL, negative=True), REFUSAL)
        for data in (REPORT, REFUSAL + SUCCESS, SUCCESS + REFUSAL, REPORT + REFUSAL, b""):
            with self.subTest(data=data), self.assertRaises(ValueError):
                report(data, negative=True)

    def test_require_the_complete_native_report(self):
        banner = b"BdsDxe: starting Boot0001\r\n"
        self.assertEqual(report(banner + REPORT, mtree=MACHINE_MAP), REPORT)
        for data in (REPORT.replace(b"EL1", b"EL0"), REPORT.replace(b"128", b"129"),
                     REPORT.replace(b"128", b"16400"), REPORT.replace(b"128", b"0"),
                     REPORT[REPORT.index(b"MD-CORE"):], REFUSAL + REPORT,
                     banner, banner + SUCCESS, REPORT[:-1], REPORT + REPORT,
                     b"prefix " + REPORT, REPORT.replace(b"AA64", b"X64"),
                     REPORT.replace(b"48000000", b"0"), REPORT.replace(b"9760", b"9761")):
            with self.subTest(data=data), self.assertRaises(ValueError):
                report(data, mtree=MACHINE_MAP)

    def test_reject_mismatched_ram_and_uart_resources(self):
        for old, new, message in ((b"48000000", b"40000000", "RAM does not match"),
                                  (b"9A00000", b"9000000", "PL011 does not match"),
                                  (b"bytes 4096", b"bytes 8192", "PL011 does not match")):
            with self.subTest(field=old), self.assertRaisesRegex(ValueError, message):
                report(REPORT.replace(old, new), mtree=MACHINE_MAP)
        with self.assertRaisesRegex(ValueError, "Invalid QEMU RAM"):
            report(REPORT, mtree=MACHINE_MAP.replace("000000004fffffff", "0000000057ffffff"))

    def test_require_one_ram_range_and_one_uart_in_the_cpu_view(self):
        uart = MACHINE_MAP.splitlines(keepends=True)[-2]
        ram = MACHINE_MAP.splitlines(keepends=True)[-1]
        for machine_map, message in (
                (None, "Missing QEMU memory map"),
                (MACHINE_MAP.replace('AS "cpu-memory-0"', 'AS "dma"'), "CPU memory view"),
                (MACHINE_MAP.replace(uart, ""), "PL011 range"),
                (MACHINE_MAP + uart, "PL011 range"),
                (MACHINE_MAP + ram.replace("mach-virt.ram", "extra-ram"), "RAM range")):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                report(REPORT, mtree=machine_map)


if __name__ == "__main__":
    unittest.main()
