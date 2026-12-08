// Copyright 2026 MOSAIC-SoC contributors
// SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1
//
// A swap of designs at run time, from flash (sweep step efpga_swap). The
// production firmware boots with tb/efpga/shell_regs.v packed; this check,
// built with EFPGA_MORE=tb/efpga/alu_regs.v, holds the streams of both in
// TITAN's image (efpga_designs.h, sw/firmware/Makefile). It removes
// shell_regs, loads alu_regs and uses it, is refused the unload of shell_regs
// while alu_regs is in the fabric, removes alu_regs, and loads shell_regs
// again. Returns 0, or the number of the check that failed.

#include <stdint.h>

#include "efpga.h"
#include "efpga_designs.h"

#define LOAD(stream) mosaic_efpga_load((stream), sizeof(stream) / sizeof((stream)[0]))
#define TAG_OF(unload) ((unload)[1] & 0xFFFFu)  // an unload's second word names its design

static uint32_t tag(void) { return *mosaic_efpga_reg(MOSAIC_EFPGA_TAG); }

uint32_t efpga_test(void) {
    volatile uint32_t *const win = (volatile uint32_t *)(uintptr_t)MOSAIC_EFPGA_WINDOW_BASE;
    const uint32_t shell = TAG_OF(efpga_shell_regs_unload), alu = TAG_OF(efpga_alu_regs_unload);

    // shell_regs, loaded at boot, answers, and its unload removes it.
    if (shell == alu || tag() != shell) return 1;
    win[0] = 0x5A5A5A5Au;
    if (win[0] != 0x5A5A5A5Au) return 2;
    if (!MOSAIC_EFPGA_EMPTY(LOAD(efpga_shell_regs_unload)) || tag() != 0u) return 3;
    // alu_regs, loaded and connected: word 0 reads A + B, word 1 reads A < B.
    if (!MOSAIC_EFPGA_LOADED(LOAD(efpga_alu_regs)) || tag() != alu) return 4;
    mosaic_efpga_connect();
    win[0] = 200u;
    win[1] = 100u;
    if (win[0] != 300u || win[1] != 0u) return 5;
    win[0] = 7u;
    if (win[0] != 107u || win[1] != 1u) return 6;
    // The unload of another design is refused at its tag word (cause 5):
    // alu_regs stays, cut off, and the wrapper answers for it.
    const uint32_t status = LOAD(efpga_shell_regs_unload);
    if ((status & (MOSAIC_EFPGA_BUSY | MOSAIC_EFPGA_CONFIGURED | MOSAIC_EFPGA_ERROR)) !=
            MOSAIC_EFPGA_ERROR ||
        ((status >> 8) & 7u) != 5u || tag() != alu) return 7;
    if (win[0] != MOSAIC_EFPGA_NO_ANSWER) return 8;
    // Its own unload removes it, and drops the refusal and the blocked flag.
    if (!MOSAIC_EFPGA_EMPTY(LOAD(efpga_alu_regs_unload)) || tag() != 0u) return 9;
    // shell_regs again, its register cleared by the user reset of the connection.
    if (!MOSAIC_EFPGA_LOADED(LOAD(efpga_shell_regs)) || tag() != shell) return 10;
    mosaic_efpga_connect();
    if (win[0] != 0u) return 11;
    win[0] = 0x12345678u;
    if (win[0] != 0x12345678u) return 12;
    if (*mosaic_efpga_reg(MOSAIC_EFPGA_STATUS) != MOSAIC_EFPGA_CONFIGURED) return 13;
    return 0;
}
