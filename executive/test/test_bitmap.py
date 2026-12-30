"""executive/test/test_bitmap.py  |  Check the workstation's two host frames.

Run from the Core root. Compare RGB before PNG compression so the zlib
version cannot change the result. See executive/docs/README.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from hashlib import sha256
from pathlib import Path
import subprocess
import sys
import unittest

from tools.console.screen import save_screen


class WorkstationBitmap(unittest.TestCase):
    def test_frames(self):
        runner = Path(".build/test-bitmap")
        subprocess.run([
            sys.executable, "-B", "-m", "tools.build.host", "-o", runner,
            "executive/test/test_bitmap.c", "executive/lib/display/bitmap.c",
            "executive/lib/display/workstation.c", "executive/lib/display/text.c",
            "executive/lib/display/font.c",
        ], check=True)
        frames = subprocess.check_output([runner])
        stride = 640 * 3
        size = stride * 400
        self.assertEqual(len(frames), 5 * size)
        small, large = frames[:size], frames[size:]
        save_screen(runner.with_name("bitmap-1x.png"), 640, 400, small)
        save_screen(runner.with_name("bitmap-2x.png"), 1280, 800, large)
        self.assertEqual(sha256(small).hexdigest(),
                         "2faed06ba320e3100bcb99d94469860f01eab29f7895927fa5ace29bff09cbd0")
        # Every source pixel must become exactly four equal pixels.
        for y in range(400):
            row = small[y * stride:(y + 1) * stride]
            doubled = b"".join(row[x:x + 3] * 2 for x in range(0, stride, 3))
            start = y * stride * 4
            self.assertEqual(large[start:start + stride * 4], doubled * 2, f"row {y}")


if __name__ == "__main__":
    unittest.main()
