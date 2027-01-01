# Makefile  |  Build and exercise the disposable Stage 0 machine.
#
# All recipes run on the host. Python selects the cross-compiler and starts
# QEMU for run, display, keyboard, recovery, artifacts and test. See docs/tools/README.md.
#
# Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

CLANG ?= clang
ARCH ?= x86_64
PLATFORM ?= q35
export ARCH PLATFORM CLANG
HOST_CC = python3 -B tools/build/host.py
export PYTHONPATH := .

.PHONY: build arm portable programs run display keyboard recovery artifacts dma native billy test regression compiler assembler linker tool-images native-copy ld-trial self-host-ld self-host-as self-host-cc toolchain toolchain-capacity test-host test-display test-keys test-buffers test-transfer test-process test-handoff test-target test-memory test-placement test-virt test-discovery test-apic test-cpu test-console test-route test-windows test-remapping

build:
	python3 -B tools/build/build.py

portable:
	python3 -B test/host/test_headers.py
	python3 -B test/host/test_portable.py
	python3 -B tools/build/portable.py

programs:
	python3 -B tools/build/build_programs.py

arm:
	ARCH=aarch64 PLATFORM=virt python3 -B tools/build/build.py --negative
	ARCH=aarch64 PLATFORM=virt python3 -Bu tools/qemu/virt.py --negative $(VIRT_ARGS)

run: build
ifeq ($(ARCH)/$(PLATFORM),aarch64/virt)
	python3 -Bu tools/qemu/virt.py $(VIRT_ARGS)
else
	python3 -Bu tools/qemu/q35.py $(Q35_ARGS)
endif

display: build
	python3 -Bu tools/qemu/q35.py --display $(Q35_ARGS)

keyboard: build
	python3 -Bu tools/qemu/q35.py --keyboard $(Q35_ARGS)

recovery: build
	python3 -Bu tools/qemu/q35.py --recovery $(Q35_ARGS)

artifacts: build
	python3 -Bu tools/qemu/q35.py --artifacts $(Q35_ARGS)

billy: build
	python3 -Bu tools/qemu/q35.py --billy $(Q35_ARGS)

native: build programs
	python3 -Bu tools/qemu/q35.py --native $(Q35_ARGS)

dma: build
	python3 -Bu tools/qemu/q35.py --dma $(Q35_ARGS)

MONITOR_SOURCES = executive/lib/display/text.c executive/lib/display/font.c \
	hal/firmware/uefi/map.c hal/firmware/uefi/route.c monitor/monitor.c monitor/buffers/hex.c monitor/storage/disk.c \
	monitor/io/format.c monitor/run/lifecycle.c monitor/buffers/commands.c monitor/storage/checks.c \
	drivers/gpt/gpt.c monitor/run/program.c monitor/buffers/buffers.c monitor/io/stream.c monitor/io/transfer.c

.PHONY: test-client-arena
test-host: test-client-arena

test-client-arena:
	$(HOST_CC) executive/test/arena_client.c executive/lib/client/arena.c -o .build/arena-client
	.build/arena-client
	$(HOST_CC) executive/test/test_client_arena.c executive/lib/client/arena.c -o .build/test-client-arena
	.build/test-client-arena

.PHONY: tui test-tui test-field test-grid test-grid-live
tui:
	python3 -B -m tui.tools.build

test-tui: tui
	python3 -B -m test.host.test_tui --installed

test-field:
	$(HOST_CC) tui/test/test_field.c tui/lib/field.c -o .build/test-field
	.build/test-field

test-grid:
	python3 -B -m unittest test.host.test_grid

test-grid-live: build programs test-grid
	python3 -Bum test.q35.execution.check_grid $(GRID_ARGS)

test-display: test-field test-grid test-tui
	$(HOST_CC) executive/test/test_display.c executive/lib/display/text.c -o .build/test-display
	.build/test-display
	$(HOST_CC) hal/test/board/q35/test_video.c hal/board/q35/console/video.c -o .build/test-video
	.build/test-video
	$(HOST_CC) monitor/test/test_screen.c $(MONITOR_SOURCES) -o .build/test-screen
	.build/test-screen
	python3 -B -m executive.test.test_bitmap

