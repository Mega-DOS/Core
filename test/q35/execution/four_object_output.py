"""test/q35/execution/four_object_output.py | Verify four-member evidence.

Inspect captured COM1 writes independently of the driver and check the
guest products after execution. See monitor/docs/operator.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from hashlib import sha256
from struct import pack

from monitor.tools.artifacts import ACK, CHUNK, frame, packets
from test.guest.probes.four_objects import PADDING, SOURCES
from test.q35.startup.check_guest import require
from tools.build.program import _image

# Host AS at ba70dc1, for comparison only. No object goes on the wire.
DIGESTS = {
    "A": "20b8b478140989247fb1131a762f4b900c21bcccc11c1f546e70629a059fb014",
    "H": "b0e5699edeafe07fd980523500ee0a83596de18b2d77cffd4b0ba1bbeea0fd16",
    "D": "fc73ce2ac7013c1df14cffa2f0a8d2fc3ebf912620fe4c220a985e18110dd8b7",
    "G": "be5d5f202f4217ec2163921730a0e391e52bc2231261de9c7e983ba2268e2329",
    "E": "4b27918f67371669986c057ac3cc741180b6046cdf23b89aa7fe7d058754eb0a",
    "M": "d17648283a8e108588510f30abeb2fcdbed71fc49a452d1d577764693e0c4588",
    "L": "5091f9262be0a78cf786478036174bc506114fe66dfadb654d6dd7721c1410c2",
    "F": "5d8811a2507540502c4d144c18c259e2782f0b34b81d1260bbf7d4a7602a1efa",
    "O": "a0cfe38ff0fe688b2daf4e5df6135988b510770b3911313d120499969e653e46",
}


def check_member(name, data):
    require(sha256(data).hexdigest() == DIGESTS[name], f"Unexpected guest object {name}")


def image_bytes(order):
    """Manual encoding in LD layout order, independent of input order."""
    require(order in ("AHDG", "GDHA", "AHDE", "FHDG"), "Unknown link")
    # Entry -> program_main (52) -> helper (20) -> draw (36) -> glyph (12).
    code = (bytes.fromhex("e8 2f000000 cd80 0f0b cccccc 48c7c0")
            + pack("<i", 38 if order.endswith("E") else 37)
            + bytes.fromhex("c3 55 4889e5 e8 07000000 4883c003 c9 c3 00 "
                            "55 4889e5 e8 dfffffff 4883c002 c9 c3 00 "
                            "55 4889e5 e8 d7ffffff c9 c3"))
    # helper+8, glyph+1 and the caller's private BSS cell. Padding grows
    # .data from one page to 32. All four section permissions are checked.
    large = order == "FHDG"
    data = pack("<QQ", 0x4000100d, 0x40023000 if large else 0x40004000)
    if large:
        data += bytes(PADDING)
    return _image([(b".text", code, len(code), 0x60000020),
                   (b".rdata", pack("<Q", 0x4000101c), 8, 0x40000040),
                   (b".data", data, len(data), 0xc0000040),
                   (b".bss", b"", 3, 0xc0000080)], 4096, 16384)


def wire_steps(tools):
    """Expected COM1 commands and binary tails, independent of the live driver."""
    steps = []
    sizes = {"A": 380, "H": 197, "D": 255, "G": 162, "E": 162, "M": 162,
             "L": 146, "F": 380 + PADDING, "O": 381 + PADDING}

    def lines(*commands):
        steps.extend((line, b"") for line in commands)

    def upload(name, data):
        lines(f"create {name} {len(data)}")
        if len(data) > CHUNK:
            steps.append((f"load {name} frames", b"".join(packets(data))))
        else:
            steps.append((f"load {name}", frame(data)))

    def export(name, length, verb="save"):
        # One ACK per data chunk, then one for the checksum and one to finish.
        chunks = (length + CHUNK - 1) // CHUNK
        steps.append((f"{verb} {name} frames", ACK * (chunks + 2)))

    def run(args):
        lines("buffers", "run " + args, "status", "status")

    def refuse(line):
        lines("buffers", line, "buffers")
        run("GOOD")

    def assemble(k):
        upload(k+".S", SOURCES[k])
        capacity = "128K" if k in "FO" else "4K"
        lines(f"create {k} {capacity}", f"create {k}LOG 512")
        run(f"AS {k}.S {k} {k}LOG")
        lines(f"drop {k}.S")

    def member(k):
        export(k, sizes[k])
        export(k+"LOG", len(b"assembled\r\n"))
        lines(f"drop {k}LOG")

    def trial(order, *, fresh=None, error=None):
        capacity = 131072 if order == "FHDG" else 1018
        size = 132608 if order == "FHDG" else 2560
        short = error == "output full"
        lines(f"create PACK {capacity}", "objects PACK " + " ".join(order),
              f"create OUT {size - int(short)}", "create LOG 512")
        run("LD PACK OUT LOG")
        if not error:
            run("OUT")
        if fresh:
            member(fresh)
        export("PACK", 24 + sum(sizes[k] for k in order))
        export("LOG", len(error or "linked") + 2)
        if error:
            lines("save OUT", "run LD OUT")
            export("OUT", size - 1 if short else 0, "dump")
        else:
            export("OUT", size)
        lines("drop PACK", "drop LOG")
        if error:
            run("GOOD")
            lines("create PACK 4K")
            refuse("objects PACK A H D OUT")
            lines("drop PACK")
        lines("drop OUT")

    # Boot and both exits precede any inspection of a guest product.
    lines("status", "buffers")
    for name in ("AS", "LD"):
        upload(name, tools[name])
    for k in "AHDG":
        assemble(k)
    links = (("PACK", "A H D G", "GOOD", "LDLOG"), ("REV", "G D H A", "BACK", "REVLOG"))
    for name, order, image, log in links:
        lines(f"create {name} 1018", f"objects {name} {order}", f"create {image} 2560",
              f"create {log} 512")
        run(f"LD {name} {image} {log}")
        run(image)
    for k in "AHDG":
        member(k)
    for name, _, image, log in links:
        export(name, 1018)
        export(log, len(b"linked\r\n"))
        export(image, 2560)
        lines("drop "+name, "drop "+log)
    lines("drop BACK", "buffers", "create PACK 1017")
    for line in ("objects PACK", "objects PACK A", "objects PACK A H D G EXTRA",
                 "run GOOD - - - EXTRA", "objects NONE A H D G", "objects PACK A H D NONE",
                 "objects PACK A H D A", "objects PACK A H D PACK", "objects GOOD A H D G",
                 "objects PACK A H D G"):
        refuse(line)

    # Reserve all 512 pool pages. A, H, D, G, GOOD and PACK use six.
    tool_pages = sum((len(tools[k]) + 4095) // 4096 for k in ("AS", "LD"))
    free = (512 - tool_pages - 6) * 4096
    lines("drop PACK", "create PACK 1018", "buffers", f"create FILL {free}", "buffers")
    refuse("create EXTRA 1")
    lines("objects PACK A H D G")
    export("PACK", 1018)
    lines("drop PACK", "drop FILL")
    for k in "EMLFO":
        assemble(k)
        if k == "E":
            trial("AHDE", fresh=k)
            trial("AHGE", error="duplicate definition input 4 and input 3 glyph")
        elif k == "M":
            trial("AHDM", fresh=k, error="unresolved symbol input 3 OBJECT .text+5 glyph")
        elif k == "L":
            trial("AHDL", fresh=k, error="program ABI input 4")
        elif k == "F":
            trial("FHDG", fresh=k)
        else:
            lines("create PACK 128K")
            refuse("objects PACK O H D G")
            member(k)
            lines("drop PACK")
        export(k, sizes[k])
        lines("drop "+k)

    trial("AHDG", error="output full")
    trial("AHDG")
    run("GOOD")
    lines("buffers")
    for k in "AHDG":
        export(k, sizes[k])
    export("GOOD", 2560)
    lines("drop AS", "drop LD", "drop A", "drop H", "drop D", "drop G", "drop GOOD",
          "status", "buffers")
    return steps


def check_wire(data, tools):
    """Check every byte, including the post-refusal retry and final balances."""
    cursor = 0
    operations = []
    for line, tail in wire_steps(tools):
        command = line.encode("ascii") + b"\r\n"
        require(data.startswith(command, cursor), f"Expected {line} at byte {cursor}")
        cursor += len(command)
        require(data.startswith(tail, cursor), f"Wrong transfer for {line} at byte {cursor}")
        cursor += len(tail)
        if line not in ("status", "buffers"):
            operations.append(line)
    require(cursor == len(data), f"Trailing COM1 input at byte {cursor}")
    return operations
