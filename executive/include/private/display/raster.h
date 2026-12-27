// executive/include/private/display/raster.h  |  Convert display colors to the surface’s pixel order.
//
// The checked surface supplies the byte ordering. See executive/docs/README.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#pragma once
#include <stdint.h>

static inline uint32_t pack_color(uint32_t rgb, bool red_first) {
    // Our little-endian CPU stores the least significant byte first.
    // For BGRx, 0xRRGGBB already puts blue there. RGBx needs a swap.
    if (!red_first) return rgb & 0xffffff;
    return ((rgb & 255) << 16) | (rgb & 0xff00) | ((rgb >> 16) & 255);
}
