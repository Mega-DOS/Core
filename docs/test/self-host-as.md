# Rebuild and replace AS and LD on Q35

*Co-authored by Mega-DOS contributors and OpenAI Codex.*

This focused qualification rebuilds the complete assembler inside Stage 0,
uses that replacement to assemble a rebuilt linker and a second program, and
then removes both seed tools. The rebuilt linker links the separately assembled
program, and that program exits 29. This is the AS replacement slice in
[Buildchain #14](https://github.com/Mega-DOS/Buildchain/issues/14) and
[Core #83](https://github.com/Mega-DOS/Core/issues/83). It does not expand the
QEMU or firmware matrix; that work follows self-hosted CC, AS and LD.

## Prepare the immutable inputs

Use the archived Core writer already required by Buildchain, then build all
three seeds from the pinned revision. The manifests must report `dirty: false`.

```sh
git -C ../Buildchain switch --detach ccedb1ddb3492273d9bbd87d0acd645d2b0e35ba
make -C ../Buildchain stream-compiler assembler linker MD_CORE=.build/core-cc65
```

The Q35 driver admits only these files and clean manifests:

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

Build Core and start one disposable Q35 guest:

```sh
make self-host-as BUILDCHAIN=../Buildchain
```

Set `SELF_HOST_AS_ARGS=--qemu=/path/to/qemu-system-x86_64` to select the
qualified QEMU 10 executable. The default firmware files are the pinned pair
under `.build/firmware`; `--code` and `--vars` may select the same verified
fixture elsewhere.

The [driver](../../test/self_host_as.py) checks the checkout, sources,
manifests, monitor, firmware and emulator identities. The
[Q35 observer](../../test/q35/execution/check_self_host_as.py) then performs
this sequence without retrieving or changing an intermediate:

1. Give ordinary `as.c` to CC and preserve its first exact unsupported-source
   diagnostic. It must publish no assembly.
2. Give complete AS `bootstrap.c` to seed CC, pass the 178,276-byte assembly to
   seed AS, and pass the 42,102-byte object to seed LD.
3. Check the resulting 37,376-byte `NEWAS` image and its 16 KiB stack request.
4. Give complete LD `bootstrap.c` to seed CC. Use `NEWAS`, not seed AS, to
   produce its 20,319-byte object, and use seed LD once to create `NEWLD`.
5. Drop seed `AS` and seed `LD`. Use `NEWAS` to assemble the separate 62-byte
   return-29 source, use `NEWLD` to link its 1,024-byte program, and execute it.
6. Reuse `NEWAS` against malformed assembly, a missing log, a one-byte-short
   object and a four-byte log. Retry in fresh buffers, compare the complete
   object and program byte-for-byte, and execute the program again.
7. Require the final frame ledger and buffer inventory to match the initial
   state, apart from the recorded peak.

The replacement's dynamic log calls preserve exact assembler diagnostics. A
short object destination contains the expected prefix and reports `output
full`; a short log contains `asse`. Neither failed buffer is admissible as
input.

## Read the evidence

Each run creates `.build/regression/self-host-as-*/report.json`. A passing
report records both replacement sources, both compiler outputs, both objects,
rebuilt AS and LD, the second object and second-program byte counts and SHA-256
identities; both CC arena and stack samples; both rebuilt tools' requested
stacks; tool timings; emulator, firmware, monitor and disk identities; failure
replies; frame ledgers; and the two return-29 executions. The adjacent files
are the exact guest artifacts and logs exported after execution.

This closes AS's replacement slice while carrying the already-qualified LD
replacement forward. Seed CC remains by design. Its own complete rebuild and
second-program proof is the final prerequisite before expanded QEMU platform
coverage.
