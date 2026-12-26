// Generated from docs/spec/ct/yaml/ct_ctrl.yaml by scripts/gen_spec.py. Do not edit.
package ct_ctrl_pkg;
    localparam int unsigned CORE_PC_OFFSET = 'h31100;
    localparam int unsigned CORE_PC_PC_MSB = 19;
    localparam int unsigned CORE_PC_PC_LSB = 0;

    localparam int unsigned CORE_SP_OFFSET = 'h31120;
    localparam int unsigned CORE_SP_SP_MSB = 19;
    localparam int unsigned CORE_SP_SP_LSB = 0;

    localparam int unsigned CORE_LR_OFFSET = 'h31130;
    localparam int unsigned CORE_LR_LR_MSB = 19;
    localparam int unsigned CORE_LR_LR_LSB = 0;

    localparam int unsigned CORE_LS_OFFSET = 'h31140;
    localparam int unsigned CORE_LS_LS_MSB = 19;
    localparam int unsigned CORE_LS_LS_LSB = 0;

    localparam int unsigned CORE_LE_OFFSET = 'h31150;
    localparam int unsigned CORE_LE_LE_MSB = 19;
    localparam int unsigned CORE_LE_LE_LSB = 0;

    localparam int unsigned CORE_LC_OFFSET = 'h31160;
    localparam int unsigned CORE_LC_LC_MSB = 31;
    localparam int unsigned CORE_LC_LC_LSB = 0;

    localparam int unsigned CORE_CR_OFFSET = 'h31170;
    localparam int unsigned CORE_CR_CR_MSB = 27;
    localparam int unsigned CORE_CR_CR_LSB = 0;

    localparam int unsigned CORE_SR_OFFSET = 'h31180;
    localparam int unsigned CORE_SR_SR_MSB = 22;
    localparam int unsigned CORE_SR_SR_LSB = 0;

    localparam int unsigned CORE_CONTROL_OFFSET = 'h32000;
    localparam int unsigned CORE_CONTROL_RESET_MSB = 1;
    localparam int unsigned CORE_CONTROL_RESET_LSB = 1;
    localparam int unsigned CORE_CONTROL_ENABLE_MSB = 0;
    localparam int unsigned CORE_CONTROL_ENABLE_LSB = 0;

    localparam int unsigned CORE_STATUS_OFFSET = 'h32004;
    localparam int unsigned CORE_STATUS_PBUS_STALL_MSB = 21;
    localparam int unsigned CORE_STATUS_PBUS_STALL_LSB = 21;
    localparam int unsigned CORE_STATUS_CORE_DONE_MSB = 20;
    localparam int unsigned CORE_STATUS_CORE_DONE_LSB = 20;
    localparam int unsigned CORE_STATUS_ERROR_HALT_MSB = 19;
    localparam int unsigned CORE_STATUS_ERROR_HALT_LSB = 19;
    localparam int unsigned CORE_STATUS_CASC_STALL_MCD_MSB = 15;
    localparam int unsigned CORE_STATUS_CASC_STALL_MCD_LSB = 15;
    localparam int unsigned CORE_STATUS_CASC_STALL_SCD_MSB = 14;
    localparam int unsigned CORE_STATUS_CASC_STALL_SCD_LSB = 14;
    localparam int unsigned CORE_STATUS_STREAM_STALL_MS0_MSB = 12;
    localparam int unsigned CORE_STATUS_STREAM_STALL_MS0_LSB = 12;
    localparam int unsigned CORE_STATUS_STREAM_STALL_SS0_MSB = 10;
    localparam int unsigned CORE_STATUS_STREAM_STALL_SS0_LSB = 10;
    localparam int unsigned CORE_STATUS_LOCK_STALL_MSB = 9;
    localparam int unsigned CORE_STATUS_LOCK_STALL_LSB = 6;
    localparam int unsigned CORE_STATUS_MEM_STALL_MSB = 5;
    localparam int unsigned CORE_STATUS_MEM_STALL_LSB = 2;
    localparam int unsigned CORE_STATUS_RESET_MSB = 1;
    localparam int unsigned CORE_STATUS_RESET_LSB = 1;
    localparam int unsigned CORE_STATUS_ENABLE_MSB = 0;
    localparam int unsigned CORE_STATUS_ENABLE_LSB = 0;

    localparam int unsigned CORE_PROCESSOR_BUS_OFFSET = 'h32038;
    localparam int unsigned CORE_PROCESSOR_BUS_ENABLE_MSB = 0;
    localparam int unsigned CORE_PROCESSOR_BUS_ENABLE_LSB = 0;
endpackage
