"""Faulty versions of oxd_fifo, see scripts/mutate.py for the format and the usage."""

from mutate import main

READY = "rdy_q   <= cnt_d < USED_W'(DEPTH); // FIFO_READY"
VALID = "assign valid_d = (LAT == 1) ? cnt_d != '0 : kept != '0;"
KEPT = "assign kept  = clr_i ? '0 : cnt_q - USED_W'(pop);"
COUNT = "assign cnt_d = clr_i ? '0 : kept + USED_W'(push);"
LOAD = "assign load  = push && (pop ? cnt_q <= USED_W'(i + 1) : cnt_q <= USED_W'(i));"
LAST = "assign last_d         = push ? in_data_i : mem_q[DEPTH-1];"
NEXT_TO_LAST = "(cnt_q > USED_W'(DEPTH - 2) && !pop) ? mem_q[DEPTH-2] : last_d;"

MUTANTS = {
    "ready_needs_two_free": ("FIFO_READY", [(READY, "rdy_q   <= cnt_d < USED_W'(DEPTH - 1);")], "DEPTH=4"),
    "ready_ignores_pop_when_full": ("FIFO_READY", [(READY, "rdy_q   <= cnt_d < USED_W'(DEPTH) && cnt_q < USED_W'(DEPTH);")]),
    "ready_in_reset": ("FIFO_READY", [("rdy_q   <= 1'b0;", "rdy_q   <= 1'b1;")]),
    "ready_low_after_clear": ("FIFO_READY", [(READY, "rdy_q   <= cnt_d < USED_W'(DEPTH) && !clr_i;")]),
    "valid_one_beat_late": ("FIFO_VALID", [(VALID, "assign valid_d = kept != '0;")]),
    "lat2_valid_after_one_beat": ("FIFO_VALID", [(VALID, "assign valid_d = cnt_d != '0;")], "DEPTH=3 LAT=2"),
    "lat2_new_head_too_early": ("FIFO_VALID", [
        (VALID, "assign valid_d = pop ? cnt_d != '0 : kept != '0;")], "DEPTH=5 LAT=2"),
    "valid_survives_clear": ("FIFO_HOLD", [
        ("valid_q <= valid_d;", "valid_q <= valid_d || (clr_i && valid_q && !out_ready_i);")]),
    "clear_keeps_new_word": ("FIFO_UPDATE", [(COUNT, "assign cnt_d = kept + USED_W'(push);")]),
    "clear_ignored_when_full": ("FIFO_UPDATE", [
        (KEPT, "assign kept  = (clr_i && cnt_q != USED_W'(DEPTH)) ? '0 : cnt_q - USED_W'(pop);"),
        (COUNT, "assign cnt_d = (clr_i && cnt_q != USED_W'(DEPTH)) ? '0 : kept + USED_W'(push);")]),
    "count_survives_reset": ("FIFO_UPDATE", [("cnt_q   <= '0;", "cnt_q   <= cnt_d;")]),
    "count_ignores_pop_with_push": ("FIFO_COUNT", [
        (COUNT, "assign cnt_d = clr_i ? '0 : (push && pop && cnt_q == USED_W'(DEPTH - 1)) ? cnt_q + 1'b1 : kept + USED_W'(push);")], "DEPTH=3"),
    "head_changes_while_waiting": ("FIFO_DATA", [(NEXT_TO_LAST, "(cnt_q > USED_W'(DEPTH - 2) && !pop && !in_valid_i) ? mem_q[DEPTH-2] : last_d;")]),
    "slot_loaded_one_too_high": ("FIFO_DATA", [
        (LOAD, "assign load  = push && (pop ? cnt_q < USED_W'(i + 1) : cnt_q <= USED_W'(i));")], "DEPTH=5"),
    "deep_slot_not_shifted": ("FIFO_DATA", [
        ("assign shift = pop && !load;", "assign shift = pop && !load && (i != 9);"),
        ("assign hold  = !pop && !load;", "assign hold  = !load && (!pop || i == 9);")], "DEPTH=16"),
    "unwritten_data_enters_last_slot": ("FIFO_DATA", [
        (LAST, "assign last_d         = in_valid_i ? in_data_i : mem_q[DEPTH-1];")]),
    "top_bit_lost": ("FIFO_DATA", [
        ("assign out_data_o  = mem_q[0];", "assign out_data_o  = mem_q[0] & ~(WIDTH'(1) << (WIDTH - 1));")], "WIDTH=512"),
}

if __name__ == "__main__":
    main(MUTANTS)
