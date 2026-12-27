"""test/q35/execution/check_native.py  |  Run the native Q35 execution scenarios.

Each boot gets an independent overlay. See docs/test/regression.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from test.q35.execution.check_abi import check_abi
from test.q35.execution.check_process import check_cpus, check_process, check_timer
from test.q35.execution.check_program_image import (check_control, check_diagnostics, check_exit,
                                                   check_output, check_program_image, check_unsafe)
from test.q35.execution.check_streams import check_streams
from test.q35.storage.check_storage import check_driver, check_mismatch, check_read
from tools.console.screen import capture, save_screen


def check_native(guest, base, vga, scenario, *, build_output, program_hashes):
    with scenario("native-abi") as output:
        check_abi(guest, base, output, build_output)
    with scenario("program-streams") as output, guest(*base, extra=vga) as port:
        check_streams(port, output, build_output, program_hashes)
    check_cpus(guest, base, vga, scenario)
    with scenario("native-execution") as output, guest(*base, extra=vga) as port:
        check_process(port)
        check_timer(port)
        check_program_image(port)
        check_exit(port)
        check_output(port)
        check_diagnostics(port, output)
        check_control(port)
        check_unsafe(port)
        check_driver(port)
        save_screen(output / "process.png", *capture(port))
        check_read(port, base[-1])
        save_screen(output / "read.png", *capture(port))
        check_mismatch(port, base[-1], "disk-guid")
    # QEMU unlinks its temporary snapshot after the first backing change.
    # Give each replacement a fresh overlay and a live boot identity.
    with scenario("storage-changed-entry-crc"), guest(*base, extra=vga) as port:
        port.ready()
        check_mismatch(port, base[-1], "entry-crc")
