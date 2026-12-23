// Generated from docs/spec/common/yaml/oxd_evt.yaml by scripts/gen_spec.py. Do not edit.
package oxd_evt_pkg;
    localparam int unsigned TIMER_CONTROL_OFFSET = 'h0;
    localparam int unsigned TIMER_CONTROL_RESET_MSB = 31;
    localparam int unsigned TIMER_CONTROL_RESET_LSB = 31;
    localparam int unsigned TIMER_CONTROL_RESET_EVENT_MSB = 15;
    localparam int unsigned TIMER_CONTROL_RESET_EVENT_LSB = 8;

    localparam int unsigned EVENT_GENERATE_OFFSET = 'h8;
    localparam int unsigned EVENT_GENERATE_EVENT_MSB = 7;
    localparam int unsigned EVENT_GENERATE_EVENT_LSB = 0;

    localparam int unsigned TIMER_TRIG_EVENT_LOW_VALUE_OFFSET = 'hF0;

    localparam int unsigned TIMER_TRIG_EVENT_HIGH_VALUE_OFFSET = 'hF4;

    localparam int unsigned TIMER_LOW_OFFSET = 'hF8;

    localparam int unsigned TIMER_HIGH_OFFSET = 'hFC;

    localparam int unsigned EVENT_STATUS_N_OFFSET = 'h200;
    localparam int unsigned EVENT_STATUS_N_STRIDE = 'h4;
    localparam int unsigned EVENT_STATUS_N_COUNT = 6;
endpackage
