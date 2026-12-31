"""tools/build/portable.py  |  Compile the common guest sources on both CPU targets.

Run from a checkout with Clang. No linker, firmware or emulator is needed.
The architecture inventory and scope of this check are in ../../docs/tools/README.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess

from drivers.tools.driver_objects import check_driver, support
from tools.build.headers import check_headers, checked_flags
from tools.build.linkage import check_tui
from tools.build.ports import CPUS, ROOT, check_object


def compile_unit(source, cpu, obj, *, defines=()):
    target = CPUS[cpu]
    command = [*target.compiler(), *target.flags(), "-Os"]
    command.extend("-D" + name for name in defines)
    command.extend(checked_flags(source, cpu, command))
    if cpu == "x86_64":
        from tools.build.x86_native import assemble, native_assembly, native_ir
        native_ir(command, ROOT / source)
        code = native_assembly(command, ROOT / source, obj.with_suffix(".s"))
        assemble(command[0], code, obj)
        check_object(source, target, obj)
        return
    command.append("-c")
    result = subprocess.run([*command, ROOT / source, "-o", obj], text=True, stderr=subprocess.PIPE)
    if result.returncode:
        raise ValueError(f"{source} for {cpu}: compiler failed\n{result.stderr}")
    check_object(source, target, obj)


def check_inventory(root, portable, exceptions):
    host = {"tools", "test/host"}
    for owner in ("drivers", "executive", "hal", "microkernel", "monitor", "tui"):
        host.update({f"{owner}/test", f"{owner}/tools"})
    units = set()
    for folder, dirs, names in os.walk(root):
        base = Path(folder).relative_to(root)
        dirs[:] = [d for d in dirs if not d.startswith(".") and str(base / d) not in host]
        units.update(str(base / name) for name in names if Path(name).suffix in (".c", ".s", ".S"))
    known = set(portable) | set(exceptions)
    if units != known:
        raise ValueError(f"Unclassified guest sources {sorted(units - known)}, stale entries {sorted(known - units)}")
    if len(known) != len(portable) + len(exceptions):
        raise ValueError("Duplicate or conflicting guest classifications")
    for path, facts in exceptions.items():
        if len(facts) != 3 or not all(value.strip() for value in facts):
            raise ValueError(f"{path} needs an owner, reason and retirement condition")


def main():
    from tools.build.guest_sources import PORTABLE, EXCEPTIONS

    check_inventory(ROOT, PORTABLE, EXCEPTIONS)
    print(subprocess.check_output([os.getenv("CLANG", "clang"), "--version"], text=True).splitlines()[0])
    # The check has no publish step. Every compiler invocation gets a
    # fresh path, even when source names coincide across components.
    with TemporaryDirectory() as tmp:
        for cpu, target in CPUS.items():
            check_headers(ROOT, target)
            for unit in PORTABLE:
                obj = (Path(tmp) / cpu / unit).with_suffix(".obj")
                obj.parent.mkdir(parents=True, exist_ok=True)
                compile_unit(Path(unit), cpu, obj)
                print(f"{cpu} {target.machine:#06x}  {unit}")
            check_tui(target, Path(tmp) / cpu / "tui/lib")
            native = Path(tmp) / cpu / "support.obj"
            compile_unit(support(cpu), cpu, native)
            check_driver(target, Path(tmp) / cpu / "drivers/nvme/nvme.obj", native)
            print(f"{cpu} {target.machine:#06x}  {support(cpu)}  driver calls and instructions verified")
    for path, (owner, reason, retirement) in sorted(EXCEPTIONS.items()):
        print(f"{path}  {owner}  {reason}  {retirement}")
    print(f"{len(PORTABLE)} common units on both CPUs, {len(EXCEPTIONS)} classified exceptions")


if __name__ == "__main__":
    try:
        main()
    except ValueError as error:
        raise SystemExit(str(error)) from error
