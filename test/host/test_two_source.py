"""test/host/test_two_source.py | Reject misleading two-source C evidence.

The checkout refusal test needs Git and a Core worktree. No emulator is
needed. See docs/test/two-source.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from struct import unpack_from
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from monitor.tools.artifacts import frame
from test.guest.probes.two_source import REFUSALS, SOURCES
from test.q35.execution.check_two_source import WINDOWS, check_transcript
from test.q35.execution.toolchain import identity
from test.q35.execution.two_source_output import (assembly, check_image, check_unit,
                                                  image_bytes, object_bytes)
from test.two_source import REVISION, TOOLS, admit, check_fresh, compare, product_names

LOADS = b"READY LOAD FRAMES\r\n"*6 + b"READY LOAD\r\n"*6
REPLY = b"Running\r\nUser CS 33  exit 42\r\n*"


def wire(inputs, commands):
    data = b"".join(f"create {k}.C {len(SOURCES[k])}\r\nload {k}.C\r\n".encode() + frame(SOURCES[k])
                    for k in inputs)
    for line in commands:
        if line.startswith("run "):
            line = "buffers\r\n" + line + "\r\nstatus\r\nstatus"
        data += line.encode() + b"\r\n"
    return data


class TwoSource(unittest.TestCase):
    def test_only_sources_before_both_exits(self):
        first = wire("AH", [
            "create A.S 264", "create A.CL 512", "create A.O 241", "create A.AL 512",
            "run NATIVE A.C A.S A.CL", "run AS A.S A.O A.AL",
            "create H.S 252", "create H.CL 512", "create H.O 196", "create H.AL 512",
            "run NATIVE H.C H.S H.CL", "run AS H.S H.O H.AL",
            "create PACK 453", "objects PACK A.O H.O", "create GOOD 1024", "create LOG 512",
            "run LD PACK GOOD LOG", "run GOOD"])
        edit = wire("D", [
            "create D.S 252", "create D.CL 512", "create D.O 196", "create D.AL 512",
            "run NATIVE D.C D.S D.CL", "run AS D.S D.O D.AL",
            "create PACK 453", "objects PACK A.O D.O", "create EDIT 1024", "create LOG 512",
            "run LD PACK EDIT LOG", "run EDIT", "run GOOD"])
        for label, data in (("first", first), ("edit", edit)):
            check_transcript(label, data)
            for extra in (b"save A.O", b"load PACK", b"put PACK FF", b"exam A.O 0", b"load GOOD"):
                with self.assertRaises(RuntimeError):
                    check_transcript(label, data.replace(b"objects", extra + b"\r\nobjects"))
            for wrong in (data[:-1], data.replace(b"program", b"driver"), data + b"\0",
                          data.replace(b"objects", b"save"), data.replace(b"NATIVE", b"CC"),
                          data.replace(b"run AS", b"load"), data.replace(b"run LD", b"run AS")):
                with self.assertRaises(RuntimeError):
                    check_transcript(label, wrong)
        with self.assertRaises(RuntimeError):
            check_transcript("edit", first)
        with self.assertRaises(RuntimeError):
            check_transcript("edit", wire("AD", WINDOWS["edit"][1]))

    def test_call_and_helper_edit(self):
        a, h, d = (object_bytes(k) for k in "AHD")
        self.assertEqual((len(a), len(h), len(d)), (241, 196, 196))
        self.assertEqual(unpack_from("<IIH", a, 178), (30, 1, 4))
        self.assertEqual(sha256(a).hexdigest(),
                         "f52e115a444be879592373201de794bc67d7d55eed3e6cdc977dcec845024198")
        images = image_bytes(1), image_bytes(2)
        for before, after, offset in ((SOURCES["H"], SOURCES["D"], 62), (h, d, 126), (*images, 550)):
            self.assertEqual(len(before), len(after))
            self.assertEqual([i for i in range(len(before)) if before[i] != after[i]], [offset])
        digests = ("b46906cf915177840a9b3ec04898acbd16346ac66055c2495b0c7f0b31cb84da",
                   "acd14567a38e041db6ea30f4b8ae7ae5ce0638e1e87018831a063bde87ac812c")
        for n, digest in enumerate(digests, 1):
            data = images[n-1]
            self.assertEqual(sha256(data).hexdigest(), digest)
            self.assertEqual(check_image(data, n), dict(caller=56, helper=12, displacement=-78))
            for offset in (60, 513, 550, 598):
                with self.assertRaises(RuntimeError):
                    check_image(data[:offset] + bytes([data[offset] ^ 1]) + data[offset+1:], n)

    def test_object_symbol_marker_and_relocation(self):
        source, text, obj = SOURCES["A"], assembly("A"), object_bytes("A")
        log = (b"external helper byte=85 argument=long result=long\r\n"
               b"source=99 assembly=264 peak_nodes=6\r\ncompiled\r\n")
        check_unit("A", source, text, obj, log)
        for offset in (100, 130, 148, 164, 178, 182, 186, 206, 218):
            damaged = obj[:offset] + bytes([obj[offset] ^ 1]) + obj[offset+1:]
            with self.assertRaises(RuntimeError):
                check_unit("A", source, text, damaged, log)
        for wrong in (text[14:], text.replace(b"helper", b"unused"), text[:-1]):
            with self.assertRaises(RuntimeError):
                check_unit("A", source, wrong, obj, log)
        with self.assertRaises(RuntimeError):
            check_unit("A", source, text, obj, log.replace(b"85", b"86"))

    def test_unpinned_checkout_cannot_reuse_an_old_result(self):
        with TemporaryDirectory() as tmp:
            old = Path(tmp)/"two-source-old"
            old.mkdir()
            (old/"report.json").write_text('{"outcome":"passed"}')
            proc = subprocess.run([sys.executable, "-B", "-m", "test.two_source", "--stage0", ".",
                                   "--buildchain", ".", "--evidence-root", tmp, "--qemu11", "unused"],
                                  capture_output=True, timeout=15)
            self.assertNotEqual(proc.returncode, 0)
            report, = [p/"report.json" for p in Path(tmp).iterdir() if p != old]
            row = json.loads(report.read_text())
            self.assertEqual((row["outcome"], row["runs"]), ("failed", {}))
            self.assertIn("Expected clean Buildchain", row["error"])
            self.assertNotIn("comparison", row)
            with patch("test.two_source.checkout", return_value=(REVISION, True)):
                with self.assertRaisesRegex(RuntimeError, "Expected clean Buildchain"):
                    admit(Path("."), REVISION, TOOLS, Path(tmp)/"tools")

    def test_stale_role_tool_and_wrong_bytes(self):
        with TemporaryDirectory() as tmp, patch("test.two_source.checkout", return_value=(REVISION, False)):
            root = Path(tmp)
            tool = root/".build"/"as"
            tool.mkdir(parents=True)
            manifest = tool/"manifest.json"
            manifest.write_text(json.dumps(dict(TOOLS["AS"], dirty=True)))
            with self.assertRaisesRegex(ValueError, "manifest.json dirty"):
                admit(root, REVISION, TOOLS, root/"dirty")
            manifest.write_text(json.dumps(TOOLS["AS"]))
            (tool/"AS.EXE").write_bytes(bytes(TOOLS["AS"]["bytes"]))
            with self.assertRaisesRegex(ValueError, "AS.EXE bytes or sha256 mismatch"):
                admit(root, REVISION, TOOLS, root/"damaged")

    def test_stale_or_truncated_serial_reply(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            row = dict(challenge="C0123456789ABCD", empty="empty\r\n*",
                       commands=[dict(command="run GOOD", run_reply=REPLY.decode())])
            name = b"NAME\r\nC0123456789ABCD 0 1 EMPTY\r\n"
            good = name + LOADS + REPLY + b"empty\r\n*"
            for serial in (good[len(name):], good[:-1], name+good, LOADS+good,
                           good.replace(b"exit 42", b"exit 43"), good.replace(REPLY, b"")):
                (folder/"com1.bin").write_bytes(serial)
                with self.assertRaises(RuntimeError):
                    check_fresh(folder, row)

    def test_compare_reads_actual_files_and_costs(self):
        # Exercise the final comparison in isolation with synthetic file
        # contents. The live boot independently verifies every translation.
        files = dict.fromkeys(product_names(), b"fixture")
        files["first.exe"] = image_bytes(1)
        links = {k: {} for k, _, _ in REFUSALS}
        for key, answer in (("first", 42), ("edit", 43), ("retry", 42), ("retry-edit", 43)):
            links[key] = {"exit": answer}
        with TemporaryDirectory() as tmp:
            folder, rows = Path(tmp), {}
            for profile, version in (("qemu10", "10.0.12"), ("qemu11", "11.2.0")):
                path = folder/profile
                (path/"compiler").mkdir(parents=True)
                for name, data in files.items():
                    (path/name).write_bytes(data)
                serial = f"NAME\r\nC{profile} 0 1 EMPTY\r\n".encode() + LOADS + REPLY + b"empty\r\n*"
                (path/"com1.bin").write_bytes(serial)
                rows[profile] = dict(outcome="passed", engine_profile=profile, challenge="C"+profile,
                    qemu_version="QEMU emulator version "+version, serial=identity(serial),
                    products={k: identity(v) for k, v in files.items()}, empty="empty\r\n*",
                    initial=dict(owned=0, peak=0), final=dict(owned=0, peak=248),
                    commands=[dict(command="run GOOD", run_reply=REPLY.decode(),
                                   buffer_bytes=180224, run_ms=len(rows))], builds={}, links=links,
                    handoffs=dict.fromkeys(WINDOWS), units=dict.fromkeys("AHDULR"),
                    monitor_sha256="m", disk_sha256="d",
                    firmware={}, machine={}, peak_buffer_bytes=671744, direct_buffer_bytes=180224)
            self.assertEqual(compare(folder, rows)["files"], 97)
            for key, value in (("challenge", "Cqemu10"), ("engine_profile", "qemu10"),
                               ("outcome", "pending"), ("outcome", "failed"), ("commands", []),
                               ("handoffs", {}), ("links", {}), ("direct_buffer_bytes", 1),
                               ("final", dict(owned=1, peak=248)), ("disk_sha256", "other")):
                changed = deepcopy(rows)
                changed["qemu11"][key] = value
                with self.assertRaises(RuntimeError):
                    compare(folder, changed)
            (folder/"qemu11/first.exe").write_bytes(image_bytes(2))
            with self.assertRaisesRegex(RuntimeError, "changed products"):
                compare(folder, rows)
            rows["qemu11"]["products"]["first.exe"] = identity(image_bytes(2))
            with self.assertRaisesRegex(RuntimeError, "Different guest output"):
                compare(folder, rows)


if __name__ == "__main__":
    unittest.main()
