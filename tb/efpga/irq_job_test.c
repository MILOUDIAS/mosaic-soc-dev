// Copyright 2026 MOSAIC-SoC contributors
// SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1
//
// The check of tb/efpga/irq_job.v that the production firmware runs once it
// has loaded the design (EFPGA_TEST of sw/firmware/Makefile; sweep step
// efpga_irq): TITAN starts a job, sleeps in wfi and is woken by the design's
// interrupt through the PLIC, then checks its level, its mask and its cut-off.
// Returns 0, or the number of the check that failed.

#include <stdint.h>

#include "efpga.h"

#define MEIP (1u << 11)
#define MTIP (1u << 7)
#define LONG_JOB 0xFFFu  // clocks of the fabric: longer than the checks before the wfi
#define SHORT_JOB 16u
#define POLLS 100000u
// The images are built for the core's -march (rv32emc here), which names no
// Zicsr: the CSR instructions below ask for it themselves.
#define CSR(insn) ".option push\n.option arch, +zicsr\n" insn "\n.option pop"

#define BACKSTOP 2000000u  // cycles of the CLINT's timer, if the interrupt never comes

static volatile uint32_t *window(uint32_t word) {
    return (volatile uint32_t *)(uintptr_t)(MOSAIC_EFPGA_WINDOW_BASE + 4u * word);
}

static uint32_t mip(void) {
    uint32_t value;
    __asm__ volatile(CSR("csrr %0, mip") : "=r"(value));
    return value;
}

static uint32_t hart(void) {
    uint32_t value;
    __asm__ volatile(CSR("csrr %0, mhartid") : "=r"(value));
    return value;
}

static uint32_t line(void) {
    return (*mosaic_efpga_reg(MOSAIC_EFPGA_STATUS) & MOSAIC_EFPGA_IRQ) != 0u;
}

// Waits, at most POLLS reads, until the wrapper's interrupt is `level`.
static uint32_t wait_line(uint32_t level) {
    for (uint32_t left = POLLS; line() != level && left != 0u; --left) {}
    return line() == level;
}

static void clint_timer(uint32_t target, uint64_t at) {
    volatile uint32_t *cmp =
        (volatile uint32_t *)(uintptr_t)(MOSAIC_CLINT_BASE + MOSAIC_CLINT_MTIMECMP_OFFSET(target));
    cmp[1] = 0xFFFFFFFFu;  // never in between
    cmp[0] = (uint32_t)at;
    cmp[1] = (uint32_t)(at >> 32);
}

static uint64_t clint_now(void) {
    volatile uint32_t *base = (volatile uint32_t *)(uintptr_t)MOSAIC_CLINT_BASE;
    uint32_t hi, lo;
    do {
        hi = base[MOSAIC_CLINT_MTIME_HI_OFFSET / 4u];
        lo = base[MOSAIC_CLINT_MTIME_LO_OFFSET / 4u];
    } while (hi != base[MOSAIC_CLINT_MTIME_HI_OFFSET / 4u]);
    return (uint64_t)hi << 32 | lo;
}

// Sleeps until the PLIC's or the timer's interrupt: wfi wakes on an enabled one
// with mstatus.MIE clear, and no trap is taken. Returns whether the job was
// still running when TITAN went to sleep.
static uint32_t sleep_until_interrupt(uint32_t target) {
    clint_timer(target, clint_now() + BACKSTOP);
    __asm__ volatile(CSR("csrw mie, %0") ::"r"(MEIP | MTIP));
    const uint32_t running = *window(0) != 0u;
    __asm__ volatile("wfi");
    __asm__ volatile(CSR("csrw mie, zero"));
    clint_timer(target, ~0ull);
    return running;
}

uint32_t efpga_test(void) {
    const uint32_t target = hart();

    // Connected, before any job: no interrupt, anywhere.
    if (line() || mosaic_efpga_irq_pending() || (mip() & MEIP) || *window(1) != 0u) return 1;

    // A job, slept through: the design's interrupt wakes TITAN, not the timer.
    mosaic_efpga_irq_enable(target, 1u);
    *window(0) = LONG_JOB;
    if (line() || (mip() & MEIP)) return 2;  // the job is still running
    if (!sleep_until_interrupt(target)) return 3;
    if ((mip() & (MEIP | MTIP)) != MEIP) return 4;
    if (!line() || !mosaic_efpga_irq_pending() || *window(1) != 1u || *window(0) != 0u) return 5;

    // A level: claimed, and pending again at its completion while the design
    // holds it; dropped by the design, then gone.
    if (mosaic_plic_claim(target) != MOSAIC_EFPGA_PLIC_SOURCE) return 6;
    if (mosaic_efpga_irq_pending() || (mip() & MEIP)) return 7;
    mosaic_plic_complete(target, MOSAIC_EFPGA_PLIC_SOURCE);
    if (!mosaic_efpga_irq_pending() || !(mip() & MEIP)) return 8;
    if (mosaic_plic_claim(target) != MOSAIC_EFPGA_PLIC_SOURCE) return 9;
    *window(1) = 1u;
    if (!wait_line(0u)) return 10;
    mosaic_plic_complete(target, MOSAIC_EFPGA_PLIC_SOURCE);
    if (mosaic_efpga_irq_pending() || (mip() & MEIP) || mosaic_plic_claim(target) != 0u) return 11;

    // Not enabled, it does not reach the hart, but the PLIC keeps it pending
    // until it is enabled and claimed.
    mosaic_efpga_irq_enable(target, 0u);
    *window(0) = SHORT_JOB;
    if (!wait_line(1u)) return 12;
    if ((mip() & MEIP) || !mosaic_efpga_irq_pending()) return 13;
    *window(1) = 1u;
    if (!wait_line(0u)) return 14;
    mosaic_efpga_irq_enable(target, 1u);
    if (!(mip() & MEIP) || mosaic_plic_claim(target) != MOSAIC_EFPGA_PLIC_SOURCE) return 15;
    mosaic_plic_complete(target, MOSAIC_EFPGA_PLIC_SOURCE);
    if (mosaic_efpga_irq_pending() || (mip() & MEIP)) return 16;

    // Cut off, the fabric raises none. The design keeps its interrupt, with its
    // clock stopped, and raises it again once connected without its user reset.
    *window(0) = SHORT_JOB;
    if (!wait_line(1u) || mosaic_plic_claim(target) != MOSAIC_EFPGA_PLIC_SOURCE) return 17;
    *mosaic_efpga_reg(MOSAIC_EFPGA_CONTROL) = MOSAIC_EFPGA_ISOLATE;
    if (line()) return 18;
    mosaic_plic_complete(target, MOSAIC_EFPGA_PLIC_SOURCE);
    if (mosaic_efpga_irq_pending() || (mip() & MEIP)) return 19;
    *mosaic_efpga_reg(MOSAIC_EFPGA_CONTROL) = 0u;
    if (!wait_line(1u) || !(mip() & MEIP)) return 20;
    if (mosaic_plic_claim(target) != MOSAIC_EFPGA_PLIC_SOURCE) return 21;
    *window(1) = 1u;
    if (!wait_line(0u)) return 22;
    mosaic_plic_complete(target, MOSAIC_EFPGA_PLIC_SOURCE);
    mosaic_efpga_irq_enable(target, 0u);
    if (mosaic_efpga_irq_pending() || (mip() & MEIP)) return 23;
    if (*mosaic_efpga_reg(MOSAIC_EFPGA_STATUS) & (MOSAIC_EFPGA_TIMEOUT | MOSAIC_EFPGA_BLOCKED))
        return 24;  // every request was answered by the design
    return 0;
}
