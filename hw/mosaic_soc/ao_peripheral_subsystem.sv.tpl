// Copyright 2022 OpenHW Group
// Solderpad Hardware License, Version 2.1, see LICENSE.md for details.
// SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1

<%
  base_peripheral_domain = xheep.get_base_peripheral_domain()
  is_mc = xheep.is_multi_core()
  tdu_enabled = is_mc and bool(xheep.get_extension("tdu_enabled"))
  _rt = xheep.get_extension("ao_rv_timer")
  ao_rv_timer = True if _rt is None else bool(_rt)
  _fi = xheep.get_extension("ao_fast_intr")
  ao_fast_intr = True if _fi is None else bool(_fi)
  sched_mode = xheep.get_extension("sched_mode") or "static"
  sched_mode_sv = {
      "static": "tdu_pkg::SCHED_STATIC",
      "dynamic": "tdu_pkg::SCHED_DYNAMIC",
      "power-aware": "tdu_pkg::SCHED_POWER_AWARE",
  }[sched_mode]
  nh = xheep.num_harts()
  efpga = xheep.get_extension("efpga")
  n_efpga = len(xheep.get_extension("efpgas") or [])  # a soc.efpga list: one TDU slot each
  # With the eFPGA the TDU has one more worker slot than harts, the last.
  tdu_slots = "mosaic_soc_pkg::TDU_SLOTS" if efpga else "mosaic_soc_pkg::NUM_HARTS"
%>


module ao_peripheral_subsystem
  import obi_pkg::*;
  import reg_pkg::*;
  import power_manager_pkg::*;
  import fifo_pkg::*;
