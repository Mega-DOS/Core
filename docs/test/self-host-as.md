# Rebuild and replace AS and LD on Q35

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

This focused qualification rebuilds the complete assembler inside Stage 0,
uses that replacement to assemble a rebuilt linker and a second program, and
then removes both seed tools. The rebuilt linker links the separately assembled
program, and that program exits 29. This is the AS replacement slice in
[Buildchain #14](https://github.com/Mega-DOS/Buildchain/issues/14) and
[Core #83](https://github.com/Mega-DOS/Core/issues/83). The proof uses one
Q35 firmware pair.

## Prepare the immutable inputs

Start in Core with clean sibling checkouts. Skip the clone commands for
existing trial directories. An ordinary clone omits the historical pull
request head, so fetch it explicitly and verify the full revision first.
All three manifests must report `dirty: false`.

```sh
git clone --no-checkout https://github.com/Mega-DOS/Core.git ../Core-cc65
git -C ../Core-cc65 switch --detach ac82d547e7a8ab3bd1ab0c38ef29e6761cb0c3ab
git clone --no-checkout https://github.com/Mega-DOS/Buildchain.git ../Buildchain
git -C ../Buildchain fetch origin refs/pull/15/head || exit 1
test "$(git -C ../Buildchain rev-parse FETCH_HEAD)" = ccedb1ddb3492273d9bbd87d0acd645d2b0e35ba || exit 1
git -C ../Buildchain switch --detach ccedb1ddb3492273d9bbd87d0acd645d2b0e35ba
make -C ../Buildchain stream-compiler assembler linker MD_CORE=../Core-cc65
```

The default `original` profile requires these three seed images.

| Tool | Bytes | SHA-256 |
| --- | ---: | --- |
| CC | 45056 | `b856697b05df4ac8e036ea5c919eb47c331af7defb56766f9ee6ef595a371fd5` |
| AS | 15360 | `8d783c7bb2129cefde369b18b269d9504f1df26a5ec95fc19b6a444d4fe4bab3` |
| LD | 8704 | `fdfca1eb5a66aa7852abcd3915f1cc95ee7f133dead89cc6e48bffa0e56f941f` |

The driver also checks the complete 27,373-byte
[`bootstrap.c`](https://github.com/Mega-DOS/Buildchain/blob/ccedb1ddb3492273d9bbd87d0acd645d2b0e35ba/experiments/as/bootstrap.c),
the original 24,493-byte `as.c` and the complete 15,673-byte replacement-LD
source by SHA-256. Both replacement sources have no include directive and the
guest receives them verbatim. There is no host preprocessing, source
extraction or helper object in the guest proof.

## Run the proof

Run the original seed set on Q35 with the default profile.

```sh
make self-host-as BUILDCHAIN=../Buildchain
```

For arm64 macOS with Apple Clang 21.0.0 (`clang-2100.5.3.3`) and Zig
0.14.1 providing LLD 19.1.7, use the separate
[`APPLE_HASHES` set](../../test/self_host_as.py). The guest source and
expected outputs stay the same.

```sh
make self-host-as BUILDCHAIN=../Buildchain SELF_HOST_AS_ARGS="--seed-profile apple"
```

Both profiles require QEMU 10.0.12. To select the executable, include
`--qemu=/path/to/qemu-system-x86_64` in `SELF_HOST_AS_ARGS`. The driver uses
the pinned firmware pair under `.build/firmware` by default. Pass both
`--code` and `--vars` to use that same verified fixture elsewhere.

The [driver](../../test/self_host_as.py) checks the checkout, sources,
manifests, monitor, firmware and emulator identities. The
[Q35 observer](../../test/q35/execution/check_self_host_as.py) exports copies
of the assembly, objects and images for inspection as each stage finishes.
The next tool consumes the original guest buffer directly. No build step
uses a host-edited or reuploaded intermediate.

1. Give ordinary `as.c` to CC and preserve its first exact unsupported-source
   diagnostic. It must publish no assembly.
2. Give complete AS `bootstrap.c` to seed CC, pass the 178,276-byte assembly to
   seed AS, and pass the 42,102-byte object to seed LD.
3. Check the resulting 37,376-byte `NEWAS` image and its 16 KiB stack request.
4. Give complete LD `bootstrap.c` to seed CC. Use `NEWAS` to produce its
   20,319-byte object, and use seed LD once to create `NEWLD`.
5. Drop seed `AS` and seed `LD`. Use `NEWAS` to assemble the separate 62-byte
   return-29 source, use `NEWLD` to link its 1,024-byte program, and execute it.
6. Reuse `NEWAS` against malformed assembly, a missing log, a one-byte-short
   object and a four-byte log. Retry in fresh buffers, compare the complete
   object and program byte-for-byte, and execute the program again.
7. Require the final frame ledger and buffer inventory to match the initial
   state, apart from the recorded peak.

The replacement's dynamic log calls preserve exact assembler diagnostics. A
short object destination keeps the expected prefix and reports `output full`. A short log contains `asse`. Neither failed buffer is admissible as
input.

## Read the evidence

Each run creates `.build/regression/self-host-as-*/report.json`. The report
identifies the selected seed profile, emulator, firmware, monitor and disk.
Compare the source byte counts and SHA-256 digests with the pinned inputs.
Check the output digests against the adjacent guest exports. The report lists
the compiler's arena and stack samples, stack requests, tool timings, failure
replies and frame ledgers. A zero stack sample means the measurement was
unavailable. A passing report records both executions that returned 29.

Continue with [the full CC, AS and LD rebuild](self-host-cc.md).
