// Generated from docs/spec/noc/yaml/ss_cfg.yaml by scripts/gen_spec.py. Do not edit.
package ss_cfg_pkg;
    localparam int unsigned MASTER_CONFIG_M_OFFSET = 'h3F000;
    localparam int unsigned MASTER_CONFIG_M_STRIDE = 'h4;
    localparam int unsigned MASTER_CONFIG_M_COUNT = 23;
    localparam int unsigned MASTER_CONFIG_M_ENABLE_MSB = 31;
    localparam int unsigned MASTER_CONFIG_M_ENABLE_LSB = 31;
    localparam int unsigned MASTER_CONFIG_M_PACKET_MSB = 30;
    localparam int unsigned MASTER_CONFIG_M_PACKET_LSB = 30;
    localparam int unsigned MASTER_CONFIG_M_DROP_HEADER_MSB = 7;
    localparam int unsigned MASTER_CONFIG_M_DROP_HEADER_LSB = 7;
    localparam int unsigned MASTER_CONFIG_M_SELECT_MSB = 6;
    localparam int unsigned MASTER_CONFIG_M_SELECT_LSB = 0;

    localparam int unsigned SLAVE_CONFIG_S_OFFSET = 'h3F100;
    localparam int unsigned SLAVE_CONFIG_S_STRIDE = 'h4;
    localparam int unsigned SLAVE_CONFIG_S_COUNT = 25;
    localparam int unsigned SLAVE_CONFIG_S_ENABLE_MSB = 31;
    localparam int unsigned SLAVE_CONFIG_S_ENABLE_LSB = 31;
    localparam int unsigned SLAVE_CONFIG_S_PACKET_MSB = 30;
    localparam int unsigned SLAVE_CONFIG_S_PACKET_LSB = 30;

    localparam int unsigned SLAVE_SLOT_N_OFFSET = 'h3F200;
    localparam int unsigned SLAVE_SLOT_N_STRIDE = 'h4;
    localparam int unsigned SLAVE_SLOT_N_COUNT = 100;
    localparam int unsigned SLAVE_SLOT_N_ID_MSB = 28;
    localparam int unsigned SLAVE_SLOT_N_ID_LSB = 24;
    localparam int unsigned SLAVE_SLOT_N_MASK_MSB = 20;
    localparam int unsigned SLAVE_SLOT_N_MASK_LSB = 16;
    localparam int unsigned SLAVE_SLOT_N_ENABLE_MSB = 8;
    localparam int unsigned SLAVE_SLOT_N_ENABLE_LSB = 8;
    localparam int unsigned SLAVE_SLOT_N_MSEL_MSB = 5;
    localparam int unsigned SLAVE_SLOT_N_MSEL_LSB = 4;
    localparam int unsigned SLAVE_SLOT_N_ARBITER_MSB = 2;
    localparam int unsigned SLAVE_SLOT_N_ARBITER_LSB = 0;

    localparam int unsigned EVENT_PORT_SELECTION_N_OFFSET = 'h3FF00;
    localparam int unsigned EVENT_PORT_SELECTION_N_STRIDE = 'h4;
    localparam int unsigned EVENT_PORT_SELECTION_N_COUNT = 2;
    localparam int unsigned EVENT_PORT_SELECTION_N_SEL3_MSB = 29;
    localparam int unsigned EVENT_PORT_SELECTION_N_SEL3_LSB = 24;
    localparam int unsigned EVENT_PORT_SELECTION_N_SEL2_MSB = 21;
    localparam int unsigned EVENT_PORT_SELECTION_N_SEL2_LSB = 16;
    localparam int unsigned EVENT_PORT_SELECTION_N_SEL1_MSB = 13;
    localparam int unsigned EVENT_PORT_SELECTION_N_SEL1_LSB = 8;
    localparam int unsigned EVENT_PORT_SELECTION_N_SEL0_MSB = 5;
    localparam int unsigned EVENT_PORT_SELECTION_N_SEL0_LSB = 0;
endpackage