#(
    parameter AO_SPC_NUM = 0,
    //do not touch these parameters
    parameter AO_SPC_NUM_RND = AO_SPC_NUM == 0 ? 0 : AO_SPC_NUM - 1,
    parameter EXT_DOMAINS_RND = mosaic_soc_pkg::EXTERNAL_DOMAINS == 0 ? 1 : mosaic_soc_pkg::EXTERNAL_DOMAINS,
    parameter NEXT_INT_RND = mosaic_soc_pkg::NEXT_INT == 0 ? 1 : mosaic_soc_pkg::NEXT_INT
) (
    input logic clk_i,
    input logic rst_ni,

    input  reg_req_t slave_req_i,
    output reg_rsp_t slave_resp_o,

    input  reg_req_t [AO_SPC_NUM_RND:0] spc2ao_req_i,
    output reg_rsp_t [AO_SPC_NUM_RND:0] ao2spc_resp_o,

    // SOC CTRL
    input  logic [31:0] xheep_instance_id_i,
    input  logic        boot_select_i,
    input  logic        execute_from_flash_i,
    output logic        exit_valid_o,
    output logic [31:0] exit_value_o,

    // Memory Map SPI Region
    input  obi_req_t  spimemio_req_i,
    output obi_resp_t spimemio_resp_o,

    // SPI Interface to flash (YosysHW SPI and OpenTitan SPI multiplexed)
    output logic                               spi_flash_sck_o,
    output logic                               spi_flash_sck_en_o,
    output logic [spi_host_reg_pkg::NumCS-1:0] spi_flash_csb_o,
    output logic [spi_host_reg_pkg::NumCS-1:0] spi_flash_csb_en_o,
    output logic [                        3:0] spi_flash_sd_o,
    output logic [                        3:0] spi_flash_sd_en_o,
    input  logic [                        3:0] spi_flash_sd_i,

    // OpenTitan SPI interface to external spi slaves
    input logic spi_rx_valid_i,
    input logic spi_tx_ready_i,

    output logic spi_flash_intr_event_o,

    // flash controller interrupt
    output logic w25q128jw_controller_intr_o,

    // POWER MANAGER
    input logic [31:0] intr_i,
    input logic [NEXT_INT_RND-1:0] intr_vector_ext_i,
    input logic core_sleep_i,

    output power_manager_out_t cpu_subsystem_pwr_ctrl_o,
    output power_manager_out_t peripheral_subsystem_pwr_ctrl_o,
    output power_manager_out_t memory_subsystem_pwr_ctrl_o[mosaic_soc_pkg::NUM_BANKS-1:0],
    output power_manager_out_t external_subsystem_pwr_ctrl_o[EXT_DOMAINS_RND-1:0],

    input power_manager_in_t cpu_subsystem_pwr_ctrl_i,
    input power_manager_in_t peripheral_subsystem_pwr_ctrl_i,
    input power_manager_in_t memory_subsystem_pwr_ctrl_i[mosaic_soc_pkg::NUM_BANKS-1:0],
    input power_manager_in_t external_subsystem_pwr_ctrl_i[EXT_DOMAINS_RND-1:0],

    // RV TIMER
    output logic rv_timer_0_intr_o,
    output logic rv_timer_1_intr_o,

    // DMA
    output obi_req_t  [mosaic_soc_pkg::DMA_NUM_MASTER_PORTS-1:0] dma_read_req_o,
    input  obi_resp_t [mosaic_soc_pkg::DMA_NUM_MASTER_PORTS-1:0] dma_read_resp_i,
    output obi_req_t  [mosaic_soc_pkg::DMA_NUM_MASTER_PORTS-1:0] dma_write_req_o,
    input  obi_resp_t [mosaic_soc_pkg::DMA_NUM_MASTER_PORTS-1:0] dma_write_resp_i,
% if not is_mc:
    output obi_req_t  [mosaic_soc_pkg::DMA_NUM_MASTER_PORTS-1:0] dma_addr_req_o,
    input  obi_resp_t [mosaic_soc_pkg::DMA_NUM_MASTER_PORTS-1:0] dma_addr_resp_i,
% endif
    output logic                                                      dma_done_intr_o,
    output logic                                                      dma_window_intr_o,

    output fifo_req_t  [mosaic_soc_pkg::DMA_CH_NUM-1:0] hw_fifo_req_o,
    input  fifo_resp_t [mosaic_soc_pkg::DMA_CH_NUM-1:0] hw_fifo_resp_i,

    // External PADs
    output reg_req_t pad_req_o,
    input  reg_rsp_t pad_resp_i,

    // FAST INTR CTRL
    input  logic [15:0] fast_intr_i,
    output logic [15:0] fast_intr_o,

    // GPIO
    input  logic [7:0] cio_gpio_i,
    output logic [7:0] cio_gpio_o,
    output logic [7:0] cio_gpio_en_o,
    output logic [7:0] intr_gpio_o,

    // I2s
    input logic i2s_rx_valid_i,

    // EXTERNAL PERIPH
    output reg_req_t ext_peripheral_slave_req_o,
    input  reg_rsp_t ext_peripheral_slave_resp_i,
% if efpga:

    // The registers of the eFPGA, instantiated in mosaic_soc
    output reg_req_t efpga_req_o,
    input  reg_rsp_t efpga_rsp_i,
% endif

    // SPC interface
    input  logic [mosaic_soc_pkg::DMA_CH_NUM-1:0] ext_dma_slot_tx_i,
    input  logic [mosaic_soc_pkg::DMA_CH_NUM-1:0] ext_dma_slot_rx_i,
    input  logic [mosaic_soc_pkg::DMA_CH_NUM-1:0] ext_dma_stop_i,
    input  logic [mosaic_soc_pkg::DMA_CH_NUM-1:0] hw_fifo_done_i,
    output logic [mosaic_soc_pkg::DMA_CH_NUM-1:0] dma_done_o

% if is_mc:
    ,
    // Per-hart core-local timer and software interrupts (CLINT-compatible)
    output logic [mosaic_soc_pkg::NUM_HARTS-1:0] clint_timer_irq_o,
    output logic [mosaic_soc_pkg::NUM_HARTS-1:0] clint_software_irq_o,
    output logic [63:0]                                clint_mtime_o
% endif
% if tdu_enabled:
    ,
    // MOSAIC Task Dispatch Unit (multi-core only)
    input  logic [${tdu_slots}-1:0] tdu_core_running_i,
    input  logic [${tdu_slots}-1:0] tdu_core_sleep_i,
    output logic [${tdu_slots}-1:0] tdu_core_wake_o,
    output logic [${tdu_slots}-1:0] tdu_core_park_o,
    output logic                                      tdu_irq_o
% if efpga:
    ,
% if n_efpga > 1:
    // The pops of the eFPGA fabrics, the TDU's last worker slots: fabric k's in [k]
    input  logic [${n_efpga - 1}:0]       tdu_hw_pop_req_i,
    output logic [${n_efpga - 1}:0]       tdu_hw_pop_gnt_o,
    output logic [${n_efpga - 1}:0][31:0] tdu_hw_pop_data_o
% else:
    // The pop of the eFPGA, the TDU's last worker slot
    input  logic        tdu_hw_pop_req_i,
    output logic        tdu_hw_pop_gnt_o,
    output logic [31:0] tdu_hw_pop_data_o
% endif
% endif
% endif
);

  import mosaic_soc_pkg::*;
  import tlul_pkg::*;

  localparam DMA_GLOBAL_TRIGGER_SLOT_NUM = 5;
  localparam DMA_EXT_TRIGGER_SLOT_NUM = mosaic_soc_pkg::DMA_CH_NUM * 2;

  /*_________________________________________________________________________________________________________________________________ */

  /* Signals declaration */

  /* NOTE: Additional xbars signals defined in the xbar generate statement */

  /* Peripheral register inteface */
  reg_pkg::reg_req_t peripheral_req;
  reg_pkg::reg_rsp_t peripheral_rsp;
  reg_pkg::reg_req_t [mosaic_soc_pkg::AO_PERIPHERALS-1:0] ao_peripheral_slv_req;
  reg_pkg::reg_rsp_t [mosaic_soc_pkg::AO_PERIPHERALS-1:0] ao_peripheral_slv_rsp;
  logic [AO_PERIPHERALS_PORT_SEL_WIDTH-1:0] peripheral_select;

  tlul_pkg::tl_h2d_t rv_timer_tl_h2d;
  tlul_pkg::tl_d2h_t rv_timer_tl_d2h;

  /* SPI memory signals */
  logic use_spimemio;
  logic spi_flash_rx_valid;
  logic spi_flash_tx_ready;

  /* GPIOs signals */
  logic [23:0] intr_gpio_unused;
  logic [23:0] cio_gpio_unused;
  logic [23:0] cio_gpio_en_unused;

  /* DMA signals */
  logic dma_clk_gate_en_n[mosaic_soc_pkg::DMA_CH_NUM-1:0];
  power_manager_out_t dma_subsystem_pwr_ctrl[mosaic_soc_pkg::DMA_CH_NUM-1:0];
  logic [DMA_GLOBAL_TRIGGER_SLOT_NUM-1:0] dma_global_trigger_slots;
  logic [DMA_EXT_TRIGGER_SLOT_NUM-1:0] dma_ext_trigger_slots;
  obi_pkg::obi_req_t slave_fifoout_req;
  obi_pkg::obi_resp_t slave_fifoout_resp;
  reg_req_t perconv2regdemux_req;
  reg_rsp_t regdemux2perconv_resp;
  dma_reg_pkg::dma_hw2reg_t [mosaic_soc_pkg::DMA_CH_NUM-1:0] external_dma_hw2reg;
  logic [mosaic_soc_pkg::DMA_CH_NUM-1:0] dma_ready;

  /*_________________________________________________________________________________________________________________________________ */

  /* Signal assignment */

  /* Peripheral demuxed register interface */
  assign ext_peripheral_slave_req_o = ao_peripheral_slv_req[mosaic_soc_pkg::EXT_PERIPHERAL_IDX];
  assign ao_peripheral_slv_rsp[mosaic_soc_pkg::EXT_PERIPHERAL_IDX] = ext_peripheral_slave_resp_i;
