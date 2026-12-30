"""test/self_host_cc.py | Prove CC, AS and LD form a seed-free Q35 toolset.

This focused qualification accepts one immutable Buildchain checkout and its
clean seed manifests. It does not expand the platform matrix. See
docs/test/self-host-cc.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from hashlib import sha256

from test.compiler import COPY_AS, COPY_CC, COPY_LD
from test.guest.probes.toolchain import PROMOTIONS
from test.self_host import checked_source, historical

BUILDCHAIN = "3c238e348bfd9e9027391e9fc46f0d7d08839b63"
TOOLS = {
    "CC": dict(COPY_CC, buildchain=BUILDCHAIN, bytes=47104,
               source_sha256="865085d701ab8d8664d2c45162de037e51f74a01eec6e750f39b4be13bcf1e04",
               sha256="212e1bd9da0b7bd31cb214087a49db47964842602533dfdf7e10012b63a3e478"),
    "AS": dict(COPY_AS, buildchain=BUILDCHAIN, bytes=15360,
               source_sha256="bb2bdb188dfff6fdc1478bf4245d25514f73685375ae60c61feb3b51fca58752",
               sha256="9a684d65b3434ff2e71643d47537423665c73ec8ff9d69e972388f76b0d89cb0"),
    "LD": dict(COPY_LD, buildchain=BUILDCHAIN, bytes=8704,
               source_sha256="782aa81cab740004c0894b2260d020f8bc190f8aec1d48158e5366af707c0f56",
               sha256="32fbdb190cd6f4583ce038cbd0e2cb71035ef29ff114faa0d2c246ce7a29e519"),
}
SOURCES = {
    "cc": {"bytes": 64005,
           "sha256": "4e7e8737cc8cfd7a1c117c4d7c3ed402f8f64f7c360a6ad97bc15cbaefee3623"},
    "ordinary_cc": {"bytes": 61176, "sha256": TOOLS["CC"]["source_sha256"]},
    "as": {"bytes": 28336,
           "sha256": "788a8d258c6ca048fb198764ef142fb4a3e14afa1b4a8b2fe5244f0912863f39"},
    "ld": {"bytes": 15674,
           "sha256": "0b879f03e1f465abffb0743fa87c8a4f2f03380a3779711c96683ad1ccc10742"},
}
SECOND = PROMOTIONS
EXPECTED = {
    "cc_assembly": {"bytes": 426345,
                    "sha256": "9dd3e37b896dc23359f781e860c5e9f32524074dcc03e345e19b0bc92657e177"},
    "cc_object": {"bytes": 98880,
                  "sha256": "e0fc60db18ac6f3a044da94e79d5ade6c153ffa57c3231b7b510322c1ec29554"},
    "new_cc": {"bytes": 79872,
               "sha256": "79a572c5fc19bbd708aa5453888aa43dafa2bdadcd472fa5d26caaf05124b5ca"},
    "as_assembly": {"bytes": 173553,
                    "sha256": "c56d623752d508bc1a5f695dec68c0becb5315b213efdfebfed79ed6c9b30b94"},
    "as_object": {"bytes": 39060,
                  "sha256": "ca2013bc760f101fa5e7d3f1da905e0cee56a556f11529be90f16917533873e8"},
    "new_as": {"bytes": 34816,
               "sha256": "0d710e901fedd7c52b5e0fafe780ea34a44e3e8d069505ab9d5e455c3dd6b6d3"},
    "ld_assembly": {"bytes": 85030,
                    "sha256": "546515c7e1994933bc4911126a988c759ad0f72bbad3bff77823f37b88d87ea7"},
    "ld_object": {"bytes": 18594,
                  "sha256": "3eac04b694f55fb6eeeba204d3880fc536aa337756ab653e6c4c74d5a22f3bee"},
    "new_ld": {"bytes": 17408,
               "sha256": "e1c7b7f73b090468ed5a3638202d7aeee902a4f52dad5681194d0a252aab33ac"},
    "second_assembly": {"bytes": 2318,
                       "sha256": "ef123b04305eee794cd7f532308d0adca9c99ec71f8b526cc88a0940fb9a2160"},
    "second_object": {"bytes": 689,
                     "sha256": "f7042a990369cca2c2428d003a006de76d3cb6544444cc279605ec9421c771d6"},
    "second_image": {"bytes": 1536,
                    "sha256": "9de57c2e770919817b15408711f8a549c39ad4a8dcb6e97dfc1ea435cf003574"},
}
APPLE_HASHES = {
    "CC": "84ff9e668b38dfce10dac41bd4d23d09adbb66a4ed95d785c4a923417d213a2f",
    "AS": "5cf814b539951d07c3decddc986e6eb996928ffc01ed6728613cfa27ea695a52",
    "LD": "c59741a44caf2b54e1cdc5da8f14db7103cd662c3867edd1b487e5d97f419c36"
}


def load(build, record):
    paths = {"ordinary_cc": build / "experiments/ccstream/cc.c",
             "cc": build / "experiments/ccstream/bootstrap.c",
             "as": build / "experiments/as/bootstrap.c",
             "ld": build / "experiments/ld/bootstrap.c"}
    sources = {name: checked_source(path, SOURCES[name], name + " source")
               for name, path in paths.items()}
    record["sources"] = {name: dict(pin) for name, pin in SOURCES.items()}
    record["second_source"] = {"bytes": len(SECOND), "sha256": sha256(SECOND).hexdigest()}
    return sources, SECOND


def main():
    from test.q35.execution.check_self_host_cc import observe
    success = dict(compiler_rebuilt=True, assembler_rebuilt=True, linker_rebuilt=True,
                   seeds_removed=True)
    historical("cc", "seed-free CC, AS and LD", BUILDCHAIN, TOOLS, APPLE_HASHES,
               EXPECTED, load, observe, success)


if __name__ == "__main__":
    main()
