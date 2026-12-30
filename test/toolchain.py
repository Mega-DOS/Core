"""test/toolchain.py | Qualify the corrected Stage 0 bridge on three clean boots.

Inputs and products are pinned independently of the running guest.
See docs/test/toolchain.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

import json
from pathlib import Path

from test.compiler import COPY_AS, COPY_CC, COPY_LD
from test.guest.probes.toolchain import PROGRAMS
from test.q35.execution.check_toolchain import observe
from test.q35.execution.toolchain import checked, identity
from test.q35.startup.check_guest import require
from test.regression import save
from test.self_host import APPLE, checked_source, qualify
from tools.qemu.q35 import STANDARD_VGA, guest

LOCK = json.loads(Path(__file__).with_suffix(".json").read_text())
TOOLS = {name: dict(base, **APPLE, **LOCK["seeds"][name], buildchain=LOCK["revision"])
         for name, base in (("CC", COPY_CC), ("AS", COPY_AS), ("LD", COPY_LD))}


def load(build, record):
    sources = {}
    for name, tool in TOOLS.items():
        source = build / "experiments" / tool["experiment"] / "bootstrap.c"
        sources[name] = checked_source(source, LOCK["sources"][name], name)
    record["sources"] = LOCK["sources"]
    require(set(LOCK["programs"]) == set(PROGRAMS), "Wrong program list")
    for name, (data, _) in PROGRAMS.items():
        checked(data, LOCK["programs"][name], name)
    return sources


def run(machine, disk, folder, images, sources, record):
    record["generations"] = []
    for number in (1, 2, 3):
        location = folder / f"generation-{number}"
        location.mkdir()
        row = dict(generation=number, inputs={k: identity(v) for k, v in images.items()})
        record["generations"].append(row)
        save(folder, record, "pending")
        with guest(*machine, disk, extra=STANDARD_VGA, evidence_dir=location) as port:
            images = observe(port, location, number, images, sources, LOCK["products"], row)
        expected = set(TOOLS) | {"replacement-" + name for name in PROGRAMS}
        if number == 1:
            expected.update("seed-" + name for name in PROGRAMS)
        require(set(row["builds"]) == expected, f"Incomplete generation {number}")
        print("Generation", number, "passed, peak owned frames", row["final"]["peak"])
        if number == 3:
            # Check the actual repeat products as well as the independent host pins.
            for name in row["builds"]:
                for suffix in ("s", "obj", "exe"):
                    path = Path(name) / ("unit." + suffix)
                    require((location / path).read_bytes() ==
                            (folder / "generation-2" / path).read_bytes(),
                            f"Repeat changed {path}")
            record["repeat_products"] = 3 * len(row["builds"])
            record["repeat_identical"] = True
        row["complete"] = True


def main():
    qualify("toolchain", "Stage 0 clean rebuilds", LOCK["revision"], {"apple": TOOLS},
            LOCK["products"], load, run)


if __name__ == "__main__":
    main()
