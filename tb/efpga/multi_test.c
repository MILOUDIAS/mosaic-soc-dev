// Copyright 2026 MOSAIC-SoC contributors
// SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1
//
// The check of two eFPGA fabrics working at once (configs/mosaic_efpga_multi.yaml,
// sweep step efpga_multi; docs/design-notes/efpga_multi_fabric_design.md).
// The firmware loaded tb/efpga/irq_job.v into both at boot; task_count.v of
// each fabric is in TITAN's image (efpga_designs.h: efpga_* for fabric 0,
// efpga1_* for fabric 1). Each fabric has its own registers, window, PLIC
// source and TDU slot, and nothing done to one disturbs the other.
// Returns 0, or the number of the check that failed, with the driver's
// outcome in bits [11:8] where there is one.

#include <stdint.h>

#include "efpga.h"
#include "efpga_designs.h"

#define POLLS 100000u
#define LONG_JOB 0xFFFu  // clocks of the fabric
#define SHORT_JOB 16u
#define CSR(insn) ".option push\n.option arch, +zicsr\n" insn "\n.option pop"
#define LOAD(fabric, stream) \
    mosaic_efpga_load_at((fabric), (stream), sizeof(stream) / sizeof((stream)[0]))
#define TAG_OF(unload) ((unload)[1] & 0xFFFFu)  // an unload's second word names its design
#define STATE(status) ((status) & (MOSAIC_EFPGA_BUSY | MOSAIC_EFPGA_CONFIGURED | MOSAIC_EFPGA_ERROR))

static volatile uint32_t *window(uint32_t fabric, uint32_t word) {
    return (volatile uint32_t *)(uintptr_t)(MOSAIC_EFPGA_WINDOW_AT(fabric) + 4u * word);
}

static uint32_t reg(uint32_t fabric, uint32_t offset) { return *mosaic_efpga_reg_at(fabric, offset); }

static uint32_t line(uint32_t fabric) {
    return (reg(fabric, MOSAIC_EFPGA_STATUS) & MOSAIC_EFPGA_IRQ) != 0u;
}

static uint32_t wait_line(uint32_t fabric, uint32_t level) {
    for (uint32_t left = POLLS; line(fabric) != level && left != 0u; --left) {}
    return line(fabric) == level;
}

static uint32_t hart(void) {
    uint32_t value;
    __asm__ volatile(CSR("csrr %0, mhartid") : "=r"(value));
    return value;
}

// A short job on `fabric` raises its interrupt, the PLIC's source of that
// fabric and not the other's, which the claim returns; dropped, it is gone.
static uint32_t own_interrupt(uint32_t fabric, uint32_t target) {
    const uint32_t other = 1u - fabric;
    *window(fabric, 0) = SHORT_JOB;
    if (!wait_line(fabric, 1u)) return 1;
    if (!mosaic_efpga_irq_pending_at(fabric) || mosaic_efpga_irq_pending_at(other) || line(other)) return 2;
    if (mosaic_plic_claim(target) != MOSAIC_EFPGA_PLIC_SOURCE + fabric) return 3;
    *window(fabric, 1) = 1u;
    if (!wait_line(fabric, 0u)) return 4;
    mosaic_plic_complete(target, MOSAIC_EFPGA_PLIC_SOURCE + fabric);
    if (mosaic_efpga_irq_pending_at(fabric) || mosaic_plic_claim(target) != 0u) return 5;
    return 0;
}

