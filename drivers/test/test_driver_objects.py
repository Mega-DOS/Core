"""drivers/test/test_driver_objects.py  |  Check native driver support.

Build genuine objects before varying CPU or instruction bytes.
See ../docs/README.md for the driver's execution boundary.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tools.build import portable


class DriverObjects(unittest.TestCase):
    def test_driver_support_must_match_the_protocol_cpu(self):
        from drivers.tools.driver_objects import check_driver, support
        with TemporaryDirectory() as tmp:
            protocol, native = Path(tmp) / "nvme.obj", Path(tmp) / "support.obj"
            for cpu in ("aarch64", "x86_64"):
                portable.compile_unit(Path("drivers/nvme/nvme.c"), cpu, protocol)
                portable.compile_unit(support(cpu), cpu, native)
                check_driver(portable.CPUS[cpu], protocol, native)
            # Preserve the machine field but remove the MFENCE instruction.
            damaged = native.read_bytes().replace(bytes.fromhex("0faef0"), bytes(3))
            native.write_bytes(damaged)
            with self.assertRaisesRegex(ValueError, "driver_order"):
                check_driver(portable.CPUS["x86_64"], protocol, native)
            portable.compile_unit(support("aarch64"), "aarch64", native)
            with self.assertRaisesRegex(ValueError, "support.*x86_64.*aa64"):
                check_driver(portable.CPUS["x86_64"], protocol, native)

if __name__ == "__main__":
    unittest.main()
