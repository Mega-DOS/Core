"""test/q35/execution/check_self_host_as.py | Replace AS and LD on Q35.

The seed tools create NEWAS. NEWAS then assembles NEWLD and a second program.
The observer drops seed AS and LD before the decisive program link and run.
See docs/test/self-host-as.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from hashlib import sha256
import re
from struct import unpack_from
from time import monotonic

from test.q35.execution.check_compiler import ERROR, OK, elapsed, get, put
from test.q35.execution.check_native_copy import check_abi
from test.q35.execution.check_stack import frames
from test.q35.execution.check_streams import command
from test.q35.execution.compiler_output import proof_reply
from test.q35.startup.check_guest import require
from tools.build.ports import CPUS, check_program


def drop(port, *names):
    for name in names:
        command(port, "drop " + name)


def identity(data):
    return {"bytes": len(data), "sha256": sha256(data).hexdigest()}


def checked(data, expected, name):
    actual = identity(data)
    require(actual == expected, f"Unexpected {name} identity {actual!r}")
    return actual


def balanced(port, initial, label):
    current = frames(port)
    require(current == initial._replace(peak=current.peak),
            f"{label} leaked frames: {current!r}")
    return current._asdict()


def run_tool(port, line, expected, row, key):
    start = monotonic()
    row[key + "_reply"] = command(port, line, expected)
    row[key + "_ms"] = elapsed(start)


def compiler_measurements(log, source, assembly, row):
    match = re.fullmatch(rb"arena=(\d+) stack_sample=(\d+)\r\n", log)
    require(match, f"Unexpected CC measurements {log!r}")
    arena, stack_sample = map(int, match.groups())
    require(arena == len(source) + len(assembly) and 0 <= stack_sample <= 256*1024,
            f"Wrong CC measurements {log!r}")
    row.update(arena=arena, stack_sample=stack_sample, cc_log=log.decode().strip())


def observe(port, folder, images, ordinary, source, linker_source, second, expected, record):
    """Build NEWAS and NEWLD, discard both seeds and run a second program."""
    (folder / "boot.txt").write_bytes(port.ready())
    initial = frames(port)
    empty = port.line(b"buffers")
    record["initial"] = initial._asdict()
    for name, image in images.items():
        put(port, name, image)

    # Preserve ordinary AS's first unsupported construct before selecting the
    # complete preprocessing-free bootstrap form.
    reject = record["ordinary_source"]
    put(port, "SOURCE", ordinary)
    command(port, "create ASSEMBLY 256K")
    command(port, "create CCLOG 512")
    run_tool(port, "run CC SOURCE ASSEMBLY CCLOG", ERROR, reject, "cc")
    assembly = get(port, "ASSEMBLY", folder / "ordinary-rejected.s", incomplete=True)
    log = get(port, "CCLOG", folder / "ordinary-rejected.log")
    require(assembly == b"", "Ordinary AS published assembly")
    match = re.fullmatch(
        rb"error at line 3, byte 142 - expected long or unsigned function\r\n"
        rb"arena=24499 stack_sample=(\d+)\r\n", log)
    require(match and 0 <= int(match[1]) <= 256*1024,
            f"Unexpected ordinary AS diagnostic {log!r}")
    reject.update(log=log.decode().strip(), stack_sample=int(match[1]))
    drop(port, "SOURCE", "ASSEMBLY", "CCLOG")
    reject["after"] = balanced(port, initial, "ordinary rejection")

    build = record["assembler"] = {"source": identity(source)}
    build["source"]["upload_ms"] = put(port, "ASOURCE", source)
    command(port, "create ASASSEMBLY 256K")
    command(port, "create ASCCLOG 512")
    run_tool(port, "run CC ASOURCE ASASSEMBLY ASCCLOG", OK, build, "cc")
    translated = get(port, "ASASSEMBLY", folder / "bootstrap-as.s")
    cc_log = get(port, "ASCCLOG", folder / "as-cc.log")
    build["assembly"] = checked(translated, expected["as_assembly"],
                                "bootstrap AS assembly")
    compiler_measurements(cc_log, source, translated, build)
    build["after_cc"] = balanced(port, initial, "AS compiler")

    command(port, "create ASOBJECT 128K")
    command(port, "create ASLOG 512")
    run_tool(port, "run AS ASASSEMBLY ASOBJECT ASLOG", OK, build, "seed_as")
    obj = get(port, "ASOBJECT", folder / "bootstrap-as.obj")
    as_log = get(port, "ASLOG", folder / "seed-as.log")
    require(as_log == b"assembled\r\n", f"Unexpected seed AS diagnostic {as_log!r}")
    check_abi(obj)
    build["object"] = checked(obj, expected["as_object"], "bootstrap AS object")
    build["after_seed_as"] = balanced(port, initial, "seed AS")

    command(port, "create NEWAS 64K")
    command(port, "create ASLDLOG 512")
    run_tool(port, "run LD ASOBJECT NEWAS ASLDLOG", OK, build, "seed_ld")
    replacement_as = get(port, "NEWAS", folder / "NEWAS.EXE")
    ld_log = get(port, "ASLDLOG", folder / "new-as-seed-ld.log")
    require(ld_log == b"linked\r\n", f"Unexpected seed LD diagnostic {ld_log!r}")
    check_program(replacement_as, CPUS["x86_64"], "NEWAS")
    build["replacement"] = checked(replacement_as, expected["new_as"], "rebuilt AS")
    reserve, commit = unpack_from("<QQ", replacement_as, 216 + 72)
    require(reserve == commit == 16384, "Unexpected rebuilt AS stack request")
    build["stack_bytes"] = reserve
    build["after_seed_ld"] = balanced(port, initial, "seed LD for AS")
    drop(port, "ASOURCE", "ASASSEMBLY", "ASCCLOG", "ASOBJECT", "ASLOG", "ASLDLOG")

    # Rebuild LD with NEWAS. Seed LD links NEWLD once; both seed AS and seed LD
    # are then removed before either replacement handles the second program.
    linker = record["linker"] = {"source": identity(linker_source)}
    linker["source"]["upload_ms"] = put(port, "LDSOURCE", linker_source)
    command(port, "create LDASSEMBLY 128K")
    command(port, "create LDCCLOG 512")
    run_tool(port, "run CC LDSOURCE LDASSEMBLY LDCCLOG", OK, linker, "cc")
    ld_assembly = get(port, "LDASSEMBLY", folder / "bootstrap-ld.s")
    ld_cc_log = get(port, "LDCCLOG", folder / "ld-cc.log")
    linker["assembly"] = checked(ld_assembly, expected["ld_assembly"],
                                 "bootstrap LD assembly")
    compiler_measurements(ld_cc_log, linker_source, ld_assembly, linker)

    command(port, "create LDOBJECT 32K")
    command(port, "create LDASLOG 512")
    run_tool(port, "run NEWAS LDASSEMBLY LDOBJECT LDASLOG", OK, linker, "new_as")
    ld_object = get(port, "LDOBJECT", folder / "bootstrap-ld.obj")
    ld_as_log = get(port, "LDASLOG", folder / "new-as-ld.log")
    require(ld_as_log == b"assembled\r\n", f"Unexpected NEWAS diagnostic {ld_as_log!r}")
    check_abi(ld_object)
    linker["object"] = checked(ld_object, expected["ld_object"], "bootstrap LD object")
    linker["after_new_as"] = balanced(port, initial, "NEWAS")

    command(port, "create NEWLD 32K")
    command(port, "create LDLDLOG 512")
    run_tool(port, "run LD LDOBJECT NEWLD LDLDLOG", OK, linker, "seed_ld")
    replacement_ld = get(port, "NEWLD", folder / "NEWLD.EXE")
    new_ld_log = get(port, "LDLDLOG", folder / "new-ld-seed-ld.log")
    require(new_ld_log == b"linked\r\n", f"Unexpected seed LD diagnostic {new_ld_log!r}")
    check_program(replacement_ld, CPUS["x86_64"], "NEWLD")
    linker["replacement"] = checked(replacement_ld, expected["new_ld"], "rebuilt LD")
    reserve, commit = unpack_from("<QQ", replacement_ld, 216 + 72)
    require(reserve == commit == 16384, "Unexpected rebuilt LD stack request")
    linker["stack_bytes"] = reserve
    linker["after_seed_ld"] = balanced(port, initial, "seed LD for LD")

    drop(port, "LDSOURCE", "LDASSEMBLY", "LDCCLOG", "LDOBJECT", "LDASLOG",
         "LDLDLOG", "AS", "LD")
    inventory = port.line(b"buffers")
    require(not re.search(rb"^(?:AS|LD) +", inventory, re.M),
            "Seed AS or LD survived replacement")

    program = record["second_program"] = {"source": identity(second)}
    program["source"]["upload_ms"] = put(port, "SECONDASM", second)
    command(port, "create SECOND 16K")
    command(port, "create SECONDASLOG 512")
    run_tool(port, "run NEWAS SECONDASM SECOND SECONDASLOG", OK, program, "new_as")
    second_object = get(port, "SECOND", folder / "second.obj")
    second_log = get(port, "SECONDASLOG", folder / "second-as.log")
    require(second_log == b"assembled\r\n", f"Unexpected second AS diagnostic {second_log!r}")
    check_abi(second_object)
    program["object"] = checked(second_object, expected["second_object"], "second object")
    drop(port, "SECONDASLOG")

    command(port, "create PROGRAM 16K")
    command(port, "create NEWLOG 512")
    run_tool(port, "run NEWLD SECOND PROGRAM NEWLOG", OK, program, "new_ld")
    program["run_reply"] = command(port, "run PROGRAM", proof_reply(29))
    linked = get(port, "PROGRAM", folder / "second.exe")
    program_log = get(port, "NEWLOG", folder / "new-ld.log")
    require(program_log == b"linked\r\n", f"Unexpected rebuilt LD diagnostic {program_log!r}")
    check_program(linked, CPUS["x86_64"], "PROGRAM")
    program["image"] = checked(linked, expected["second_image"], "second image")
    program["after"] = balanced(port, initial, "rebuilt AS, LD and second program")

    failures = record["assembler_failures"] = {}
    malformed = second.replace(b"retq", b"nope")
    put(port, "BADASM", malformed)
    command(port, "create REJECTED 16K")
    command(port, "create BADASLOG 512")
    run_tool(port, "run NEWAS BADASM REJECTED BADASLOG", ERROR, failures, "malformed")
    rejected = get(port, "REJECTED", folder / "rejected.obj", incomplete=True)
    bad_log = get(port, "BADASLOG", folder / "malformed.log")
    require(rejected == b"" and bad_log == b"line 5, column 2: unknown instruction\r\n",
            "Rebuilt AS accepted malformed input")
    failures["malformed_log"] = bad_log.decode().strip()
    drop(port, "BADASM", "REJECTED", "BADASLOG")

    command(port, "create NOOBJECT 16K")
    run_tool(port, "run NEWAS SECONDASM NOOBJECT",
             "Running\r\nOutput incomplete\r\nUser CS 33  exit 2",
             failures, "missing_log")
    require(get(port, "NOOBJECT", folder / "missing-log.obj", incomplete=True) == b"",
            "Missing log published an object")
    drop(port, "NOOBJECT")

    command(port, f"create SHORTOBJ {len(second_object)-1}")
    command(port, "create SHORTASLOG 512")
    run_tool(port, "run NEWAS SECONDASM SHORTOBJ SHORTASLOG", ERROR,
             failures, "short_output")
    prefix = get(port, "SHORTOBJ", folder / "short.obj", incomplete=True)
    short_log = get(port, "SHORTASLOG", folder / "short-output.log")
    require(prefix == second_object[:-1] and
            short_log == b"line 6, column 1: output full\r\n",
            "Wrong short-object prefix or diagnostic")
    failures["prefix"] = identity(prefix)
    drop(port, "SHORTOBJ", "SHORTASLOG")

    command(port, "create LOGOBJECT 16K")
    command(port, "create TINYASLOG 4")
    run_tool(port, "run NEWAS SECONDASM LOGOBJECT TINYASLOG",
             "Running\r\nOutput incomplete\r\nDiagnostics incomplete\r\nUser CS 33  exit 2",
             failures, "short_log")
    complete_but_failed = get(port, "LOGOBJECT", folder / "short-log.obj", incomplete=True)
    tiny_log = get(port, "TINYASLOG", folder / "short-as.log", incomplete=True)
    require(complete_but_failed == second_object and tiny_log == b"asse",
            "Short log changed assembled bytes or prefix")
    failures["short_log_prefix"] = tiny_log.decode()
    drop(port, "LOGOBJECT", "TINYASLOG")

    command(port, "create RETRY 16K")
    command(port, "create RETRYASLOG 512")
    run_tool(port, "run NEWAS SECONDASM RETRY RETRYASLOG", OK, failures, "retry")
    retry = get(port, "RETRY", folder / "retry.obj")
    retry_as_log = get(port, "RETRYASLOG", folder / "retry-as.log")
    require(retry == second_object and retry_as_log == b"assembled\r\n",
            "Retry changed the second object")
    failures["retry"] = identity(retry)

    command(port, "create RETRYPROGRAM 16K")
    command(port, "create RETRYLDLOG 512")
    run_tool(port, "run NEWLD RETRY RETRYPROGRAM RETRYLDLOG", OK,
             failures, "retry_link")
    failures["retry_run_reply"] = command(port, "run RETRYPROGRAM", proof_reply(29))
    retry_program = get(port, "RETRYPROGRAM", folder / "retry.exe")
    retry_ld_log = get(port, "RETRYLDLOG", folder / "retry-ld.log")
    require(retry_program == linked and retry_ld_log == b"linked\r\n",
            "Retry changed the second program")
    failures["retry_program"] = identity(retry_program)
    failures["after"] = balanced(port, initial, "AS failure and retry matrix")

    drop(port, "PROGRAM", "SECOND", "SECONDASM", "NEWLOG", "NEWAS", "NEWLD", "CC",
         "RETRY", "RETRYASLOG", "RETRYPROGRAM", "RETRYLDLOG")
    final = frames(port)
    record["final"] = final._asdict()
    require(final == initial._replace(peak=final.peak) and port.line(b"buffers") == empty,
            "Self-hosted AS run leaked frames or buffers")
    print("NEWAS", len(source), "source bytes,", len(translated), "assembly bytes,",
          len(obj), "object bytes,", len(replacement_as), "program bytes; NEWLD",
          len(replacement_ld), "bytes; second program exit 29")
