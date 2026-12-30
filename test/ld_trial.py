"""test/ld_trial.py | Compare pinned Buildchain tools on real LD source.

Run explicitly with local trusted inputs. No downloads or host preprocessing
of candidate C. See docs/test/ld-trial.md for supported builds and limits.
Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import tempfile
import time

from test import coff_reader, ld_layout, ld_sections, link_object, read_sections
from test.compiler import COPY_AS, COPY_CC, COPY_LD, artifact
from test.q35.execution.check_ld_trial import observe
from test.regression import PAIRS, REPORTS, save, verify_pair
from tools.build.disk import disk_image
from tools.build.ports import CPUS, ROOT, check_efi
from tools.qemu.engine import resolve
from tools.qemu.q35 import STANDARD_VGA, guest

BUILDCHAIN = "0d0daf182ee19f34333aa154016d3410c08be066"
TINYCC = "3d75aa81765c1231b00a54249e3febb3619f0fb0"
ADAPTER = "0188d1f1cdf2187c36db838b93ff095bd29a82b5ac82cc7214ecbec15d062505"
TOOLS = {
    "CC": dict(COPY_CC, buildchain=BUILDCHAIN, bytes=18944,
               source_sha256="e9e75be3f4ee61941de8c58063d1f4e1c7a05fe100b5dd76c7a8fb4630744417",
               sha256="a01f3dc422bfd2f9daa0c38df0f3e3387fb86f1a351b83fc5f841c10078efadf"),
    "AS": dict(COPY_AS, buildchain=BUILDCHAIN, bytes=12288,
               source_sha256="92036fc7e9e0b95663056f30a44125f5da24b57b9579eecbc47196ccaa24aa1f",
               sha256="5db14b8c10ff22bfe5ba7b3d65faac8a8ec35aeeeda2ee53d944c2a446b195a3"),
    "LD": dict(COPY_LD, buildchain=BUILDCHAIN),
}
# Independent worked examples. Keep the full return word, including bit 31.
VECTORS = (("round-up", "513, 512", 1024), ("exact", "4096, 4096", 4096),
           ("zero", "0, 512", 0), ("order", "17, 4", 20),
           ("wrap", "-1, 512", 0), ("widen", "-1, 1", 4294967295),
           ("nested", "1, align(9, 8)", 16))


def examples(ld):
    if sha256(ld).hexdigest() != TOOLS["LD"]["source_sha256"]:
        raise ValueError("Unexpected LD source")
    align, = (line for line in ld.splitlines(keepends=True) if line.startswith(b"static unsigned align("))
    yield "full-ld", ld, None
    yield "malformed", align + b"long program_main(void) { return align(1, ); }\n", None
    for case, args, expected in VECTORS:
        yield case, align + f"long program_main(void) {{ return align({args}); }}\n".encode(), expected


def constant(ir):
    # Refuse ambiguous IR, including a constant return from some other function.
    body = re.findall(rb"^define [^\n]*\bi64 @program_main\(\)[^{]*\{([^}]*)\}", ir, re.M)
    if len(body) != 1:
        raise ValueError("Expected one Clang entry")
    match = re.fullmatch(rb"\s*ret i64 (-?[0-9]+)\s*", body[0])
    if not match:
        raise ValueError("Clang did not reduce the entry to a constant")
    return int(match[1])


def parser_reference(clang, folder, source):
    """Execute the same caller on a little-endian LP64 host.

    The mutable table and loops prevent constant folding. Keep the target
    IR separately and check the Clang-built LD itself inside Q35 as well.
    Only run trusted, digest-checked extracts with fixed fixtures.
    """
    main = (b"\nstatic_assert(sizeof(unsigned)==4 && sizeof(long)==8 && sizeof(void *)==8);\n"
            b"static_assert(__BYTE_ORDER__ == __ORDER_LITTLE_ENDIAN__);\n"
            b"int main(void) { return program_main() == 0 ? 0 : 1; }\n")
    output = folder / "reference"
    subprocess.run([clang, "-std=c23", "-O2", "-x", "c", "-", "-o", output],
                   input=source + main, timeout=30, check=True)
    result = subprocess.run([output], timeout=10, check=True)
    return result.returncode


def prepare(build, tinycc, folder, record, *, trial=None, seed_profile="original"):
    revision, digest, pins = BUILDCHAIN, ADAPTER, TOOLS
    if trial:
        revision, digest, pins = trial.BUILDCHAIN, trial.ADAPTER, trial.TOOLS
    link = trial is link_object
    if seed_profile != "original":
        if not link or seed_profile != "apple":
            raise ValueError("The Apple seed profile requires --link-object")
        digest, pins = link_object.APPLE_ADAPTER, link_object.APPLE_TOOLS
    record["seed_profile"] = seed_profile
    layout = trial is ld_layout or link
    parse = trial is read_sections or layout
    sections = trial is ld_sections
    adapter = build / ".build/ld-trial/md-tcc"
    if sha256(adapter.read_bytes()).hexdigest() != digest:
        raise ValueError("Unexpected host TinyCC adapter")
    for repo, expected_revision in [(build, revision), (tinycc, TINYCC)]:
        head = subprocess.check_output(["git", "-C", repo, "rev-parse", "HEAD"], text=True).strip()
        if head != expected_revision:
            raise ValueError(f"Expected {expected_revision} in {repo}")
    headers = ROOT / "test/guest/x86_64"
    record["headers"] = {}
    for header, header_digest in [
        (tinycc / "include/stddef.h", "c42eaa62f574527b8d0d64f802b20c27ebeb66feb2c3608e9b9659225ad6ed45"),
        (headers / "streams.h", "4f9583b90e312973c699e9dc5915b6559e6534f331af23e0c520b1241ebc99ac"),
    ]:
        if sha256(header.read_bytes()).hexdigest() != header_digest:
            raise ValueError(f"Unexpected header {header.name}")
        record["headers"][header.name] = header_digest
    cpu = CPUS["x86_64"]
    clang = cpu.compiler() + cpu.flags() + ["-Os", "-iquote", str(headers), "-S"]
    record.update(buildchain=revision, tinycc=TINYCC, adapter=digest, flags=clang,
                  clang=subprocess.check_output([clang[0], "--version"], text=True).splitlines()[0],
                  cases={})
    images = {}
    for name, pin in pins.items():
        images[name], record[name] = artifact(build / ".build" / pin["experiment"], folder / name, pin)

    inputs = []
    ld = (build / "experiments/ld/ld.c").read_bytes()
    cases = list(examples(ld))
    if trial:
        for example in coff_reader.examples(ld):
            if parse and example[0] == "sections":
                cases.extend(read_sections.examples(example[1]))
            else:
                cases.append(example)
    if sections or parse:
        cases.extend(ld_sections.examples(ld))
        # -Os keeps a loop for the seven-byte prefix. Use the same -O2
        # reference for every new comparison so the IR has one constant.
        record["section_flags"] = cpu.compiler() + cpu.flags() + ["-O2", "-iquote", str(headers), "-S"]
        record["tinycc_defines"] = {"bool": "_Bool", "true": "1", "false": "0"}
    if parse:
        record["tinycc_defines"]["nullptr"] = "((void *)0)"
        record["parser_reference"] = "Clang -std=c23 -O2 on LP64 host and Clang-built LD on Q35"
    if layout:
        cases.extend(ld_layout.examples(build, ld))
        record["layout_fixture_sha256"] = ld_layout.FIXTURE_SHA256
    if link:
        cases.extend(link_object.examples(build, ld))
        record["link_object_fixture_sha256"] = link_object.FIXTURE_SHA256
        record["link_object_input_sha256"] = link_object.OBJECT_SHA256
        reference = link_object.expected_image()
        (folder / "expected-inner.exe").write_bytes(reference)
        record["expected_inner_image"] = dict(bytes=len(reference), sha256=sha256(reference).hexdigest())
        # The extract declares INT32_MIN/MAX for both compiler candidates.
        # Core's forced model header reaches host stdint.h and defines those
        # macros first. The explicit x86-64 target and the executed LP64
        # static assertions retain the same model without that forced header.
        link_flags = list(record["section_flags"])
        model = str(ROOT / "tools/build/x86_model.h")
        include = link_flags.index("-include")
        if link_flags[include + 1] != model:
            raise ValueError("Unexpected forced target model")
        del link_flags[include:include + 2]
        record["link_flags"] = link_flags
    for case, source, expected in cases:
        here = folder / case
        here.mkdir()
        (here / "source.c").write_bytes(source)
        row = dict(source_sha256=sha256(source).hexdigest(), source_bytes=len(source), expected=expected)
        record["cases"][case] = row
        flags = (link_flags if link and case in link_object.VECTORS else
                 record["section_flags"] if (case in ld_sections.VECTORS or
                                              case in ld_layout.VECTORS) else clang)
        if case == "match":
            record["section_offsets"] = ld_sections.check_layout(flags[:-1], source, folder)
        ref = subprocess.run(flags + (["-emit-llvm"] if expected is not None else []) +
                             ["-x", "c", "-", "-o", "-"], input=source, capture_output=True, timeout=30)
        (here / "clang.log").write_bytes(ref.stderr)
        (here / ("clang.ll" if expected is not None else "clang.s")).write_bytes(ref.stdout)
        if case == "malformed":
            if ref.returncode != 1 or b"expected expression" not in ref.stderr:
                raise ValueError("Expected Clang syntax error")
        else:
            ref.check_returncode()
        start = time.monotonic()
        result = subprocess.run([adapter, tinycc / "include", headers], input=source,
                                capture_output=True, timeout=30)
        row["host_tcc_ms"] = round((time.monotonic() - start) * 1000, 2)
        (here / "tinycc.log").write_bytes(result.stderr)
        if expected is None:
            row["diagnostic"], reason = {
                "full-ld": ("expected long or unsigned function", b"include file 'stdint.h' not found"),
                "malformed": ("expected expression", b"expression expected"),
                "sections": ("line 28, byte 1956 - static const char unsupported",
                             b"integer multiplication unsupported") if sections else
                            ("line 4, byte 729 - expected long or unsigned function",
                             b"';' expected (got 'equal')"),
            }[case]
            row["tinycc_rejected"] = result.stderr.decode().splitlines()[-1] if result.stderr else ""
            if result.returncode != 1 or result.stdout or reason not in result.stderr:
                raise ValueError(f"Unexpected TinyCC result for {case}: {result.stderr!r}")
        else:
            # The monitor prints the entire register as an unsigned word.
            if ((layout and case in ld_layout.VECTORS) or
                    (link and case in link_object.VECTORS)):
                row["clang_value"] = parser_reference(clang[0], here, source)
                row["reference"] = "Clang -std=c23 -O2 on LP64 host"
            elif parse and case in read_sections.VECTORS:
                row["clang_value"] = parser_reference(clang[0], here, source)
                row["parser_diagnostic"] = read_sections.VECTORS[case][1]
            else:
                row["clang_value"] = constant(ref.stdout) % (1 << 64)
            if row["clang_value"] != expected:
                raise ValueError(f"Clang disagrees for {case}")
            result.check_returncode()
            if case in coff_reader.VECTORS:
                coff_reader.check_calls(case, result.stdout)
            elif case in ld_sections.VECTORS:
                ld_sections.check_calls(result.stdout)
            elif parse and case in read_sections.VECTORS:
                read_sections.check_calls(case, result.stdout)
            elif layout and case in ld_layout.VECTORS:
                ld_layout.check_calls(result.stdout)
            elif link and case in link_object.VECTORS:
                link_object.check_calls(result.stdout)
            elif b" call align\n" not in result.stdout or b".globl align" in result.stdout:
                raise ValueError("Expected a call to a local function")
            (here / "tinycc.s").write_bytes(result.stdout)
        inputs.append((case, source, expected, result.stdout))
    return images, inputs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--buildchain", type=Path, required=True)
    parser.add_argument("--tinycc", type=Path, required=True)
    trial = parser.add_mutually_exclusive_group()
    trial.add_argument("--coff-reader", dest="trial", action="store_const", const=coff_reader,
                       help="run the original COFF reader trial")
    trial.add_argument("--sections", dest="trial", action="store_const", const=ld_sections,
                       help="run alignment, readers and section comparisons")
    trial.add_argument("--read-sections", dest="trial", action="store_const", const=read_sections,
                       help="include LD's complete section parser")
    trial.add_argument("--layout", dest="trial", action="store_const", const=ld_layout,
                       help="include LD's unchanged layout function")
    trial.add_argument("--link-object", dest="trial", action="store_const", const=link_object,
                       help="include LD's pure symbol and relocation core")
    parser.add_argument("--seed-profile", choices=("original", "apple"), default="original",
                        help="select the pinned adapter and seed set (apple requires --link-object)")
    parser.add_argument("--evidence-root", type=Path, default=REPORTS)
    args = parser.parse_args()
    args.evidence_root.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="ld-trial-", dir=args.evidence_root)).resolve()
    print("LD trial", folder, flush=True)
    suite = {None: "LD alignment extract", coff_reader: "LD alignment and COFF readers",
             ld_sections: "LD alignment, COFF readers and section comparisons",
             read_sections: "LD alignment, COFF readers, names and read_sections",
             ld_layout: "LD readers, section parser and PE layout",
             link_object: "LD pure link_object core"}[args.trial]
    record = dict(suite=suite, full_linker_rebuilt=False)
    if (ROOT / ".git").exists():
        record["core"] = subprocess.check_output(["git", "-C", ROOT, "rev-parse", "HEAD"], text=True).strip()
        record["dirty"] = bool(subprocess.check_output(["git", "-C", ROOT, "status", "--porcelain"]))
    try:
        images, inputs = prepare(args.buildchain.resolve(), args.tinycc.resolve(),
                                 folder, record, trial=args.trial, seed_profile=args.seed_profile)
        monitor = (ROOT / ".build/monitor.efi").read_bytes()
        check_efi(monitor, CPUS["x86_64"], "monitor")
        record["monitor_sha256"] = sha256(monitor).hexdigest()
        fw = PAIRS["q35"][1]
        pair = fw / "edk2-x86_64-code.fd", fw / "edk2-i386-vars.fd"
        fixture = json.loads((ROOT / "tools/qemu/ovmf.json").read_text())["q35"]
        verify_pair(pair, fixture)
        machine = resolve("x86_64", folder, None, None, *pair)
        with guest(*machine, disk_image(monitor), extra=STANDARD_VGA, evidence_dir=folder) as port:
            observe(port, folder, images, inputs, record)
        verify_pair(pair, fixture)
    except Exception as exc:
        save(folder, dict(record, error=str(exc)), "failed")
        raise
    save(folder, record, "passed")
    print("LD extract passed on Q35. Full linker remains blocked.")


if __name__ == "__main__":
    main()
