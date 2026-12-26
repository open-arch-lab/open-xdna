"""Faulty versions of ct_align, see scripts/mutate.py for the format and the usage."""

from mutate import main

LEN1 = "4'b0001:          len_hw = 4'd1;"
LEN3 = "4'b0101, 4'b1101: len_hw = 4'd3;"
LEN5 = "4'b1011:          len_hw = 4'd5;"
LEN6 = "4'b0111:          len_hw = 4'd6;"
DEFAULT = "default:          len_hw = 4'd8;"
SELECT = "shifted[i] |= {16{start[s]}} & win[s+i];"
KEEP = "assign keep[i]         = len_hw > 4'(i);"
PKT = "assign pkt_o[16*i+:16] = shifted[i] & {16{keep[i]}};"
SPANS = "spans |= start[s] && keep[BLOCK_HW-s];"
OK = "assign ok_o = vld_i[0] && (!spans || vld_i[1]);"

MUTANTS = {
    "shortest_packet_is_4_bytes": ("ALIGN_LEN", [(LEN1, LEN1.replace("4'd1", "4'd2"))]),
    "one_prefix_of_6_bytes_is_4": ("ALIGN_LEN", [
        (LEN3, "4'b0101:          len_hw = 4'd3;\n            4'b1101:          len_hw = 4'd2;")]),
    "lengths_10_and_12_swapped": ("ALIGN_LEN", [
        (LEN5, LEN5.replace("4'd5", "4'd6")), (LEN6, LEN6.replace("4'd6", "4'd5"))]),
    "one_even_prefix_is_14_bytes": ("ALIGN_LEN", [
        (DEFAULT, "4'b1110:          len_hw = 4'd7;\n            " + DEFAULT)]),
    "length_16_reported_as_0": ("ALIGN_PKT", [
        ("assign len_o = {len_hw, 1'b0};", "assign len_o = {1'b0, len_hw[2:0], 1'b0};")]),
    "prefix_ignores_top_bit_at_last_start": ("ALIGN_LEN", [
        ("case (shifted[0][3:0])", "case ({shifted[0][3] && !start[7], shifted[0][2:0]})")]),
    "packet_up_to_block_end_waits": ("ALIGN_OK", [(SPANS, SPANS.replace("BLOCK_HW-s]", "BLOCK_HW-1-s]"))]),
    "crossing_missed_at_start_1": ("ALIGN_OK", [("for (int unsigned s = 1;", "for (int unsigned s = 2;")]),
    "crossing_missed_at_start_7": ("ALIGN_OK", [(SPANS, SPANS.replace("start[s] &&", "start[s] && s != 7 &&"))]),
    "second_block_alone_is_enough": ("ALIGN_OK", [(OK, OK.replace("vld_i[0] &&", "(|vld_i) &&"))]),
    "both_blocks_always_needed": ("ALIGN_OK", [(OK, OK.replace("(!spans || vld_i[1])", "vld_i[1]"))]),
    "one_start_waits_for_second_block": ("ALIGN_INVALID", [
        (OK, OK.replace("!spans ||", "(!spans && !start[6]) ||"))]),
    "crossing_packet_never_complete_at_start_4": ("ALIGN_OK", [
        (OK, OK.replace("vld_i[1])", "(vld_i[1] && !(start[4] && len_hw == 4'd8)))"))]),
    "halfword_after_packet_kept": ("ALIGN_PKT", [
        (KEEP, KEEP.replace("4'(i);", "4'(i) || (i == 5 && len_hw == 4'd5);"))]),
    "last_halfword_of_14_bytes_cleared": ("ALIGN_PKT", [
        (PKT, PKT.replace("{16{keep[i]}}", "{16{keep[i] && !(i == 6 && len_hw == 4'd7)}}"))]),
    "one_halfword_from_wrong_place": ("ALIGN_PKT", [
        (SELECT, SELECT.replace("win[s+i]", "win[(s == 5 && i == 4) ? s+i-1 : s+i]"))]),
    "second_block_read_from_first": ("ALIGN_PKT", [
        (SELECT, SELECT.replace("win[s+i]", "win[(s+i == 9) ? 1 : s+i]"))]),
    "one_bit_of_one_halfword_lost": ("ALIGN_PKT", [
        (PKT, PKT.replace("shifted[i]", "(shifted[i] & ~16'(i == 7 && start[3] ? 16'h0100 : 0))"))]),
    "content_of_invalid_second_block_used": ("ALIGN_INVALID", [
        (OK, OK.replace("vld_i[1])", "vld_i[1] || (&win_i[255:128]))"))]),
    "content_of_invalid_first_block_used": ("ALIGN_INVALID", [
        (OK, OK.replace("vld_i[0] &&", "(vld_i[0] || (&win_i[127:0])) &&"))]),
    "second_block_leaks_into_short_packet": ("ALIGN_INVALID", [
        (PKT, PKT.replace("{16{keep[i]}};", "{16{keep[i] || (i == 7 && start[2] && vld_i == 2'b11)}};"))]),
}

if __name__ == "__main__":
    main(MUTANTS)
