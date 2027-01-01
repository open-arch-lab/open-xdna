// Scalar and address registers of the core. The behavior is specified in
// docs/spec/ct/ct_rf_scalar.md and docs/spec/ct/pipeline.md. Rule names from these
// documents mark the code that implements them.
//
// A write passes three steps: the arbitration within its group, the arbitration between
// all writes of one register, and the write enable of that register.
//
// The operands are read one cycle early. When a packet enters E1 (E7 for sb and s7),
// they are selected from the next values of the registers and stored. The registers
// change only in cycles that advance, and then the packet leaves the stage as well, so
// the stored operand equals the register in every cycle of that stage.
//
// The exception is dp as the source of mv or st. Write port 10 computes its data from dp
// in the same cycle, too late for a selection behind the write. So these two operands
// take dp from the register itself, and only the choice is stored.
module ct_rf_scalar import ct_pkg::*; (
    input  logic           clk,
    input  logic           rst_n,
    input  ct_pipe_t       pipe_i,
    input  ct_rd_t         rd_i,
    input  ct_agrd_t [2:0] agrd_i,
    input  ct_swr_t [10:0] wr_i,
    input  ct_agwr_t [2:0] agwr_i,
    output ct_op_t         op_o,
    output ct_agop_t [2:0] agop_o,
    output logic           wb_conflict_o
);
    localparam int unsigned NUM_AGUS    = 3;
    localparam int unsigned NUM_PORTS   = 11;
    // Writers 0 to 10 are the write ports. The AGUs follow.
    localparam int unsigned NUM_WRITERS = NUM_PORTS + NUM_AGUS;

    // ---------------------------------------------------------------------------
    // Register map
    // ---------------------------------------------------------------------------
    // All registers form one list. These are the positions of the first register of
    // each class.
    localparam int unsigned R0       = 0;
    localparam int unsigned P0       = 32;
    localparam int unsigned M0       = 40;
    localparam int unsigned DN0      = 48;
    localparam int unsigned DJ0      = 56;
    localparam int unsigned DC0      = 64;
    localparam int unsigned S0       = 72;
    localparam int unsigned DP       = 76;
    localparam int unsigned LR       = 77;
    localparam int unsigned SP       = 78;
    localparam int unsigned NUM_REGS = 79;

    function automatic ct_sreg_t reg_name(input int unsigned n);
        if (n < P0)  return '{cls: CT_RC_R,  idx: 5'(n - R0)};
        if (n < M0)  return '{cls: CT_RC_P,  idx: 5'(n - P0)};
        if (n < DN0) return '{cls: CT_RC_M,  idx: 5'(n - M0)};
        if (n < DJ0) return '{cls: CT_RC_DN, idx: 5'(n - DN0)};
        if (n < DC0) return '{cls: CT_RC_DJ, idx: 5'(n - DJ0)};
        if (n < S0)  return '{cls: CT_RC_DC, idx: 5'(n - DC0)};
        if (n < DP)  return '{cls: CT_RC_S,  idx: 5'(n - S0)};
        if (n == DP) return '{cls: CT_RC_SPC, idx: 5'd2};
        if (n == LR) return '{cls: CT_RC_SPC, idx: 5'd4};
        return '{cls: CT_RC_SPC, idx: 5'd12};
    endfunction

    function automatic int unsigned reg_width(input ct_rc_e cls);
        case (cls)
            CT_RC_R: return 32;
            CT_RC_S: return 6;
            default: return 20;
        endcase
    endfunction

    // ---------------------------------------------------------------------------
    // Stage of each writer
    // ---------------------------------------------------------------------------
    // Only ports 7 and 8 write from more than one stage (RFS_ENV_WR and the table of the
    // write ports), so the stages of the others are constants.
    logic [NUM_WRITERS-1:0][2:0] stage;

    // younger[j][k]: the packet of writer k is younger than the packet of writer j.
    logic [NUM_WRITERS-1:0][NUM_WRITERS-1:0] younger;

    always_comb begin
        stage[0] = 3'd1;                       // ct_alu
        stage[1] = 3'd1;                       // divs, r31
        stage[2] = 3'd2;                       // mul
        stage[3] = 3'd1;                       // mova
        stage[4] = 3'd7;                       // scalar load
        stage[5] = 3'd7;                       // stream read
        stage[6] = 3'd7;                       // lda.tm
        stage[7] = wr_i[7].stg[2:0];           // mv and lng slots, 1 to 7
        stage[8] = {1'b0, wr_i[8].stg[1:0]};   // upper half of a pair, 1 or 2
        stage[9] = 3'd4;                       // jl
        stage[10] = 3'd6;                      // dp from ct_dcmp
        for (int unsigned i = 0; i < NUM_AGUS; i++)
            stage[NUM_PORTS + i] = 3'd1;       // RFS_CROSS
    end

    for (genvar j = 0; j < NUM_WRITERS; j++) begin : gen_younger
        for (genvar k = 0; k < NUM_WRITERS; k++) begin : gen_other
            assign younger[j][k] = stage[k] < stage[j];
        end
    end

    // ---------------------------------------------------------------------------
    // Step 1: arbitration within a group (RFS_GROUP)
    // ---------------------------------------------------------------------------
    localparam logic [NUM_PORTS-1:0] GROUP_X = 11'b000_0000_0111;
    localparam logic [NUM_PORTS-1:0] GROUP_A = 11'b000_0111_1000;
    localparam logic [NUM_PORTS-1:0] GROUP_M = 11'b001_1000_0000;

    logic [NUM_PORTS-1:0] contends, lost, live;

    for (genvar j = 0; j < NUM_PORTS; j++) begin : gen_group
        localparam logic [NUM_PORTS-1:0] GROUP = GROUP_X[j] ? GROUP_X :
                                                 GROUP_A[j] ? GROUP_A :
                                                 GROUP_M[j] ? GROUP_M : '0;

        // Groups X and A only count writes to r. Group M counts every write, also one
        // to a register of another module.
        assign contends[j] = wr_i[j].we && (GROUP_M[j] || wr_i[j].dst.cls == CT_RC_R);

        // The destination does not matter. Writes of the same packet stay together.
        assign lost[j] = contends[j] && (contends & GROUP & younger[j][NUM_PORTS-1:0]) != '0;
        assign live[j] = wr_i[j].we && !lost[j];
    end

    // ---------------------------------------------------------------------------
    // Steps 2 and 3: arbitration and write enable of each register
    // ---------------------------------------------------------------------------
    logic [NUM_REGS-1:0][31:0] regs_q, regs_d; // zero above the width of the register
    logic [NUM_REGS-1:0]       dropped;

    for (genvar n = 0; n < NUM_REGS; n++) begin : gen_reg
        localparam ct_sreg_t    NAME  = reg_name(n);
        localparam int unsigned WIDTH = reg_width(NAME.cls);

        logic [NUM_WRITERS-1:0]            request, beaten;
        logic [NUM_WRITERS-1:0][WIDTH-1:0] data;
        logic [WIDTH-1:0]                  value_q, value_d, wdata;

        // RFS_WR: a narrow register takes the low bits. A destination that is not in
        // this module matches no name.
        for (genvar j = 0; j < NUM_PORTS; j++) begin : gen_port
            // RFS_ENV_WR: port 9 writes only lr and port 10 only dp.
            if ((j == 9 && n != LR) || (j == 10 && n != DP)) begin : gen_never
                assign request[j] = 1'b0;
                assign data[j]    = '0;
            end else begin : gen_match
                assign request[j] = live[j] && wr_i[j].dst == NAME;
                assign data[j]    = wr_i[j].data[WIDTH-1:0];
            end
        end

        // RFS_AGU_WR
        for (genvar i = 0; i < NUM_AGUS; i++) begin : gen_agu
            localparam int unsigned J = NUM_PORTS + i;
            if (NAME.cls == CT_RC_P) begin : gen_p
                assign request[J] = agwr_i[i].p_we && agwr_i[i].p_idx == NAME.idx[2:0];
                assign data[J]    = agwr_i[i].ptr;
            end else if (n == SP) begin : gen_sp
                assign request[J] = agwr_i[i].sp_we;
                assign data[J]    = agwr_i[i].ptr;
            end else if (NAME.cls == CT_RC_DC) begin : gen_dc
                // dc and dch never name the same register: k and k + 4 modulo 8.
                logic dc_hit, dch_hit;
                assign dc_hit     = agwr_i[i].dc_we && agwr_i[i].m_idx == NAME.idx[2:0];
                assign dch_hit    = agwr_i[i].dch_we && agwr_i[i].m_idx + 3'd4 == NAME.idx[2:0];
                assign request[J] = dc_hit || dch_hit;
                assign data[J]    = dc_hit ? agwr_i[i].dc : agwr_i[i].dch;
            end else begin : gen_none
                assign request[J] = 1'b0;
                assign data[J]    = '0;
            end
        end

        // Step 2. RFS_CROSS, PIPE_YOUNGEST: only writes that are still live compete here,
        // whether or not they belong to the same group.
        for (genvar j = 0; j < NUM_WRITERS; j++) begin : gen_beaten
            assign beaten[j] = request[j] && (request & younger[j]) != '0;
        end
        assign dropped[n] = beaten != '0;

        // One-hot selection as AND-OR. Two winners would come from the same packet, and
        // then the new value is undefined.
        always_comb begin
            wdata = '0;
            for (int unsigned j = 0; j < NUM_WRITERS; j++) begin
                wdata |= data[j] & {WIDTH{request[j] && !beaten[j]}};
            end
        end

        // Step 3. PIPE_WB
        assign value_d = (pipe_i.step && request != '0) ? wdata : value_q;

        // RFS_RST
        always_ff @(posedge clk) begin
            if (!rst_n)
                value_q <= '0;
            else
                value_q <= value_d;
        end

        assign regs_q[n] = 32'(value_q);
        assign regs_d[n] = 32'(value_d);
    end

    // RFS_CONFLICT
    assign wb_conflict_o = pipe_i.step && (lost != '0 || dropped != '0);

    // ---------------------------------------------------------------------------
    // Next values by class
    // ---------------------------------------------------------------------------
    logic [31:0][31:0] r_d;
    logic [7:0][19:0]  p_d, m_d, dn_d, dj_d, dc_d;
    logic [3:0][5:0]   s_d;

    for (genvar i = 0; i < 32; i++) begin : gen_r
        assign r_d[i] = regs_d[R0 + i];
    end
    for (genvar i = 0; i < 8; i++) begin : gen_narrow
        assign p_d[i]  = regs_d[P0 + i][19:0];
        assign m_d[i]  = regs_d[M0 + i][19:0];
        assign dn_d[i] = regs_d[DN0 + i][19:0];
        assign dj_d[i] = regs_d[DJ0 + i][19:0];
        assign dc_d[i] = regs_d[DC0 + i][19:0];
    end
    for (genvar i = 0; i < 4; i++) begin : gen_s
        assign s_d[i] = regs_d[S0 + i][5:0];
    end

    // The selections that lie behind the write data are written as AND-OR, because
    // synthesis balances this form into a tree.
    function automatic logic [31:0] read_r(input logic [31:0][31:0] regs, input logic [4:0] idx);
        logic [31:0] value;
        value = '0;
        for (int unsigned i = 0; i < 32; i++)
            value |= regs[i] & {32{idx == 5'(i)}};
        return value;
    endfunction

    // ---------------------------------------------------------------------------
    // Sources of any class: mv and st
    // ---------------------------------------------------------------------------
    // RFS_RD_OTHER: a name that no register has selects nothing and reads 0.
    logic [NUM_REGS-1:0]       mv_sel, st_sel;
    logic [NUM_REGS-1:0][31:0] ext_d;
    logic [31:0]               mv_d, st_d;

    for (genvar n = 0; n < NUM_REGS; n++) begin : gen_any
        localparam ct_sreg_t NAME = reg_name(n);
        assign mv_sel[n] = rd_i.mv == NAME;
        assign st_sel[n] = rd_i.st == NAME;

        // RFS_EXT
        if (n == DP) begin : gen_behind
            assign ext_d[n] = '0; // dp joins at the outputs
        end else if (NAME.cls == CT_RC_M || NAME.cls == CT_RC_DJ) begin : gen_signed
            assign ext_d[n] = 32'(signed'(regs_d[n][19:0]));
        end else begin : gen_unsigned
            assign ext_d[n] = regs_d[n];
        end
    end

    always_comb begin
        mv_d = '0;
        st_d = '0;
        for (int unsigned n = 0; n < NUM_REGS; n++) begin
            mv_d |= ext_d[n] & {32{mv_sel[n]}};
            st_d |= ext_d[n] & {32{st_sel[n]}};
        end
    end

    // ---------------------------------------------------------------------------
    // Operands of E1 (RFS_RD_E1, PIPE_RBW)
    // ---------------------------------------------------------------------------
    typedef struct packed {
        logic [31:0] a;
        logic [31:0] b;
        logic [31:0] mv;
        logic [31:0] st;
        logic [19:0] bp;
        logic [19:0] cm;
        logic [31:0] vc;
        logic [63:0] vp;
        logic [5:0]  s1;
        logic [5:0]  s1s;
        logic        mv_dp; // the source of mv is dp
        logic        st_dp;
    } e1_op_t;

    typedef struct packed {
        logic [19:0] p;
        logic [19:0] m;
        logic [19:0] dj;
        logic [19:0] dn;
        logic [19:0] dc;
        logic [19:0] djh;
        logic [19:0] dnh;
        logic [19:0] dch;
    } e1_agop_t;

    e1_op_t                  e1_d, e1_q;
    e1_agop_t [NUM_AGUS-1:0] ag_d, ag_q;

    assign e1_d.a  = read_r(r_d, rd_i.a);
    assign e1_d.b  = read_r(r_d, rd_i.b);
    assign e1_d.mv = mv_d;
    assign e1_d.st = st_d;
    assign e1_d.bp = p_d[rd_i.bp];
    assign e1_d.cm = m_d[rd_i.cm];
    assign e1_d.vc = read_r(r_d, rd_i.vc);
    assign e1_d.vp = {read_r(r_d, {rd_i.vp[4:1], 1'b1}), read_r(r_d, rd_i.vp)}; // RFS_RD_PAIR
    assign e1_d.s1 = s_d[rd_i.s1];
    assign e1_d.s1s = s_d[rd_i.s1s];
    assign e1_d.mv_dp = mv_sel[DP];
    assign e1_d.st_dp = st_sel[DP];

    // RFS_RD_AGU
    for (genvar i = 0; i < NUM_AGUS; i++) begin : gen_agu_read
        logic [2:0] k, k_high;
        assign k      = agrd_i[i].m;
        assign k_high = k + 3'd4;

        assign ag_d[i].p   = p_d[agrd_i[i].p];
        assign ag_d[i].m   = m_d[k];
        assign ag_d[i].dj  = dj_d[k];
        assign ag_d[i].dn  = dn_d[k];
        assign ag_d[i].dc  = dc_d[k];
        assign ag_d[i].djh = dj_d[k_high];
        assign ag_d[i].dnh = dn_d[k_high];
        assign ag_d[i].dch = dc_d[k_high];
    end

    // PIPE_CTL: without iss, the read addresses may have any value. The operands of an
    // empty packet are undefined, so they keep the previous values.
    always_ff @(posedge clk) begin
        if (!rst_n) begin
            e1_q <= '0;
            ag_q <= '0;
        end else if (pipe_i.iss) begin
            e1_q <= e1_d;
            ag_q <= ag_d;
        end
    end

    // ---------------------------------------------------------------------------
    // Operands of E7 (RFS_RD_E7)
    // ---------------------------------------------------------------------------
    // Read addresses of the packets in E1 to E6
    logic [6:1][4:0] sb_idx_q;
    logic [6:1][1:0] s7_idx_q;
    logic [31:0]     sb_q;
    logic [5:0]      s7_q;

    always_ff @(posedge clk) begin
        if (pipe_i.iss) begin
            sb_idx_q[1] <= rd_i.sb;
            s7_idx_q[1] <= rd_i.s7;
        end
        if (pipe_i.step) begin
            sb_idx_q[6:2] <= sb_idx_q[5:1];
            s7_idx_q[6:2] <= s7_idx_q[5:1];
        end
    end

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            sb_q <= '0;
            s7_q <= '0;
        end else if (pipe_i.step) begin
            sb_q <= read_r(r_d, sb_idx_q[6]);
            s7_q <= s_d[s7_idx_q[6]];
        end
    end

    // ---------------------------------------------------------------------------
    // Outputs (RFS_COMB)
    // ---------------------------------------------------------------------------
    // RFS_RD_E1, RFS_EXT: mv and st take dp from the register, zero-extended. It only changes
    // when the packet leaves E1.
    logic [19:0] dp;
    assign dp = regs_q[DP][19:0];

    assign op_o.a  = e1_q.a;
    assign op_o.b  = e1_q.b;
    assign op_o.mv = e1_q.mv | {12'd0, dp & {20{e1_q.mv_dp}}};
    assign op_o.st = e1_q.st | {12'd0, dp & {20{e1_q.st_dp}}};
    assign op_o.bp = e1_q.bp;
    assign op_o.cm = e1_q.cm;
    assign op_o.sb = sb_q;
    assign op_o.vc = e1_q.vc;
    assign op_o.vp = e1_q.vp;
    assign op_o.s1 = e1_q.s1;
    assign op_o.s1s = e1_q.s1s;
    assign op_o.s7 = s7_q;

    // RFS_FIXED: these follow the register itself.
    assign op_o.r26 = regs_q[R0 + 26];
    assign op_o.r27 = regs_q[R0 + 27];
    assign op_o.r28 = regs_q[R0 + 28];
    assign op_o.r29 = regs_q[R0 + 29];
    assign op_o.r31 = regs_q[R0 + 31];
    assign op_o.lr  = regs_q[LR][19:0];
    assign op_o.dp  = dp;

    for (genvar i = 0; i < NUM_AGUS; i++) begin : gen_agop
        assign agop_o[i].p   = ag_q[i].p;
        assign agop_o[i].sp  = regs_q[SP][19:0];
        assign agop_o[i].m   = ag_q[i].m;
        assign agop_o[i].dj  = ag_q[i].dj;
        assign agop_o[i].dn  = ag_q[i].dn;
        assign agop_o[i].dc  = ag_q[i].dc;
        assign agop_o[i].djh = ag_q[i].djh;
        assign agop_o[i].dnh = ag_q[i].dnh;
        assign agop_o[i].dch = ag_q[i].dch;
    end

    // Inputs that have no use here: the sequence number, and the stages that the table of
    // the write ports fixes.
    logic [NUM_PORTS:0] unused_inputs;
    for (genvar j = 0; j < NUM_PORTS; j++) begin : gen_unused_stage
        assign unused_inputs[j] = ^wr_i[j].stg;
    end
    assign unused_inputs[NUM_PORTS] = ^pipe_i.seq;
endmodule
