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
MINIMUM = (640, 400)
VIEWS = (MINIMUM, (639, 400), MINIMUM, (640, 399), MINIMUM)


def build_surface(folder):
    owner = folder / "surface"
    subprocess.run([
        sys.executable, "-B", "-m", "tools.build.host", "-o", owner,
        "executive/test/grid_surface.c", "executive/lib/display/bitmap.c",
        "executive/lib/display/workstation.c",
    ], check=True)
    return owner


def receive(surface, count):
    # EOF or a stalled owner must never be mistaken for an empty report.
    data = b""
    while len(data) < count:
        if not select([surface.stdout], [], [], 5)[0]:
            surface.kill()
            raise TimeoutError("Missing grid report")
        chunk = os.read(surface.stdout.fileno(), count - len(data))
        if not chunk:
            raise ValueError("Surface rejected the reply or pixel check")
        data += chunk
    return data


def views(owner, sizes, enlarge, exchange):
    """Keep the same owner and backing pixels alive across every exchange."""
    width, height = sizes[0]
    args = [owner, str(width), str(height), str(int(enlarge))]
    args.extend(str(n) for size in sizes[1:] for n in size)
    results = []
    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as surface:
        for index in range(len(sizes)):
            # The two lengths and the scale are private to the host harness.
            # Only the observed report and reply cross the client boundary.
            count = receive(surface, 1)[0]
            if count not in (0, PAIR.size):
                raise ValueError(f"Unexpected grid report length {count}")
            report = receive(surface, count)
            reply = exchange(index, report)
            surface.stdin.write(bytes([len(reply)]) + reply)
            surface.stdin.flush()
            scale = receive(surface, 1)[0]
            if not report:
                if reply or scale:
                    raise ValueError("Unexpected reply without a grid")
                results.append(None)
                continue
            columns, rows = PAIR.unpack(report)
            x, y = PAIR.unpack(reply)
            if (x, y) != (columns - 1, rows - 1) or scale not in (1, 2):
                raise ValueError(f"GRID returned {x},{y} for {columns} by {rows} at {scale}x")
            results.append((columns, rows, scale))
        try:
            extra, _ = surface.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            surface.kill()
            raise
        if extra or surface.returncode:
            raise ValueError("Unexpected data or failed surface check")
    return results


def exercise(owner, width, height, enlarge, client):
    return views(owner, [(width, height)], enlarge,
                 lambda index, report: client(report) if report else b"")[0]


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

    def test_refuse_and_restore(self):
        def exchange(index, report):
            run = subprocess.run([self.client], input=report, capture_output=True, timeout=5)
            if VIEWS[index] == MINIMUM:
                self.assertEqual((report, run.returncode, run.stdout),
                                 (PAIR.pack(80, 25), 0, PAIR.pack(79, 24)))
            else:
                self.assertEqual((report, run.returncode, run.stdout), (b"", 2, b""))
            return run.stdout

        valid = (80, 25, 1)
        self.assertEqual(views(self.owner, VIEWS, False, exchange),
                         [valid, None, valid, None, valid])

    def test_refused_view_rejects_stale_reply(self):
        def replay(index, report):
            nonlocal previous
            if not index:
                previous = self.reply(report)
            return previous

        for size in ((639, 400), (640, 399)):
            previous = None
            with self.subTest(size=size), self.assertRaisesRegex(ValueError, "Surface rejected"):
                views(self.owner, (MINIMUM, size), False, replay)

    def test_invalid_view_is_not_a_refusal(self):
        # A view outside the allocation must stop the test before the
        # callback could recover from an apparent zero-length report.
        def exchange(index, report):
            self.assertEqual(index, 0)
            return self.reply(report)

        for size in ((641, 399), (639, 401)):
            with self.subTest(size=size), self.assertRaisesRegex(ValueError, "Surface rejected"):
                views(self.owner, (MINIMUM, size), False, exchange)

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