test-target:
	python3 -B tools/build/program.py .build/fixtures
	$(HOST_CC) monitor/test/test_target.c $(MONITOR_SOURCES) -o .build/test-target
	.build/test-target .build/fixtures/EXIT.EXE .build/fixtures/LAYOUT.EXE
	for enabled in 0 1; do \
		$(HOST_CC) -DENABLE_ENTRY=$$enabled \
		monitor/test/test_program.c monitor/run/program.c monitor/buffers/buffers.c -o .build/test-program && \
		.build/test-program .build/fixtures/EXIT.EXE .build/fixtures/LAYOUT.EXE || exit 1; \
	done

test-virt:
	$(HOST_CC) \
		hal/test/board/virt/test_virt.c hal/board/virt/binding.c hal/firmware/uefi/map.c \
		microkernel/memory.c -o .build/test-virt
	.build/test-virt
	$(HOST_CC) \
		hal/test/board/virt/test_tree.c hal/board/virt/tree.c -o .build/test-tree
	.build/test-tree

test-memory:
	$(HOST_CC) \
		microkernel/test/test_memory.c microkernel/memory.c hal/firmware/uefi/map.c -o .build/test-memory
	.build/test-memory
	$(HOST_CC) microkernel/test/test_frame_pool.c microkernel/frame_pool.c -o .build/test-frame-pool
	.build/test-frame-pool
	$(HOST_CC) microkernel/test/test_working_set.c microkernel/frames.c microkernel/frame_pool.c -o .build/test-working-set
	.build/test-working-set

test-placement:
	$(HOST_CC) microkernel/test/test_placement.c microkernel/placement.c -o .build/test-placement
	.build/test-placement

.PHONY: test-kernel-image kernel-fixture kernel-image
test-host: test-kernel-image

test-kernel-image:
	python3 -B -m unittest test.host.test_kernel_image

kernel-fixture:
	python3 -B -m tools.build.kernel_fixture

kernel-image:
	python3 -B -m tools.build.kernel_evidence

test-windows:
	$(HOST_CC) \
		hal/test/board/q35/test_bar.c hal/board/q35/pci/bar.c -o .build/test-bar
	.build/test-bar
	$(HOST_CC) \
		hal/test/board/q35/test_msix.c hal/board/q35/pci/msix.c -o .build/test-msix
	.build/test-msix
	$(HOST_CC) \
		hal/test/cpu/x86_64/test_window.c hal/cpu/x86_64/window.c -o .build/test-window
	.build/test-window

test-remapping:
	$(HOST_CC) \
		hal/test/board/q35/test_binding.c hal/board/q35/dma/nvme_binding.c -o .build/test-binding
	.build/test-binding
	$(HOST_CC) \
		hal/test/board/q35/test_dmar.c hal/board/q35/dma/dmar.c hal/board/q35/pci/bar.c -o .build/test-dmar
	.build/test-dmar
	$(HOST_CC) \
		hal/test/board/q35/test_vtd.c hal/board/q35/dma/vtd_layout.c -o .build/test-vtd
	.build/test-vtd
	$(HOST_CC) hal/test/board/q35/test_takeover.c -o .build/test-takeover
	.build/test-takeover

test-route:
	$(HOST_CC) hal/test/firmware/uefi/test_exit.c -o .build/test-exit
	.build/test-exit
	$(HOST_CC) hal/test/board/q35/test_identity.c -o .build/test-identity
	.build/test-identity
	$(HOST_CC) drivers/test/test_namespace.c -o .build/test-namespace
	.build/test-namespace
	$(HOST_CC) \
		hal/test/firmware/uefi/test_route.c hal/firmware/uefi/route.c -o .build/test-route
	.build/test-route
	$(HOST_CC) monitor/test/test_disk.c monitor/storage/disk.c drivers/gpt/gpt.c -o .build/test-disk
	.build/test-disk
	$(HOST_CC) test/host/test_boot_disk.c hal/firmware/uefi/route.c monitor/storage/disk.c drivers/gpt/gpt.c -o .build/test-boot-disk
	.build/test-boot-disk

test-console:
	$(HOST_CC) hal/test/board/q35/test_resources.c hal/board/q35/console/resources.c -o .build/test-resources
	.build/test-resources
	$(HOST_CC) hal/test/board/q35/test_uart_io.c -o .build/test-uart-io
	.build/test-uart-io

