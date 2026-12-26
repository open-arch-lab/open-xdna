// Generated from docs/spec/yaml/common.yaml by scripts/gen_spec.py. Do not edit.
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

    typedef struct packed {
        logic tvalid;
        logic tlast;
        logic [31:0] tdata;
    } oxd_axis32_t;

    typedef struct packed {
        logic req;
        logic we;
        logic wide;
        logic [11:0] addr;
        logic [7:0] wmask;
        logic [5:0] tag;
        logic [255:0] wdata;
        logic commit;
        logic [5:0] ctag;
    } oxd_dm_req_t;

    typedef struct packed {
        logic gnt;
        logic [5:0] gtag;
        logic rvalid;
        logic [5:0] rtag;
        logic [255:0] rdata;
    } oxd_dm_rsp_t;

    typedef struct packed {
        logic req;
        logic we;
        logic [11:0] addr;
        logic [3:0] wmask;
        logic [127:0] wdata;
    } oxd_bank_req_t;

    typedef struct packed {
        logic gnt;
        logic wdone;
        logic rvalid;
        logic [127:0] rdata;
    } oxd_bank_rsp_t;
endpackage
