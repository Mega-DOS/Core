"""test/q35/execution/check_self_host_cc.py | Remove all three Q35 seed tools.

Seed CC, AS and LD create NEWCC. NEWCC creates NEWAS and, with NEWAS, NEWLD.
All seeds are dropped before the rebuilt trio creates a second C program.
See docs/test/self-host-cc.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from hashlib import sha256
import re
from struct import unpack_from
from time import monotonic

from monitor.tools.artifacts import export
from test.q35.execution.check_compiler import ERROR, OK, elapsed, get, put
from test.q35.execution.check_native_copy import check_abi
from test.q35.execution.check_stack import frames
from test.q35.execution.check_streams import command
from test.q35.execution.compiler_output import proof_reply
from test.q35.startup.check_guest import require
from tools.build.ports import CPUS, check_program
from tools.qemu.q35 import READY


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
    port.write(line.encode() + b"\r\n")
    reply = port.until(b"*", timeout=15, alternate=READY).decode()
    require(reply == expected + "\r\n*",
            f"{line} returned {reply!r}, expected {expected!r}")
    row[key + "_reply"] = reply
    row[key + "_ms"] = elapsed(start)


def incomplete(port, name, destination):
    command(port, "save " + name, "Incomplete output. Use dump")
    command(port, "run NEWCC " + name,
            "RUN refused Input requires a complete buffer")
    path, size = export(port, name, destination, diagnostic=True)
    data = path.read_bytes()
    require(len(data) == size, f"Short export of {name}")
    return data


def compiler_measurements(log, source, assembly, row):
    match = re.fullmatch(rb"arena=(\d+) stack_sample=(\d+)\r\n", log)
    require(match, f"Unexpected CC measurements {log!r}")
    arena, stack_sample = map(int, match.groups())
    require(arena == len(source) + len(assembly) and 0 <= stack_sample <= 256*1024,
            f"Wrong CC measurements {log!r}")
    row.update(arena=arena, stack_sample=stack_sample, cc_log=log.decode().strip())


def program_stack(image, row, name):
    reserve, commit = unpack_from("<QQ", image, 216 + 72)
    require(reserve == commit == 16384, f"Unexpected rebuilt {name} stack request")
    row["stack_bytes"] = reserve


def observe(port, folder, images, sources, second, expected, record):
    """Build all replacements, discard all seeds and run a second C program."""
    (folder / "boot.txt").write_bytes(port.ready())
    initial = frames(port)
    empty = port.line(b"buffers")
    record["initial"] = initial._asdict()
    for name, image in images.items():
        put(port, name, image)

    # Preserve ordinary CC's first unsupported construct before selecting its
    # complete preprocessing-free bootstrap form.
    reject = record["ordinary_source"] = identity(sources["ordinary_cc"])
    put(port, "SOURCE", sources["ordinary_cc"])
    command(port, "create ASSEMBLY 448K")
    command(port, "create CCLOG 512")
    run_tool(port, "run CC SOURCE ASSEMBLY CCLOG", ERROR, reject, "cc")
    require(get(port, "ASSEMBLY", folder / "ordinary-cc-rejected.s", incomplete=True) == b"",
            "Ordinary CC published assembly")
    log = get(port, "CCLOG", folder / "ordinary-cc-rejected.log")
    match = re.fullmatch(
        rb"error at line 4, byte 230 - expected long or unsigned function\r\n"
        rb"arena=61182 stack_sample=(\d+)\r\n", log)
    require(match and 0 <= int(match[1]) <= 256*1024,
            f"Unexpected ordinary CC diagnostic {log!r}")
    reject.update(log=log.decode().strip(), stack_sample=int(match[1]))
    drop(port, "SOURCE", "ASSEMBLY", "CCLOG")
    reject["after"] = balanced(port, initial, "ordinary CC rejection")

    compiler = record["compiler"] = {"source": identity(sources["cc"])}
    compiler["source"]["upload_ms"] = put(port, "CCSOURCE", sources["cc"])
    command(port, "create CCASSEMBLY 448K")
    command(port, "create CCCLOG 512")
    run_tool(port, "run CC CCSOURCE CCASSEMBLY CCCLOG", OK, compiler, "seed_cc")
    cc_assembly = get(port, "CCASSEMBLY", folder / "bootstrap-cc.s")
    cc_log = get(port, "CCCLOG", folder / "cc-seed-cc.log")
    compiler["assembly"] = checked(cc_assembly, expected["cc_assembly"],
                                   "bootstrap CC assembly")
    compiler_measurements(cc_log, sources["cc"], cc_assembly, compiler)
    compiler["after_seed_cc"] = balanced(port, initial, "seed CC")

    command(port, "create CCOBJECT 128K")
    command(port, "create CCASLOG 512")
    run_tool(port, "run AS CCASSEMBLY CCOBJECT CCASLOG", OK, compiler, "seed_as")
    cc_object = get(port, "CCOBJECT", folder / "bootstrap-cc.obj")
    as_log = get(port, "CCASLOG", folder / "cc-seed-as.log")
    require(as_log == b"assembled\r\n", f"Unexpected seed AS diagnostic {as_log!r}")
    check_abi(cc_object)
    compiler["object"] = checked(cc_object, expected["cc_object"], "bootstrap CC object")
    compiler["after_seed_as"] = balanced(port, initial, "seed AS for CC")

    command(port, "create NEWCC 96K")
    command(port, "create CCLDLOG 512")
    run_tool(port, "run LD CCOBJECT NEWCC CCLDLOG", OK, compiler, "seed_ld")
    replacement_cc = get(port, "NEWCC", folder / "NEWCC.EXE")
    ld_log = get(port, "CCLDLOG", folder / "cc-seed-ld.log")
    require(ld_log == b"linked\r\n", f"Unexpected seed LD diagnostic {ld_log!r}")
    check_program(replacement_cc, CPUS["x86_64"], "NEWCC")
    compiler["replacement"] = checked(replacement_cc, expected["new_cc"], "rebuilt CC")
    program_stack(replacement_cc, compiler, "CC")
    compiler["after_seed_ld"] = balanced(port, initial, "seed LD for CC")
    drop(port, "CCSOURCE", "CCASSEMBLY", "CCCLOG", "CCOBJECT", "CCASLOG", "CCLDLOG")

    assembler = record["assembler"] = {"source": identity(sources["as"])}
    assembler["source"]["upload_ms"] = put(port, "ASOURCE", sources["as"])
    command(port, "create ASASSEMBLY 256K")
    command(port, "create ASCCLOG 512")
    run_tool(port, "run NEWCC ASOURCE ASASSEMBLY ASCCLOG", OK, assembler, "new_cc")
    as_assembly = get(port, "ASASSEMBLY", folder / "bootstrap-as.s")
    as_cc_log = get(port, "ASCCLOG", folder / "as-new-cc.log")
    assembler["assembly"] = checked(as_assembly, expected["as_assembly"],
                                    "bootstrap AS assembly")
    compiler_measurements(as_cc_log, sources["as"], as_assembly, assembler)
    assembler["after_new_cc"] = balanced(port, initial, "NEWCC for AS")

    command(port, "create ASOBJECT 128K")
    command(port, "create ASASLOG 512")
    run_tool(port, "run AS ASASSEMBLY ASOBJECT ASASLOG", OK, assembler, "seed_as")
    as_object = get(port, "ASOBJECT", folder / "bootstrap-as.obj")
    as_seed_log = get(port, "ASASLOG", folder / "as-seed-as.log")
    require(as_seed_log == b"assembled\r\n",
            f"Unexpected seed AS diagnostic {as_seed_log!r}")
    check_abi(as_object)
    assembler["object"] = checked(as_object, expected["as_object"], "bootstrap AS object")

    command(port, "create NEWAS 64K")
    command(port, "create ASLDLOG 512")
    run_tool(port, "run LD ASOBJECT NEWAS ASLDLOG", OK, assembler, "seed_ld")
    replacement_as = get(port, "NEWAS", folder / "NEWAS.EXE")
    as_ld_log = get(port, "ASLDLOG", folder / "as-seed-ld.log")
    require(as_ld_log == b"linked\r\n", f"Unexpected seed LD diagnostic {as_ld_log!r}")
    check_program(replacement_as, CPUS["x86_64"], "NEWAS")
    assembler["replacement"] = checked(replacement_as, expected["new_as"], "rebuilt AS")
    program_stack(replacement_as, assembler, "AS")
    assembler["after"] = balanced(port, initial, "rebuilt AS")
    drop(port, "ASOURCE", "ASASSEMBLY", "ASCCLOG", "ASOBJECT", "ASASLOG", "ASLDLOG")

    linker = record["linker"] = {"source": identity(sources["ld"])}
    linker["source"]["upload_ms"] = put(port, "LDSOURCE", sources["ld"])
    command(port, "create LDASSEMBLY 128K")
    command(port, "create LDCCLOG 512")
    run_tool(port, "run NEWCC LDSOURCE LDASSEMBLY LDCCLOG", OK, linker, "new_cc")
    ld_assembly = get(port, "LDASSEMBLY", folder / "bootstrap-ld.s")
    ld_cc_log = get(port, "LDCCLOG", folder / "ld-new-cc.log")
    linker["assembly"] = checked(ld_assembly, expected["ld_assembly"],
                                 "bootstrap LD assembly")
    compiler_measurements(ld_cc_log, sources["ld"], ld_assembly, linker)

    command(port, "create LDOBJECT 32K")
    command(port, "create LDASLOG 512")
    run_tool(port, "run NEWAS LDASSEMBLY LDOBJECT LDASLOG", OK, linker, "new_as")
    ld_object = get(port, "LDOBJECT", folder / "bootstrap-ld.obj")
    ld_as_log = get(port, "LDASLOG", folder / "ld-new-as.log")
    require(ld_as_log == b"assembled\r\n", f"Unexpected NEWAS diagnostic {ld_as_log!r}")
    check_abi(ld_object)
    linker["object"] = checked(ld_object, expected["ld_object"], "bootstrap LD object")

    command(port, "create NEWLD 32K")
    command(port, "create LDLDLOG 512")
    run_tool(port, "run LD LDOBJECT NEWLD LDLDLOG", OK, linker, "seed_ld")
    replacement_ld = get(port, "NEWLD", folder / "NEWLD.EXE")
    new_ld_log = get(port, "LDLDLOG", folder / "ld-seed-ld.log")
    require(new_ld_log == b"linked\r\n", f"Unexpected seed LD diagnostic {new_ld_log!r}")
    check_program(replacement_ld, CPUS["x86_64"], "NEWLD")
    linker["replacement"] = checked(replacement_ld, expected["new_ld"], "rebuilt LD")
    program_stack(replacement_ld, linker, "LD")
    linker["after"] = balanced(port, initial, "rebuilt LD")
    drop(port, "LDSOURCE", "LDASSEMBLY", "LDCCLOG", "LDOBJECT", "LDASLOG",
         "LDLDLOG", "CC", "AS", "LD")
    inventory = port.line(b"buffers")
    require(not re.search(rb"^(?:CC|AS|LD) +", inventory, re.M),
            "A seed tool survived replacement")
    record["seed_free_inventory"] = inventory.decode()

    program = record["second_program"] = {"source": identity(second)}
    program["source"]["upload_ms"] = put(port, "SECONDSRC", second)
    command(port, "create SECONDASM 4K")
    command(port, "create SECONDCCLOG 512")
    run_tool(port, "run NEWCC SECONDSRC SECONDASM SECONDCCLOG", OK, program, "new_cc")
    second_assembly = get(port, "SECONDASM", folder / "second.s")
    second_cc_log = get(port, "SECONDCCLOG", folder / "second-cc.log")
    program["assembly"] = checked(second_assembly, expected["second_assembly"],
                                  "second assembly")
    compiler_measurements(second_cc_log, second, second_assembly, program)

    command(port, "create SECONDOBJ 16K")
    command(port, "create SECONDASLOG 512")
    run_tool(port, "run NEWAS SECONDASM SECONDOBJ SECONDASLOG", OK, program, "new_as")
    second_object = get(port, "SECONDOBJ", folder / "second.obj")
    second_as_log = get(port, "SECONDASLOG", folder / "second-as.log")
    require(second_as_log == b"assembled\r\n",
            f"Unexpected second AS diagnostic {second_as_log!r}")
    check_abi(second_object)
    program["object"] = checked(second_object, expected["second_object"], "second object")

    command(port, "create PROGRAM 16K")
    command(port, "create NEWLOG 512")
    run_tool(port, "run NEWLD SECONDOBJ PROGRAM NEWLOG", OK, program, "new_ld")
    program["run_reply"] = command(port, "run PROGRAM", proof_reply(29))
    linked = get(port, "PROGRAM", folder / "second.exe")
    program_log = get(port, "NEWLOG", folder / "second-ld.log")
    require(program_log == b"linked\r\n", f"Unexpected rebuilt LD diagnostic {program_log!r}")
    check_program(linked, CPUS["x86_64"], "PROGRAM")
    program["image"] = checked(linked, expected["second_image"], "second image")
    program["after"] = balanced(port, initial, "seed-free second program")

    failures = record["compiler_failures"] = {}
    malformed = second.replace(b"29", b"")
    put(port, "BADSOURCE", malformed)
    command(port, "create BADOUT 1K")
    command(port, "create BADCCLOG 512")
    run_tool(port, "run NEWCC BADSOURCE BADOUT BADCCLOG", ERROR,
             failures, "malformed")
    rejected = incomplete(port, "BADOUT", folder / "rejected.s")
    bad_log = get(port, "BADCCLOG", folder / "malformed.log")
    require(rejected == b"" and bad_log ==
            b"error at line 16, byte 464 - expected expression\r\n"
            b"arena=2759 stack_sample=0\r\n",
            "Rebuilt CC accepted malformed source")
    failures["malformed_log"] = bad_log.decode().strip()
    drop(port, "BADSOURCE", "BADOUT", "BADCCLOG")

    command(port, "create NOOUT 1K")
    run_tool(port, "run NEWCC SECONDSRC NOOUT",
             "Running\r\nOutput incomplete\r\nUser CS 33  exit 2",
             failures, "missing_log")
    require(incomplete(port, "NOOUT", folder / "missing-log.s") == b"",
            "Missing log published assembly")
    drop(port, "NOOUT")

    command(port, f"create SHORTASM {len(second_assembly)-1}")
    command(port, "create SHORTCCLOG 512")
    run_tool(port, "run NEWCC SECONDSRC SHORTASM SHORTCCLOG", ERROR,
             failures, "short_output")
    prefix = incomplete(port, "SHORTASM", folder / "short.s")
    short_log = get(port, "SHORTCCLOG", folder / "short-output.log")
    require(prefix == second_assembly[:-1] and short_log ==
            b"error at line 18, byte 470 - output full\r\n"
            b"arena=2788 stack_sample=0\r\n",
            "Wrong short-assembly prefix or diagnostic")
    failures["prefix"] = identity(prefix)
    drop(port, "SHORTASM", "SHORTCCLOG")

    command(port, "create LOGOUT 4K")
    command(port, "create TINYCCLOG 4")
    run_tool(port, "run NEWCC SECONDSRC LOGOUT TINYCCLOG",
             "Running\r\nOutput incomplete\r\nDiagnostics incomplete\r\nUser CS 33  exit 2",
             failures, "short_log")
    complete_but_failed = incomplete(port, "LOGOUT", folder / "short-log.s")
    tiny_log = incomplete(port, "TINYCCLOG", folder / "short-cc.log")
    require(complete_but_failed == second_assembly and tiny_log == b"aren",
            "Short log changed compiled bytes or prefix")
    failures["short_log_prefix"] = tiny_log.decode()
    drop(port, "LOGOUT", "TINYCCLOG")

    command(port, "create RETRYASM 4K")
    command(port, "create RETRYCCLOG 512")
    run_tool(port, "run NEWCC SECONDSRC RETRYASM RETRYCCLOG", OK,
             failures, "retry_cc")
    retry_assembly = get(port, "RETRYASM", folder / "retry.s")
    retry_cc_log = get(port, "RETRYCCLOG", folder / "retry-cc.log")
    require(retry_assembly == second_assembly and retry_cc_log == second_cc_log,
            "Retry changed the second assembly")
    failures["retry_assembly"] = identity(retry_assembly)

    command(port, "create RETRYOBJ 16K")
    command(port, "create RETRYASLOG 512")
    run_tool(port, "run NEWAS RETRYASM RETRYOBJ RETRYASLOG", OK,
             failures, "retry_as")
    retry_object = get(port, "RETRYOBJ", folder / "retry.obj")
    retry_as_log = get(port, "RETRYASLOG", folder / "retry-as.log")
    require(retry_object == second_object and retry_as_log == second_as_log,
            "Retry changed the second object")

    command(port, "create RETRYPROGRAM 16K")
    command(port, "create RETRYLDLOG 512")
    run_tool(port, "run NEWLD RETRYOBJ RETRYPROGRAM RETRYLDLOG", OK,
             failures, "retry_ld")
    failures["retry_run_reply"] = command(port, "run RETRYPROGRAM", proof_reply(29))
    retry_program = get(port, "RETRYPROGRAM", folder / "retry.exe")
    retry_ld_log = get(port, "RETRYLDLOG", folder / "retry-ld.log")
    require(retry_program == linked and retry_ld_log == program_log,
            "Retry changed the second program")
    failures["retry_program"] = identity(retry_program)
    failures["after"] = balanced(port, initial, "CC failure and retry matrix")

    drop(port, "PROGRAM", "SECONDSRC", "SECONDASM", "SECONDCCLOG", "SECONDOBJ",
         "SECONDASLOG", "NEWLOG", "NEWCC", "NEWAS", "NEWLD", "RETRYASM",
         "RETRYCCLOG", "RETRYOBJ", "RETRYASLOG", "RETRYPROGRAM", "RETRYLDLOG")
    final = frames(port)
    record["final"] = final._asdict()
    require(final == initial._replace(peak=final.peak) and port.line(b"buffers") == empty,
            "Self-hosted toolset run leaked frames or buffers")
    print("NEWCC", len(sources["cc"]), "source bytes,", len(cc_assembly),
          "assembly bytes,", len(cc_object), "object bytes,", len(replacement_cc),
          "program bytes; NEWAS", len(replacement_as), "bytes; NEWLD",
          len(replacement_ld), "bytes; second C program exit 29")
