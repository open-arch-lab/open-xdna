"""Faulty versions of oxd_perf, see scripts/mutate.py for the format and the usage."""

from mutate import main

RUN_CLEAR = "if ((cfg_wr && at_control) || same_evt || evt_stop)"
RUN_KEEP = "run_d = run_q;"
INC = "assign inc     = same_evt ? evt_start : run_q;"
WRITE_CNT = "if (cfg_wr && at_cnt) begin"
CLEAR = "end else if (evt_clr) begin"
MATCH = "match_d[n] = inc && cnt_sum == cmp_q;"
READ = "for (int unsigned n = 0; n < NUM_CNT; n++)\n                cfg_rdata_d |= reg_part[n];"

MUTANTS = {
    "run_survives_select_write": ("PERF_RUN", [(RUN_CLEAR, "if (same_evt || evt_stop)")]),
    "run_cleared_by_any_control_write": ("PERF_RUN", [(RUN_CLEAR, "if ((cfg_wr && (at_control || at_clr)) || same_evt || evt_stop)")]),
    "run_cleared_only_if_selection_changes": ("PERF_RUN", [
        (RUN_CLEAR, "if ((cfg_wr && at_control && cfg_wdata_i[START_LSB[n]+:SEL_W] != start_q) || same_evt || evt_stop)")]),
    "start_beats_stop": ("PERF_RUN", [(RUN_CLEAR, "if ((cfg_wr && at_control) || same_evt || (evt_stop && !evt_start))")]),
    "start_beats_select_write": ("PERF_RUN", [
        (RUN_CLEAR, "if ((cfg_wr && at_control && !evt_start) || same_evt || evt_stop)")]),
    "clear_event_stops": ("PERF_RUN", [(RUN_KEEP, "run_d = run_q && !evt_clr;")]),
    "start_beat_counted": ("PERF_INC", [(INC, "assign inc     = same_evt ? evt_start : (run_q || evt_start);")]),
    "stop_beat_not_counted": ("PERF_INC", [(INC, "assign inc     = same_evt ? evt_start : (run_q && !evt_stop);")]),
    "same_event_counts_edges": ("PERF_INC", [
        (INC, "logic prev_q;\n        always_ff @(posedge clk) prev_q <= evt_start;\n"
              "        assign inc     = same_evt ? (evt_start && !prev_q) : run_q;")]),
    "clear_beats_write": ("PERF_COUNT", [(WRITE_CNT, "if (cfg_wr && at_cnt && !evt_clr) begin")]),
    "increment_beats_clear": ("PERF_COUNT", [(CLEAR, "end else if (evt_clr && !inc) begin")]),
    "saturates": ("PERF_COUNT", [("assign cnt_sum = cnt_q + 32'(inc);", "assign cnt_sum = (&cnt_q) ? cnt_q : cnt_q + 32'(inc);")]),
    "clear_survives_reset_beat": ("PERF_COUNT", [("cnt_q   <= '0;", "cnt_q   <= cnt_d;")]),
    "match_while_waiting": ("PERF_MATCH", [(MATCH, "match_d[n] = cnt_sum == cmp_q;")]),
    "match_before_increment": ("PERF_MATCH", [(MATCH, "match_d[n] = inc && cnt_q == cmp_q;")]),
    "match_ignores_top_bit": ("PERF_MATCH", [(MATCH, "match_d[n] = inc && cnt_sum[30:0] == cmp_q[30:0];")]),
    "match_not_at_zero": ("PERF_MATCH", [(MATCH, "match_d[n] = inc && cnt_sum == cmp_q && cnt_sum != '0;")]),
    "match_after_clear": ("PERF_MATCH", [("cnt_d = '0;", "cnt_d = '0;\n                match_d[n] = cmp_q == '0;")]),
    "match_after_write": ("PERF_MATCH", [("cnt_d = cfg_wdata_i;", "cnt_d = cfg_wdata_i;\n                match_d[n] = cfg_wdata_i == cmp_q;")]),
    "counter3_not_readable": ("PERF_REG", [(READ, READ.replace("n < NUM_CNT", "n < 3"))]),
    "read_returns_next_value": ("PERF_REG", [("reg_part[n] = cnt_q;", "reg_part[n] = cnt_d;")]),
    "address_high_bits_decoded": ("PERF_REG", [("assign cfg_wr     = cfg_active && cfg_we_i;", "assign cfg_wr     = cfg_active && cfg_we_i && !cfg_addr_i[19];")]),
    "undefined_bit_reads_back": ("PERF_REG", [("if (at_cmp)\n                reg_part[n] = cmp_q;", "if (at_cmp)\n                reg_part[n] = cmp_q;\n            if (at_control)\n                reg_part[n][31] = cmp_q[31];")]),
    "second_access_not_accepted": ("CFG_ONCE", [("cfg_ack_q   <= cfg_active;", "cfg_ack_q   <= cfg_req_i;")]),
    "select_bit_lost_with_two": ("PERF_REG", [
        ("stop_q  <= cfg_wdata_i[STOP_LSB[n]+:SEL_W];", "stop_q  <= SEL_W'(cfg_wdata_i[STOP_LSB[n]+:SEL_W-1]);")], "NUM_CNT=2"),
    "event_group_swapped": ("PERF_INC", [("evt = (2**SEL_W)'(evt_i);", "evt = {evt_i[NUM_EVT-1:66], evt_i[64], evt_i[65], evt_i[63:0]};")]),
    "compare_write_used_at_once": ("PERF_MATCH", [(MATCH, "match_d[n] = inc && cnt_sum == ((cfg_wr && at_cmp) ? cfg_wdata_i : cmp_q);")]),
    "match_lost_on_compare_write": ("PERF_MATCH", [(MATCH, "match_d[n] = inc && cnt_sum == cmp_q && !(cfg_wr && at_cmp);")]),
    "clear_ignored_on_control2_write": ("PERF_COUNT", [(CLEAR, "end else if (evt_clr && !(cfg_wr && at_clr)) begin")]),
    "no_increment_on_select_write": ("PERF_INC", [(INC, "assign inc     = same_evt ? evt_start : (run_q && !(cfg_wr && at_control));")]),
    "same_event_not_counted_on_select_write": ("PERF_INC", [(INC, "assign inc     = same_evt ? (evt_start && !(cfg_wr && at_control)) : run_q;")]),
    "compare_not_reset": ("PERF_REG", [("cmp_q   <= '0;", "cmp_q   <= cmp_q;")]),
    "clear_selection_not_reset": ("PERF_REG", [("clr_q   <= '0;", "clr_q   <= clr_q;")]),
    "match_lost_when_start_event_repeats": ("PERF_MATCH", [(MATCH, "match_d[n] = inc && cnt_sum == cmp_q && (same_evt || !evt_start);")]),
    "write_without_request": ("PERF_REG", [("assign cfg_wr     = cfg_active && cfg_we_i;", "assign cfg_wr     = !cfg_ack_q && cfg_we_i;")]),
    "read_data_without_request": ("CFG_RDATA", [("assign cfg_rd     = cfg_active && !cfg_we_i;", "assign cfg_rd     = !cfg_ack_q && !cfg_we_i;")]),
}

if __name__ == "__main__":
    main(MUTANTS)
