"""test/q35/execution/check_process.py  |  Observe containment across the Q35 command boundary.

Use the hardware view over QMP to check retained state after each
return to the prompt. See docs/tools/README.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

import re

from test.q35.startup.refusal import check_refusal
from test.q35.storage.check_dma import EVENTS, TAKEOVER_EVENTS, trace_options

from test.q35.monitor.check_screen import video_bytes
from test.q35.startup.check_guest import HELP, banner, check_status, physical, require


def check_process(port):
    ready = banner(port)
    status = port.line(b"status").decode()
    scratch = int(re.search(r"Physical scratch ([0-9A-F]+)", status)[1], 16)
    require(port.line(f"poke {scratch:X} 6D".encode()).endswith(b"  6D\r\n*"), "Scratch setup")
    require(port.line(b"create KEEP 1K") == b"OK\r\n*", "Reservation setup")
    require(port.line(b"put KEEP 4D44") == b"OK\r\n*", "Buffer setup")
    inventory = port.line(b"buffers")
    for i in range(3):
        reply = port.line(b"test user")
        require(reply == b"User CS 33  exit 51\r\n*", f"Ring 3 exit {i}: {reply!r}")
        require(port.line(b"help").decode() == HELP, "Prompt after exit")
        denied = port.line(b"test fault")
        require(denied == f"User CS 33  fault 14  error 7  address {scratch:X}\r\n*".encode(),
                f"Supervisor write did not fault: {denied!r}")
        require(physical(port, scratch, "b") == [0x6d], "Changed kernel memory")
        require(port.line(b"buffers") == inventory, "Changed reservations")
    check_status(port, ready, port.line(b"status").decode(), video_bytes(port))
    print("User   repeated ring 3 exit, intact scratch, buffers and kernel CPU mappings")


def check_timer(port):
    # Each run keeps a counter in RAX, a register marker and a copy
    # on its stack. A timer must recover it without a voluntary trap.
    for _ in range(3):
        reply = port.line(b"test timer")
        require(re.fullmatch(rb"Timer 4 preemptions  progress [1-9]\d*  stack intact\r\n"
                             rb"User CS 33  fault 6  error 0\r\n\*", reply),
                f"Failed to resume ring 3: {reply!r}")
        require(port.line(b"test user") == b"User CS 33  exit 51\r\n*", "Lost the next launch")
    print("Timer  four preemptions, preserved progress, fault after resume, relaunch")


def check_cpus(guest, base, vga, directory, scenario):
    """Check CPU refusals before VT-d use and run the same monitor on Westmere."""
    profiles = (("nx", "NX unavailable"), ("clflush", "CLFLUSH unavailable"),
                ("sep", "CPU features unavailable"), ("syscall", "CPU features unavailable"),
                ("sse2", "CPU features unavailable"))
    for feature, reason in profiles:
        cpu = f"Nehalem,-{feature}"
        trace = directory / f"cpu-{cpu.replace(',', '-')}.trace"
        with scenario(f"cpu-no-{feature}"):
            extra = ("-cpu", cpu, *trace_options(trace, EVENTS))
            with guest(*base, extra=extra) as port:
                check_refusal(port, reason)
            events = trace.read_text()
            require("pci_nvme_identify_ctrl" in events, "Missing firmware trace before CPU refusal")
            require(not any(event in events for event in TAKEOVER_EVENTS),
                    f"{cpu} refusal reached native NVMe stop or VT-d translation")
            print(f"Trace  {cpu} refusal precedes native VT-d root and requester grants")

    with scenario("cpu-westmere"), guest(*base, extra=("-cpu", "Westmere", *vga)) as port:
        check_process(port)
        check_timer(port)
    print("CPU    Westmere passed ring 3 exits and timer preemption with VGA")