% if efpga:
  assign efpga_req_o = ao_peripheral_slv_req[mosaic_soc_pkg::EFPGA_IDX];
  assign ao_peripheral_slv_rsp[mosaic_soc_pkg::EFPGA_IDX] = efpga_rsp_i;
% endif


% if base_peripheral_domain.contains_peripheral('pad_control'):
  assign pad_req_o = ao_peripheral_slv_req[mosaic_soc_pkg::PAD_CONTROL_IDX];
  assign ao_peripheral_slv_rsp[mosaic_soc_pkg::PAD_CONTROL_IDX] = pad_resp_i;
% else:
  assign pad_req_o = '0;
% endif

  assign dma_global_trigger_slots[0] = spi_rx_valid_i;
  assign dma_global_trigger_slots[1] = spi_tx_ready_i;
  assign dma_global_trigger_slots[2] = spi_flash_rx_valid;
  assign dma_global_trigger_slots[3] = spi_flash_tx_ready;
  assign dma_global_trigger_slots[4] = i2s_rx_valid_i;

  generate
    for (genvar i = 0; i < mosaic_soc_pkg::DMA_CH_NUM; i++) begin : dma_trigger_slots_gen
      assign dma_ext_trigger_slots[2*i]   = ext_dma_slot_tx_i[i];
      assign dma_ext_trigger_slots[2*i+1] = ext_dma_slot_rx_i[i];
      if (i > 0) begin : external_dma_hw2reg_gen
        assign external_dma_hw2reg[i] = '0;  //TODO: make it programmable
      end
    end
  endgenerate

  /* DMA clock gating */
  generate
    for (genvar i = 0; i < mosaic_soc_pkg::DMA_CH_NUM; i++) begin : dma_clk_gate_gen
      assign dma_clk_gate_en_n[i] = dma_subsystem_pwr_ctrl[i].clkgate_en_n;
    end
  endgenerate

  /*_________________________________________________________________________________________________________________________________ */

  /* Module instantiation */

  /* System bus to AO OBI FIFO */
  obi_fifo obi_fifo_i (
      .clk_i,
      .rst_ni,
      .producer_req_i (slave_req_i),
      .producer_resp_o(slave_resp_o),
      .consumer_req_o (slave_fifoout_req),
      .consumer_resp_i(slave_fifoout_resp)
  );

  /* Peripheral to register interface converter*/
  periph_to_reg #(
      .req_t(reg_pkg::reg_req_t),
      .rsp_t(reg_pkg::reg_rsp_t),
      .IW(1)
  ) periph_to_reg_i (
      .clk_i,
      .rst_ni,
      .req_i(slave_fifoout_req.req),
      .add_i(slave_fifoout_req.addr),
      .wen_i(~slave_fifoout_req.we),
      .wdata_i(slave_fifoout_req.wdata),
      .be_i(slave_fifoout_req.be),
      .id_i('0),
      .gnt_o(slave_fifoout_resp.gnt),
      .r_rdata_o(slave_fifoout_resp.rdata),
      .r_opc_o(),
      .r_id_o(),
      .r_valid_o(slave_fifoout_resp.rvalid),
      .reg_req_o(peripheral_req),
      .reg_rsp_i(peripheral_rsp)
  );

  /* SPC crossbar & FIFOs */
  generate
    if (AO_SPC_NUM > 0) begin : gen_aopb
      /* Assign the bus port to the first input port of the AOPB */
      reg_req_t [AO_SPC_NUM:0] packet_req;
      reg_rsp_t [AO_SPC_NUM:0] packet_rsp;

      assign packet_req[0]  = peripheral_req;
      assign peripheral_rsp = packet_rsp[0];

      for (genvar i = 0; i < AO_SPC_NUM; i++) begin : gen_spc
        assign packet_req[i+1]  = spc2ao_req_i[i];
        assign ao2spc_resp_o[i] = packet_rsp[i+1];
      end

      reg_mux #(
          .NoPorts(AO_SPC_NUM + 1),
          .req_t  (reg_pkg::reg_req_t),
          .rsp_t  (reg_pkg::reg_rsp_t),
          .AW     (32),
          .DW     (32)
      ) reg_mux_i (
          .clk_i,
          .rst_ni,
          .in_req_i (packet_req),
          .in_rsp_o (packet_rsp),
          .out_req_o(perconv2regdemux_req),
          .out_rsp_i(regdemux2perconv_resp)
      );

    end else begin : gen_no_aopb
      assign ao2spc_resp_o = '0;
      assign perconv2regdemux_req = peripheral_req;
      assign peripheral_rsp = regdemux2perconv_resp;
    end
  endgenerate

  /* Address decoder for the peripheral registers */
  addr_decode #(
      .NoIndices(mosaic_soc_pkg::AO_PERIPHERALS),
      .NoRules(mosaic_soc_pkg::AO_PERIPHERALS),
      .addr_t(logic [31:0]),
      .rule_t(addr_map_rule_pkg::addr_map_rule_t)
  ) i_addr_decode_soc_regbus_periph_xbar (
% if is_mc:
      .addr_i(ao_periph_req.addr),
% else:
      .addr_i(perconv2regdemux_req.addr),
% endif
      .addr_map_i(mosaic_soc_pkg::AO_PERIPHERALS_ADDR_RULES),
      .idx_o(peripheral_select),
      .dec_valid_o(),
      .dec_error_o(),
      .en_default_idx_i(1'b0),
      .default_idx_i('0)
  );

  /* Register demux */
  reg_demux #(
      .NoPorts(mosaic_soc_pkg::AO_PERIPHERALS),
      .req_t  (reg_pkg::reg_req_t),
      .rsp_t  (reg_pkg::reg_rsp_t)
  ) reg_demux_i (
      .clk_i,
      .rst_ni,
      .in_select_i(peripheral_select),
% if is_mc:
      .in_req_i(ao_periph_req),
      .in_rsp_o(ao_periph_rsp),
% else:
      .in_req_i(perconv2regdemux_req),
      .in_rsp_o(regdemux2perconv_resp),
% endif
      .out_req_o(ao_peripheral_slv_req),
      .out_rsp_i(ao_peripheral_slv_rsp)
  );

  soc_ctrl #(
      .reg_req_t(reg_pkg::reg_req_t),
      .reg_rsp_t(reg_pkg::reg_rsp_t)
  ) soc_ctrl_i (
      .clk_i,
      .rst_ni,
      .reg_req_i(ao_peripheral_slv_req[mosaic_soc_pkg::SOC_CTRL_IDX]),
      .reg_rsp_o(ao_peripheral_slv_rsp[mosaic_soc_pkg::SOC_CTRL_IDX]),
      .boot_select_i,
      .execute_from_flash_i,
      .xheep_instance_id_i,
      .use_spimemio_o(use_spimemio),
      .exit_valid_o,
      .exit_value_o
  );

  /* Boot ROM */
  boot_rom boot_rom_i (
      .reg_req_i(ao_peripheral_slv_req[mosaic_soc_pkg::BOOTROM_IDX]),
      .reg_rsp_o(ao_peripheral_slv_rsp[mosaic_soc_pkg::BOOTROM_IDX])
  );

