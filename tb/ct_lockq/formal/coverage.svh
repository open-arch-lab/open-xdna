// Included in ct_lockq_checks for cover tasks.
    logic [6:0] lock_departures_q;
    logic [2:0] e1_pauses_q, unavailable_pauses_q, stall_cycles_q;
    logic [10:0] advance_cycles_q;
    logic [11:0] bubble_cycles_q;
    logic [7:0] unsent_cycles_q;
    logic [3:0] request_age_q, previous_done_dir_q;
    logic [3:0] stopped_done_dir_q;
    logic [4:0] soft_resets_q;
    logic soft_episode_q = 1'b0;
    logic restarted_q;
    logic unavailable_between_q, once_finished_q;
    logic all_stages, missing_e1, reset_visible, quiesce_rise, same_request;
    logic stopped_advance, held_operand_used;

    assign all_stages = defined && rst_n && (&packet_q);
    assign missing_e1 = e1_q.valid && !directions[enq_dir];
    assign reset_visible = defined && reset_q && req == 0 && stall_o == 0 &&
                           !full_o && !evt_unavail_o && idle_o;
    assign quiesce_rise = defined && quiesce_i && !quiesce_q && rst_n;
    assign same_request = req != 0 && req == req_q;
    assign stopped_advance = defined && rst_n && pipe_i.step && (&e1_pauses_q);
    assign held_operand_used = defined && watch_operand_q && req_q == 0 &&
                               req[order_q[0].dir] && chosen_slot_q == head_slot_q &&
                               requested_operands[chosen_operand_bit_q] == expected_operand_bit_q;

    always @(posedge clk) begin
        soft_resets_q <= {soft_resets_q[3:0], !rst_n && quiesce_i};
        if (!quiesce_i)
            soft_episode_q <= 1'b0;
        else if (quiesce_rise)
            soft_episode_q <= 1'b1;

        if (!rst_n) begin
            lock_departures_q <= '0;
            e1_pauses_q <= '0;
            unavailable_pauses_q <= '0;
            stall_cycles_q <= '0;
            advance_cycles_q <= '0;
            bubble_cycles_q <= '0;
            unsent_cycles_q <= '0;
            request_age_q <= '0;
            previous_done_dir_q <= '0;
            stopped_done_dir_q <= '0;
            restarted_q <= 1'b0;
            unavailable_between_q <= 1'b0;
            once_finished_q <= 1'b0;
        end else begin
            lock_departures_q <= {lock_departures_q[5:0], push};
            e1_pauses_q <= {e1_pauses_q[1:0], packet_q[1] && e1_q.valid && !pipe_i.step};
            unavailable_pauses_q <= {unavailable_pauses_q[1:0],
                                     effective && missing_e1 && !pipe_i.step && !evt_unavail_o};
            stall_cycles_q <= {stall_cycles_q[1:0], stall_o != 0 && !pipe_i.step};
            advance_cycles_q <= {advance_cycles_q[9:0], pipe_i.step};
            bubble_cycles_q <= {bubble_cycles_q[10:0], pipe_i.step && !pipe_i.iss};
            unsent_cycles_q <= {unsent_cycles_q[6:0], ctl_i.valid && !pipe_i.iss &&
                               !pipe_i.step && idle_o && req == 0 && !evt_unavail_o};
            if (!same_request)
                request_age_q <= req == 0 ? 4'd0 : 4'd1;
            else if (request_age_q < 4'd8)
                request_age_q <= request_age_q + 1'b1;

            previous_done_dir_q <= ack ? req : '0;
            if (pipe_i.step)
                stopped_done_dir_q <= '0;
            else if (ack)
                stopped_done_dir_q <= req;

            if (quiesce_q && !quiesce_i && soft_episode_q)
                restarted_q <= 1'b1;
            unavailable_between_q <= ack_q && count_q >= 2 && head_unavailable &&
                                     req == 0 && directions[order_q[1].dir];
            once_finished_q <= ack && count_q == 1 && head_stage == 4'd8 &&
                               !order_q[0].rel && !pipe_i.step;
        end

        if (defined) begin
            LKQ_REQ_VALID_1_south: cover (same_request && req[0]);
            LKQ_REQ_VALID_1_west: cover (same_request && req[1]);
            LKQ_REQ_VALID_1_north: cover (same_request && req[2]);
            LKQ_REQ_VALID_1_local: cover (same_request && req[3]);

            LKQ_ENV_GNT_1_immediate: cover (ack && $past(tag_start_matches));
            LKQ_ENV_GNT_1_delayed: cover (ack && same_request && request_age_q >= 4'd7);
            LKQ_ENV_GNT_1_after_quiesce: cover (quiesce_start_q && req == 0 &&
                                              (req_q & lk_gnt_i) != 0);

            LKQ_ENV_PEND_1_e2: cover (st_pend_i == 10'b0000000001);
            LKQ_ENV_PEND_1_e3: cover (st_pend_i == 10'b0000000010);
            LKQ_ENV_PEND_1_e4: cover (st_pend_i == 10'b0000000100);
            LKQ_ENV_PEND_1_e5: cover (st_pend_i == 10'b0000001000);
            LKQ_ENV_PEND_1_e6: cover (st_pend_i == 10'b0000010000);
            LKQ_ENV_PEND_1_e7: cover (st_pend_i == 10'b0000100000);
            LKQ_ENV_PEND_1_e8: cover (st_pend_i == 10'b0001000000);
            LKQ_ENV_PEND_1_e9: cover (st_pend_i == 10'b0010000000);
            LKQ_ENV_PEND_1_e10: cover (st_pend_i == 10'b0100000000);
            LKQ_ENV_PEND_1_e11: cover (st_pend_i == 10'b1000000000);

            LKQ_ENV_NBR_1_000: cover (nbr_i == 3'b000);
            LKQ_ENV_NBR_1_001: cover (nbr_i == 3'b001);
            LKQ_ENV_NBR_1_010: cover (nbr_i == 3'b010);
            LKQ_ENV_NBR_1_011: cover (nbr_i == 3'b011);
            LKQ_ENV_NBR_1_100: cover (nbr_i == 3'b100);
            LKQ_ENV_NBR_1_101: cover (nbr_i == 3'b101);
            LKQ_ENV_NBR_1_110: cover (nbr_i == 3'b110);
            LKQ_ENV_NBR_1_111: cover (nbr_i == 3'b111);

            LKQ_COND_1_false: cover (skipped_q && !evt_unavail_o);
            LKQ_COND_1_true: cover (push && e1_q.cond && r26_i);
            LKQ_COND_2_acquire: cover (push && !e1_q.rel && !e1_q.cond);
            LKQ_COND_2_release: cover (push && e1_q.rel && !e1_q.cond);
            LKQ_COND_2_cond_acquire: cover (push && !e1_q.rel && e1_q.cond);
            LKQ_COND_2_cond_release: cover (push && e1_q.rel && e1_q.cond);

            LKQ_ENQ_1_seven: cover (&lock_departures_q);
            LKQ_ENQ_2_together: cover (replacement_req_q != 0 && req == replacement_req_q);
            LKQ_ENQ_3_paused: cover (stopped_advance && push);
            LKQ_FULL_1_slot_freed: cover (!full_o && ack_q &&
                                        $past(defined && full_o && ack && !pipe_i.step));
            LKQ_FULL_2_skipped: cover (full_o && e1_q.valid && e1_q.cond && !r26_i &&
                                      count_q == CAPACITY);
            LKQ_UNAVAIL_1_acquire: cover (count_q != 0 && head_unavailable &&
                                         !order_q[0].rel && req == 0);
            LKQ_UNAVAIL_1_release: cover (count_q != 0 && head_unavailable &&
                                         order_q[0].rel && req == 0);
            LKQ_UNAVAIL_2_between: cover (req != 0 && $past(unavailable_between_q));

            LKQ_REQ_2_held: cover (same_request && request_age_q >= 4'd7);
            LKQ_REQ_3_advance: cover (same_request && pipe_i.step);
            LKQ_REQ_3_stop: cover (same_request && !pipe_i.step);
            LKQ_REQ_1_tag_wrap: cover (ack &&
                                      $past(defined && wrapped_request_q && req_q == 0 &&
                                            req[wrapped_dir_q] && lk_req_o[wrapped_dir_q].tag == 0));

            LKQ_DONE_1_south: cover (req == 0 && previous_done_dir_q == 4'b0001);
            LKQ_DONE_1_west: cover (req == 0 && previous_done_dir_q == 4'b0010);
            LKQ_DONE_1_north: cover (req == 0 && previous_done_dir_q == 4'b0100);
            LKQ_DONE_1_local: cover (req == 0 && previous_done_dir_q == 4'b1000);
            LKQ_GAP_1_same: cover (req != 0 && req_q == 0 && req == $past(previous_done_dir_q) &&
                                   $past(defined && ack && (count_q > 1 || push), 2));
            LKQ_GAP_1_different: cover (req != 0 && req_q == 0 &&
                                       $past(previous_done_dir_q) != 0 &&
                                       req != $past(previous_done_dir_q) &&
                                       $past(defined && ack && (count_q > 1 || push), 2));

            LKQ_EVT_1_once: cover (!evt_unavail_o &&
                                 $past(defined && evt_unavail_o && !push &&
                                       $past((&unavailable_pauses_q) && push && missing_e1)));
            LKQ_EVT_2_cond_false: cover (skipped_q && !evt_unavail_o &&
                                       $past(defined && missing_e1 && e1_q.cond && !r26_i));
            LKQ_IDLE_1_drained: cover (grant_drained_q && !idle_q && idle_o);
            LKQ_IDLE_2_soft: cover (soft_episode_q && quiesce_q && idle_o && !idle_q &&
                                   $past(defined && quiesce_q && req_q != 0 && req == 0));

            if (reset_visible && $past(defined && !reset_q)) begin
                LKQ_RST_1_full: cover ($past(full_o));
                LKQ_RST_1_request: cover ($past(req) != 0);
                LKQ_RST_1_e8: cover ($past(stall_o) != 0);
                LKQ_RST_1_late_grant: cover ((lk_gnt_i & req_q) != 0);
                PIPE_RST_1_all_stages: cover ($past(&packet_q));
                PIPE_RST_2_paused: cover ($past((&stall_cycles_q) && !pipe_i.step));
            end

            if (immediate_acq_q[6] && stall_o == 0) begin
                LKQ_NO_STALL_1_south: cover ($past(push && enq_dir == 2'd0, 7));
                LKQ_NO_STALL_1_west: cover ($past(push && enq_dir == 2'd1, 7));
                LKQ_NO_STALL_1_north: cover ($past(push && enq_dir == 2'd2, 7));
                LKQ_NO_STALL_1_local: cover ($past(push && enq_dir == 2'd3, 7));
            end

            PIPE_STEP_1_one: cover (all_stages && pipe_i.step &&
                                    $past(all_stages && !pipe_i.step) &&
                                    $past(defined && rst_n && pipe_i.step, 2));
            PIPE_STEP_1_many: cover (all_stages && pipe_i.step &&
                                     $past(all_stages && !pipe_i.step) &&
                                     $past(all_stages && !pipe_i.step, 2));
            PIPE_STEP_2_continuous: cover ((&advance_cycles_q) && pipe_i.step);
            PIPE_STEP_3_alternating: cover ((&advance_cycles_q) && pipe_i.step &&
                                           (packet_q == 11'b10101010101 ||
                                            packet_q == 11'b01010101010));
            PIPE_ISS_1_bubble: cover (!packet_q[1] &&
                                     $past(defined && rst_n && pipe_i.step && !pipe_i.iss));
            PIPE_ISS_2_held: cover (ctl_i.valid && stall_o != 0 &&
                                   !pipe_i.iss && !pipe_i.step);
            PIPE_CTL_1_held: cover ($past(defined && rst_n && !pipe_i.iss && !pipe_i.step &&
                                         ctl_i.valid && e1_q.valid && ctl_i != e1_q) &&
                                   packet_q[1] && !idle_o);
            PIPE_CTL_1_drain: cover (step_q && !packet_q[1] &&
                                    $past(defined && rst_n && ctl_i.valid &&
                                          !pipe_i.iss && (|packet_q)));
            PIPE_EMPTY_1_twelve: cover ((&bubble_cycles_q) && idle_o &&
                                       req == 0 && stall_o == 0 && !evt_unavail_o);
            PIPE_EMPTY_2_between: cover (push && !e1_q.rel &&
                                        $past(defined && rst_n && pipe_i.step && !packet_q[1]) &&
                                        $past(defined && rst_n && push && !e1_q.rel, 2));

            PIPE_OPND_HOLD_1_id: cover (held_operand_used && chosen_operand_bit_q >= 4'd7 &&
                                      $past(stopped_advance, 2));
            PIPE_OPND_HOLD_1_value: cover (held_operand_used && chosen_operand_bit_q < 4'd7 &&
                                         $past(stopped_advance, 2));
            PIPE_OPND_HOLD_1_condition: cover (stopped_advance && e1_q.cond && push &&
                                             r26_i == r26_q);

            PIPE_ONCE_1_still_held: cover (rst_n && !reset_q &&
                                         $past(defined && rst_n && once_finished_q &&
                                               !pipe_i.step && stall_o == 0 && req == 0) &&
                                         !pipe_i.step && stall_o == 0 && req == 0);
            PIPE_ONCE_2_advance_with_ack: cover (ack && pipe_i.step);
            PIPE_ONCE_3_peer_repeats: cover (!pipe_i.step && ack && req == stopped_done_dir_q &&
                                            stopped_done_dir_q != 0);

            PIPE_NO_SPEC_1_unsent: cover ((&unsent_cycles_q) && ctl_i.valid &&
                                         !pipe_i.iss && idle_o && req == 0 && !evt_unavail_o);
            PIPE_IDLE_1_acquire: cover (grant_drained_q && idle_o &&
                                      $past(defined && ack && !order_q[0].rel, 2));
            PIPE_IDLE_1_release: cover (grant_drained_q && idle_o &&
                                      $past(defined && ack && order_q[0].rel, 2));
            PIPE_IDLE_1_unavailable: cover (idle_o && !idle_q && !quiesce_q &&
                                          $past(defined && pop && head_unavailable && count_q == 1));
            PIPE_IDLE_2_drain: cover (idle_o && packet_q == 0 &&
                                    $past(defined && rst_n && pipe_i.step && !pipe_i.iss &&
                                          packet_q == 11'b10000000000));

            PIPE_ENV_STEP_1_single: cover (pipe_i.step &&
                                          $past(defined && rst_n && !pipe_i.step) &&
                                          $past(defined && rst_n && pipe_i.step, 2));
            PIPE_ENV_STEP_2_stopped: cover ((&stall_cycles_q) && stall_o != 0 && !pipe_i.step);
            PIPE_ENV_OPND_1_one: cover (pipe_i.step && e1_q.valid && e1_q.id_reg &&
                                      e1_pauses_q[0] && !e1_pauses_q[1] &&
                                      a_i == a_q && b_i == b_q && r26_i == r26_q);
            PIPE_ENV_OPND_1_many: cover (stopped_advance && e1_q.id_reg &&
                                       a_i == a_q && b_i == b_q && r26_i == r26_q);
            PIPE_ENV_OPND_1_change: cover (step_q && e1_q.valid && e1_q.id_reg &&
                                         a_i != a_q && b_i != b_q &&
                                         $past(defined && stopped_advance));
            if (quiesce_q && !quiesce_i && soft_episode_q && rst_n) begin
                PIPE_ENV_QUIESCE_1_four: cover (soft_resets_q == 5'b01111);
                PIPE_ENV_QUIESCE_1_more: cover (&soft_resets_q);
            end
        end

        if (defined && quiesce_start_q && req == 0 && $past(quiesce_rise)) begin
            LKQ_QUIESCE_1_no_request: cover ($past(req == 0));
            LKQ_QUIESCE_1_first: cover ($past(req != 0 && req_q == 0 && !ack));
            LKQ_QUIESCE_1_held: cover ($past(same_request && !ack));
            LKQ_QUIESCE_1_grant: cover ($past(ack));
        end

        if (quiesce_rise) begin
            PIPE_QUIESCE_1_e1_acquire: cover (effective && !e1_q.rel && req == 0);
            PIPE_QUIESCE_1_e1_release: cover (effective && e1_q.rel && req == 0);
            PIPE_QUIESCE_1_queued_acquire: cover (count_q >= 2 && !order_q[1].rel &&
                                               directions[order_q[1].dir]);
            PIPE_QUIESCE_1_queued_release: cover (count_q >= 2 && order_q[1].rel &&
                                               directions[order_q[1].dir]);
            PIPE_QUIESCE_1_ready_acquire: cover (count_q != 0 && !head_unavailable &&
                                              !order_q[0].rel && req == 0 && head_ready);
            PIPE_QUIESCE_1_ready_release: cover (release_head && req == 0 && head_ready);
            PIPE_QUIESCE_1_release_store: cover (release_head && req == 0 && !head_ready);
            PIPE_QUIESCE_1_sent_acquire: cover (req != 0 && !order_q[0].rel);
            PIPE_QUIESCE_1_sent_release: cover (req != 0 && order_q[0].rel);
            PIPE_QUIESCE_1_e8: cover (pending_acquire);
        end
        LKQ_QUIESCE_2_late_e8: cover (defined && late_stall_q != 0 &&
                                    (stall_o & late_stall_q) == late_stall_q && req == 0);
        PIPE_QUIESCE_2_delayed: cover (defined && quiesce_start_q && request_age_q == 4'd8 &&
                                     req == 0 && (req_q & lk_gnt_i) != 0);
        PIPE_QUIESCE_3_restart: cover (defined && restarted_q && !quiesce_i && req != 0);
    end

`ifdef COVER_CTL_GROUP
    // One group fixes the two high bits. The two covers in each instance
    // exhaust the low byte, including fields that are ignored by the DUT.
    for (genvar word = 0; word < 128; word++) begin : gen_control_word
        always @(posedge clk) begin
            PIPE_ENV_CTL_1_even: cover (defined && rst_n && pipe_i.iss &&
                                       ctl_i == {2'(`COVER_CTL_GROUP), 8'(2*word)});
            PIPE_ENV_CTL_1_odd: cover (defined && rst_n && pipe_i.iss &&
                                      ctl_i == {2'(`COVER_CTL_GROUP), 8'(2*word+1)});
        end
    end
`endif
