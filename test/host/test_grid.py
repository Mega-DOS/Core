"""test/host/test_grid.py  |  Connect a real bitmap surface to an independent client.

The display and client are separate programs. Only GRID gets this input.
See executive/docs/README.md for the separate Q35 run.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

import os
from pathlib import Path
from select import select
from struct import Struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

PAIR = Struct("<II")


def build_surface(folder):
    owner = folder / "surface"
    subprocess.run([
        sys.executable, "-B", "-m", "tools.build.host", "-o", owner,
        "executive/test/grid_surface.c", "executive/lib/display/bitmap.c",
        "executive/lib/display/workstation.c",
    ], check=True)
    return owner


def exercise(owner, width, height, enlarge, client):
    """Keep the surface alive until the client has chosen its cell."""
    args = [owner, str(width), str(height), str(int(enlarge))]
    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as surface:
        # Bound both halves of the exchange. A missing flush in the owner
        # must fail the test even when both programs are waiting for input.
        report = b""
        while len(report) < PAIR.size:
            if not select([surface.stdout], [], [], 5)[0]:
                surface.kill()
                raise TimeoutError("Missing grid report")
            chunk = os.read(surface.stdout.fileno(), PAIR.size - len(report))
            if not chunk:
                break
            report += chunk
        reply = client(report) if report else b""
        try:
            verified, _ = surface.communicate(reply, timeout=5)
        except subprocess.TimeoutExpired:
            surface.kill()
            raise
        if surface.returncode:
            raise ValueError("Surface rejected the reply or pixel check")
        if not report:
            if verified:
                raise ValueError("Unexpected reply without a grid")
            return None
        columns, rows = PAIR.unpack(report)
        x, y = PAIR.unpack(reply)
        if (x, y) != (columns - 1, rows - 1):
            raise ValueError(f"GRID returned {x},{y} for {columns} by {rows}")
        if verified not in (b"\1", b"\2"):
            raise ValueError(f"Unexpected scale acknowledgement {verified!r}")
        return columns, rows, verified[0]


class Grid(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        work = TemporaryDirectory()
        cls.addClassCleanup(work.cleanup)
        folder = Path(work.name)
        cls.owner = build_surface(folder)
        # Reuse the counted stdio binding. Its handles differ from those
        # on Q35, and the client only sees the Stage 0 stream declarations.
        cls.client = folder / "grid"
        subprocess.run([os.getenv("CLANG", "clang"), "-std=c23", "-Wall", "-Wextra", "-Werror",
                        "-Os", "-iquote", "test/guest/x86_64", "test/guest/probes/grid.c",
                        "test/host/arena_io.c", "-o", cls.client], check=True)

    def reply(self, report):
        return subprocess.check_output([self.client], input=report, timeout=5)

    def test_measured_grid(self):
        for width, height, enlarge, expected in (
                (640, 400, True, (80, 25, 1)),
                (800, 600, False, (100, 37, 1)),
                (800, 600, True, (100, 37, 1)),
                (1279, 800, True, (159, 50, 1)),
                (1280, 799, True, (160, 49, 1)),
                (1280, 800, False, (160, 50, 1)),
                (1280, 800, True, (80, 25, 2)),
                (1317, 839, True, (82, 26, 2)),
                (2081, 447, False, (260, 27, 1))):
            with self.subTest(size=(width, height), enlarge=enlarge):
                result = exercise(self.owner, width, height, enlarge, self.reply)
                self.assertEqual(result, expected)

    def test_no_grid_supplies_nothing(self):
        for width, height in ((639, 400), (640, 399), (0, 0)):
            self.assertIsNone(exercise(self.owner, width, height, False, self.fail))

    def test_bad_input_yields_no_coordinates(self):
        good = PAIR.pack(100, 37)
        for data in (b"", good[:-1], good + b"\0", PAIR.pack(0, 0),
                     PAIR.pack(79, 25), PAIR.pack(80, 24)):
            with self.subTest(data=data):
                run = subprocess.run([self.client], input=data, capture_output=True, timeout=5)
                self.assertEqual((run.returncode, run.stdout, run.stderr), (2, b"", b""))

    def test_owner_rejects_bad_coordinates(self):
        good = PAIR.pack(79, 24)
        for data in (b"", good[:-1], good + b"!", PAIR.pack(159, 49), PAIR.pack(78, 24)):
            with self.subTest(data=data), self.assertRaisesRegex(ValueError, "Surface rejected"):
                exercise(self.owner, 1280, 800, True, lambda report: data)


if __name__ == "__main__":
    unittest.main()
