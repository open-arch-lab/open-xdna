// Generated from docs/spec/noc/yaml/types.yaml by scripts/gen_spec.py. Do not edit.
package noc_pkg;
    typedef struct packed {
        logic en;
        logic pkt;
    } noc_scfg_t;

    typedef struct packed {
        logic en;
        logic [4:0] id;
        logic [4:0] mask;
        logic [1:0] msel;
        logic [2:0] arb;
    } noc_slot_t;

    typedef struct packed {
        logic en;
        logic pkt;
        logic drop;
        logic [6:0] sel;
    } noc_mcfg_t;

    typedef struct packed {
        logic mst;
        logic [4:0] idx;
    } noc_esel_t;

    typedef struct packed {
        logic tlast;
        logic stalled;
        logic running;
        logic idle;
    } noc_pevt_t;
endpackage
