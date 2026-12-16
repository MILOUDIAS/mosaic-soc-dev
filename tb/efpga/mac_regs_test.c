// Copyright 2026 MOSAIC-SoC contributors
// SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1
//
// The check of mac_regs.v that TITAN runs once the design is loaded:
//   ./mosaic efpga run mac_regs.v --test mac_regs_test.c --config configs/mosaic_efpga_custom.yaml
// It returns 0, or the number of the check that failed: 10 * (pair + 1) plus
// the word for a product, 100 + k for the k-th sum, 200 for the clear.
// Written by ./mosaic efpga new from tb/efpga/shell_regs_test.c; every
// expected value is a constant, worked out off line.

#include <stdint.h>

#include "efpga.h"

struct pair {
    uint32_t a, b;
    uint32_t product, product_signed, product_narrow;  // words 0, 1 and 2
};

static const struct pair pairs[] = {
    {0xFFu, 0x01u, 0x000000FFu, 0xFFFFFFFFu, 0xFFFFFFFFu},  // -1, -1
    {0x80u, 0x80u, 0x00004000u, 0x00004000u, 0x00000000u},  // 16384, 0
    {0x7Fu, 0x81u, 0x00003FFFu, 0xFFFFC0FFu, 0xFFFFFFFFu},  // -16129, -1
    {0x00u, 0x5Au, 0x00000000u, 0x00000000u, 0x00000000u},  // 0, 0
    {0xFFu, 0xFFu, 0x0000FE01u, 0x00000001u, 0x00000001u},  // 1, 1
    {0x37u, 0x9Cu, 0x00002184u, 0xFFFFEA84u, 0xFFFFFFE4u},  // -5500, -28
    {0x08u, 0x08u, 0x00000040u, 0x00000040u, 0x00000040u},  // 64, 64
    {0x5Au, 0xC3u, 0x0000448Eu, 0xFFFFEA8Eu, 0xFFFFFFEEu},  // -5490, -18
};

// The accumulation: the pair added, the accumulator after it (word 3).
static const uint32_t sums[][2] = {
    {2u, 0xFFFFC0FFu},  // -16129
    {1u, 0x000000FFu},  // 255
    {5u, 0xFFFFEB83u},  // -5245
    {4u, 0xFFFFEB84u},  // -5244
};

uint32_t efpga_test(void) {
    volatile uint32_t *const reg = (volatile uint32_t *)(uintptr_t)MOSAIC_EFPGA_WINDOW_BASE;

    if (reg[0] != 0u || reg[3] != 0u) return 1;  // the user reset cleared a, b and the accumulator
    for (uint32_t k = 0u; k < sizeof pairs / sizeof pairs[0]; k++) {
        reg[0] = pairs[k].a | pairs[k].b << 8;
        if (reg[0] != pairs[k].product) return 10u * (k + 1u);
        if (reg[1] != pairs[k].product_signed) return 10u * (k + 1u) + 1u;
        if (reg[2] != pairs[k].product_narrow) return 10u * (k + 1u) + 2u;
    }
    reg[2] = 0u;  // the accumulator to 0
    if (reg[3] != 0u) return 2;
    for (uint32_t k = 0u; k < sizeof sums / sizeof sums[0]; k++) {
        const struct pair *const p = &pairs[sums[k][0]];
        reg[0] = p->a | p->b << 8;
        reg[3] = 0u;  // adds a * b once
        if (reg[3] != sums[k][1]) return 100u + k;
        if (reg[3] != sums[k][1]) return 100u + k;  // and not again on a read
    }
    reg[2] = 0u;
    if (reg[3] != 0u) return 200;
    if (*mosaic_efpga_reg(MOSAIC_EFPGA_STATUS) != MOSAIC_EFPGA_CONFIGURED) return 6;
    return 0;
}
