"""test/self_host_ld.py | Prove a rebuilt LD replaces its seed on Q35.

This focused qualification accepts one immutable Buildchain checkout and its
clean seed manifests. It does not expand the platform matrix. See
docs/test/self-host-ld.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from hashlib import sha256

from test.compiler import COPY_AS, COPY_CC, COPY_LD
from test.guest.probes.toolchain import RETURN_29
from test.self_host import checked_source, historical

BUILDCHAIN = "2ca943dfaa8cac21e0f83c3fe814b934739af28c"
TOOLS = {
    "CC": dict(COPY_CC, buildchain=BUILDCHAIN, bytes=45056,
               source_sha256="78c465fe6fe13190377fece29832b62f4a69cafbf224f8610ada5d42a5833c53",
               sha256="f4d046b041f833404b2ce84d72c0846011a6fdc4accecd19b588eba2ff990c24"),
    "AS": dict(COPY_AS, buildchain=BUILDCHAIN, bytes=15360,
               source_sha256="65d195c365c04892f4a7b317c50996660f46dadecb2a92140232f7b77a5ce1c8",
               sha256="8da56a9e2ddaa1e555e883c48e6541a53fcbc61e0ca7a5e6c8b7a4bf015f4651"),
    "LD": dict(COPY_LD, buildchain=BUILDCHAIN,
               source_sha256="63d0e11a4697a261386fcfed8ff3cd6473d7ea75d6b523d83b92ba5a3dc4bffe",
               sha256="fdfca1eb5a66aa7852abcd3915f1cc95ee7f133dead89cc6e48bffa0e56f941f"),
}
SOURCE = {"bytes": 15673,
          "sha256": "ea63d3a0f02ab4df6916b20f1aa7da282fdcbe3e4a9b006d4b26fd4936da6739"}
ORDINARY = {"bytes": 14736, "sha256": TOOLS["LD"]["source_sha256"]}
SECOND = RETURN_29
EXPECTED = {
    "assembly": {"bytes": 90089,
                 "sha256": "ec01251dd0e604e1a3cbcff545b4e079ff773ca88a590d1e91591e74c642ca67"},
    "object": {"bytes": 20319,
               "sha256": "377dabaffca5d7d015b5a24dd403a0aeeca6dd2b49c64cfa360662f98fe7a14f"},
    "replacement": {"bytes": 19456,
                    "sha256": "c9116cdd52edb295be0bb505e93aecb525de245bab996662cd6f9a732018d7ef"},
    "second_object": {"bytes": 159,
                      "sha256": "7259240956a4d639ddc1fc9c27189f6c1b99c08ea985c4a92a68c4032d898a39"},
    "second_image": {"bytes": 1024,
                     "sha256": "24f40a83f11b9cbd1d753c28eaa4a1aa9a5b910081af0e7f00affaccb418d21b"},
}
APPLE_HASHES = {
    "CC": "a114786812e247f0ec4306e90ddc6a5f94917696bfc6bf31ff59415df3e51406",
    "AS": "194663845ba52201c0f9841efef36a5b7f8d2351d729fa7529fc88c57fc18d5a",
    "LD": "62939cb7039081f213eff901d4b29072dc72766c1b90e16790181ac274e93f13"
}


def load(build, record):
    ordinary = checked_source(build / "experiments/ld/ld.c", ORDINARY, "ordinary LD source")
    source = checked_source(build / "experiments/ld/bootstrap.c", SOURCE, "bootstrap LD source")
    record["ordinary_source"] = dict(ORDINARY)
    record["source"] = dict(SOURCE)
    record["second_source"] = {"bytes": len(SECOND), "sha256": sha256(SECOND).hexdigest()}
    return ordinary, source, SECOND


def main():
    from test.q35.execution.check_self_host_ld import observe
    success = dict(full_linker_rebuilt=True)
    historical("ld", "self-hosted LD", BUILDCHAIN, TOOLS, APPLE_HASHES,
               EXPECTED, load, observe, success)


if __name__ == "__main__":
    main()
