"""test/native_four.py | Run the four-member collection proof on Q35.

Use the clean Buildchain #30 checkout and Apple tools. See
monitor/docs/operator.md. Mega-DOS contributors and OpenAI Codex. MIT.
"""

from test.native_objects import TOOLS as PREVIOUS
from test.q35.execution.check_four_objects import observe
from test.self_host import qualify
from tools.qemu.q35 import STANDARD_VGA, guest

REVISION = "ba70dc12cae6e768bca58ce7ad8830a08ce5cf11"
TOOLS = {
    "AS": dict(PREVIOUS["AS"], buildchain=REVISION),
    "LD": dict(PREVIOUS["LD"], buildchain=REVISION,
               source_sha256="18d5810bc945b2a84dcf86ba4bdc7e6944445cb74488cb4689b3023a029405fb",
               sha256="11ae5e7e65ae5d113079f6d6a31507103b33fcf78a180398bfa578679d3719ec"),
}


def run(machine, disk, folder, images, sources, record):
    with guest(*machine, disk, extra=STANDARD_VGA, evidence_dir=folder) as port:
        observe(port, folder, images, record)


if __name__ == "__main__":
    qualify("four-objects", "Four guest objects", REVISION, {"apple": TOOLS},
            {"forward": 42, "reverse": 42, "edited": 43}, lambda build, record: None, run)
