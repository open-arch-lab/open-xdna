// Generated from docs/spec/dma/yaml/dma_bd_store.yaml by scripts/gen_spec.py. Do not edit.
package dma_bd_store_pkg;
    localparam int unsigned DMA_BDN_0_OFFSET = 'h1D000;
    localparam int unsigned DMA_BDN_0_STRIDE = 'h20;
    localparam int unsigned DMA_BDN_0_COUNT = 16;
    localparam int unsigned DMA_BDN_0_BASE_ADDRESS_MSB = 27;
    localparam int unsigned DMA_BDN_0_BASE_ADDRESS_LSB = 14;
    localparam int unsigned DMA_BDN_0_BUFFER_LENGTH_MSB = 13;
    localparam int unsigned DMA_BDN_0_BUFFER_LENGTH_LSB = 0;

    localparam int unsigned DMA_BDN_1_OFFSET = 'h1D004;
    localparam int unsigned DMA_BDN_1_STRIDE = 'h20;
    localparam int unsigned DMA_BDN_1_COUNT = 16;
    localparam int unsigned DMA_BDN_1_ENABLE_COMPRESSION_MSB = 31;
    localparam int unsigned DMA_BDN_1_ENABLE_COMPRESSION_LSB = 31;
    localparam int unsigned DMA_BDN_1_ENABLE_PACKET_MSB = 30;
    localparam int unsigned DMA_BDN_1_ENABLE_PACKET_LSB = 30;
    localparam int unsigned DMA_BDN_1_OUT_OF_ORDER_BD_ID_MSB = 29;
    localparam int unsigned DMA_BDN_1_OUT_OF_ORDER_BD_ID_LSB = 24;
    localparam int unsigned DMA_BDN_1_PACKET_ID_MSB = 23;
    localparam int unsigned DMA_BDN_1_PACKET_ID_LSB = 19;
    localparam int unsigned DMA_BDN_1_PACKET_TYPE_MSB = 18;
    localparam int unsigned DMA_BDN_1_PACKET_TYPE_LSB = 16;

    localparam int unsigned DMA_BDN_2_OFFSET = 'h1D008;
    localparam int unsigned DMA_BDN_2_STRIDE = 'h20;
    localparam int unsigned DMA_BDN_2_COUNT = 16;
    localparam int unsigned DMA_BDN_2_D1_STEPSIZE_MSB = 25;
    localparam int unsigned DMA_BDN_2_D1_STEPSIZE_LSB = 13;
    localparam int unsigned DMA_BDN_2_D0_STEPSIZE_MSB = 12;
    localparam int unsigned DMA_BDN_2_D0_STEPSIZE_LSB = 0;

    localparam int unsigned DMA_BDN_3_OFFSET = 'h1D00C;
    localparam int unsigned DMA_BDN_3_STRIDE = 'h20;
    localparam int unsigned DMA_BDN_3_COUNT = 16;
    localparam int unsigned DMA_BDN_3_D1_WRAP_MSB = 28;
    localparam int unsigned DMA_BDN_3_D1_WRAP_LSB = 21;
    localparam int unsigned DMA_BDN_3_D0_WRAP_MSB = 20;
    localparam int unsigned DMA_BDN_3_D0_WRAP_LSB = 13;
    localparam int unsigned DMA_BDN_3_D2_STEPSIZE_MSB = 12;
    localparam int unsigned DMA_BDN_3_D2_STEPSIZE_LSB = 0;

    localparam int unsigned DMA_BDN_4_OFFSET = 'h1D010;
    localparam int unsigned DMA_BDN_4_STRIDE = 'h20;
    localparam int unsigned DMA_BDN_4_COUNT = 16;
    localparam int unsigned DMA_BDN_4_ITERATION_CURRENT_MSB = 24;
    localparam int unsigned DMA_BDN_4_ITERATION_CURRENT_LSB = 19;
    localparam int unsigned DMA_BDN_4_ITERATION_WRAP_MSB = 18;
    localparam int unsigned DMA_BDN_4_ITERATION_WRAP_LSB = 13;
    localparam int unsigned DMA_BDN_4_ITERATION_STEPSIZE_MSB = 12;
    localparam int unsigned DMA_BDN_4_ITERATION_STEPSIZE_LSB = 0;

    localparam int unsigned DMA_BDN_5_OFFSET = 'h1D014;
    localparam int unsigned DMA_BDN_5_STRIDE = 'h20;
    localparam int unsigned DMA_BDN_5_COUNT = 16;
    localparam int unsigned DMA_BDN_5_TLAST_SUPPRESS_MSB = 31;
    localparam int unsigned DMA_BDN_5_TLAST_SUPPRESS_LSB = 31;
    localparam int unsigned DMA_BDN_5_NEXT_BD_MSB = 30;
    localparam int unsigned DMA_BDN_5_NEXT_BD_LSB = 27;
    localparam int unsigned DMA_BDN_5_USE_NEXT_BD_MSB = 26;
    localparam int unsigned DMA_BDN_5_USE_NEXT_BD_LSB = 26;
    localparam int unsigned DMA_BDN_5_VALID_BD_MSB = 25;
    localparam int unsigned DMA_BDN_5_VALID_BD_LSB = 25;
    localparam int unsigned DMA_BDN_5_LOCK_REL_VALUE_MSB = 24;
    localparam int unsigned DMA_BDN_5_LOCK_REL_VALUE_LSB = 18;
    localparam int unsigned DMA_BDN_5_LOCK_REL_ID_MSB = 16;
    localparam int unsigned DMA_BDN_5_LOCK_REL_ID_LSB = 13;
    localparam int unsigned DMA_BDN_5_LOCK_ACQ_ENABLE_MSB = 12;
    localparam int unsigned DMA_BDN_5_LOCK_ACQ_ENABLE_LSB = 12;
    localparam int unsigned DMA_BDN_5_LOCK_ACQ_VALUE_MSB = 11;
    localparam int unsigned DMA_BDN_5_LOCK_ACQ_VALUE_LSB = 5;
    localparam int unsigned DMA_BDN_5_LOCK_ACQ_ID_MSB = 3;
    localparam int unsigned DMA_BDN_5_LOCK_ACQ_ID_LSB = 0;
endpackage
