"""test/q35/startup/refusal.py  |  Check the terminal COM1 verdict at startup.

CPU, board and remapper fixtures share the same serial contract before
they check their own device or trace evidence. See docs/test/regression.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

import re

from tools.qemu.q35 import ACK_PROMPT, BANNER


def check_refusal(port, reason, *, timeout=30):
    status, transcript = port.finish(timeout, fresh=True)
    stop = f"\r\nSTOP  {reason}\r\n".encode("ascii")
    # A prompt may appear without the banner or at the start of the pipe.
    # Examine the full exchange after exit so a later prompt cannot pass.
    progress = (BANNER.strip() in transcript or ACK_PROMPT in transcript
                or re.search(rb"(?:^|[\r\n])\*", transcript))
    if (status != 0 or progress or not transcript.endswith(stop)
            or len(re.findall(rb"(?:^|[\r\n])STOP  ", transcript)) != 1):
        print(f"COM1 refusal transcript {transcript!r}", flush=True)
        raise RuntimeError(f"Expected safe refusal {reason!r}, exit {status}, "
                           f"COM1 tail {transcript[-512:]!r}")
    print(f"STOP   {reason}, guest reset before prompt")
