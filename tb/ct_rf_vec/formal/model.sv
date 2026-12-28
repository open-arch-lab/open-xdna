package ct_rf_vec_formal_pkg;
    import ct_pkg::*;

    function automatic logic selector_legal(input ct_vsel_t sel);
        case (sel.file)
            CT_VF_X:  return sel.idx < 12 && (sel.mask[3:2] == 0 || !sel.idx[0]);
            CT_VF_Q:  return sel.idx < 4 && sel.mask == 4'b0001;
            CT_VF_CM: return sel.idx < 9;
            default:  return 1'b0;
        endcase
    endfunction

    function automatic logic selector_write_legal(input int port, input ct_vwr_t w);
        if (!w.we) return 1'b1;
        if (!selector_legal(w.sel)) return 1'b0;
        case (port)
            0: return w.stg == 7;
            1: return w.stg == 7 && w.sel.file != CT_VF_Q;
            2, 5: return (w.stg == 2 || w.stg == 4) && w.sel.file == CT_VF_X;
            3, 4: return w.stg == 7 && w.sel.file == CT_VF_X;
            6: return (w.stg == 5 || w.stg == 6) && w.sel.file == CT_VF_CM;
            7: return (w.stg == 2 || w.stg == 3) && w.sel.file == CT_VF_CM;
            8: return (w.stg == 7 || w.stg == 9) && w.sel.file == CT_VF_CM;
            default: return 1'b0;
        endcase
    endfunction

    // RFV_GROUP compares enabled writers, including zero-slice writes.
    function automatic int group_for(input int port, input ct_vf_e file_id);
        case (file_id)
            CT_VF_X: return port <= 2 ? 0 : (port <= 4 ? 1 : 2);
            CT_VF_CM: return port == 6 ? 4 : 3;
            default: return -1;
        endcase
    endfunction

    // The high half of y aliases the low-indexed slices of the next x.
    function automatic logic selector_overlap(input ct_vsel_t a, input ct_vsel_t b);
        if (a.file != b.file) return 1'b0;
        if (a.idx == b.idx) return |(a.mask & b.mask);
        if (a.file != CT_VF_X) return 1'b0;
        return ((a.idx + 1 == b.idx) && |(a.mask[3:2] & b.mask[1:0])) ||
               ((b.idx + 1 == a.idx) && |(b.mask[3:2] & a.mask[1:0]));
    endfunction

    // Rank in the original transfer, before arbitration removes any slices.
    function automatic logic [1:0] rank_before(input logic [3:0] mask,
                                               input logic [1:0] slice);
        return 2'($countones(mask & ((4'b0001 << slice) - 1'b1)));
    endfunction
endpackage
