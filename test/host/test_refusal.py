"""test/host/test_refusal.py  |  Send real subprocess bytes through COM1 handling.

Exercise refusal, timeout and child cleanup without requiring firmware.
See docs/test/regression.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from contextlib import contextmanager, redirect_stdout
from io import StringIO
import select
import subprocess
import sys
import unittest

from test.q35.execution import check_process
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


if __name__ == "__main__":
    unittest.main()
