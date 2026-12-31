"""test/host/test_refusal.py  |  Send real subprocess bytes through COM1 handling.

Exercise refusal, timeout and child cleanup without requiring firmware.
See docs/test/regression.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from contextlib import contextmanager, redirect_stdout
from io import BytesIO, StringIO
import select
import socket
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test.q35.execution import check_process
from test.q35.monitor import check_billy
from test.q35.startup import check_apic, check_board
from test.q35.startup.refusal import check_refusal
from test.q35.storage import check_dma
from tools.qemu.q35 import BANNER, Console, running_process

REASON = "NX unavailable"
STOP = b"\r\nSTOP  NX unavailable\r\n"
WRITER = """
import os
import sys
import time

for chunk in bytes.fromhex(sys.argv[1]), bytes.fromhex(sys.argv[2]):
    os.write(1, chunk)
    time.sleep(0.01)
os.write(2, b"ready\\n")
if sys.argv[4] == "True":
    time.sleep(60)
sys.exit(int(sys.argv[3]))
"""


@contextmanager
def child(output=b"", *, status=0, stay=False):
    # A split in the middle of the stop line exercises pipe framing.
    cmd = [sys.executable, "-c", WRITER, output[:-4].hex(), output[-4:].hex(),
           str(status), str(stay)]
    with running_process(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, bufsize=0) as proc:
        # Construct the serial side of Console around actual process pipes.
        # QMP setup is exercised independently by the real Q35 launches.
        port = Console.__new__(Console)
        port.proc, port.reader = proc, proc.stdout
        port.link, port.buffer = None, bytearray()
        port.received = port.finished = False
        yield port


class Refusal(unittest.TestCase):
    def test_cpu_board_and_remapper_share_the_serial_verdict(self):
        for checker in (check_process, check_board, check_dma):
            self.assertIs(checker.check_refusal, check_refusal, checker.__name__)

    def test_failed_refusal_keeps_the_early_prompt_in_the_log(self):
        output = b"\r\n*" + b"x" * 600 + STOP
        log = StringIO()
        with child(output) as port, redirect_stdout(log), self.assertRaises(RuntimeError):
            check_refusal(port, REASON)
        self.assertIn(repr(output), log.getvalue())

    def test_transcripts(self):
        samples = (
            ("clean-stop", b"Firmware boot * entry\r\n" + STOP, 0, True),
            ("prompt-then-stop", b"\r\n*" + STOP, 0, False),
            ("prompt-at-stream-start", b"*" + STOP, 0, False),
            ("stop-then-prompt", STOP + b"*", 0, False),
            ("banner-then-stop", BANNER + b"0.1" + STOP, 0, False),
            ("transfer-progress", b"\x06*" + STOP, 0, False),
            ("wrong-reason", b"\r\nSTOP  CLFLUSH unavailable\r\n", 0, False),
            ("wrong-stop-then-right-stop", b"\r\nSTOP  CLFLUSH unavailable\r\n" + STOP, 0, False),
            ("missing-stop", b"Firmware boot\r\n", 0, False),
            ("early-exit", b"", 1, False),
            ("nonzero-exit-after-stop", STOP, 1, False),
        )
        for name, output, status, accepted in samples:
            with self.subTest(case=name), child(output, status=status) as port:
                if accepted:
                    with redirect_stdout(StringIO()):
                        check_refusal(port, REASON, timeout=3)
                else:
                    with self.assertRaisesRegex(RuntimeError, rf"Expected safe refusal .* exit {status}"):
                        check_refusal(port, REASON, timeout=3)

    def test_timeout_preserves_transcript_and_only_reaps_the_failed_child(self):
        with child(stay=True) as unrelated:
            with child(STOP, stay=True) as port:
                self.assertTrue(select.select([port.proc.stderr], [], [], 3)[0])
                self.assertEqual(port.proc.stderr.readline(), b"ready\n")
                with self.assertRaisesRegex(RuntimeError, "Timed out.*NX unavailable"):
                    check_refusal(port, REASON, timeout=0.1)
                self.assertIsNone(port.proc.poll())
            self.assertIsNotNone(port.proc.returncode)
            self.assertIsNone(unrelated.proc.poll())

    def test_previously_consumed_or_reused_output_cannot_pass(self):
        with child(b"\r\n*" + STOP) as port:
            self.assertEqual(port.until(b"*"), b"\r\n*")
            with self.assertRaisesRegex(RuntimeError, "single terminal read"):
                check_refusal(port, REASON, timeout=3)
        with child(STOP) as port, redirect_stdout(StringIO()):
            check_refusal(port, REASON, timeout=3)
            with self.assertRaisesRegex(RuntimeError, "single terminal read"):
                check_refusal(port, REASON, timeout=3)


class GoInterrupts(unittest.TestCase):
    # Q35 writes a mask-only low word to every redirection entry. The
    # legacy PIC can still latch inputs behind its two all-masked bytes.
    PINS = ("ioapic0: ver=0x20 id=0x00 sel=0x19\n"
            + "".join(f"  pin {i}  0x0000000000010000 masked\n" for i in range(24))
            + "  IRR      (none)\n  Remote IRR (none)\n"
            "pic0: irr=13 imr=ff isr=00 hprio=0\npic1: irr=04 imr=ff isr=00 hprio=0\n")
    LOCAL = ("".join(f"{name}\t 0x00010000 masked\n"
                     for name in ("LVT0", "LVT1", "LVTPC", "LVTERR", "LVTTHMR"))
             + "LVTT\t 0x00010050 masked\n"
             "Timer\t DCR=0x3 (divide by 16) initial_count = 0 current_count = 0\n"
             "ISR\t (none)\nIRR\t (none)\n")

    def check(self, pins, local):
        # One observation of each controller. Never poll for a later clear sample.
        reports = {"info pic": pins, "info lapic": local}
        with redirect_stdout(StringIO()):
            check_apic.check_handoff(SimpleNamespace(hmp=reports.pop))
        self.assertFalse(reports)

    def test_closed_routes_and_clear_banks(self):
        self.check(self.PINS, self.LOCAL)
        self.check(self.PINS.replace("imr=ff isr=00", "imr=0xff isr=0x00"), self.LOCAL)

    def test_complete_auxiliary_rows(self):
        heading = "dumping local APIC state for CPU 0"
        spiv = "SPIV 0x000001ff APIC enabled, focus=off, spurious vec 255"
        esr = "ESR\t 0x00000000"
        priority = "APR 0x00 TPR 0x00 DFR 0x0f LDR 0x00 PPR 0x00"
        for icr, dest in (("ICR 0x000c4687 physical edge assert all", "ICR2 0x00000000"),
                          ("ICR 0x00000000 physical edge de-assert no-shorthand",
                           "ICR2 0x00000000 cpu 0 (APIC ID)")):
            rows = (heading, spiv, icr, dest, esr, priority)
            report = "\r\n".join((*rows, self.LOCAL))
            self.check(self.PINS, report)
            for row in rows:
                for bad in (row + "ISR\t 68", row + "\n" + row, row + " extra"):
                    with self.subTest(row=bad), self.assertRaises(RuntimeError):
                        self.check(self.PINS, report.replace(row, bad))
            with self.assertRaises(RuntimeError):
                self.check(self.PINS, report.replace("CPU 0", "CPU 1"))

    def test_recorded_hmp_rows(self):
        # The two engines show byte fields differently. The stopped timer
        # keeps the divide setting that preceded GO, including firmware's.
        pins = self.PINS.replace("sel=0x19", "sel=0x19 (redir[4])").replace(
            " masked", " dest=0 vec=0   active-hi edge  masked fixed  physical")
        pins = pins.replace("hprio=0", "hprio=0 irq_base=00 rr_sel=0 elcr=00 fnm=0")
        local = self.LOCAL.replace("0x00010000 masked",
                                   "0x00010000 active-hi edge  masked  Fixed  (vec 0)")
        local = local.replace("0x00010050 masked",
                              "0x00010050 active-hi edge  masked  one-shot  Fixed  (vec 80)")
        for prefix in ("", "0x"):
            pic = pins
            for field in ("irr", "imr", "isr", "irq_base", "elcr"):
                pic = pic.replace(field + "=", field + "=" + prefix)
            for divider in ("0xb (divide by 1)", "0x0 (divide by 2)", "0x3 (divide by 16)"):
                lapic = local.replace("0x3 (divide by 16)", divider)
                with self.subTest(prefix=prefix, divider=divider):
                    self.check(pic.replace("\n", "\r\n"), lapic.replace("\n", "\r\n"))

    def test_pin_and_legacy_fields_must_have_one_complete_row(self):
        pin = "pin 4  0x0000000000010000 masked"
        for bad in (self.PINS.replace(pin, pin.replace("  0x", "\n 0x")),
                    self.PINS.replace(pin, pin + "  " + pin),
                    self.PINS.replace(pin, pin + "  pin 4  0x0000000000000044"),
                    self.PINS.replace(pin, pin + "  pin 5"),
                    self.PINS.replace(pin, pin.replace(" masked", "")),
                    self.PINS.replace("isr=00 hprio=0", "isr=00 hprio=0\n  isr=10", 1),
                    self.PINS + " isr=00\n", self.PINS + " imr=ff\n",
                    self.PINS.replace("imr=ff isr=00", "imr=ff\n isr=00", 1),
                    self.PINS.replace("id=0x00", "id=0x01 id=0x00")):
            with self.subTest(pic=bad), self.assertRaises(RuntimeError):
                self.check(bad, self.LOCAL)

    def test_lvt_and_timer_fields_must_have_one_complete_row(self):
        lvt = "LVT1\t 0x00010000 masked"
        for bad in (self.LOCAL.replace(lvt, lvt.replace("\t ", "\t\n ")),
                    self.LOCAL.replace(lvt, lvt + " " + lvt),
                    self.LOCAL.replace(lvt, lvt + " LVT1 0x00000041 enabled"),
                    self.LOCAL.replace(lvt, lvt + " LVT0"),
                    self.LOCAL.replace(lvt, lvt.replace(" masked", "")),
                    self.LOCAL.replace("Timer\t ", "Timer\t\r\n "),
                    self.LOCAL.replace("current_count = 0", "current_count = 0\n current_count = 1"),
                    self.LOCAL + " current_count = 0\n", self.LOCAL + " initial_count = 0\n",
                    self.LOCAL + " DCR=0x3\n", self.LOCAL + "SPIV 0x000001ff ISR 68\n",
                    self.LOCAL + "IRRextra 68\n", self.LOCAL + "Timer2\n",
                    self.LOCAL.replace(lvt, lvt + "\n  0x00000041 enabled"),
                    self.LOCAL.replace("ISR\t (none)", "ISR\t\n (none)"),
                    self.LOCAL.replace("divide by 16", "divide by 1")):
            with self.subTest(lapic=bad), self.assertRaises(RuntimeError):
                self.check(self.PINS, bad)

    def test_exact_marker_does_not_override_a_late_request(self):
        reader, peer = socket.socketpair()
        with reader, peer, patch.object(check_billy, "inspect"), \
                patch.object(check_billy, "ram", return_value=b"x"):
            reports = {
                "info registers": "HLT=1 RDI=41 RIP=42 RFL=2 RSP=1000",
                "info pic": self.PINS,
                "info lapic": self.LOCAL.replace("IRR\t (none)", "IRR\t 68"),
            }
            port = Console.__new__(Console)
            port.reader, port.buffer, port.com1_log = reader, bytearray(), BytesIO()
            port.hmp = reports.pop
            port.uart_in = {1: 0, 2: 0xc1, 3: 3, 5: 0x60}.__getitem__

            def send(line):
                self.assertEqual(line, "go 41")
                peer.sendall(b"!")

            with self.assertRaisesRegex(RuntimeError, "in-service or pending"):
                check_billy.surrender(port, (0, 1, 0), 65, b"x", b"!", send_go=send)
            self.assertEqual(port.com1_log.getvalue(), b"!")
            self.assertFalse(reports)

    def test_missing_or_busy_pin_is_not_idle(self):
        for bad in (self.PINS.replace("  pin 23  0x0000000000010000 masked\n", ""),
                    self.PINS.replace("pin 4  0x0000000000010000", "pin 4  0x0000000000011000"),
                    self.PINS.replace("pin 4  0x0000000000010000", "pin 4  0x0000000000014000"),
                    self.PINS.replace("pin 4  0x0000000000010000", "pin 4  0x0000000000000044"),
                    self.PINS.replace("IRR      (none)", "IRR      4"),
                    self.PINS.replace("Remote IRR (none)", "Remote IRR 4"),
                    self.PINS.replace("Remote IRR (none)", ""),
                    self.PINS + "  pin 24 unknown\n",
                    self.PINS.replace("isr=00", "isr=10 isr=00"),
                    self.PINS.replace("isr=00", "isr=10")):
            with self.subTest(pic=bad), self.assertRaises(RuntimeError):
                self.check(bad, self.LOCAL)

    def test_one_unambiguous_local_snapshot(self):
        for bad in (self.LOCAL.replace("IRR\t (none)", "IRR\t 68"),
                    self.LOCAL.replace("ISR\t (none)", "ISR\t 68"),
                    self.LOCAL.replace("IRR\t (none)", ""),
                    self.LOCAL + "IRR\n",
                    self.LOCAL + "IRR\t 68 80\n", "ISR\t 65\n" + self.LOCAL,
                    self.LOCAL.replace("current_count = 0", "current_count = 1"),
                    self.LOCAL.replace("current_count = 0", "current_count = 0 current_count = 1"),
                    self.LOCAL + "Timer DCR=0x3 (divide by 16) initial_count = 1 current_count = 0\n",
                    "LVT0\t 0x00000044 enabled\n" + self.LOCAL,
                    self.LOCAL + "  LVT1\t 0x00000041 enabled\n",
                    self.LOCAL.replace("0x00010050", "0x00011050")):
            with self.subTest(lapic=bad), self.assertRaises(RuntimeError):
                self.check(self.PINS, bad)


# The complete terminal format fits the HAL's 256-byte reason buffer.
# Split it at the same boundary as the incomplete moved-1-2 observation.
PENDING = (b"\r\nSTOP  GO pending interrupt delivery none ISR none IRR 04:2:00000010:44:UART"
           b" timer 00010050:00000000:00000000 UART 00000044:00010000:00000000"
           b" KEY 00000000:00000000:00000000 polling 1\r\n")


class GoMarker(unittest.TestCase):
    def test_surrender_never_retries_or_resumes_after_cr(self):
        reader, peer = socket.socketpair()
        with reader, peer, patch.object(check_billy, "inspect"), \
                patch.object(check_billy, "ram", return_value=b"x"):
            port = Console.__new__(Console)
            port.reader, port.buffer, port.com1_log = reader, bytearray(), BytesIO()
            sent = []

            def send(line):
                sent.append(line)
                peer.sendall(PENDING)
                peer.shutdown(socket.SHUT_WR)

            with self.assertRaisesRegex(RuntimeError, "Wrong COM1 output.*polling 1"):
                check_billy.surrender(port, (0, 1, 0), 65, b"x", b"!", send_go=send)
            self.assertEqual(sent, ["go 41"])
            self.assertEqual(port.com1_log.getvalue(), PENDING)

    def replay(self, chunks, marker=b"!", failure=None):
        # Model arbitrary pipe boundaries. The real Console records bytes
        # once on arrival, independently of the marker verdict.
        stream = iter(chunks)
        port = Console.__new__(Console)
        port.buffer, port.com1_log = bytearray(), BytesIO()
        deadlines = []

        def receive(deadline):
            deadlines.append(deadline)
            chunk = next(stream, None)
            if chunk is None:
                if failure is None:
                    self.fail("unexpected read past supplied output")
                raise failure
            port._capture_com1(chunk)
            port.buffer.extend(chunk)

        port._read_more = receive
        with self.assertRaisesRegex(RuntimeError, "Wrong COM1 output") as error:
            check_billy.go_marker(port, marker)
        self.assertEqual(len(set(deadlines)), 1, "each fragment must share the marker deadline")
        return str(error.exception), port.com1_log.getvalue()

    def test_complete_stop_is_still_a_failed_marker(self):
        for marker in (b"!", b"BILLY", b"SILLY"):
            for split in range(1, len(PENDING)):
                with self.subTest(marker=marker, split=split):
                    reason, raw = self.replay([PENDING[:split], PENDING[split:]], marker)
                    self.assertIn(r"byte 0 b'\r'", reason)
                    self.assertIn(repr(PENDING), reason)
                    self.assertEqual(raw, PENDING)
        reason, raw = self.replay([bytes([byte]) for byte in PENDING])
        self.assertIn(repr(PENDING), reason)
        self.assertEqual(raw, PENDING)

    def test_closed_or_timed_out_stop_stays_partial(self):
        partial = PENDING[:PENDING.index(b"IRR 04:2:000") + len(b"IRR 04:2:000")]
        for failure in (RuntimeError("timed out"), OSError("closed")):
            reason, raw = self.replay([partial], failure=failure)
            self.assertIn(r"Wrong COM1 output b'\r'", reason)
            self.assertIn("incomplete", reason)
            self.assertIn(repr(partial), reason)
            self.assertNotIn("44:UART", reason)
            self.assertEqual(raw, partial)

    def test_no_resynchronization_or_extra_deadline(self):
        for wrong in (b"?", b"*!", b"\r\n*!", b"\r\nSTOP  short\r\n!"):
            reason, raw = self.replay([wrong, b"!"])
            self.assertEqual(raw, wrong)
        reason, raw = self.replay([b"BI!", b"BILLY"], b"BILLY")
        self.assertIn("byte 2 b'!'", reason)
        self.assertEqual(raw, b"BI!")
        too_long = b"\r\nSTOP  " + b"x" * 256
        reason, raw = self.replay([too_long + b"\r\n", b"!"])
        self.assertIn("incomplete", reason)
        self.assertLess(len(reason), 512)

    def test_original_pipe_retains_stop_and_leaves_trailing_bytes_for_checks(self):
        with child(PENDING) as port:
            port.com1_log = BytesIO()
            with self.assertRaisesRegex(RuntimeError, "polling 1"):
                check_billy.go_marker(port, b"!")
            self.assertEqual(port.com1_log.getvalue(), PENDING)
        for marker in (b"!", b"BILLY", b"SILLY"):
            with child(marker + b"more") as port:
                self.assertEqual(check_billy.go_marker(port, marker), marker)
                self.assertEqual(port.take(4), b"more")


if __name__ == "__main__":
    unittest.main()