% if base_peripheral_domain.contains_peripheral('spi_flash'):
  /* SPI subsystem */
  spi_subsystem spi_subsystem_i (
      .clk_i,
      .rst_ni,
      .use_spimemio_i(use_spimemio),
      .spimemio_req_i,
      .spimemio_resp_o,
      .yo_reg_req_i(ao_peripheral_slv_req[mosaic_soc_pkg::SPI_MEMIO_IDX]),
      .yo_reg_rsp_o(ao_peripheral_slv_rsp[mosaic_soc_pkg::SPI_MEMIO_IDX]),
      .ot_reg_req_i(ao_peripheral_slv_req[mosaic_soc_pkg::SPI_FLASH_IDX]),
      .ot_reg_rsp_o(ao_peripheral_slv_rsp[mosaic_soc_pkg::SPI_FLASH_IDX]),
% if base_peripheral_domain.contains_peripheral('w25q128jw_controller'):
      .flash_ctr_reg_req_i(ao_peripheral_slv_req[mosaic_soc_pkg::W25Q128JW_CONTROLLER_IDX]),
      .flash_ctr_reg_rsp_o(ao_peripheral_slv_rsp[mosaic_soc_pkg::W25Q128JW_CONTROLLER_IDX]),
% else:
      .flash_ctr_reg_req_i('0),
      .flash_ctr_reg_rsp_o(),
% endif
      .external_dma_hw2reg_o(external_dma_hw2reg[0]),
      .w25q128jw_controller_intr_o,
      .dma_ready_i(dma_ready),
      .dma_done_i(dma_done_o),
      .spi_flash_sck_o,
      .spi_flash_sck_en_o,
      .spi_flash_csb_o,
      .spi_flash_csb_en_o,
      .spi_flash_sd_o,
      .spi_flash_sd_en_o,
      .spi_flash_sd_i,
      .spi_flash_intr_error_o(),
      .spi_flash_intr_event_o,
      .spi_flash_rx_valid_o(spi_flash_rx_valid),
      .spi_flash_tx_ready_o(spi_flash_tx_ready)
  );
% else:
  assign spimemio_resp_o        = '0;
  assign spi_flash_sck_o        = '0;
  assign spi_flash_sck_en_o     = '0;
  assign spi_flash_csb_o        = '0;
  assign spi_flash_csb_en_o     = '0;
  assign spi_flash_sd_o         = '0;
  assign spi_flash_sd_en_o      = '0;
  assign spi_flash_intr_event_o = '0;
  assign spi_flash_rx_valid     = '0;
  assign spi_flash_tx_ready     = '0;
  assign w25q128jw_controller_intr_o = '0;
  assign external_dma_hw2reg[0] = '0;
% endif

  /* Power manager */
  power_manager #(
      .reg_req_t(reg_pkg::reg_req_t),
      .reg_rsp_t(reg_pkg::reg_rsp_t)
  ) power_manager_i (
      .clk_i,
      .rst_ni,
      .reg_req_i(ao_peripheral_slv_req[mosaic_soc_pkg::POWER_MANAGER_IDX]),
      .reg_rsp_o(ao_peripheral_slv_rsp[mosaic_soc_pkg::POWER_MANAGER_IDX]),
      .intr_i,
      .ext_irq_i(intr_vector_ext_i),
      .core_sleep_i,
      .cpu_subsystem_pwr_ctrl_o,
      .peripheral_subsystem_pwr_ctrl_o,
      .memory_subsystem_pwr_ctrl_o,
      .external_subsystem_pwr_ctrl_o,
      .cpu_subsystem_pwr_ctrl_i,
      .peripheral_subsystem_pwr_ctrl_i,
      .memory_subsystem_pwr_ctrl_i,
      .external_subsystem_pwr_ctrl_i,
      .dma_subsystem_pwr_ctrl_o(dma_subsystem_pwr_ctrl)
  );

