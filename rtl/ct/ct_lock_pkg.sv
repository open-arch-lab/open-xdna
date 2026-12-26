// Generated from docs/spec/ct/yaml/ct_lock.yaml by scripts/gen_spec.py. Do not edit.
package ct_lock_pkg;
    localparam int unsigned LOCKN_VALUE_OFFSET = 'h1F000;
    localparam int unsigned LOCKN_VALUE_STRIDE = 'h10;
    localparam int unsigned LOCKN_VALUE_COUNT = 16;
    localparam int unsigned LOCKN_VALUE_VALUE_MSB = 5;
    localparam int unsigned LOCKN_VALUE_VALUE_LSB = 0;

    localparam int unsigned LOCKS_EVENT_SELECTION_N_OFFSET = 'h1F100;
    localparam int unsigned LOCKS_EVENT_SELECTION_N_STRIDE = 'h4;
    localparam int unsigned LOCKS_EVENT_SELECTION_N_COUNT = 8;

    localparam int unsigned LOCKS_OVERFLOW_OFFSET = 'h1F120;
    localparam int unsigned LOCKS_OVERFLOW_OVERFLOW_MSB = 15;
    localparam int unsigned LOCKS_OVERFLOW_OVERFLOW_LSB = 0;

    localparam int unsigned LOCKS_UNDERFLOW_OFFSET = 'h1F128;
    localparam int unsigned LOCKS_UNDERFLOW_UNDERFLOW_MSB = 15;
    localparam int unsigned LOCKS_UNDERFLOW_UNDERFLOW_LSB = 0;

    localparam int unsigned LOCK_REQUEST_OFFSET = 'h40000;
    localparam int unsigned LOCK_REQUEST_SIZE = 'h4000;
    localparam int unsigned LOCK_REQUEST_OK_MSB = 0;
    localparam int unsigned LOCK_REQUEST_OK_LSB = 0;
    localparam int unsigned LOCK_REQUEST_ADDR_ID_MSB = 13;
    localparam int unsigned LOCK_REQUEST_ADDR_ID_LSB = 10;
    localparam int unsigned LOCK_REQUEST_ADDR_ACQ_MSB = 9;
    localparam int unsigned LOCK_REQUEST_ADDR_ACQ_LSB = 9;
    localparam int unsigned LOCK_REQUEST_ADDR_VAL_MSB = 8;
    localparam int unsigned LOCK_REQUEST_ADDR_VAL_LSB = 2;
endpackage