test-cpu:
	$(HOST_CC) hal/test/cpu/x86_64/test_layout.c hal/cpu/x86_64/layout.c -o .build/test-layout
	.build/test-layout
	$(HOST_CC) hal/test/cpu/x86_64/test_capabilities.c -o .build/test-capabilities
	.build/test-capabilities

test-apic:
	$(HOST_CC) \
		hal/test/board/q35/test_apic.c hal/board/q35/pci/bar.c -o .build/test-apic
	.build/test-apic
	$(HOST_CC) \
		hal/test/board/q35/test_madt.c hal/board/q35/interrupt/madt.c hal/board/q35/pci/bar.c -o .build/test-madt
	.build/test-madt

test-discovery:
	$(HOST_CC) \
		hal/test/board/q35/test_discovery.c hal/board/q35/discovery.c microkernel/memory.c hal/firmware/uefi/map.c -o .build/test-discovery
	.build/test-discovery

test-keys:
	$(HOST_CC) hal/test/input/test_keys.c hal/input/keys.c -o .build/test-keys
	.build/test-keys

test-buffers:
	$(HOST_CC) \
		monitor/test/test_buffers.c monitor/buffers/hex.c monitor/buffers/buffers.c -o .build/test-buffers
	.build/test-buffers

test-handoff:
	$(HOST_CC) microkernel/test/test_handoff.c microkernel/test/handoff_examples.S microkernel/handoff.c -o .build/test-handoff
	.build/test-handoff

test-process:
	$(HOST_CC) \
		microkernel/test/test_process.c microkernel/process.c -o .build/test-process
	.build/test-process

test-transfer:
	$(HOST_CC) \
		monitor/test/test_transfer.c monitor/io/transfer.c monitor/buffers/buffers.c -o .build/test-transfer
	.build/test-transfer
	python3 -B monitor/test/test_artifacts.py

test-host: portable test-display test-keys test-buffers test-transfer test-process test-handoff test-target test-memory test-placement test-virt test-discovery test-apic test-cpu test-console test-route test-windows test-remapping
ifeq ($(shell uname -s),Darwin)
	$(CLANG) -fobjc-arc -Wall -Wextra -Werror -fsyntax-only tools/console/mac_view.m
endif
	python3 -B test/host/test_docs.py
	python3 -B test/host/test_manual.py
	python3 -B hal/test/cpu/x86_64/test_switch.py
	python3 -B hal/test/cpu/x86_64/test_x86_stack.py
	python3 -B drivers/test/test_driver_objects.py
	python3 -B test/host/test_linkage.py
	python3 -B test/host/test_ports.py
	python3 -B test/host/test_arena.py
	python3 -B test/host/test_compiler.py
	python3 -B test/host/test_assembler.py
	python3 -B test/host/test_linker.py
	python3 -B test/host/test_tool_images.py
	python3 -B test/host/test_native_copy.py
	python3 -B test/host/test_ld_trial.py
	python3 -B test/host/test_self_host_ld.py
	python3 -B test/host/test_self_host_as.py
	python3 -B test/host/test_self_host_cc.py
	python3 -B test/host/test_toolchain.py
	python3 -B test/host/test_objects.py
	python3 -B test/host/test_four_objects.py
	python3 -B test/host/test_two_source.py
	python3 -B hal/test/cpu/aarch64/test_arm_stack.py
	python3 -B test/host/test_virt.py
	python3 -B test/host/test_arm_protection.py
	python3 -B test/host/test_engine.py
	python3 -B test/host/test_matrix.py
	python3 -B test/host/test_refusal.py
	python3 -B test/host/test_suite.py
	python3 -B test/host/test_regression.py
	python3 -B monitor/test/test_serial_protocol.py

compiler:
	python3 -Bu -m test.compiler $(if $(COMPILER_DIR),--compiler-dir "$(COMPILER_DIR)") $(COMPILER_ARGS)

assembler:
	python3 -Bu -m test.compiler --with-assembler $(if $(COMPILER_DIR),--compiler-dir "$(COMPILER_DIR)") \
		$(if $(ASSEMBLER_DIR),--assembler-dir "$(ASSEMBLER_DIR)") $(ASSEMBLER_ARGS)

