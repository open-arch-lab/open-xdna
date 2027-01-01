// Vector register files x, q and cm with their write-back arbitration, and vmov. The
// behavior is specified in docs/spec/ct/ct_rf_vec.md and docs/spec/ct/pipeline.md. Rule
// names from these documents mark the code that implements them.
//
// x is stored as six rows of two registers and cm as nine rows of one, so a row of either
// has four lanes of 256 bits. Every access names one row and some of its lanes. Reads
// select a row first and pack its selected lanes afterwards. Writes are unpacked into
// lanes first, and the arbitration then works on rows and lanes alone.
module ct_rf_vec import ct_pkg::*; (
    input logic clk,
    input logic rst_n,
    input ct_pipe_t pipe_i,
    input ct_vrd_t rd_i,
    input ct_vmov_ctl_t vmov_i,
    input ct_vwr_t [8:0] wr_i,
    input ct_qhwr_t qwr_i,
    output ct_vop_t op_o,
    output logic [255:0] r4_o,
    output logic wb_conflict_o,
    output logic rd_conflict_o
);
    localparam int unsigned X_ROWS  = 6;
    localparam int unsigned CM_ROWS = 9;
    localparam int unsigned Q_REGS  = 4;

    // Writers 0 to 8 are the write ports. vmov is the last.
    localparam int unsigned NUM_WR  = 10;
    localparam int unsigned VMOV_WR = NUM_WR - 1;

    // Write-back groups for each destination file, one bit per writer
    localparam logic [2:0][NUM_WR-1:0] X_GROUPS = {
        10'b10_0010_0000, // Vector M: 5, vmov
        10'b00_0001_1000, // Vector B: 3, 4
        10'b00_0000_0111  // Vector A: 0, 1, 2
    };
    localparam logic [1:0][NUM_WR-1:0] CM_GROUPS = {
        10'b00_0100_0000, // Accumulator V: 6
        10'b11_1000_0011  // Accumulator M: 0, 1, 7, 8, vmov
    };
    localparam logic [NUM_WR-1:0] X_WRITERS  = X_GROUPS[0] | X_GROUPS[1] | X_GROUPS[2];
    localparam logic [NUM_WR-1:0] CM_WRITERS = CM_GROUPS[0] | CM_GROUPS[1];
    localparam logic [NUM_WR-1:0] Q_WRITERS  = 10'b10_0000_0001;

    // The write port that can carry the bypass flag
    localparam int unsigned BYP_WR = 5;

    typedef logic [3:0][255:0] lanes_t;

    // A register segment as a row of its file and the selected lanes of this row
    typedef struct packed {
        logic       x;
        logic       q;
        logic       cm;
        logic [3:0] row;
        logic [3:0] lanes;
    } place_t;

    // ---------------------------------------------------------------------------
    // Segments and lanes
    // ---------------------------------------------------------------------------
    // The odd x registers are the upper lanes of a row. Bits 2 and 3 of the mask select
    // the next x, and the register number is even then (RFV_ENV_WR).
    function automatic place_t locate(input ct_vsel_t sel);
        locate.x  = sel.file == CT_VF_X;
        locate.q  = sel.file == CT_VF_Q;
        locate.cm = sel.file == CT_VF_CM;
        if (locate.x) begin
            locate.row   = 4'(sel.idx[3:1]);
            locate.lanes = sel.idx[0] ? {sel.mask[1:0], 2'b00} : sel.mask;
        end else begin
            locate.row   = sel.idx;
            locate.lanes = sel.mask;
        end
    endfunction

    // RFV_RD_PACK: bit [l][p] is 1 if lane l is selected and p selected lanes are below
    // it, so that it is segment p of the packed data.
    function automatic logic [3:0][3:0] segment_of(input logic [3:0] lanes);
        logic [2:0] below;
        below = '0;
        for (int unsigned l = 0; l < 4; l++) begin
            for (int unsigned p = 0; p < 4; p++)
                segment_of[l][p] = lanes[l] && below == 3'(p);
            below += 3'(lanes[l]);
        end
    endfunction

    function automatic lanes_t pack(input logic [3:0] lanes, input lanes_t data);
        logic [3:0][3:0] segment;
        segment = segment_of(lanes);
        pack    = '0;
        for (int unsigned p = 0; p < 4; p++)
            for (int unsigned l = p; l < 4; l++)
                pack[p] |= {256{segment[l][p]}} & data[l];
    endfunction

    function automatic lanes_t unpack(input logic [3:0] lanes, input lanes_t data);
        logic [3:0][3:0] segment;
        segment = segment_of(lanes);
        unpack  = '0;
        for (int unsigned l = 0; l < 4; l++)
            for (int unsigned p = 0; p <= l; p++)
                unpack[l] |= {256{segment[l][p]}} & data[p];
    endfunction

    // ---------------------------------------------------------------------------
    // State
    // ---------------------------------------------------------------------------
    lanes_t [X_ROWS-1:0]        x_q; // Row r holds x(2r) in its lower and x(2r+1) in its upper half
    lanes_t [CM_ROWS-1:0]       cm_q;
    logic   [Q_REGS-1:0][127:0] q_q;

    // Read addresses, indexed by the stage, up to the stage that reads
    logic                rs_en_q, r4_en_q;
    ct_vsel_t            rs_q, r4_q, mva_q, mvb_q, vca_q, vcb_q;
    logic                mva_byp_q, mvb_byp_q;
    logic          [1:0] vcq_q;
    logic     [2:1][1:0] rq_q;
    ct_vsel_t [3:1]      ac1_q, ac2_q;
    logic     [7:1]      ru_en_q;
    ct_vsel_t [7:1]      ru_q;

    // vmov in E1 and in E2
    ct_vmov_ctl_t vmov_q;
    logic         vmov_wr_valid_q, vmov_wr_byp_q;
    ct_vsel_t     vmov_wr_dst_q;
    lanes_t       vmov_wr_data_q;

    // ---------------------------------------------------------------------------
    // Writers
    // ---------------------------------------------------------------------------
    ct_vwr_t [NUM_WR-1:0]      wr;
    place_t  [NUM_WR-1:0]      wr_place;
    lanes_t  [NUM_WR-1:0]      wr_data; // Unpacked
    logic    [NUM_WR-1:0]      to_x, to_q, to_cm;
    logic    [NUM_WR-1:0]      kept;    // Not discarded as a whole by RFV_GROUP
    logic    [NUM_WR-1:0][3:0] win;     // Lanes that are written
    logic    [NUM_WR-1:0]      loses;   // A selected lane is not written

    assign wr[VMOV_WR-1:0] = wr_i;
    assign wr[VMOV_WR]     = '{
        we: vmov_wr_valid_q, byp: vmov_wr_byp_q, stg: 4'd2, sel: vmov_wr_dst_q, data: vmov_wr_data_q
    };

    for (genvar j = 0; j < NUM_WR; j++) begin : gen_writer
        logic [NUM_WR-1:0] younger, group;
        logic [3:0]        lost;
        ct_vsel_t          sel;

        // RFV_ENV_WR: write port 5 writes x only. Its file is not decoded, as the bypass
        // needs its place early.
        always_comb begin
            sel = wr[j].sel;
            if (j == BYP_WR)
                sel.file = CT_VF_X;
        end
        assign wr_place[j] = locate(sel);
        assign wr_data[j]  = unpack(wr_place[j].lanes, wr[j].data);
        assign to_x[j]     = wr[j].we && wr_place[j].x && X_WRITERS[j];
        assign to_q[j]     = wr[j].we && wr_place[j].q && Q_WRITERS[j];
        assign to_cm[j]    = wr[j].we && wr_place[j].cm && CM_WRITERS[j];

        for (genvar i = 0; i < NUM_WR; i++) begin : gen_younger
            assign younger[i] = wr[i].stg < wr[j].stg;
        end

        // RFV_GROUP: a younger packet in the same group discards the whole write, whatever
        // its destination is. A write to q belongs to no group.
        always_comb begin
            group = '0;
            for (int unsigned g = 0; g < 3; g++)
                if (to_x[j] && X_GROUPS[g][j])
                    group |= to_x & X_GROUPS[g];
            for (int unsigned g = 0; g < 2; g++)
                if (to_cm[j] && CM_GROUPS[g][j])
                    group |= to_cm & CM_GROUPS[g];
        end
        assign kept[j] = (to_x[j] || to_q[j] || to_cm[j]) && (group & younger) == '0;

        // RFV_CROSS: a lane goes to the youngest packet that is left.
        always_comb begin
            lost = '0;
            for (int unsigned i = 0; i < NUM_WR; i++)
                if (kept[i] && younger[i] && wr_place[i].row == wr_place[j].row &&
                    ((to_x[i] && to_x[j]) || (to_q[i] && to_q[j]) || (to_cm[i] && to_cm[j])))
                    lost |= wr_place[i].lanes;
        end
        assign win[j]   = kept[j] ? wr_place[j].lanes & ~lost : '0;
        assign loses[j] = wr[j].we && win[j] != wr_place[j].lanes;
    end

    // RFV_QH: a write to half of a q counts as stage 7. vmov is the only younger writer
    // of q. A load is in the same packet, so the result for the same q is undefined.
    logic qh_loses;
    assign qh_loses = qwr_i.we && to_q[VMOV_WR] && wr_place[VMOV_WR].row == 4'(qwr_i.idx);

    // RFV_WB_CONFLICT
    assign wb_conflict_o = pipe_i.step && (loses != '0 || qh_loses);

    // RFV_WR, PIPE_WB. RFV_RST: a reset cycle does not write, and nothing is cleared.
    logic wr_en;
    assign wr_en = rst_n && pipe_i.step;

    for (genvar l = 0; l < 4; l++) begin : gen_lane
        for (genvar r = 0; r < X_ROWS; r++) begin : gen_x
            logic [NUM_WR-1:0] sel;
            logic [255:0]      data;
            always_comb begin
                data = '0;
                for (int unsigned j = 0; j < NUM_WR; j++) begin
                    sel[j] = to_x[j] && win[j][l] && wr_place[j].row == 4'(r);
                    data |= {256{sel[j]}} & wr_data[j][l];
                end
            end
            always_ff @(posedge clk)
                if (wr_en && sel != '0)
                    x_q[r][l] <= data;
        end
        for (genvar r = 0; r < CM_ROWS; r++) begin : gen_cm
            logic [NUM_WR-1:0] sel;
            logic [255:0]      data;
            always_comb begin
                data = '0;
                for (int unsigned j = 0; j < NUM_WR; j++) begin
                    sel[j] = to_cm[j] && win[j][l] && wr_place[j].row == 4'(r);
                    data |= {256{sel[j]}} & wr_data[j][l];
                end
            end
            always_ff @(posedge clk)
                if (wr_en && sel != '0)
                    cm_q[r][l] <= data;
        end
    end

    for (genvar r = 0; r < Q_REGS; r++) begin : gen_q
        logic [NUM_WR-1:0] sel;
        logic [1:0]        half_sel;
        logic [1:0][63:0]  data;
        always_comb begin
            data = '0;
            for (int unsigned j = 0; j < NUM_WR; j++) begin
                sel[j] = to_q[j] && win[j][0] && wr_place[j].row == 4'(r);
                data |= {128{sel[j]}} & wr_data[j][0][127:0];
            end
            for (int unsigned h = 0; h < 2; h++) begin
                half_sel[h] = qwr_i.we && !qh_loses && qwr_i.idx == 2'(r) && qwr_i.hi == 1'(h);
                data[h] |= {64{half_sel[h]}} & qwr_i.data;
            end
        end
        for (genvar h = 0; h < 2; h++) begin : gen_half
            always_ff @(posedge clk)
                if (wr_en && (sel != '0 || half_sel[h]))
                    q_q[r][64*h +: 64] <= data[h];
        end
    end

    // ---------------------------------------------------------------------------
    // Read ports (RFV_RD)
    // ---------------------------------------------------------------------------
    function automatic lanes_t read_x(
        input logic en, input logic [3:0] row, input lanes_t [X_ROWS-1:0] regs
    );
        read_x = '0;
        for (int unsigned r = 0; r < X_ROWS; r++)
            read_x |= {$bits(lanes_t){en && row == 4'(r)}} & regs[r];
    endfunction

    function automatic lanes_t read_cm(
        input logic en, input logic [3:0] row, input lanes_t [CM_ROWS-1:0] regs
    );
        read_cm = '0;
        for (int unsigned r = 0; r < CM_ROWS; r++)
            read_cm |= {$bits(lanes_t){en && row == 4'(r)}} & regs[r];
    endfunction

    // q is the lower half of lane 0.
    function automatic lanes_t read_q(
        input logic en, input logic [3:0] row, input logic [Q_REGS-1:0][127:0] regs
    );
        read_q = '0;
        for (int unsigned r = 0; r < Q_REGS; r++)
            read_q[0][127:0] |= {128{en && row == 4'(r)}} & regs[r];
    endfunction

    // The ports that serve one operand. The first NUM_BYP of them can take the bypass.
    localparam int unsigned NUM_RD  = 7;
    localparam int unsigned NUM_BYP = 3;

    ct_vsel_t [NUM_RD-1:0]  rd_sel;
    lanes_t   [NUM_RD-1:0]  rd_op;
    logic     [NUM_BYP-1:0] byp_en;
    lanes_t                 vmov_src;

    assign rd_sel = {ac2_q[3], ac1_q[3], vcb_q, vca_q, vmov_q.src, mvb_q, mva_q};
    assign byp_en = {vmov_q.byp_src, mvb_byp_q, mva_byp_q};

    // RFV_BYP: the write with the flag comes from vmov or from write port 5, never from both
    // (RFV_ENV_BYP). It is never discarded, so its destination alone decides what is
    // bypassed. The step does not matter here.
    logic       byp_vmov, byp_valid;
    logic [2:0] byp_row; // Only x takes the bypass, and idx[3:1] is its row.
    logic [3:0] byp_lanes;
    lanes_t     byp_data;

    assign byp_vmov  = to_x[VMOV_WR] && wr[VMOV_WR].byp;
    assign byp_valid = byp_vmov || (to_x[BYP_WR] && wr[BYP_WR].byp);
    assign byp_row   = byp_vmov ? wr[VMOV_WR].sel.idx[3:1] : wr[BYP_WR].sel.idx[3:1];
    assign byp_lanes = byp_vmov ? wr_place[VMOV_WR].lanes : wr_place[BYP_WR].lanes;
    assign byp_data  = byp_vmov ? wr_data[VMOV_WR] : wr_data[BYP_WR];

    for (genvar p = 0; p < NUM_RD; p++) begin : gen_rd
        place_t place;
        lanes_t old_data, data;

        assign place    = locate(rd_sel[p]);
        assign old_data = read_x(place.x, place.row, x_q) | read_cm(place.cm, place.row, cm_q) |
                          read_q(place.q, place.row, q_q);

        if (p < NUM_BYP) begin : gen_byp
            logic hit;
            assign hit = byp_en[p] && place.x && byp_valid && byp_row == rd_sel[p].idx[3:1];
            for (genvar l = 0; l < 4; l++) begin : gen_lane
                assign data[l] = hit && byp_lanes[l] ? byp_data[l] : old_data[l];
            end
        end else begin : gen_no_byp
            assign data = old_data;
        end

        assign rd_op[p] = pack(place.lanes, data);
    end

    assign op_o.mva = rd_op[0];
    assign op_o.mvb = 512'(rd_op[1]);
    assign vmov_src = rd_op[2];
    assign op_o.vca = rd_op[3];
    assign op_o.vcb = 512'(rd_op[4]);
    assign op_o.ac1 = rd_op[5];
    assign op_o.ac2 = rd_op[6];
    assign op_o.rq  = q_q[rq_q[2]];
    assign op_o.vcq = q_q[vcq_q];

    // rs, r4 and ru share a port of x. RFV_RD_SHARE: the packet in E1 comes first, and ru
    // then gets the first segment that this packet reads. rs and r4 of the same packet do
    // not both use the port.
    place_t       rs_place, r4_place, ru_place;
    logic         rs_uses_x, e1_uses_x;
    logic [3:0]   share_row, share_lanes;
    lanes_t       share_data, rs_other;
    logic [255:0] ru_other;

    assign rs_place    = locate(rs_q);
    assign r4_place    = locate(r4_q);
    assign ru_place    = locate(ru_q[7]);
    assign rs_uses_x   = rs_en_q && rs_place.x;
    assign e1_uses_x   = rs_uses_x || r4_en_q;
    assign share_row   = r4_en_q ? r4_place.row : rs_uses_x ? rs_place.row : ru_place.row;
    assign share_lanes = r4_en_q ? r4_place.lanes : rs_uses_x ? rs_place.lanes : ru_place.lanes;
    assign share_data  = pack(share_lanes, read_x(1'b1, share_row, x_q));

    assign rs_other = pack(rs_place.lanes, read_cm(rs_place.cm, rs_place.row, cm_q) |
                                           read_q(rs_place.q, rs_place.row, q_q));
    assign ru_other = 256'(pack(ru_place.lanes, read_cm(ru_place.cm, ru_place.row, cm_q) |
                                                read_q(ru_place.q, ru_place.row, q_q)));

    assign op_o.rs = rs_uses_x ? share_data : rs_other;
    assign op_o.ru = (e1_uses_x || ru_place.x) ? share_data[0] : ru_other;
    assign r4_o    = share_data[0];

    assign rd_conflict_o = ru_en_q[7] && e1_uses_x;

    // ---------------------------------------------------------------------------
    // Pipeline registers
    // ---------------------------------------------------------------------------
    // PIPE_CTL, PIPE_STEP, RFV_RST: an empty packet has no vmov and no user of rs, r4
    // and ru. The other operands have no user in it either (RFV_RD_IDLE).
    always_ff @(posedge clk) begin
        if (!rst_n) begin
            rs_en_q         <= 1'b0;
            r4_en_q         <= 1'b0;
            ru_en_q         <= '0;
            vmov_q.valid    <= 1'b0;
            vmov_wr_valid_q <= 1'b0;
        end else if (pipe_i.step) begin
            rs_en_q         <= pipe_i.iss && rd_i.rs_en;
            r4_en_q         <= pipe_i.iss && rd_i.r4_en;
            ru_en_q         <= {ru_en_q[6:1], pipe_i.iss && rd_i.ru_en};
            vmov_q.valid    <= pipe_i.iss && vmov_i.valid;
            vmov_wr_valid_q <= vmov_q.valid;
        end
    end

    // RFV_VMOV: the source is read in the cycle in which vmov leaves E1.
    always_ff @(posedge clk) begin
        if (pipe_i.step) begin
            rs_q           <= rd_i.rs;
            r4_q           <= rd_i.r4;
            mva_q          <= rd_i.mva;
            mvb_q          <= rd_i.mvb;
            mva_byp_q      <= rd_i.mva_byp;
            mvb_byp_q      <= rd_i.mvb_byp;
            vca_q          <= rd_i.vca;
            vcb_q          <= rd_i.vcb;
            vcq_q          <= rd_i.vcq;
            rq_q           <= {rq_q[1], rd_i.rq};
            ac1_q          <= {ac1_q[2:1], rd_i.ac1};
            ac2_q          <= {ac2_q[2:1], rd_i.ac2};
            ru_q           <= {ru_q[6:1], rd_i.ru};
            vmov_q.byp_src <= vmov_i.byp_src;
            vmov_q.byp_dst <= vmov_i.byp_dst;
            vmov_q.src     <= vmov_i.src;
            vmov_q.dst     <= vmov_i.dst;
            vmov_wr_byp_q  <= vmov_q.byp_dst;
            vmov_wr_dst_q  <= vmov_q.dst;
            vmov_wr_data_q <= vmov_src;
        end
    end

    // The unit does not use the sequence number of the packet.
    logic unused_seq;
    assign unused_seq = ^pipe_i.seq;

    // Only write port 5 carries the bypass flag (RFV_ENV_BYP).
    logic [VMOV_WR-1:0] unused_byp;
    for (genvar j = 0; j < VMOV_WR; j++) begin : gen_unused_byp
        assign unused_byp[j] = wr[j].byp;
    end

    // r4 always selects x.
    logic unused_r4_file;
    assign unused_r4_file = ^{r4_place.x, r4_place.q, r4_place.cm};
endmodule
