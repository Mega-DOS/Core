// hal/test/board/q35/test_video.c  |  Exercise Q35 framebuffer validation on the host.
//
// The HAL decides whether firmware dimensions fit the checked PCI window.
// See hal/docs/README.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include <assert.h>
#include "q35/machine.h"

static void modes(void) {
    struct machine board = {.ecam = {0xe0000000, 0x10000000},
                            .video_bar = 0x80000000, .nvme_bar = 0x800000000, .nvme_bytes = 4 * PAGE};
    // Three rows of 14 visible pixels. The first two include two extra
    // pixels each. The final visible pixel ends at byte 184, exclusively.
    const struct video_mode good = {
        .base = board.video_bar, .bytes = 184, .width = 14, .height = 3, .stride = 16
    };
    struct video_mode v = good;
    assert(video_span(&v, &board) == 184);
    board.ecam = (struct span){board.video_bar, 0x10000000};
    assert(!video_span(&v, &board));
    board.ecam.base = 0xe0000000;
    v.height = 1;
    v.bytes = v.width * sizeof(uint32_t);
    assert(video_span(&v, &board) == v.bytes);
    v = good;
    v.format = 1;
    v.bytes = VGA_BYTES;
    assert(video_span(&v, &board) == 184);
    v.bytes = 183;
    assert(!video_span(&v, &board));
    v.bytes = VGA_BYTES + 1;
    assert(!video_span(&v, &board));
    v = good;
    v.format = 2;
    assert(!video_span(&v, &board));
    v.format = 3;
    assert(!video_span(&v, &board));
    v = good;
    v.stride = 13;
    assert(!video_span(&v, &board));
    v.width = 0;
    assert(!video_span(&v, &board));
    v = good;
    v.height = 0;
    assert(!video_span(&v, &board));
    v.height = v.stride = UINT32_MAX;
    assert(!video_span(&v, &board));
    v = good;
    v.base = UINT64_MAX - 3;
    assert(!video_span(&v, &board));
    v.base = board.video_bar = PAGE;
    assert(!video_span(&v, &board));
    v.base = board.video_bar = 0x80001000;
    assert(!video_span(&v, &board));
    board.video_bar = good.base;
    board.ecam.base = 0xb0000000;
    v = (struct video_mode){.base=0xc0000000, .bytes=1920000, .width=800, .height=600,
                            .stride=800, .format=1};
    board.video_bar = v.base;
    assert(video_span(&v, &board) == 1920000);
    board.video_bar = 0xd0000000;
    assert(!video_span(&v, &board));
    v.base = board.video_bar;
    assert(video_span(&v, &board) == 1920000);
    board.nvme_bar = v.base - PAGE;
    assert(!video_span(&v, &board));
    board.nvme_bar = v.base - 4 * PAGE;
    assert(video_span(&v, &board) == 1920000);
    board.nvme_bytes = 8 * PAGE;
    assert(!video_span(&v, &board));
    board.nvme_bytes = 4 * PAGE;
    board.nvme_bar = 0x800000000;
    v.base = board.video_bar = 0xbf000000;
    assert(!video_span(&v, &board));
    v.base = board.video_bar = 0xfe000000;
    assert(!video_span(&v, &board));
    v.base = board.video_bar = 0xff000000;
    assert(!video_span(&v, &board));
    board.video_bar = good.base;
    board.nvme_bar = good.base + PAGE;
    assert(!video_span(&good, &board));
}

int main(void) {
    modes();
}