% if ao_rv_timer:
  reg_to_tlul #(
      .req_t(reg_pkg::reg_req_t),
      .rsp_t(reg_pkg::reg_rsp_t),
      .tl_h2d_t(tlul_pkg::tl_h2d_t),
      .tl_d2h_t(tlul_pkg::tl_d2h_t),
      .tl_a_user_t(tlul_pkg::tl_a_user_t),
      .tl_a_op_e(tlul_pkg::tl_a_op_e),
      .TL_A_USER_DEFAULT(tlul_pkg::TL_A_USER_DEFAULT),
      .PutFullData(tlul_pkg::PutFullData),
      .Get(tlul_pkg::Get)
  ) rv_timer_reg_to_tlul_i (
      .tl_o(rv_timer_tl_h2d),
      .tl_i(rv_timer_tl_d2h),
      .reg_req_i(ao_peripheral_slv_req[mosaic_soc_pkg::RV_TIMER_AO_IDX]),
      .reg_rsp_o(ao_peripheral_slv_rsp[mosaic_soc_pkg::RV_TIMER_AO_IDX])
  );

  rv_timer rv_timer_0_1_i (
      .clk_i,
      .rst_ni,
      .tl_i(rv_timer_tl_h2d),
      .tl_o(rv_timer_tl_d2h),
      .intr_timer_expired_0_0_o(rv_timer_0_intr_o),
      .intr_timer_expired_1_0_o(rv_timer_1_intr_o)
  );
