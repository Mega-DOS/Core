"""test/native_objects.py | Qualify the private guest AS to LD handoff.

Use a clean pinned Buildchain with the Apple seed profile. See
monitor/docs/operator.md. Mega-DOS contributors and OpenAI Codex. MIT.
"""

from test.compiler import ASSEMBLER, LINKER
from test.q35.execution.check_objects import observe
from test.self_host import APPLE, qualify
from tools.qemu.q35 import STANDARD_VGA, guest

REVISION = "998bb9013b422e667546a3711dc32c5b04d800c2"
TOOLS = {
    "AS": dict(ASSEMBLER, **APPLE, buildchain=REVISION, bytes=15872,
               source_sha256="d4a4bdf0f5f2c42198c35332434be15e9ff9c207c2b01468ddc54b04f1f4e52f",
               sha256="5011e9933fa9bda52083310b051e6e1d4999055343216095a22bfd7483863c06"),
    "LD": dict(LINKER, **APPLE, buildchain=REVISION, bytes=11264,
               source_sha256="05b8a815ad948d4cc1a4cd317d72c6f9d41f1fd1699964c5a3d4160a8f7ef431",
               sha256="d3264efc0e9b77989f8e7491a875f28978badc1b0c5bfd7a99f9d9d7e00a8845"),
}


def run(machine, disk, folder, images, sources, record):
    with guest(*machine, disk, extra=STANDARD_VGA, evidence_dir=folder) as port:
        observe(port, folder, images, record)


if __name__ == "__main__":
    qualify("objects", "Guest object collection", REVISION, {"apple": TOOLS},
            {"pair": 42, "triple": 42, "edited": 43}, lambda build, record: None, run)
