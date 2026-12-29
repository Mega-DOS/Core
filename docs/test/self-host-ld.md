# Rebuild and replace LD on Q35

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

This focused qualification rebuilds the complete linker inside Stage 0 and
then removes the seed linker. The rebuilt PE links a separately assembled
program, and that program exits 29. This is the first replacement slice in
[Buildchain #12](https://github.com/Mega-DOS/Buildchain/issues/12) and
[Core #81](https://github.com/Mega-DOS/Core/issues/81). It does not expand the
QEMU or firmware matrix; that work follows self-hosted CC, AS and LD.

## Prepare the immutable inputs

Use the archived Core writer already required by Buildchain, then build all
three seeds from the pinned revision. The manifests must report `dirty: false`.

```sh
git -C ../Buildchain switch --detach 2ca943dfaa8cac21e0f83c3fe814b934739af28c
make -C ../Buildchain stream-compiler assembler linker MD_CORE=.build/core-cc65
```

The Q35 driver admits only these files and clean manifests:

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

Build Core and start one disposable Q35 guest:

```sh
make self-host-ld BUILDCHAIN=../Buildchain
```

Set `SELF_HOST_LD_ARGS=--qemu=/path/to/qemu-system-x86_64` to select a
particular QEMU 10 executable. The default firmware files are the pinned pair
under `.build/firmware`; `--code` and `--vars` may select the same verified
fixture elsewhere.

The [driver](../../test/self_host_ld.py) checks the checkout, source, manifests,
monitor, firmware and emulator identities. The
[Q35 observer](../../test/q35/execution/check_self_host_ld.py) then performs
this sequence without retrieving or changing an intermediate:

1. Give ordinary `ld.c` to CC and preserve its first exact unsupported-source
   diagnostic. It must publish no assembly.
2. Give complete `bootstrap.c` to seed CC, pass the 90,089-byte assembly to
   seed AS, and pass the 20,319-byte object to seed LD.
3. Check the resulting 19,456-byte `NEWLD` image and its 16 KiB stack request,
   then drop the seed `LD` buffer.
4. Assemble a separate 62-byte return-29 source into a 159-byte object. Run
   `NEWLD`, not seed LD, to create a 1,024-byte program and execute it.
5. Reuse `NEWLD` against a damaged header, a missing log, a one-byte-short
   output and a four-byte log. Retry in fresh buffers, compare the complete
   program byte-for-byte and execute it again.
6. Require the final frame ledger and buffer inventory to match the initial
   state, apart from the recorded peak.

The replacement's dynamic log calls preserve exact linker diagnostics. A
short program destination contains the expected prefix and `output full`; a
short log contains `link`. Neither failed buffer is admissible as input.

## Read the evidence

Each run creates `.build/regression/self-host-ld-*/report.json`. A passing
report records source, assembly, object, rebuilt linker, second object and
second-program byte counts and SHA-256 identities; CC arena and stack samples
(the early ordinary-source rejection can report zero while the complete build
records its measured use);
the rebuilt linker's requested stack; tool timings; emulator, firmware,
monitor and disk identities; failure replies; frame ledgers; and the two
return-29 executions. The adjacent files are the exact guest artifacts and
logs exported after execution.

This closes only LD's replacement slice. Seed CC and seed AS remain by design;
their own complete rebuild-and-second-program proofs are required before the
expanded QEMU test platform work begins.
