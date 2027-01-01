"""tools/build/headers.py  |  Enforce include boundaries per translation unit.

Ask the selected compiler for the full dependency closure, then inspect
both spelling and resolved file identity. See ../../docs/tools/build.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from functools import lru_cache
from pathlib import Path
import shlex
import subprocess

from tools.build.ports import ROOT
from tools.build.x86_native import MODEL

# Buildchain installs this one standalone header and compiles this client
# from their original paths. Neither belongs to the privileged Executive.
TUI_HEADER = Path("executive/include/public/md/executive/tui.h")
TUI_SECOND = Path("executive/test/tui_second.c")

# A public header must compile with only these other public interfaces.
PUBLIC = {
    "drivers": (),
    "hal": ("drivers", "microkernel"),
    "microkernel": ("hal", "drivers"),
    "executive": ("hal",),
    "monitor": ("hal", "microkernel", "drivers"),
}
# Stage 0 also has implementation-only edges. No header exports these.
IMPLEMENTATION = {
    "hal": ("executive", "monitor"),
    "microkernel": ("monitor",),
    "monitor": ("executive",),
}


def access(source, arch, root, public=False):
    """Return public search paths and owner-local quote paths."""
    relative = source.relative_to(root)
    part = relative.parts
    owner = part[0]
    if relative in (Path("executive/lib/client/arena.c"), Path("executive/test/arena_client.c"),
                    Path("executive/test/test_client_arena.c")):
        return [], [root / "executive/include/private/client"]
    if owner == "tui" or relative in (TUI_HEADER, TUI_SECOND):
        internal = part[:2] == ("tui", "lib") or relative == Path("tui/test/test_field.c")
        private = [root / "tui/include/private"] if internal and not public else []
        return [root / "executive/include/public"], private
    if owner == "test" and part[1] == "guest":
        return [], [root / "test/guest/x86_64"]
    if owner == "test" and part[1] == "host":
        return [root / name / "include/public" for name in PUBLIC], []
    if owner not in PUBLIC:
        raise ValueError(f"Missing source owner for {source}")
    names = (owner,) + PUBLIC[owner]
    quotes = []
    if not public:
        names += IMPLEMENTATION.get(owner, ())
        private = root / owner / "include/private"
        if owner == "hal":
            board = {"aarch64": "virt", "x86_64": "q35"}[arch]
            quotes = [private, private / "cpu" / arch, private / board]
        elif owner == "executive":
            if part[1:3] == ("lib", "display") or part[1] == "test":
                quotes = [private / "display"]
        elif owner == "drivers":
            if part[1] == "nvme" or part[1] == "test":
                quotes = [private / "nvme"]
        else:
            quotes = [private]
    return [root / name / "include/public" for name in names], quotes


@lru_cache(maxsize=None)
def builtin_headers(clang):
    directory = subprocess.check_output([clang, "-print-resource-dir"], text=True).strip()
    return (Path(directory) / "include").resolve()


def hal_private(source, header, arch):
    """Check the resolved private path, including transitive dependencies."""
    area = source[2] if source[1] == "test" else source[1]
    if area == "input":
        return header == ("keyboard.h",)
    if area == "firmware" and source[-1] != "loader.c":
        return header[0] == "uefi"
    board = {"x86_64": "q35", "aarch64": "virt"}[arch]
    return (header[:2] == ("cpu", arch) or header[0] in (board, "uefi")
            or (board == "q35" and area == "board" and header == ("keyboard.h",)))


def checked_flags(source, arch, command, root=ROOT, *, public=False, generated=None):
    """Return flags only after the compiler has resolved the complete graph."""
    source = (root / source).resolve()
    if not source.is_relative_to(root):
        # Standalone scratch files used for compiler and stack probes.
        return []
    includes, quotes = access(source, arch, root, public)
    flags = [arg for folder in includes for arg in ("-I", str(folder))]
    if generated and source == root / "hal/cpu/x86_64/execution.c":
        quotes.append(generated.parent)
    else:
        generated = None
    flags.extend(arg for folder in quotes for arg in ("-iquote", str(folder)))
    result = subprocess.run([*command, *flags, "-M", "-MT", "unit", source],
                            text=True, capture_output=True)
    if result.returncode:
        raise ValueError(f"{source} for {arch}: dependency scan failed\n{result.stderr}")
    deps = shlex.split(result.stdout.replace("\\\n", " "))
    # -M retains paths supplied through C_INCLUDE_PATH even when Clang
    # treats them as system headers. Guests need only compiler builtins.
    trusted = [builtin_headers(command[0])]
    if not any(arg.startswith("--target=") for arg in command):
        # Apple Clang lists its SDK manifest before the host input.
        if len(deps) > 2 and deps[1].endswith(".sdk/SDKSettings.json"):
            trusted.append((Path(deps.pop(1)).parent / "usr/include").resolve())
        else:
            trusted.append(Path("/usr/include"))
    if deps[:1] != ["unit:"] or len(deps) < 2 or Path(deps[1]).resolve() != source:
        raise ValueError(f"Unexpected dependency report for {source}")
    # Only the native guest build may force the checked model. Continue
    # checking every header reached through it against the source owner.
    model = arch == "x86_64" and not public and str(MODEL) in command
    relative = source.relative_to(root)
    tui = relative.parts[0] == "tui" or relative in (TUI_HEADER, TUI_SECOND)
    for name in deps[2:]:
        header = Path(name)
        real = header.resolve()
        if any(real.is_relative_to(folder) for folder in trusted):
            continue
        valid = (any(real.is_relative_to(p / "md" / p.parents[1].name) for p in includes)
                 or any(real.is_relative_to(q) for q in quotes if not generated or q != generated.parent)
                 or real == generated or (model and real == MODEL))
        private = root / "hal/include/private"
        # The compatibility path shares a search directory, not access
        # to the rest of that directory. Enforce this in both directions.
        if real.is_relative_to(root / "executive/include/public") and relative.parts[:2] != ("test", "host"):
            valid = valid and (real == root / TUI_HEADER) == tui
        if valid and real.is_relative_to(private):
            valid = hal_private(source.relative_to(root).parts, real.relative_to(private).parts, arch)
        if not valid or str(real) != name:
            raise ValueError(f"{source} for {arch}: forbidden header or alias {header}")
    return flags


def check_headers(root, cpu):
    command = cpu.compiler() + cpu.flags(standalone_header=True) + ["-x", "c-header"]
    for owner in PUBLIC:
        base = root / owner / "include/public"
        for header in sorted(base.rglob("*.h")):
            if not header.is_relative_to(base / "md" / owner) or header.resolve() != header:
                raise ValueError(f"Unnamespaced or aliased public header {header}")
            flags = checked_flags(header, cpu.arch, command, root, public=True)
            result = subprocess.run(command + flags + ["-fsyntax-only", header],
                                    text=True, capture_output=True)
            if result.returncode:
                raise ValueError(f"{header} for {cpu.arch}: {result.stderr}")
