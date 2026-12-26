"""Faulty versions of oxd_rr_arb, see scripts/mutate.py for the format and the usage."""

from mutate import main

LOW = "low[k]   = ahead[2*k] || (req[2*k] && !ahead[2*k+1]);"
AHEAD = "ahead[LEAVES+i] = req_i[i] && IDX_W'(i) >= ptr_q;"
GRANT = "assign gnt_o = sel[LEAVES+:N] & req_i;"
NEXT = "assign ptr_d = (idx_o == IDX_W'(N - 1)) ? '0 : idx_o + 1'b1;"
UPDATE = "else if (adv_i)"

MUTANTS = {
    "any_ignores_last": ("RR_ANY", [("assign any_o = req[1];", "assign any_o = |req_i[N-2:0];")]),
    "any_needs_reset_high": ("RR_ANY", [("assign any_o = req[1];", "assign any_o = req[1] && rst_n;")], "N=5"),
    "fixed_priority": ("RR_PICK", [(LOW, "low[k]   = req[2*k];")]),
    "search_after_ptr": ("RR_PICK", [(AHEAD, "ahead[LEAVES+i] = req_i[i] && IDX_W'(i) > ptr_q;")]),
    "search_from_zero_is_descending": ("RR_PICK", [(LOW, "low[k]   = ahead[2*k] || (req[2*k] && !req[2*k+1]);")]),
    "one_ptr_value_starts_at_zero": ("RR_PICK", [
        (AHEAD, "ahead[LEAVES+i] = req_i[i] && (IDX_W'(i) >= ptr_q || ptr_q == 5'd17);")], "N=25"),
    "last_leaf_unmasked": ("RR_PICK", [(GRANT, "assign gnt_o = sel[LEAVES+:N];")]),
    "idx_low_bits_only": ("RR_PICK", [("idx_o |= IDX_W'(i);", "idx_o |= IDX_W'(i % 16);")], "N=25"),
    "grant_masked_by_adv": ("RR_PICK", [(GRANT, "assign gnt_o = sel[LEAVES+:N] & req_i & {N{adv_i || !any_o}};")]),
    "grant_masked_in_reset": ("RR_PICK", [(GRANT, "assign gnt_o = sel[LEAVES+:N] & req_i & {N{rst_n}};")]),
    "ptr_stays_at_winner": ("RR_PTR", [(NEXT, "assign ptr_d = idx_o;")]),
    "ptr_wraps_one_early": ("RR_PTR", [(NEXT, "assign ptr_d = (idx_o >= IDX_W'(N - 2)) ? '0 : idx_o + 1'b1;")], "N=5"),
    "ptr_skips_after_wrap": ("RR_PTR", [(NEXT, "assign ptr_d = (idx_o == IDX_W'(N - 1)) ? 5'd1 : idx_o + 1'b1;")], "N=3"),
    "ptr_counts_beats": ("RR_PTR", [(NEXT, "assign ptr_d = (ptr_q == IDX_W'(N - 1)) ? '0 : ptr_q + 1'b1;")]),
    "ptr_moves_without_adv": ("RR_PTR", [(UPDATE, "else if (any_o)")]),
    "ptr_waits_for_all": ("RR_PTR", [(UPDATE, "else if (adv_i && !(&req_i))")], "N=3"),
    "ptr_survives_reset": ("RR_PTR", [("ptr_q <= '0;", "ptr_q <= ptr_q;")]),
    "ptr_updates_in_reset": ("RR_PTR", [("ptr_q <= '0;", "ptr_q <= adv_i ? ptr_d : '0;")]),
}

if __name__ == "__main__":
    main(MUTANTS)
