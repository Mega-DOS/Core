"""test/q35/execution/check_self_host_ld.py | Rebuild and replace LD on Q35.

The seed tools create NEWLD entirely in guest memory. The observer drops the
seed LD before NEWLD links and runs a separately assembled program. See
docs/test/self-host-ld.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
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


def observe(port, folder, images, ordinary, source, second, expected, record):
    """Build NEWLD, discard seed LD and use NEWLD for every decisive link."""
    (folder / "boot.txt").write_bytes(port.ready())
    initial = frames(port)
    empty = port.line(b"buffers")
    record["initial"] = initial._asdict()
    for name, image in images.items():
        put(port, name, image)

    # Preserve the original full source's first unsupported construct before
    # switching to the complete, preprocessing-free replacement source.
    reject = record["ordinary_source"]
    put(port, "SOURCE", ordinary)
    command(port, "create ASSEMBLY 128K")
    command(port, "create CCLOG 512")
    run_tool(port, "run CC SOURCE ASSEMBLY CCLOG", ERROR, reject, "cc")
    assembly = get(port, "ASSEMBLY", folder / "ordinary-rejected.s", incomplete=True)
    log = get(port, "CCLOG", folder / "ordinary-rejected.log")
    require(assembly == b"", "Ordinary LD published assembly")
    match = re.fullmatch(
        rb"error at line 4, byte 199 - expected long or unsigned function\r\n"
        rb"arena=14742 stack_sample=(\d+)\r\n", log)
    require(match and 0 <= int(match[1]) <= 256*1024,
            f"Unexpected ordinary LD diagnostic {log!r}")
    reject.update(log=log.decode().strip(), stack_sample=int(match[1]))
    drop(port, "SOURCE", "ASSEMBLY", "CCLOG")
    reject["after"] = balanced(port, initial, "ordinary rejection")

    build = record["build"] = {"source": identity(source)}
    build["source"]["upload_ms"] = put(port, "SOURCE", source)
    command(port, "create ASSEMBLY 128K")
    command(port, "create CCLOG 512")
    run_tool(port, "run CC SOURCE ASSEMBLY CCLOG", OK, build, "cc")
    translated = get(port, "ASSEMBLY", folder / "bootstrap.s")
    cc_log = get(port, "CCLOG", folder / "cc.log")
    build["assembly"] = checked(translated, expected["assembly"], "bootstrap assembly")
    build.update(source_bytes=len(source), assembly_bytes=len(translated))
    measurements = re.fullmatch(rb"arena=(\d+) stack_sample=(\d+)\r\n", cc_log)
    require(measurements, f"Unexpected CC measurements {cc_log!r}")
    arena, stack_sample = map(int, measurements.groups())
    require(arena == len(source) + len(translated) and 0 <= stack_sample <= 256*1024,
            f"Wrong CC measurements {cc_log!r}")
    build.update(arena=arena, stack_sample=stack_sample)
    build["cc_log"] = cc_log.decode().strip()
    build["after_cc"] = balanced(port, initial, "CC")

    command(port, "create OBJECT 32K")
    command(port, "create ASLOG 512")
    run_tool(port, "run AS ASSEMBLY OBJECT ASLOG", OK, build, "as")
    obj = get(port, "OBJECT", folder / "bootstrap.obj")
    as_log = get(port, "ASLOG", folder / "as.log")
    require(as_log == b"assembled\r\n", f"Unexpected AS diagnostic {as_log!r}")
    check_abi(obj)
    build["object"] = checked(obj, expected["object"], "bootstrap object")
    build["after_as"] = balanced(port, initial, "AS")

    command(port, "create NEWLD 32K")
    command(port, "create LDLOG 512")
    run_tool(port, "run LD OBJECT NEWLD LDLOG", OK, build, "seed_ld")
    replacement = get(port, "NEWLD", folder / "NEWLD.EXE")
    ld_log = get(port, "LDLOG", folder / "seed-ld.log")
    require(ld_log == b"linked\r\n", f"Unexpected seed LD diagnostic {ld_log!r}")
    check_program(replacement, CPUS["x86_64"], "NEWLD")
    build["replacement"] = checked(replacement, expected["replacement"], "rebuilt LD")
    reserve, commit = unpack_from("<QQ", replacement, 216 + 72)
    require(reserve == commit == 16384, "Unexpected rebuilt LD stack request")
    build["stack_bytes"] = reserve
    build["after_seed_ld"] = balanced(port, initial, "seed LD")

    # NEWLD remains, but the source, intermediates and seed LD do not. Keeping
    # CC temporarily lets Core's generic exporter prove failed outputs remain
    # inadmissible as input during the failure matrix below.
    drop(port, "SOURCE", "ASSEMBLY", "CCLOG", "OBJECT", "ASLOG", "LDLOG", "LD")
    require(not re.search(rb"^LD +", port.line(b"buffers"), re.M),
            "Seed LD survived replacement")

    program = record["second_program"] = {"source": identity(second)}
    program["source"]["upload_ms"] = put(port, "SECONDASM", second)
    command(port, "create SECOND 16K")
    command(port, "create SECONDASLOG 512")
    run_tool(port, "run AS SECONDASM SECOND SECONDASLOG", OK, program, "as")
    second_object = get(port, "SECOND", folder / "second.obj")
    second_log = get(port, "SECONDASLOG", folder / "second-as.log")
    require(second_log == b"assembled\r\n", f"Unexpected second AS diagnostic {second_log!r}")
    check_abi(second_object)
    program["object"] = checked(second_object, expected["second_object"], "second object")
    drop(port, "SECONDASM", "SECONDASLOG", "AS")

    command(port, "create PROGRAM 16K")
    command(port, "create NEWLOG 512")
    run_tool(port, "run NEWLD SECOND PROGRAM NEWLOG", OK, program, "new_ld")
    program["run_reply"] = command(port, "run PROGRAM", proof_reply(29))
    linked = get(port, "PROGRAM", folder / "second.exe")
    new_log = get(port, "NEWLOG", folder / "new-ld.log")
    require(new_log == b"linked\r\n", f"Unexpected rebuilt LD diagnostic {new_log!r}")
    check_program(linked, CPUS["x86_64"], "PROGRAM")
    program["image"] = checked(linked, expected["second_image"], "second image")
    program["after"] = balanced(port, initial, "rebuilt LD and second program")
    drop(port, "NEWLOG")

    failures = record["failures"] = {}
    damaged = bytes((second_object[0] ^ 1,)) + second_object[1:]
    put(port, "BAD", damaged)
    command(port, "create REJECTED 16K")
    command(port, "create BADLOG 512")
    run_tool(port, "run NEWLD BAD REJECTED BADLOG", ERROR, failures, "damaged")
    rejected = get(port, "REJECTED", folder / "rejected.exe", incomplete=True)
    bad_log = get(port, "BADLOG", folder / "damaged.log")
    require(rejected == b"" and bad_log == b"AMD64 COFF header\r\n",
            "Rebuilt LD accepted damaged input")
    failures["damaged_log"] = bad_log.decode().strip()
    drop(port, "BAD", "REJECTED", "BADLOG")

    command(port, "create NOLOG 16K")
    run_tool(port, "run NEWLD SECOND NOLOG",
             "Running\r\nOutput incomplete\r\nUser CS 33  exit 2", failures, "missing_log")
    require(get(port, "NOLOG", folder / "missing-log.exe", incomplete=True) == b"",
            "Missing log published output")
    drop(port, "NOLOG")

    command(port, f"create SHORT {len(linked)-1}")
    command(port, "create SHORTLOG 512")
    run_tool(port, "run NEWLD SECOND SHORT SHORTLOG", ERROR, failures, "short_output")
    prefix = get(port, "SHORT", folder / "short.exe", incomplete=True)
    short_log = get(port, "SHORTLOG", folder / "short-output.log")
    require(prefix == linked[:-1] and short_log == b"output full\r\n",
            "Wrong short-output prefix or diagnostic")
    failures["prefix"] = identity(prefix)
    drop(port, "SHORT", "SHORTLOG")

    command(port, "create LOGPROGRAM 16K")
    command(port, "create TINYLOG 4")
    run_tool(port, "run NEWLD SECOND LOGPROGRAM TINYLOG",
             "Running\r\nOutput incomplete\r\nDiagnostics incomplete\r\nUser CS 33  exit 2",
             failures, "short_log")
    complete_but_failed = get(port, "LOGPROGRAM", folder / "short-log.exe", incomplete=True)
    tiny_log = get(port, "TINYLOG", folder / "short.log", incomplete=True)
    require(complete_but_failed == linked and tiny_log == b"link",
            "Short log changed linked bytes or prefix")
    failures["short_log_prefix"] = tiny_log.decode()
    drop(port, "LOGPROGRAM", "TINYLOG")

    command(port, "create RETRY 16K")
    command(port, "create RETRYLOG 512")
    run_tool(port, "run NEWLD SECOND RETRY RETRYLOG", OK, failures, "retry")
    failures["retry_run_reply"] = command(port, "run RETRY", proof_reply(29))
    retry = get(port, "RETRY", folder / "retry.exe")
    retry_log = get(port, "RETRYLOG", folder / "retry.log")
    require(retry == linked and retry_log == b"linked\r\n", "Retry changed the second program")
    failures["retry"] = identity(retry)
    failures["after"] = balanced(port, initial, "failure and retry matrix")

    drop(port, "PROGRAM", "SECOND", "NEWLD", "CC", "RETRY", "RETRYLOG")
    final = frames(port)
    record["final"] = final._asdict()
    require(final == initial._replace(peak=final.peak) and port.line(b"buffers") == empty,
            "Self-hosted LD run leaked frames or buffers")
    print("NEWLD", len(source), "source bytes,", len(translated), "assembly bytes,",
          len(obj), "object bytes,", len(replacement), "program bytes; second program exit 29")
