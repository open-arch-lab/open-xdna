// Generated from docs/spec/common/yaml/oxd_perf.yaml by scripts/gen_spec.py. Do not edit.
package oxd_perf_pkg;
    localparam int unsigned PERFORMANCE_CONTROL0_OFFSET = 'h0;
    localparam int unsigned PERFORMANCE_CONTROL0_CNT1_STOP_MSB = 30;
    localparam int unsigned PERFORMANCE_CONTROL0_CNT1_STOP_LSB = 24;
    localparam int unsigned PERFORMANCE_CONTROL0_CNT1_START_MSB = 22;
    localparam int unsigned PERFORMANCE_CONTROL0_CNT1_START_LSB = 16;
    localparam int unsigned PERFORMANCE_CONTROL0_CNT0_STOP_MSB = 14;
    localparam int unsigned PERFORMANCE_CONTROL0_CNT0_STOP_LSB = 8;
    localparam int unsigned PERFORMANCE_CONTROL0_CNT0_START_MSB = 6;
    localparam int unsigned PERFORMANCE_CONTROL0_CNT0_START_LSB = 0;

    localparam int unsigned PERFORMANCE_CONTROL1_OFFSET = 'h4;
    localparam int unsigned PERFORMANCE_CONTROL1_CNT3_STOP_MSB = 30;
    localparam int unsigned PERFORMANCE_CONTROL1_CNT3_STOP_LSB = 24;
    localparam int unsigned PERFORMANCE_CONTROL1_CNT3_START_MSB = 22;
    localparam int unsigned PERFORMANCE_CONTROL1_CNT3_START_LSB = 16;
    localparam int unsigned PERFORMANCE_CONTROL1_CNT2_STOP_MSB = 14;
    localparam int unsigned PERFORMANCE_CONTROL1_CNT2_STOP_LSB = 8;
    localparam int unsigned PERFORMANCE_CONTROL1_CNT2_START_MSB = 6;
    localparam int unsigned PERFORMANCE_CONTROL1_CNT2_START_LSB = 0;

    localparam int unsigned PERFORMANCE_CONTROL2_OFFSET = 'h8;
    localparam int unsigned PERFORMANCE_CONTROL2_CNT3_RESET_MSB = 30;
    localparam int unsigned PERFORMANCE_CONTROL2_CNT3_RESET_LSB = 24;
    localparam int unsigned PERFORMANCE_CONTROL2_CNT2_RESET_MSB = 22;
    localparam int unsigned PERFORMANCE_CONTROL2_CNT2_RESET_LSB = 16;
    localparam int unsigned PERFORMANCE_CONTROL2_CNT1_RESET_MSB = 14;
    localparam int unsigned PERFORMANCE_CONTROL2_CNT1_RESET_LSB = 8;
    localparam int unsigned PERFORMANCE_CONTROL2_CNT0_RESET_MSB = 6;
    localparam int unsigned PERFORMANCE_CONTROL2_CNT0_RESET_LSB = 0;

    localparam int unsigned PERFORMANCE_COUNTERN_OFFSET = 'h20;
    localparam int unsigned PERFORMANCE_COUNTERN_STRIDE = 'h4;
    localparam int unsigned PERFORMANCE_COUNTERN_COUNT = 4;

    localparam int unsigned PERFORMANCE_COUNTERN_EVENT_VALUE_OFFSET = 'h80;
    localparam int unsigned PERFORMANCE_COUNTERN_EVENT_VALUE_STRIDE = 'h4;
    localparam int unsigned PERFORMANCE_COUNTERN_EVENT_VALUE_COUNT = 4;
endpackage