% else:
  // soc.ao_rv_timer: false -- the always-on rv_timer and its TL-UL bridge are
  // omitted. mosaic_clint still provides per-hart mtime/mtimecmp and software
  // interrupts, which is what the TDU wake path uses. Anything that polls the
  // AO timer's register window gets error+ready instead of hanging.
  // Both halves of the TL-UL pair are tied off. h2d was driven by the
  // reg_to_tlul bridge that this branch omits, so absorbing it into an unused
  // signal instead of driving it left 107 bits used-but-undriven -- the same
  // synth-check signature that exposed the DMA response bug.
  assign rv_timer_tl_h2d = '0;
  assign rv_timer_tl_d2h = '0;
  assign rv_timer_0_intr_o = 1'b0;
  assign rv_timer_1_intr_o = 1'b0;
  assign ao_peripheral_slv_rsp[mosaic_soc_pkg::RV_TIMER_AO_IDX] =
      '{error: 1'b1, ready: 1'b1, rdata: '0};
% endif

% if base_peripheral_domain.contains_peripheral('dma') and xheep.get_base_peripheral_domain().get_dma().get_is_included():
% if is_mc:

  // MOSAIC-SoC: iDMA replaces x-heep's simple DMA for every explicit
  // topology. DMA selection is independent of the optional TDU.
  // It exposes one OBI read/write pair per stream; the legacy simple-DMA
  // address master is absent from explicit topologies.
  idma_mosaic_wrapper #(
      .reg_req_t(reg_pkg::reg_req_t),
      .reg_rsp_t(reg_pkg::reg_rsp_t),
      .obi_req_t(obi_pkg::obi_req_t),
      .obi_resp_t(obi_pkg::obi_resp_t),
      .fifo_resp_t(fifo_pkg::fifo_resp_t),
      .fifo_req_t(fifo_pkg::fifo_req_t),
      .GLOBAL_SLOT_NUM(DMA_GLOBAL_TRIGGER_SLOT_NUM),
      .EXT_SLOT_NUM(DMA_EXT_TRIGGER_SLOT_NUM)
  ) dma_subsystem_i (
      .clk_i,
      .rst_ni,
      .clk_gate_en_ni(dma_clk_gate_en_n),
      .reg_req_i(ao_peripheral_slv_req[mosaic_soc_pkg::DMA_IDX]),
      .reg_rsp_o(ao_peripheral_slv_rsp[mosaic_soc_pkg::DMA_IDX]),
      .dma_read_req_o,
      .dma_read_resp_i,
      .dma_write_req_o,
      .dma_write_resp_i,
      .hw_fifo_req_o,
      .hw_fifo_resp_i,
      .external_hw2reg_i(external_dma_hw2reg),
      .global_trigger_slot_i(dma_global_trigger_slots),
      .ext_trigger_slot_i(dma_ext_trigger_slots),
      .ext_dma_stop_i(ext_dma_stop_i),
      .hw_fifo_done_i,
      .dma_done_intr_o(dma_done_intr_o),
      .dma_window_intr_o(dma_window_intr_o),
      .dma_ready_o(dma_ready),
      .dma_done_o(dma_done_o)
  );

