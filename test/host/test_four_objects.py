"""test/host/test_four_objects.py | Reject false four-object handoffs.

See monitor/docs/operator.md. Mega-DOS contributors and OpenAI Codex. MIT.
"""

from hashlib import sha256
from pathlib import Path
from struct import pack, unpack_from
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from monitor.tools.artifacts import ACK, CHUNK, frame, packets
from test.guest.probes.four_objects import LIMIT, PADDING, SOURCES
from test.q35.execution.check_four_objects import capture
from test.q35.execution.four_object_output import check_member, check_wire, image_bytes, wire_steps
from test.q35.execution.object_output import check_collection, object_bytes
from tools.build.ports import CPUS, check_program


def upload(name, data):
    large = len(data) > CHUNK
    suffix = " frames" if large else ""
    header = f"create {name} {len(data)}\r\nload {name}{suffix}\r\n".encode()
    return header + (b"".join(packets(data)) if large else frame(data))


class FourObjects(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tools = {"AS": b"A"*15872, "LD": b"L"*11264}
        cls.steps = wire_steps(cls.tools)
        cls.wire = b"".join(line.encode()+b"\r\n"+tail for line, tail in cls.steps)

    def test_wire(self):
        # Independent reference from both live recordings, replacing just
        # the two tool packet streams with same-size A and L fixtures.
        wire = self.wire
        self.assertEqual(sha256(wire).hexdigest(),
                         "e401864b92b8e8e6bc3ac2177328d164aea2eebc7cd8a71c7d6f57d73d280ccd")
        self.assertEqual(len(self.steps), 445)
        self.assertEqual(len(check_wire(wire, self.tools)), 273)
        for bad in (wire[:-1], wire.replace(b"run BACK\r\n", b""),
                    wire.replace(b"G D H A", b"A H D G"),
                    wire.replace(b"objects REV", b"drop H\r\nobjects REV"),
                    wire.replace(b"objects PACK A H D E", b"objects PACK A H D G"),
                    wire.replace(b"objects PACK F", b"save F frames\r\n"+ACK*34+b"objects PACK F"),
                    wire + b"run AS A.S A ALOG\r\n",
                    wire.replace(b"objects PACK", b"save G frames\r\n"+ACK*3+b"objects PACK"),
                    wire.replace(b"load AS frames", b"load OBJECT frames"),
                    wire.replace(b"A"*200, b"B"*200), wire.replace(b"$37", b"$39"),
                    wire.replace(upload("A.S", SOURCES["A"]), upload("A.S", object_bytes("A"))),
                    wire + upload("PACK", b"MDL0"), wire + upload("G.S", SOURCES["G"]),
                    wire + b"put OUT 55\r\n", wire + ACK, wire + b"load A\r\n"):
            with self.assertRaises(RuntimeError):
                check_wire(bad, self.tools)

    def test_every_command_and_ack(self):
        cursor = exports = 0
        for line, tail in self.steps:
            end = cursor + len(line) + 2 + len(tail)
            with self.subTest(line=line, offset=cursor):
                with self.assertRaises(RuntimeError):
                    check_wire(self.wire[:cursor] + self.wire[end:], self.tools)
                if line.startswith(("save ", "dump ")) and line.endswith(" frames"):
                    exports += 1
                    for change in (-1, 1):
                        bad = self.wire[:end-len(tail)] + ACK*(len(tail)+change) + self.wire[end:]
                        with self.assertRaises(RuntimeError):
                            check_wire(bad, self.tools)
            cursor = end
        self.assertEqual(exports, 56)

    def test_closed_capture(self):
        wire = self.wire
        sent = bytearray()
        port = Mock()
        port.write.side_effect = sent.extend
        record = {}
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"inputs.tx"
            with capture(port, path, self.tools, record):
                port.write(wire[:1234])
                port.write(wire[1234:])
            self.assertEqual(path.read_bytes(), sent)
        self.assertEqual(record["sent"], {"bytes": 34371, "sha256": sha256(sent).hexdigest()})
        self.assertEqual(record["sent"], record["wire"])
        self.assertEqual(len(record["operations"]), 273)

    def test_changes_after_close(self):
        wire = self.wire
        overflow = b"objects PACK O H D G\r\n"
        retry = wire.rindex(b"create PACK 1018\r\n")
        resume = wire.rindex(b"buffers\r\nrun GOOD\r\n")
        save = b"save A frames\r\n"
        changes = {"truncated": wire[:wire.index(overflow)+len(overflow)],
                   "equal length": wire.replace(b"drop GOOD", b"drop VOID"),
                   "retry": wire[:retry]+wire[resume:],
                   "last reads": wire[:-len(b"status\r\nbuffers\r\n")],
                   "missing ACK": wire.replace(save+ACK, save, 1),
                   "extra ACK": wire.replace(save, save+ACK, 1)}
        with TemporaryDirectory() as tmp:
            for name, bad in changes.items():
                with self.subTest(case=name):
                    with self.assertRaises(RuntimeError):
                        check_wire(bad, self.tools)
                    port, record = Mock(), {}
                    port.write.return_value = None
                    with patch.object(Path, "read_bytes", return_value=bad):
                        with self.assertRaisesRegex(RuntimeError, "Closed trace differs"):
                            with capture(port, Path(tmp)/name, self.tools, record):
                                port.write(wire)
                    self.assertEqual(record["sent"]["sha256"], sha256(wire).hexdigest())
                    self.assertNotIn("wire", record)
                    self.assertNotIn("operations", record)

    def test_replaced_with_intact_recording(self):
        # A previously valid capture cannot stand in for different writes.
        altered = self.wire.replace(b"drop GOOD", b"drop VOID")
        port, record = Mock(), {}
        port.write.return_value = None
        with TemporaryDirectory() as tmp, patch.object(Path, "read_bytes", return_value=self.wire):
            with self.assertRaisesRegex(RuntimeError, "Closed trace differs"):
                with capture(port, Path(tmp)/"inputs.tx", self.tools, record):
                    port.write(altered)
        self.assertEqual(record["sent"]["sha256"], sha256(altered).hexdigest())
        self.assertNotIn("wire", record)

    def test_short_writes(self):
        for message, sent, stored in (("Short COM1", 2, 3), ("Short trace", None, 2)):
            with self.subTest(message=message), TemporaryDirectory() as tmp, patch.object(Path, "open") as opened:
                port = Mock()
                port.write.return_value = sent
                opened.return_value.__enter__.return_value.write.return_value = stored
                with self.assertRaisesRegex(RuntimeError, message):
                    with capture(port, Path(tmp)/"inputs.tx", self.tools, {}):
                        port.write(b"abc")

    def test_framing(self):
        parts = (bytes(380+PADDING), b"h"*197, b"d"*255, b"g"*162)
        data = b"MDL0" + pack("<I", 4) + b"".join(pack("<I", len(x))+x for x in parts)
        self.assertEqual(len(data), LIMIT)
        check_collection(data, parts)
        over = data[:-166] + pack("<I", 163) + parts[-1] + b"g"
        for wire, members in ((over, parts[:-1]+(b"g"*163,)), (data, parts[::-1]),
                              (data[:-1], parts), (data[:4]+pack("<I", 3)+data[8:], parts),
                              (data[:-1]+b"x", parts)):
            with self.assertRaises(RuntimeError):
                check_collection(wire, members)
        with self.assertRaises(RuntimeError):
            check_member("A", object_bytes("A"))

    def test_calls_and_edit(self):
        for order, length in (("AHDG", 2560), ("GDHA", 2560), ("AHDE", 2560), ("FHDG", 132608)):
            data = image_bytes(order)
            check_program(data, CPUS["x86_64"], Path(order))
            self.assertEqual(len(data), length)
            for site, dest in ((0, 52), (56, 20), (24, 36), (40, 12)):
                opcode, offset = unpack_from("<Bi", data, 1024+site)
                self.assertEqual((opcode, site+5+offset), (0xe8, dest))
            self.assertEqual(unpack_from("<I", data, 1039)[0]+2+3, 43 if order == "AHDE" else 42)
        original = image_bytes("AHDG")
        self.assertEqual(original, image_bytes("GDHA"))
        self.assertEqual(sha256(original).hexdigest(),
                         "60f47ceba37e4eb8ce62e54a460b21c22626c42ea38b02ea9b0664f388c99185")
        self.assertEqual(image_bytes("AHDE"), original[:1039] + b"\x26" + original[1040:])


if __name__ == "__main__":
    unittest.main()
