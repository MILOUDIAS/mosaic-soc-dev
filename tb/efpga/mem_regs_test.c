// Copyright 2026 MOSAIC-SoC contributors
// SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1
//
// The check of mem_regs.v that TITAN runs once the design is loaded:
//   ./mosaic efpga run mem_regs.v --test mem_regs_test.c --config configs/mosaic_efpga_custom.yaml
// It returns 0, or the number of the check that failed. Written by
// ./mosaic efpga new from tb/efpga/shell_regs_test.c. It never reads a byte
// before writing it.

#include <stdint.h>

#include "efpga.h"

#define BYTES 64u

uint32_t efpga_test(void) {
    volatile uint32_t *const reg = (volatile uint32_t *)(uintptr_t)MOSAIC_EFPGA_WINDOW_BASE;
    uint8_t want[BYTES];
    uint32_t v = 5u;

    for (uint32_t i = 0u; i < BYTES; i++, v += 37u) {  // (37 * i + 5) & 0xFF
        want[i] = (uint8_t)v;
        reg[i] = 0xABCDEF00u | want[i];  // only wdata[7:0] is the byte
    }
    for (uint32_t i = BYTES; i-- > 0u;)  // in reverse
        if (reg[i] != want[i]) return 1;
    for (uint32_t k = 0u, i = 0u; k < BYTES; k++, i = (i + 7u) % BYTES)  // stride 7: each once
        if (reg[i] != want[i]) return 2;
    for (uint32_t i = 3u; i < BYTES; i += 8u) {  // eight overwritten
        want[i] = (uint8_t)~want[i];
        reg[i] = want[i];
    }
    for (uint32_t i = 0u; i < BYTES; i++)
        if (reg[i] != want[i]) return 3;
    if (*mosaic_efpga_reg(MOSAIC_EFPGA_STATUS) != MOSAIC_EFPGA_CONFIGURED) return 6;
    return 0;
}
