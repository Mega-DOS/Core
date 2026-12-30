#!/usr/bin/env bash
# tools/qemu/container/qualify.sh | Prepare private inputs and run one clean Q35 comparison.
# Run from Core. See docs/tools/qemu.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
set -euo pipefail
umask 077
core=c7e43a5206a922698071ecff780c6c895339b617
buildchain=95e429e353abdad360370b87d0ed107ab75e31d2
reference=${1:?Supply the reference OVMF directory}
utm=${2:?Supply the UTM 5.0.9 QEMU resource directory}
if [[ $(id -u) == 0 ]]; then
    echo "Run as an unprivileged user" >&2
    exit 1
fi
mkdir -p .build
run=$(mktemp -d "$PWD/.build/q35-linux-XXXXXXXX")
echo "Private Q35 run $run"
exec > >(tee "$run/host.log") 2>&1
set -x
date -u
mkdir "$run"/{Core,Buildchain,inputs,output}
mkdir "$run"/inputs/{q35,q35-utm,roms}
git archive "$core" | tar -xf - -C "$run/Core"
git -C ../Buildchain archive "$buildchain" | tar -xf - -C "$run/Buildchain"
printf '{"Core":"%s","Buildchain":"%s"}\n' "$core" "$buildchain" > "$run/inputs/revisions.json"

# Overlay only this host check on the archived sources. Never copy a
# checkout's .git, generated tools, old evidence or writable flash state.
mkdir "$run/Core/.build" "$run/Core/tools/qemu/container"
cp tools/qemu/container/{Dockerfile,compare.py,qualify.sh} "$run/Core/tools/qemu/container/"
cp test/host/test_q35_container.py "$run/Core/test/host/"
cp "$reference"/{edk2-x86_64-code.fd,edk2-i386-vars.fd} "$run/inputs/q35/"
cp "$utm"/{edk2-x86_64-code.fd,edk2-i386-vars.fd} "$run/inputs/q35-utm/"
cp "$utm"/{vgabios-stdvga.bin,kvmvapic.bin} "$run/inputs/roms/"

# Only the Dockerfile goes to the builder. Runtime has no network, no
# capabilities, and one writable host directory, unique to this attempt.
time docker build --no-cache --platform=linux/arm64 --progress=plain --iidfile "$run/image.id" \
    - < "$run/Core/tools/qemu/container/Dockerfile"
image=$(cat "$run/image.id")
docker image inspect --format '{{.Id}} {{.Architecture}} {{.Size}}' "$image"
time docker run --pull=never --platform=linux/arm64 --init --read-only --network=none \
    --cap-drop=ALL --security-opt=no-new-privileges --user "$(id -u):$(id -g)" \
    --tmpfs /tmp:rw,exec,nosuid,nodev,size=2g \
    --mount "type=bind,src=$run/Core,dst=/work/Core,readonly" \
    --mount "type=bind,src=$run/Buildchain,dst=/work/Buildchain,readonly" \
    --mount "type=bind,src=$run/inputs,dst=/inputs,readonly" \
    --mount "type=bind,src=$run/output,dst=/work/Core/.build" \
    "$image" sh -exc '
        export PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1
        date -u
        uname -m
        dpkg-query -W > .build/packages.txt
        clang --version
        lld-link --version
        python3 --version
        sha256sum tools/qemu/container/* test/host/test_q35_container.py /inputs/*/* /opt/qemu*/qemu-system-x86_64
        python3 -B -m unittest -v test.host.test_matrix test.host.test_engine test.host.test_suite \
            test.host.test_q35_container test.host.test_regression test.host.test_refusal
        make build programs
        python3 -Bum tools.qemu.container.compare
    '
date -u
