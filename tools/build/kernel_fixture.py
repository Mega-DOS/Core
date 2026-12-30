"""tools/build/kernel_fixture.py | Check and save only the non-booting A2 example.

The single archive is a host test artifact. No firmware, monitor buffer
or live kernel consumes it. See docs/tools/build.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZipInfo

from tools.build import kernel_image
from tools.build.inspect_kernel import inspect
from tools.build.ports import BUILD, ROOT


# Fixed independently by Design #49, not learned from a candidate's own report.
EXAMPLE = "eb9761271869cb425ca852cf637f2cd3b72f81b5f57a023f02b03ecb3b0800ac"
MAPPED = "6403ee141fd1e0af0a8ad11f15a12e84c89be1093bb4214e9cad27edec86805f"


def compile_reader(folder):
    reader = folder.resolve() / "read-kernel"
    subprocess.run([sys.executable, "-B", "-m", "tools.build.host",
                    "microkernel/test/test_kernel_image.c", "microkernel/kernel_image.c",
                    "microkernel/placement.c", "-o", reader], cwd=ROOT, check=True)
    return reader


def read_kernel(reader, data, layout="q35", conflict="none", *, verbose=False):
    # Supply exactly this immutable string over a pipe. Hash it here and
    # hash the C reader's actual output, including the last page tail.
    run = subprocess.run([reader, layout, conflict], input=data, capture_output=True, cwd=ROOT)
    if run.returncode == 1:
        raise ValueError(run.stderr.decode().strip())
    run.check_returncode()
    if verbose:
        print(run.stderr.decode().strip())
    header, sep, pages = run.stdout.partition(b"\n")
    if not sep:
        raise RuntimeError("missing reader description")
    report = json.loads(header)
    report.update(sha256=sha256(data).hexdigest(), mapped_sha256=sha256(pages).hexdigest())
    return report, pages


def publish_example(reader, path):
    data, report, pages = kernel_image.example()
    if len(data) != 2560 or sha256(data).hexdigest() != EXAMPLE:
        raise ValueError("different file selection")
    if (report["entry"] != 0x401000 or report["stack"] != 16384
            or sha256(pages).hexdigest() != MAPPED):
        raise ValueError("different entry, bootstrap budget or mapped bytes")
    if inspect(data) != (report, pages):
        raise ValueError("offline inspection differs")
    for layout in ("q35", "q35-utm"):
        if read_kernel(reader, data, layout, verbose=True) != (report, pages):
            raise ValueError(f"{layout} placement differs")
    # Commit the file and matching evidence with one same-directory rename.
    # ZipInfo gives the fixture a fixed date and non-executable members.
    with TemporaryDirectory(dir=path.parent) as work:
        draft = Path(work) / "checked.zip"
        with ZipFile(draft, "x") as archive:
            archive.writestr(ZipInfo("example.pe"), data)
            archive.writestr(ZipInfo("layout.json"), json.dumps(report, indent=2, sort_keys=True))
        with ZipFile(draft) as archive:
            if archive.read("example.pe") != data or json.loads(archive.read("layout.json")) != report:
                raise ValueError("staged example differs")
        draft.replace(path)
    return report


if __name__ == "__main__":
    BUILD.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=BUILD) as work:
        result = publish_example(compile_reader(Path(work)), BUILD / "kernel-example.zip")
    print("Non-booting example only", result["sha256"], "mapped", result["mapped_sha256"])
