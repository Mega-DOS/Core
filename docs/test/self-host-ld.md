# Rebuild and replace LD on Q35

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

This focused qualification rebuilds the complete linker inside Stage 0 and
then removes the seed linker. The rebuilt PE links a separately assembled
program, and that program exits 29. This is the first replacement slice in
[Buildchain #12](https://github.com/Mega-DOS/Buildchain/issues/12) and
[Core #81](https://github.com/Mega-DOS/Core/issues/81). The proof uses one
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
git -C ../Buildchain fetch origin refs/pull/13/head || exit 1
test "$(git -C ../Buildchain rev-parse FETCH_HEAD)" = 2ca943dfaa8cac21e0f83c3fe814b934739af28c || exit 1
git -C ../Buildchain switch --detach 2ca943dfaa8cac21e0f83c3fe814b934739af28c
make -C ../Buildchain stream-compiler assembler linker MD_CORE=../Core-cc65
```

The default `original` profile requires these three seed images.

| Tool | Bytes | SHA-256 |
| --- | ---: | --- |
| CC | 45056 | `f4d046b041f833404b2ce84d72c0846011a6fdc4accecd19b588eba2ff990c24` |
| AS | 15360 | `8da56a9e2ddaa1e555e883c48e6541a53fcbc61e0ca7a5e6c8b7a4bf015f4651` |
| LD | 8704 | `fdfca1eb5a66aa7852abcd3915f1cc95ee7f133dead89cc6e48bffa0e56f941f` |

The driver also checks the complete 15,673-byte
[`bootstrap.c`](https://github.com/Mega-DOS/Buildchain/blob/2ca943dfaa8cac21e0f83c3fe814b934739af28c/experiments/ld/bootstrap.c)
and the original 14,736-byte `ld.c` by SHA-256. The replacement source has no
include directive and the guest receives it verbatim. There is no host
preprocessing, source extraction or helper object in the guest proof.

## Run the proof

Run the original seed set on Q35 with the default profile.

```sh
make self-host-ld BUILDCHAIN=../Buildchain
```

For arm64 macOS with Apple Clang 21.0.0 (`clang-2100.5.3.3`) and Zig
0.14.1 providing LLD 19.1.7, use the separate
[`APPLE_HASHES` set](../../test/self_host_ld.py). The guest source and
expected outputs stay the same.

```sh
make self-host-ld BUILDCHAIN=../Buildchain SELF_HOST_LD_ARGS="--seed-profile apple"
```

Both profiles require QEMU 10.0.12. To select the executable, include
`--qemu=/path/to/qemu-system-x86_64` in `SELF_HOST_LD_ARGS`. The driver uses
the pinned firmware pair under `.build/firmware` by default. Pass both
`--code` and `--vars` to use that same verified fixture elsewhere.

The [driver](../../test/self_host_ld.py) checks the checkout, source, manifests,
monitor, firmware and emulator identities. The
[Q35 observer](../../test/q35/execution/check_self_host_ld.py) exports copies
of the assembly, objects and images for inspection as each stage finishes.
The next tool consumes the original guest buffer directly. No build step
uses a host-edited or reuploaded intermediate.

1. Give ordinary `ld.c` to CC and preserve its first exact unsupported-source
   diagnostic. It must publish no assembly.
2. Give complete `bootstrap.c` to seed CC, pass the 90,089-byte assembly to
   seed AS, and pass the 20,319-byte object to seed LD.
3. Check the resulting 19,456-byte `NEWLD` image and its 16 KiB stack request,
   then drop the seed `LD` buffer.
4. Assemble a separate 62-byte return-29 source into a 159-byte object. Run
   `NEWLD` to create a 1,024-byte program and execute it.
5. Upload a separate copy of the second object with a damaged header. Test
   the damaged input, a missing log, a one-byte-short output and a four-byte
   log. Retry with the original guest object and fresh output buffers,
   compare the complete program byte-for-byte and execute it again.
6. Require the final frame ledger and buffer inventory to match the initial
   state, apart from the recorded peak.

The replacement's dynamic log calls preserve exact linker diagnostics. A
short program destination contains the expected prefix and `output full`. A
short log contains `link`. Neither failed buffer is admissible as input.

## Read the evidence

Each run creates `.build/regression/self-host-ld-*/report.json`. The report
identifies the selected seed profile, emulator, firmware, monitor and disk.
Compare the source byte counts and SHA-256 digests with the pinned inputs.
Check the output digests against the adjacent guest exports. The report lists
the compiler's arena and stack samples, stack requests, tool timings, failure
replies and frame ledgers. A zero stack sample means the measurement was
unavailable. A passing report records both executions that returned 29.

Continue with [the AS and LD rebuild](self-host-as.md).