% else:

  dma_subsystem #(
      .reg_req_t(reg_pkg::reg_req_t),
      .reg_rsp_t(reg_pkg::reg_rsp_t),
      .obi_req_t(obi_pkg::obi_req_t),
      .obi_resp_t(obi_pkg::obi_resp_t),
      .fifo_resp_t(fifo_pkg::fifo_resp_t),
      .fifo_req_t(fifo_pkg::fifo_req_t),
      .GLOBAL_SLOT_NUM(DMA_GLOBAL_TRIGGER_SLOT_NUM),
      .EXT_SLOT_NUM(DMA_EXT_TRIGGER_SLOT_NUM)
  ) dma_subsystem_i (
      .clk_i,
      .rst_ni,
      .clk_gate_en_ni(dma_clk_gate_en_n),
      .reg_req_i(ao_peripheral_slv_req[mosaic_soc_pkg::DMA_IDX]),
      .reg_rsp_o(ao_peripheral_slv_rsp[mosaic_soc_pkg::DMA_IDX]),
      .dma_read_req_o,
      .dma_read_resp_i,
      .dma_write_req_o,
      .dma_write_resp_i,
      .dma_addr_req_o,
      .dma_addr_resp_i,
      .hw_fifo_req_o,
      .hw_fifo_resp_i,
      .external_hw2reg_i(external_dma_hw2reg),
      .global_trigger_slot_i(dma_global_trigger_slots),
      .ext_trigger_slot_i(dma_ext_trigger_slots),
      .ext_dma_stop_i(ext_dma_stop_i),
      .hw_fifo_done_i,
      .dma_done_intr_o(dma_done_intr_o),
      .dma_window_intr_o(dma_window_intr_o),
      .dma_ready_o(dma_ready),
      .dma_done_o(dma_done_o)
  );

% endif
% else:
  assign dma_read_req_o     = '0;
  assign dma_write_req_o    = '0;
% if not is_mc:
  assign dma_addr_req_o     = '0;
% endif
  assign hw_fifo_req_o      = '0;
  assign dma_done_intr_o    = '0;
  assign dma_window_intr_o  = '0;
  assign dma_done_o         = '0;
  assign dma_ready          = '0;

  // The DMA still occupies its slot in the AO register demux even when it is
  // not instantiated (soc.dma: none). Leaving the response undriven makes any
  // access to the DMA window hang the bus forever -- and it leaves an undriven
  // wire that Yosys' synth check reports as an error, which is how this was
  // found. Answer with error+ready so a stray access terminates instead.
  //
  // ONE slot, not two. DMA_CH0_IDX is NOT an AO peripheral index: it is an
  // 8-bit index into the DMA's own channel address map (DMA_ADDR_RULES), and
  // it equals 0 -- the same value as SOC_CTRL_IDX. Driving
  // ao_peripheral_slv_rsp[DMA_CH0_IDX] therefore double-drives the soc_ctrl
  // response, and the constant wins: soc_ctrl reads return error=1, rdata=0.
  // The whole DMA register window is covered by DMA_IDX alone.
  assign ao_peripheral_slv_rsp[mosaic_soc_pkg::DMA_IDX] =
      '{error: 1'b1, ready: 1'b1, rdata: '0};
% endif

% if ao_fast_intr:
  fast_intr_ctrl #(
      .reg_req_t(reg_pkg::reg_req_t),
      .reg_rsp_t(reg_pkg::reg_rsp_t)
  ) fast_intr_ctrl_i (
      .clk_i,
      .rst_ni,
      .reg_req_i(ao_peripheral_slv_req[mosaic_soc_pkg::FAST_INTR_CTRL_IDX]),
      .reg_rsp_o(ao_peripheral_slv_rsp[mosaic_soc_pkg::FAST_INTR_CTRL_IDX]),
      .fast_intr_i,
      .fast_intr_o
  );
% else:
  // soc.ao_fast_intr: false -- no fast interrupt controller. Nothing routes a
  // fast interrupt to a hart; with soc.plic already false this design takes no
  // external interrupts at all, so the controller had nothing to deliver.
  assign fast_intr_o = '0;
  assign ao_peripheral_slv_rsp[mosaic_soc_pkg::FAST_INTR_CTRL_IDX] =
      '{error: 1'b1, ready: 1'b1, rdata: '0};

  logic unused_fast_intr_i;
  assign unused_fast_intr_i = ^{fast_intr_i};
% endif