linker:
	python3 -Bu -m test.compiler --with-linker $(if $(COMPILER_DIR),--compiler-dir "$(COMPILER_DIR)") \
		$(if $(ASSEMBLER_DIR),--assembler-dir "$(ASSEMBLER_DIR)") \
		$(if $(LINKER_DIR),--linker-dir "$(LINKER_DIR)") $(LINKER_ARGS)

tool-images:
	python3 -Bu -m test.compiler --tool-images $(if $(COMPILER_DIR),--compiler-dir "$(COMPILER_DIR)") \
		$(if $(ASSEMBLER_DIR),--assembler-dir "$(ASSEMBLER_DIR)") \
		$(if $(LINKER_DIR),--linker-dir "$(LINKER_DIR)") $(TOOL_IMAGES_ARGS)

native-copy:
	python3 -Bu -m test.compiler --native-copy $(if $(COMPILER_DIR),--compiler-dir "$(COMPILER_DIR)") \
		$(if $(ASSEMBLER_DIR),--assembler-dir "$(ASSEMBLER_DIR)") \
		$(if $(LINKER_DIR),--linker-dir "$(LINKER_DIR)") \
		$(if $(COPY_SOURCE),--copy-source "$(COPY_SOURCE)") $(NATIVE_COPY_ARGS)

ld-trial: build
	python3 -Bu -m test.ld_trial $(if $(BUILDCHAIN),--buildchain "$(BUILDCHAIN)") \
		$(if $(TINYCC),--tinycc "$(TINYCC)") $(LD_TRIAL_ARGS)

self-host-ld: build
	python3 -Bu -m test.self_host_ld $(if $(BUILDCHAIN),--buildchain "$(BUILDCHAIN)") \
		$(SELF_HOST_LD_ARGS)

self-host-as: build
	python3 -Bu -m test.self_host_as $(if $(BUILDCHAIN),--buildchain "$(BUILDCHAIN)") \
		$(SELF_HOST_AS_ARGS)

self-host-cc: build
	python3 -Bu -m test.self_host_cc $(if $(BUILDCHAIN),--buildchain "$(BUILDCHAIN)") \
		$(SELF_HOST_CC_ARGS)

toolchain: build
	python3 -Bu -m test.toolchain $(if $(BUILDCHAIN),--buildchain "$(BUILDCHAIN)") \
		$(TOOLCHAIN_ARGS)

.PHONY: native-objects
native-objects: build
	python3 -Bu -m test.native_objects $(if $(BUILDCHAIN),--buildchain "$(BUILDCHAIN)") \
		$(OBJECTS_ARGS)

.PHONY: native-four
native-four: build
	python3 -Bu -m test.native_four $(if $(BUILDCHAIN),--buildchain "$(BUILDCHAIN)") \
		$(FOUR_ARGS)

.PHONY: two-source
two-source: build
	python3 -Bu -m test.two_source $(if $(BUILDCHAIN),--buildchain "$(BUILDCHAIN)") \
		$(if $(STAGE0),--stage0 "$(STAGE0)") $(TWO_SOURCE_ARGS)

toolchain-capacity: build
	python3 -Bu -m test.toolchain_capacity $(if $(BUILDCHAIN),--buildchain "$(BUILDCHAIN)") \
		$(TOOLCHAIN_ARGS)

regression:
	@echo "External CC, AS and LD unexercised by Core regression. See docs/test/linker.md."
	python3 -Bu test/regression.py $(REGRESSION_ARGS)

test: test-host build programs
	python3 -Bu tools/qemu/q35.py --test $(Q35_ARGS)

.PHONY: test-matrix matrix-check matrix-short matrix
test-matrix:
	python3 -B -m unittest test.host.test_matrix test.host.test_engine

matrix-check:
	python3 -Bum test.matrix --preflight $(MATRIX_ARGS)

matrix-short:
	ARCH=x86_64 PLATFORM=q35 python3 -B tools/build/build.py
	ARCH=aarch64 PLATFORM=virt python3 -B tools/build/build.py
	python3 -Bum test.matrix --short $(MATRIX_ARGS)

matrix: test-host build programs
	ARCH=aarch64 PLATFORM=virt python3 -B tools/build/build.py --negative
	python3 -Bum test.matrix $(MATRIX_ARGS)
