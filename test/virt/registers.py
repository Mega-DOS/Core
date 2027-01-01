"""test/virt/registers.py | Read the stopped Cortex-A53's live registers.

The local QEMU debugging socket is private to one disposable boot. Use
only feature queries and register reads. See ../../hal/docs/arm.md.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

import re
import socket
import time
from xml.etree import ElementTree


def packet(sock, text, deadline):
    data = text.encode("ascii")
    sock.sendall(b"$" + data + b"#%02x" % (sum(data) & 255))

    def byte():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Arm register observation timed out")
        sock.settimeout(remaining)
        value = sock.recv(1)
        if not value:
            raise ValueError("Missing Arm register reply")
        return value

    if byte() != b"+" or byte() != b"$":
        raise ValueError("Missing Arm register acknowledgement")
    wire = bytearray()
    while (value := byte()) != b"#":
        wire.extend(value)
        if len(wire) > 4096:
            raise ValueError("Oversized Arm register packet")
    if int(byte() + byte(), 16) != sum(wire) & 255:
        raise ValueError("Arm register packet checksum mismatch")
    sock.sendall(b"+")
    return re.sub(rb"}(.)", lambda m: bytes([m[1][0] ^ 32]), bytes(wire), flags=re.S)


def registers(path, deadline):
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(2)
        sock.connect(str(path))

        def read(command):
            return packet(sock, command, deadline)

        def feature(name):
            data = bytearray()
            while len(data) < 128 * 1024:
                part = read(f"qXfer:features:read:{name}:{len(data):x},800")
                if part[:1] not in (b"l", b"m") or len(part) < 2:
                    break
                data.extend(part[1:])
                if part[:1] == b"l":
                    return bytes(data)
            raise ValueError(f"Incomplete Arm register description {name}")

        if (b"qXfer:features:read+" not in read("qSupported:multiprocess+;xmlRegisters=aarch64")
                or b'system-registers.xml' not in feature("target.xml")):
            raise ValueError("Missing Arm system registers")
        # Register numbers are engine-specific. Prefer no observation
        # to reading an unrelated register at yesterday's index.
        wanted = {"SCTLR", "TTBR0_EL1", "TTBR1_EL1", "TCR_EL1", "MAIR_EL1", "SP_EL1", "VBAR"}
        values = {}
        for item in ElementTree.fromstring(feature("system-registers.xml")).iter("reg"):
            name = item.get("name")
            if name in ("SCTLR_EL1", "VBAR_EL1"):
                name = name[:-4]
            if name not in wanted:
                continue
            raw = read(f'p{int(item.attrib["regnum"]):x}')
            if name in values or item.get("bitsize") != "64" or not re.fullmatch(rb"[0-9a-f]{16}", raw):
                raise ValueError(f"Ambiguous Arm register {name}")
            values[name] = int.from_bytes(bytes.fromhex(raw.decode("ascii")), "little")
        if values.keys() != wanted:
            raise ValueError(f"Missing Arm registers {wanted - values.keys()}")
        return values
