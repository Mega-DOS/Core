# tools/qemu/container/Dockerfile | Build the Linux Q35 host, never its private firmware.
# See docs/tools/qemu.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
FROM debian:sid-slim@sha256:519babd7eb8bea95d110bfcd2c322c1a4ddb453dcba0aec454073917eec5d28a AS host

# Keep archive signature and package hash checks. A fixed snapshot can
# outlive the freshness window of its signed release file.
RUN printf '%s\n' 'deb [check-valid-until=no] http://snapshot.debian.org/archive/debian/20261227T000000Z/ sid main' > /etc/apt/sources.list.d/debian.list && \
    mv /etc/apt/sources.list.d/debian.sources /etc/debian.sources.original && \
    apt-get -o Acquire::Retries=3 update && \
    DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::Retries=3 install -y --no-install-recommends \
        build-essential clang-21 lld-21 libfdt-dev libglib2.0-dev libpixman-1-dev \
        ninja-build pkgconf python3-venv xz-utils zlib1g-dev

ENV PATH="/usr/lib/llvm-21/bin:${PATH}"

# Upstream release archives include Meson and the required subprojects.
# Configure offline and copy only the emulator executables to the host.
FROM host AS build
RUN DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::Retries=3 install -y --no-install-recommends \
    python3-setuptools python3-wheel python3-pip
WORKDIR /src
COPY <<'BUILD' /build.sh
set -eu
tar -xJf /source.tar.xz --strip-components=1
./configure --target-list=x86_64-softmmu --without-default-features \
    --disable-download --disable-werror --enable-tcg --enable-pixman \
    --enable-fdt=system --enable-trace-backends=log "$@"
ninja -C build -j4 qemu-system-x86_64
strip -o /engine build/qemu-system-x86_64
BUILD

FROM build AS qemu10
ADD --checksum=sha256:96c889f9d9f1cdd2413f033378078d95acb3f05b23da2dea31ef9ffd7f6ffc09 https://download.qemu.org/qemu-10.0.12.tar.xz /source.tar.xz
RUN --network=none sh /build.sh

FROM build AS qemu11
ADD --checksum=sha256:baae6eac4a6dbeffaff194e23f0fe7f72514480071bb2d0f0e9b70c3b4aaded5 https://download.qemu.org/qemu-11.2.0.tar.xz /source.tar.xz
# HMP became optional. QMP must still provide human-monitor-command for
# the exact info mtree checks before the host touches any UART register.
RUN --network=none sh /build.sh --enable-hmp

FROM host
# Clang -M otherwise records Linux stdint.h via __has_include_next.
# Keep the freestanding guest on compiler builtins, without changing
# either the host include paths or Core's header ownership checks.
RUN echo -nostdlibinc > /usr/lib/llvm-21/bin/x86_64-unknown-none-elf.cfg
COPY --from=qemu10 /engine /opt/qemu10/qemu-system-x86_64
COPY --from=qemu11 /engine /opt/qemu11/qemu-system-x86_64
WORKDIR /work/Core
USER 1000:1000