uint32_t efpga_test(void) {
    const uint32_t target = hart();
    const uint32_t job0 = TAG_OF(efpga_irq_job_unload), job1 = TAG_OF(efpga1_irq_job_unload);
    const uint32_t count0 = TAG_OF(efpga_task_count_unload), count1 = TAG_OF(efpga1_task_count_unload);
    uint32_t result = 0u, outcome, failed;

    // 1. Both loaded at boot, each with its own design; registers of no fabric read 0.
    if (MOSAIC_EFPGA_COUNT != 2u || reg(0, MOSAIC_EFPGA_TAG) != job0 || reg(1, MOSAIC_EFPGA_TAG) != job1)
        return 1;
    if (reg(2, MOSAIC_EFPGA_TAG) != 0u || reg(2, MOSAIC_EFPGA_STATUS) != 0u) return 2;

    // 2. Both count at once: a job on each, each count falls.
    *window(1, 0) = LONG_JOB;
    *window(0, 0) = LONG_JOB;
    const uint32_t a0 = *window(0, 0), a1 = *window(1, 0);
    const uint32_t b0 = *window(0, 0), b1 = *window(1, 0);
    if (a0 == 0u || a1 == 0u || b0 >= a0 || b1 >= a1) return 3;
    if (!wait_line(0, 1u) || !wait_line(1, 1u)) return 4;
    *window(0, 1) = 1u;
    *window(1, 1) = 1u;
    if (!wait_line(0, 0u) || !wait_line(1, 0u)) return 5;
    // The PLIC kept both pending, each as its own source: claimed, the lower first.
    mosaic_efpga_irq_enable_at(0, target, 1u);
    mosaic_efpga_irq_enable_at(1, target, 1u);
    if (mosaic_plic_claim(target) != MOSAIC_EFPGA_PLIC_SOURCE) return 6;
    mosaic_plic_complete(target, MOSAIC_EFPGA_PLIC_SOURCE);
    if (mosaic_plic_claim(target) != MOSAIC_EFPGA_PLIC_SOURCE + 1u) return 7;
    mosaic_plic_complete(target, MOSAIC_EFPGA_PLIC_SOURCE + 1u);
    if (mosaic_plic_claim(target) != 0u) return 8;

    // 3. Each interrupt is its fabric's source: 53 for fabric 1, 52 for fabric 0.
    if ((failed = own_interrupt(1, target)) != 0u) return 10u + failed;
    if ((failed = own_interrupt(0, target)) != 0u) return 20u + failed;

    // 4. Fabric 0 swapped while fabric 1 counts: fabric 1's job goes on, ends,
    // and interrupts as before; its design stays.
    *window(1, 0) = LONG_JOB;
    const uint32_t c1 = *window(1, 0);
    if (c1 == 0u) return 30;
    if (!MOSAIC_EFPGA_EMPTY(LOAD(0, efpga_irq_job_unload)) || reg(0, MOSAIC_EFPGA_TAG) != 0u) return 31;
    if (*window(1, 0) >= c1) return 32;
    if (!MOSAIC_EFPGA_LOADED(LOAD(0, efpga_task_count)) || reg(0, MOSAIC_EFPGA_TAG) != count0) return 33;
    mosaic_efpga_connect_at(0);
    if (!wait_line(1, 1u) || mosaic_plic_claim(target) != MOSAIC_EFPGA_PLIC_SOURCE + 1u) return 34;
    *window(1, 1) = 1u;
    if (!wait_line(1, 0u)) return 35;
    mosaic_plic_complete(target, MOSAIC_EFPGA_PLIC_SOURCE + 1u);
    if (reg(1, MOSAIC_EFPGA_TAG) != job1 || reg(1, MOSAIC_EFPGA_STATUS) != MOSAIC_EFPGA_CONFIGURED) return 36;

    // 5. A task for fabric 0's TDU slot: fabric 0 takes it, fabric 1 does not.
    const uint32_t task1 = reg(1, MOSAIC_EFPGA_TASK);
    outcome = mosaic_efpga_task_at(0, 0x0101u, &result, 1000u);
    if (outcome != MOSAIC_EFPGA_TASK_DONE) return 40u | outcome << 8;
    if (result != (1u << 16 | (0x0101u ^ 0xA5A5u))) return 41;
    if (reg(1, MOSAIC_EFPGA_TASK) != task1) return 42;

    // 6. Fabric 1 swapped to task_count: a task for its slot is its own.
    if (!MOSAIC_EFPGA_EMPTY(LOAD(1, efpga1_irq_job_unload)) || reg(1, MOSAIC_EFPGA_TAG) != 0u) return 50;
    if (!MOSAIC_EFPGA_LOADED(LOAD(1, efpga1_task_count)) || reg(1, MOSAIC_EFPGA_TAG) != count1) return 51;
    mosaic_efpga_connect_at(1);
    outcome = mosaic_efpga_task_at(1, 0x0202u, &result, 1000u);
    if (outcome != MOSAIC_EFPGA_TASK_DONE) return 52u | outcome << 8;
    if (result != (1u << 16 | (0x0202u ^ 0xA5A5u))) return 53;
    if (reg(0, MOSAIC_EFPGA_RESULT) != (1u << 16 | (0x0101u ^ 0xA5A5u))) return 54;

    // 7. Fabric 0's unload written to fabric 1 is refused at its tag (cause 5);
    // fabric 1 keeps its design, cut off, until its own unload removes it.
    const uint32_t status = LOAD(1, efpga_task_count_unload);
    if (count0 == count1 || STATE(status) != MOSAIC_EFPGA_ERROR || ((status >> 8) & 7u) != 5u ||
        reg(1, MOSAIC_EFPGA_TAG) != count1) return 60;
    if (!MOSAIC_EFPGA_EMPTY(LOAD(1, efpga1_task_count_unload)) || reg(1, MOSAIC_EFPGA_TAG) != 0u) return 61;
    if (reg(0, MOSAIC_EFPGA_TAG) != count0 || reg(0, MOSAIC_EFPGA_STATUS) != MOSAIC_EFPGA_CONFIGURED)
        return 62;
    return 0;
}
