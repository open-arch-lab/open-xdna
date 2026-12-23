// Generated from docs/spec/dma/yaml/types.yaml by scripts/gen_spec.py. Do not edit.
package dma_pkg;
    typedef struct packed {
        logic [1:0] fot;
        logic [7:0] cid;
        logic comp;
        logic ooo;
    } dma_ctl_t;

    typedef struct packed {
        logic token;
        logic [7:0] rep;
        logic [3:0] bd;
    } dma_task_t;

    typedef struct packed {
        logic bad;
        logic [13:0] addr;
        logic [13:0] len;
        logic [12:0] s0;
        logic [12:0] s1;
        logic [12:0] s2;
        logic [7:0] w0;
        logic [7:0] w1;
        logic pkt;
        logic [5:0] ooo_id;
        logic [4:0] pkt_id;
        logic [2:0] pkt_type;
        logic no_tlast;
        logic chain;
        logic [3:0] next;
        logic signed [6:0] rel_val;
        logic [3:0] rel_id;
        logic acq;
        logic signed [6:0] acq_val;
        logic [3:0] acq_id;
    } dma_bd_t;

    typedef struct packed {
        logic valid;
        logic [11:0] row;
        logic [1:0] lane;
        logic [2:0] len;
        logic [1:0] rec;
        logic first;
        logic last;
    } dma_seg_t;

    typedef struct packed {
        logic [1:0] status;
        logic lk_acq;
        logic lk_rel;
        logic tok;
        logic bd_inv;
        logic busy;
        logic [3:0] cur_bd;
    } dma_st_t;

    typedef struct packed {
        logic start_task;
        logic bd_done;
        logic task_done;
        logic lock_stall;
        logic strm_stall;
        logic mem_stall;
        logic error;
        logic tok_stall;
    } dma_evt_t;
endpackage