% if base_peripheral_domain.contains_peripheral('gpio_ao'):
  /* GPIO subsystem */
  gpio #(
      .reg_req_t(reg_pkg::reg_req_t),
      .reg_rsp_t(reg_pkg::reg_rsp_t)
  ) gpio_ao_i (
      .clk_i,
      .rst_ni,
      .reg_req_i(ao_peripheral_slv_req[mosaic_soc_pkg::GPIO_AO_IDX]),
      .reg_rsp_o(ao_peripheral_slv_rsp[mosaic_soc_pkg::GPIO_AO_IDX]),
      .gpio_in({24'b0, cio_gpio_i}),
      .gpio_out({cio_gpio_unused, cio_gpio_o}),
      .gpio_tx_en_o({cio_gpio_en_unused, cio_gpio_en_o}),
      .gpio_in_sync_o(),
      .pin_level_interrupts_o({intr_gpio_unused, intr_gpio_o}),
      .global_interrupt_o()
  );
% else:
  assign cio_gpio_o    = '0;
  assign cio_gpio_en_o = '0;
  assign intr_gpio_o   = '0;
% endif

% if is_mc:
  // ── MOSAIC multi-hart platform register windows ─────────────────
  // CLINT is always present for an explicit hart topology. TDU follows
  // scheduler.tdu. Both are tapped before the legacy AO decoder.
  logic clint_select;
  reg_pkg::reg_req_t clint_req;
  reg_pkg::reg_rsp_t clint_rsp;
  reg_pkg::reg_req_t ao_periph_req;
  reg_pkg::reg_rsp_t ao_periph_rsp;
% if tdu_enabled:
  logic tdu_select;
  reg_pkg::reg_req_t tdu_req;
  reg_pkg::reg_rsp_t tdu_rsp;
% endif

  assign clint_select = (perconv2regdemux_req.addr >= mosaic_soc_pkg::CLINT_START_ADDRESS) &&
                        (perconv2regdemux_req.addr <  mosaic_soc_pkg::CLINT_END_ADDRESS);
  assign clint_req.valid = perconv2regdemux_req.valid & clint_select;
  assign clint_req.write = perconv2regdemux_req.write;
  assign clint_req.wstrb = perconv2regdemux_req.wstrb;
  assign clint_req.addr  = perconv2regdemux_req.addr - mosaic_soc_pkg::CLINT_START_ADDRESS;
  assign clint_req.wdata = perconv2regdemux_req.wdata;

% if tdu_enabled:
  assign tdu_select = (perconv2regdemux_req.addr >= mosaic_soc_pkg::TDU_START_ADDRESS) &&
                      (perconv2regdemux_req.addr <  mosaic_soc_pkg::TDU_END_ADDRESS);
  assign tdu_req.valid  = perconv2regdemux_req.valid & tdu_select;
  assign tdu_req.write  = perconv2regdemux_req.write;
  assign tdu_req.wstrb  = perconv2regdemux_req.wstrb;
  assign tdu_req.addr   = perconv2regdemux_req.addr - mosaic_soc_pkg::TDU_START_ADDRESS;
  assign tdu_req.wdata  = perconv2regdemux_req.wdata;
% endif

  assign ao_periph_req.valid = perconv2regdemux_req.valid & ~clint_select
% if tdu_enabled:
                               & ~tdu_select
% endif
                               ;
  assign ao_periph_req.write = perconv2regdemux_req.write;
  assign ao_periph_req.wstrb = perconv2regdemux_req.wstrb;
  assign ao_periph_req.addr  = perconv2regdemux_req.addr;
  assign ao_periph_req.wdata = perconv2regdemux_req.wdata;

  always_comb begin
    regdemux2perconv_resp = ao_periph_rsp;
    if (clint_select) regdemux2perconv_resp = clint_rsp;
% if tdu_enabled:
    if (tdu_select) regdemux2perconv_resp = tdu_rsp;
% endif
  end

  mosaic_clint #(
      .NUM_HARTS(mosaic_soc_pkg::NUM_HARTS)
  ) mosaic_clint_i (
      .clk_i,
      .rst_ni,
      .reg_req_i     (clint_req),
      .reg_rsp_o     (clint_rsp),
      .software_irq_o(clint_software_irq_o),
      .timer_irq_o   (clint_timer_irq_o),
      .mtime_o       (clint_mtime_o)
  );

% if tdu_enabled:
  tdu #(
      .NUM_HARTS(${tdu_slots}),
      .RESET_SCHED_MODE(${sched_mode_sv})${"," if n_efpga > 1 else ""}
% if n_efpga > 1:
      .NUM_HW_POP(${n_efpga})
% endif
  ) tdu_i (
      .clk_i          (clk_i),
      .rst_ni         (rst_ni),
      .reg_req_i      (tdu_req),
      .reg_rsp_o      (tdu_rsp),
      .core_running_i (tdu_core_running_i),
      .core_sleep_i   (tdu_core_sleep_i),
      .core_wake_o    (tdu_core_wake_o),
      .core_park_o    (tdu_core_park_o),
      .tdu_irq_o      (tdu_irq_o),
% if efpga:
      .hw_pop_req_i   (tdu_hw_pop_req_i),
      .hw_pop_gnt_o   (tdu_hw_pop_gnt_o),
      .hw_pop_data_o  (tdu_hw_pop_data_o)
% else:
      .hw_pop_req_i   (1'b0),
      .hw_pop_gnt_o   (),
      .hw_pop_data_o  ()
% endif
  );
% endif
% endif

endmodule : ao_peripheral_subsystem
