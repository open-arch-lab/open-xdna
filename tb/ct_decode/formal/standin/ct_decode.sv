/* verilator lint_off IMPORTSTAR */
import ct_pkg::*;

module ct_decode (
    input logic [127:0] pkt_i,
    output ct_rd_t rd_o,
    output ct_agrd_t [2:0] agrd_o,
    output ct_agu_ctl_t [2:0] agu_o,
    output ct_alu_ctl_t alu_o,
    output ct_mov_ctl_t mov_o,
    output ct_mova_ctl_t mova_o,
    output ct_br_ctl_t br_o,
    output ct_sys_ctl_t sys_o,
    output ct_iev_t iev_o,
    output ct_lk_ctl_t lk_o,
    output ct_ss_ctl_t ss_o,
    output ct_ms_ctl_t ms_o,
    output ct_tm_ctl_t tm_o,
    output ct_ls_ctl_t [2:0] ls_o,
    output ct_scd_ctl_t scd_o,
    output logic mcd_o,
    output ct_vmov_ctl_t vmov_o,
    output ct_vrd_t vrd_o,
    output ct_t2_t t2_o
);
    logic is_nop;
    always_comb begin
        is_nop = (pkt_i == 128'h00000000000000000000000000000001) ||
                 (pkt_i == 128'h00000000000000000000000000000019) ||
                 (pkt_i == 128'h00000000000000000000000038000019) ||
                 (pkt_i == 128'h00000000000000000000000008000019) ||
                 (pkt_i == 128'h00000000000000000000000010000019) ||
                 (pkt_i == 128'h00000000000000000000000018000719) ||
                 (pkt_i == 128'h00000000000000000000000000007809) ||
                 (pkt_i == 128'h00000000000000000000000000000015);
        rd_o = '0;
        agrd_o = '0;
        agu_o = '0;
        alu_o = '0;
        mov_o = '0;
        mova_o = '0;
        br_o = '0;
        sys_o = '0;
        iev_o = '0;
        lk_o = '0;
        ss_o = '0;
        ms_o = '0;
        tm_o = '0;
        ls_o = '0;
        scd_o = '0;
        mcd_o = 1'b0;
        vmov_o = '0;
        vrd_o = '0;
        t2_o = '0;
        sys_o.err = !is_nop;
`ifdef BUG_NO_TEMPLATE
        sys_o.err = 1'b0;
`endif
        /* Independent scalar ALU reference for the standalone I32_ALU form. */
        if (pkt_i[3:0] == 4'b1001 && pkt_i[31:27] == 5'b00010 &&
            pkt_i[24:5] != 20'b0 && pkt_i[0] == 1'b0) begin
            sys_o.err = 1'b0;
            alu_o.op = ct_alu_op_e'({1'b0, pkt_i[9:6]});
            alu_o.dst.cls = CT_RC_R;
            alu_o.dst.idx = pkt_i[19:15];
            alu_o.use_imm = 1'b0;
            alu_o.imm = '0;
            rd_o.a = pkt_i[24:20];
            rd_o.b = pkt_i[14:10];
        end
        if (is_nop) begin
`ifdef BUG_SLOT_PAD
            alu_o = '1;
`elsif BUG_LNG_TEMPLATE
            mov_o = '1;
`elsif BUG_ERR_ALL
            sys_o.err = 1'b1;
`elsif BUG_MV_ZERO_NOP
            mov_o = '1;
`elsif BUG_X12
            rd_o = '1;
`elsif BUG_CORE_DST
            mova_o = '1;
`elsif BUG_LOCK_UNUSED
            lk_o = '1;
`elsif BUG_MOV_D7
            mov_o = '1;
`elsif BUG_SP_SIGN
            agu_o[0] = '1;
`elsif BUG_PADDB_IMM
            alu_o = '1;
`elsif BUG_MOV_DLY
            mov_o = '1;
`elsif BUG_WH_BYP
            vmov_o = '1;
`elsif BUG_VMOV_LO
            scd_o = '1;
`elsif BUG_TLAST_11
            ms_o = '1;
`elsif BUG_ST_S16
            ls_o[0] = '1;
`elsif BUG_LOCK_COND
            lk_o = '1;
`elsif BUG_VST_RS
            vrd_o = '1;
`elsif BUG_LINK
            br_o = '1;
`elsif BUG_IDLE_AGU
            agu_o[0] = '1;
`elsif BUG_IDLE_ALU
            alu_o = '1;
`elsif BUG_IDLE_MOV
            mov_o = '1;
`elsif BUG_IDLE_SYS
            sys_o.done = 1'b1;
`elsif BUG_IDLE_IEV
            iev_o = '1;
`elsif BUG_IDLE_MEM
            ls_o[0] = '1;
`elsif BUG_IDLE_VEC
            vmov_o = '1;
`elsif BUG_IDLE_T2
            t2_o = '1;
`endif
        end
    end
endmodule

/* verilator lint_on IMPORTSTAR */
