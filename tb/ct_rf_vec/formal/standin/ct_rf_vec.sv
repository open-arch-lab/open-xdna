/* verilator lint_off DECLFILENAME */
/* verilator lint_off IMPORTSTAR */
/* verilator lint_off WIDTHEXPAND */
/* verilator lint_off UNUSEDSIGNAL */
`ifdef RFV_NEGATIVE
package ct_pkg;
    typedef enum logic [1:0] {
        CT_VF_X = 2'd0,
        CT_VF_Q = 2'd1,
        CT_VF_CM = 2'd2
    } ct_vf_e;

    typedef struct packed {
        logic step;
        logic iss;
        logic [3:0] seq;
    } ct_pipe_t;

    typedef struct packed {
        ct_vf_e file;
        logic [3:0] idx;
        logic [3:0] mask;
    } ct_vsel_t;

    typedef struct packed {
        logic we;
        logic byp;
        logic [3:0] stg;
        ct_vsel_t sel;
        logic [1023:0] data;
    } ct_vwr_t;

    typedef struct packed {
        logic valid;
        logic byp_src;
        logic byp_dst;
        ct_vsel_t src;
        ct_vsel_t dst;
    } ct_vmov_ctl_t;

    typedef struct packed {
        ct_vsel_t rs;
        logic rs_en;
        ct_vsel_t ru;
        logic ru_en;
        logic [1:0] rq;
        ct_vsel_t mva;
        ct_vsel_t mvb;
        logic mva_byp;
        logic mvb_byp;
        ct_vsel_t vca;
        ct_vsel_t vcb;
        logic [1:0] vcq;
        ct_vsel_t ac1;
        ct_vsel_t ac2;
    } ct_vrd_t;

    typedef struct packed {
        logic [1023:0] rs;
        logic [255:0] ru;
        logic [127:0] rq;
        logic [1023:0] mva;
        logic [511:0] mvb;
        logic [1023:0] vca;
        logic [511:0] vcb;
        logic [127:0] vcq;
        logic [1023:0] ac1;
        logic [1023:0] ac2;
    } ct_vop_t;
endpackage
`endif
import ct_pkg::*;
module ct_rf_vec (
    input logic clk,
    input logic rst_n,
    input ct_pipe_t pipe_i,
    input ct_vrd_t rd_i,
    input ct_vmov_ctl_t vmov_i,
    input ct_vwr_t [8:0] wr_i,
    output ct_vop_t op_o,
    output logic wb_conflict_o,
    output logic rd_conflict_o
);
    // Each row holds one even/odd x pair or one cm. q uses a separate bank.
    typedef logic [3:0][255:0] row_t;
    row_t rows [0:14];
    logic [127:0] masks [0:3];
    ct_vrd_t [7:1] reads;
    ct_vmov_ctl_t move_e1;
    ct_vwr_t move_e2;
    ct_vwr_t [9:0] writers;
    assign writers = {move_e2, wr_i};

    function automatic logic [3:0] row_id(input ct_vsel_t s);
        return s.file == CT_VF_X ? {1'b0, s.idx[3:1]} : 4'd6 + s.idx;
    endfunction

    function automatic logic [3:0] lanes(input ct_vsel_t s);
        return s.file == CT_VF_X && s.idx[0] ? s.mask << 2 : s.mask;
    endfunction

    function automatic row_t expand_data(input row_t d, input logic [3:0] mask);
        int pos;
        pos = 0;
        expand_data = '0;
        for (int k = 0; k < 4; k++) begin
            if (mask[k]) begin
                expand_data[k] = d[pos];
                pos++;
            end
        end
    endfunction

    function automatic row_t pack_data(input row_t d, input logic [3:0] mask);
        int pos;
        pos = 0;
        pack_data = '0;
        for (int k = 0; k < 4; k++) begin
            if (mask[k]) begin
                pack_data[pos] = d[k];
                pos++;
            end
        end
    endfunction

    // Build per-group minima, then remove individual lanes shadowed by
    // younger surviving writers. A deterministic priority is used on ties.
    typedef enum logic [2:0] {VA, VB, VM, AM, AV, NO_GROUP} group_t;
    function automatic group_t destination_group(input int p, input ct_vf_e file_id);
        case (file_id)
            CT_VF_X: begin
                case (p)
                    0, 1, 2: return VA;
                    3, 4: return VB;
                    default: return VM;
                endcase
            end
            CT_VF_CM: return p == 6 ? AV : AM;
            default: return NO_GROUP;
        endcase
    endfunction

    logic [9:0][3:0] addr, requested, accepted;
    row_t [9:0] payload;
    always_comb begin
        group_t [9:0] dest;
        logic [5:0][3:0] min_stage;
        logic [9:0][3:0] retained;
        min_stage = '1;
        for (int n = 0; n < 10; n++) begin
            dest[n] = destination_group(n, writers[n].sel.file);
            if (writers[n].we && writers[n].stg < min_stage[dest[n]])
                min_stage[dest[n]] = writers[n].stg;
            addr[n] = row_id(writers[n].sel);
            requested[n] = writers[n].we ? lanes(writers[n].sel) : '0;
            payload[n] = expand_data(writers[n].data, requested[n]);
        end
        for (int n = 0; n < 10; n++) begin
            retained[n] = (dest[n] == NO_GROUP || writers[n].stg == min_stage[dest[n]])
                          ? requested[n] : '0;
        end
        for (int n = 0; n < 10; n++) begin
            accepted[n] = retained[n];
            for (int m = 0; m < 10; m++) begin
                if (writers[n].sel.file == writers[m].sel.file && addr[n] == addr[m] &&
                    (writers[m].stg < writers[n].stg ||
                     (writers[m].stg == writers[n].stg && m < n)))
                    accepted[n] &= ~retained[m];
            end
        end
`ifdef BUG_GROUP
        // The older X writer incorrectly survives at a different address.
        if (dest[0] == VA && writers[2].we && addr[2] != addr[0])
            accepted[0] = requested[0];
`endif
`ifdef BUG_CROSS
        // Incorrectly drop even the disjoint part of an overlapping load.
        if (addr[2] == addr[3] && |(retained[2] & retained[3]) && |(retained[3] & ~retained[2]))
            accepted[3] = '0;
`endif
    end

    function automatic logic [1023:0] read_port(input ct_vsel_t s, input logic forward);
        row_t r;
        r = rows[row_id(s)];
        if (forward && s.file == CT_VF_X) begin
            for (int n = 0; n < 10; n++) begin
                if (writers[n].byp && writers[n].sel.file == CT_VF_X && addr[n] == row_id(s))
                    for (int k = 0; k < 4; k++)
`ifdef BUG_BYP_LOST
                        if (requested[n][k]) r[k] = payload[n][k];
`else
                        if (accepted[n][k]) r[k] = payload[n][k];
`endif
            end
        end
        if (s.file == CT_VF_Q) return {896'b0, masks[s.idx[1:0]]};
        return pack_data(r, lanes(s));
    endfunction

    always_comb begin
        wb_conflict_o = pipe_i.step && (requested != accepted);
        rd_conflict_o = reads[7].ru_en && reads[1].rs_en && reads[1].rs.file == CT_VF_X;
        op_o.rs = read_port(reads[1].rs, 1'b0);
        op_o.ru = rd_conflict_o ? op_o.rs[255:0] : read_port(reads[7].ru, 1'b0)[255:0];
        op_o.rq = masks[reads[2].rq];
        op_o.mva = read_port(reads[1].mva, reads[1].mva_byp);
        op_o.mvb = read_port(reads[1].mvb, reads[1].mvb_byp)[511:0];
        op_o.vca = read_port(reads[1].vca, 1'b0);
        op_o.vcb = read_port(reads[1].vcb, 1'b0)[511:0];
        op_o.vcq = masks[reads[1].vcq];
        op_o.ac1 = read_port(reads[3].ac1, 1'b0);
        op_o.ac2 = read_port(reads[3].ac2, 1'b0);
`ifdef BUG_RBW
        op_o.rs = read_port(reads[1].rs, 1'b1);
`endif
`ifdef BUG_RD_SHARE
        rd_conflict_o = 1'b0;
`endif
`ifdef BUG_WB_CONFLICT
        wb_conflict_o = requested != accepted;
`endif
`ifdef BUG_BYP_STALL
        if (!pipe_i.step) op_o.mva = read_port(reads[1].mva, 1'b0);
`endif
    end

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            reads <= '0;
`ifdef BUG_RST
            reads[1].rs_en <= 1'b1;
            reads[7].ru_en <= 1'b1;
`endif
            move_e1 <= '0;
            move_e2 <= '0;
        end else if (pipe_i.step) begin
            reads <= {reads[6:1], pipe_i.iss ? rd_i : ct_vrd_t'('0)};
            move_e1 <= pipe_i.iss ? vmov_i : ct_vmov_ctl_t'('0);
            move_e2.we <= move_e1.valid;
            move_e2.byp <= move_e1.byp_dst;
            move_e2.stg <= 4'd2;
            move_e2.sel <= move_e1.dst;
`ifdef BUG_VMOV
            move_e2.data <= read_port(move_e1.src, move_e1.byp_src) ^ 1024'd1;
`else
            move_e2.data <= read_port(move_e1.src, move_e1.byp_src);
`endif
            for (int n = 0; n < 10; n++) begin
                if (writers[n].sel.file == CT_VF_Q) begin
                    if (accepted[n][0])
`ifdef BUG_WRITE_Q
                        masks[writers[n].sel.idx[1:0]] <= writers[n].data[127:0] ^ 128'd1;
`else
                        masks[writers[n].sel.idx[1:0]] <= writers[n].data[127:0];
`endif
                end else begin
                    for (int k = 0; k < 4; k++)
`ifdef BUG_WRITE_X
                        if (accepted[n][k] && n != 3) rows[addr[n]][k] <= payload[n][k];
`elsif BUG_WRITE_CM
                        if (accepted[n][k] && !(n == 6 && k == 3)) rows[addr[n]][k] <= payload[n][k];
`else
                        if (accepted[n][k]) rows[addr[n]][k] <= payload[n][k];
`endif
                end
            end
        end
    end
endmodule
/* verilator lint_on UNUSEDSIGNAL */
/* verilator lint_on WIDTHEXPAND */
/* verilator lint_on IMPORTSTAR */
/* verilator lint_on DECLFILENAME */
