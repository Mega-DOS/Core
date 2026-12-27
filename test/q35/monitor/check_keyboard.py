"""test/q35/monitor/check_keyboard.py  |  Drive the monitor through two real Q35 inputs.

QMP supplies make and break events to the emulated keyboard. Read serial
replies, guest pixels and physical scratch separately. See docs/tools/README.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

import re
import string

from test.q35.startup.check_guest import HELP, banner, physical, require
from test.q35.monitor.check_screen import compare
from tools.console.keyboard import tap, type_keys


def check_keyboard(port, directory):
    transcript = banner(port)
    # A mis-cased go must leave both the host and guest at the prompt.
    unknown = b"Unknown command or arguments. Try help\r\n*"
    for line in ("GO 0", "HELP", "HeLp", "test FAIL"):
        require(port.operator(line) == unknown, f"Host or monitor accepted {line}")
        transcript += line + "\r\n" + unknown.decode()
    type_keys(port, "HeLp")
    compare(port, directory / "case-draft.png", transcript, "HeLp")
    tap(port, "ret")
    require(port.until(b"*") == unknown, "Shifted letters were lost")
    transcript += "HeLp\r\n" + unknown.decode()

    # The screen must change before Return with no help from serial input.
    type_keys(port, "helx")
    compare(port, directory / "typo.png", transcript, "helx")
    type_keys(port, "\bp")
    compare(port, directory / "edited.png", transcript, "help")
    tap(port, "ret")
    help_reply = port.until(b"*").decode()
    require(help_reply == HELP, "Keyboard HELP differs from serial HELP")
    transcript += "help\r\n" + HELP

    # A serial command can run without swallowing a local draft. The
    # same draft must reappear below the reply with the cursor restored.
    type_keys(port, "tes")
    compare(port, directory / "pending.png", transcript, "tes")
    status = port.line(b"status").decode()
    address = re.search(r"Physical scratch ([0-9A-F]+)-", status)[1]
    transcript += "status\r\n" + status
    compare(port, directory / "interleaved.png", transcript, "tes")
    regions = port.line(b"map").decode()
    require(regions.count("\r\n") > 32, "MAP did not scroll past the draft")
    transcript += "map\r\n" + regions
    compare(port, directory / "draft-scroll.png", transcript, "tes")
    type_keys(port, "t faix\x7fl")
    tap(port, "kp_enter")
    result = port.until(b"*").decode()
    require(result == "FAIL  expected test failure\r\n*", "Local draft was lost")
    transcript += "test fail\r\n" + result
    compare(port, directory / "keyboard.png", transcript)

    # Reverse the roles. Both editors have unfinished lines and typos.
    # Only the submitted line should appear above each reply on screen.
    port.write(b"tex\b")
    type_keys(port, "helx\bp\r")
    require(port.until(b"*").decode() == HELP, "Serial draft leaked into local HELP")
    transcript += "help\r\n" + HELP
    compare(port, directory / "serial-draft.png", transcript)
    require(port.line(b"st fail").decode() == result, "Serial draft was lost")
    transcript += "test fail\r\n" + result
    compare(port, directory / "shared-replies.png", transcript)

    def scratch():
        return physical(port, int(address, 16), "b")[0]

    # Check a complete row of punctuation, including Shift, then erase it
    # without sending a command. The keyboard preview must disappear.
    type_keys(port, string.punctuation)
    compare(port, directory / "symbols.png", transcript, string.punctuation)
    type_keys(port, "\b" * len(string.punctuation))

    # Joining either pair would execute `poke`. Neither device may borrow
    # the other device's prefix or terminator.
    require(scratch() == 0, "Dirty scratch")
    suffix = f"ke {address} a5"
    type_keys(port, "po")
    compare(port, directory / "prefix.png", transcript, "po")
    require(port.line(suffix.encode()) == unknown, "Serial completed a local command")
    tap(port, "ret")
    require(port.until(b"*") == unknown and scratch() == 0, "Local prefix was consumed")
    port.write(b"po")
    type_keys(port, suffix + "\r")
    require(port.until(b"*") == unknown and scratch() == 0, "Keyboard completed serial POKE")
    require(port.line(b"") == unknown, "Lost serial prefix")

    # Wait for proof the prefix reached the local editor before BREAK.
    # The suffix would change RAM if the old draft survived.
    transcript += (suffix + "\r\n" + unknown.decode() + "po\r\n" + unknown.decode()) * 2
    port.write(b"po")
    type_keys(port, "po")
    compare(port, directory / "before-break.png", transcript, "po")
    require(port.send_break() == b"BREAK\r\n*", "BREAK did not cancel keyboard input")
    compare(port, directory / "fresh-prompt.png", transcript + "BREAK\r\n*")
    require(port.line(suffix.encode()) == unknown and scratch() == 0, "BREAK left a serial prefix")
    type_keys(port, suffix + "\r")
    require(port.until(b"*") == unknown and scratch() == 0, "BREAK left a local prefix")

    # Prove `poke` really works when a single operator supplies the line.
    type_keys(port, f"poke {address} 2a\r")
    reply = f"Physical {address}  2A\r\n*".encode()
    require(port.until(b"*") == reply and scratch() == 0x2a, "Keyboard POKE failed")
    require(port.line(f"peek {address}".encode()) == reply, "Serial readback failed")

    # One line fits exactly. One extra byte followed by Backspace must
    # still invalidate the whole command on either input.
    type_keys(port, " " * 75 + "help\r")
    require(port.until(b"*").decode() == HELP, "79-character keyboard line failed")
    invalid = b"Invalid command line\r\n*"
    over = " " * 75 + "helpx\b"
    type_keys(port, over + "\r")
    require(port.until(b"*") == invalid and port.line(over.encode()) == invalid,
            "Overflow handling differs")
    type_keys(port, "help\r")
    require(port.until(b"*").decode() == HELP, "No keyboard recovery after overflow")
    print("PS/2   live edits, independent lines, scratch readback, bounds and recovery passed")
    return help_reply


def check_absent(port, directory):
    ready = banner(port)
    require("i8042" not in port.hmp("info qtree"), "Controller still attached")
    require(port.line(b"help").decode() == HELP, "Lost COM1 without a keyboard")
    compare(port, directory / "no-keyboard.png", ready + "help\r\n" + HELP)
    print("PS/2   controller absent, COM1 and display working")
