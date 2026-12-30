"""test/self_host_as.py | Rebuild and replace AS and LD on Q35.

This focused qualification accepts one immutable Buildchain checkout and its
clean seed manifests. It does not expand the platform matrix. See
docs/test/self-host-as.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from hashlib import sha256

from test.compiler import COPY_AS, COPY_CC, COPY_LD
from test.guest.probes.toolchain import RETURN_29
from test.self_host import checked_source, historical

BUILDCHAIN = "ccedb1ddb3492273d9bbd87d0acd645d2b0e35ba"
TOOLS = {
    "CC": dict(COPY_CC, buildchain=BUILDCHAIN, bytes=45056,
               source_sha256="0173928c838ad7d5227cc7138cd8c49053180ed026ce5d706671f04b7bd0ddc7",
               sha256="b856697b05df4ac8e036ea5c919eb47c331af7defb56766f9ee6ef595a371fd5"),
    "AS": dict(COPY_AS, buildchain=BUILDCHAIN, bytes=15360,
               source_sha256="b51d14f85ebc153d849fac3111d50d14e36ef0328bae12e10c37f93c14ddd5c3",
               sha256="8d783c7bb2129cefde369b18b269d9504f1df26a5ec95fc19b6a444d4fe4bab3"),
    "LD": dict(COPY_LD, buildchain=BUILDCHAIN,
               source_sha256="63d0e11a4697a261386fcfed8ff3cd6473d7ea75d6b523d83b92ba5a3dc4bffe",
               sha256="fdfca1eb5a66aa7852abcd3915f1cc95ee7f133dead89cc6e48bffa0e56f941f"),
}
SOURCE = {"bytes": 27373,
          "sha256": "99f502231cb7abdc2bdd55b0d8f3a91d2d46e3f6d8c3d6fd57bfad0061663463"}
ORDINARY = {"bytes": 24493, "sha256": TOOLS["AS"]["source_sha256"]}
LINKER_SOURCE = {"bytes": 15673,
                 "sha256": "ea63d3a0f02ab4df6916b20f1aa7da282fdcbe3e4a9b006d4b26fd4936da6739"}
SECOND = RETURN_29
EXPECTED = {
    "as_assembly": {"bytes": 178276,
                    "sha256": "8436af7b105a4476f6c4ed27106cebf23cc411b9efe4ba847a486362f0f3d3ff"},
    "as_object": {"bytes": 42102,
                  "sha256": "fa49ba5210e9d4caca0bb0cad8a05d88e71ef04f83eb2990db6e67342a752b98"},
    "new_as": {"bytes": 37376,
               "sha256": "a75c6e1603e7a16e762c65aea6e816cca102747edf2292e5c954c6b90e2b217e"},
    "ld_assembly": {"bytes": 90089,
                    "sha256": "ec01251dd0e604e1a3cbcff545b4e079ff773ca88a590d1e91591e74c642ca67"},
    "ld_object": {"bytes": 20319,
                  "sha256": "377dabaffca5d7d015b5a24dd403a0aeeca6dd2b49c64cfa360662f98fe7a14f"},
    "new_ld": {"bytes": 19456,
               "sha256": "c9116cdd52edb295be0bb505e93aecb525de245bab996662cd6f9a732018d7ef"},
    "second_object": {"bytes": 159,
                      "sha256": "7259240956a4d639ddc1fc9c27189f6c1b99c08ea985c4a92a68c4032d898a39"},
    "second_image": {"bytes": 1024,
                     "sha256": "24f40a83f11b9cbd1d753c28eaa4a1aa9a5b910081af0e7f00affaccb418d21b"},
}
APPLE_HASHES = {
    "CC": "8caf0d76980b4a83a424fa6d83d4540a220f8526a162a6ad1007c50c05f753de",
    "AS": "7c88c155d6f2cb660507223e2b12ac574c64482559684ca9543f1abbe572b94c",
    "LD": "62939cb7039081f213eff901d4b29072dc72766c1b90e16790181ac274e93f13"
}


def load(build, record):
    ordinary = checked_source(build / "experiments/as/as.c", ORDINARY,
                              "ordinary AS source")
    source = checked_source(build / "experiments/as/bootstrap.c", SOURCE,
                            "bootstrap AS source")
    linker_source = checked_source(build / "experiments/ld/bootstrap.c", LINKER_SOURCE,
                                   "bootstrap LD source")
    record["ordinary_source"] = dict(ORDINARY)
    record["source"] = dict(SOURCE)
    record["linker_source"] = dict(LINKER_SOURCE)
    record["second_source"] = {"bytes": len(SECOND), "sha256": sha256(SECOND).hexdigest()}
    return ordinary, source, linker_source, SECOND


def main():
    from test.q35.execution.check_self_host_as import observe
    success = dict(assembler_rebuilt=True, linker_rebuilt=True)
    historical("as", "self-hosted AS and LD", BUILDCHAIN, TOOLS, APPLE_HASHES,
               EXPECTED, load, observe, success)


if __name__ == "__main__":
    main()
