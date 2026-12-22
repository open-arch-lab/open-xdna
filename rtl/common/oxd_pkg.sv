// Generated from docs/spec/common.yaml by scripts/gen_spec.py. Do not edit.
package oxd_pkg;
    typedef enum logic [1:0] {
        OXD_LOCK_REL = 2'd0,
        OXD_LOCK_ACQ = 2'd1
    } oxd_lock_op_e;

    typedef struct packed {
        logic req;
        logic [3:0] id;
        oxd_lock_op_e op;
        logic signed [6:0] val;
        logic [3:0] tag;
    } oxd_lock_req_t;
endpackage
