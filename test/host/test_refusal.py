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
import unittest
from unittest.mock import patch

from test.q35.execution import check_process
from test.q35.monitor import check_billy
from test.q35.startup import check_board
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
