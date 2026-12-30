"""test/toolchain_capacity.py | Repeat the three Q35 boots with larger sources.

This experiment changes only the in-memory copies of admitted sources.
It never qualifies a new seed profile. See docs/test/toolchain.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from test.self_host import qualify
from test.toolchain import LOCK, TOOLS, identity, load, run

# Reproduce the original experiment, including the two one-byte crossings.
LENGTHS = {"CC": 72 * 1024, "AS": 32 * 1024 + 1, "LD": 16 * 1024 + 1}


def padded_sources(build, record):
    original = load(build, record)
    padded = {}
    for name, size in LENGTHS.items():
        if len(original[name]) >= size:
            raise ValueError(f"{name} no longer fits the padding experiment")
        padded[name] = original[name].rjust(size, b" ")
    record["original_sources"] = record["sources"]
    record["sources"] = {k: identity(v) for k, v in padded.items()}
    record["experiment"] = "Leading spaces only, unchanged Stage 0 product pins"
    return padded


if __name__ == "__main__":
    qualify("toolchain-capacity", "Q35 source capacity experiment", LOCK["revision"],
            {"apple": TOOLS}, LOCK["products"], padded_sources, run)
