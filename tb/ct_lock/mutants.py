"""Edit the real RTL so that each version breaks one rule, then run the checks on it.

usage: python -B tb/ct_lock/mutants.py {all,sim,formal} [name ...]

A version counts as detected only if a check reports a behavior that differs from
the spec. Build errors, tool errors and timeouts do not count. With "all" every
version has to be detected by at least one of the two environments, and the ones
that only one of them detects are listed. Every edit has to match the RTL exactly
once, so a change of the RTL shows which entries need work.
"""

import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

RTL = Path("rtl/ct/ct_lock.sv")
CAND = "cand[i] && op[i].id == 4'(n)"
EXEC = "value_wr ? '0 : winner;"
GNT = "gnt_q       <= executed[NUM_PORTS-1:0];"
NEXT = "(i == WIN) ? 4'd0 : 4'(i + 1)"
WINNER = "(upper_cand != '0) ? lowest_set(upper_cand) : lowest_set(lock_cand)"
PORT_VALID = "lk_req_i[i].req && !done_q[i];"

# name: (rule, [(old, new), ...])
MUTANTS = {
    "equal_ignores_msb": ("LOCK_OP_RESULT", [
        ("met = value == op[i].val[5:0];", "met = value[4:0] == op[i].val[4:0];")]),
    "overflow_from_65": ("LOCK_OP_RESULT", [("sum > 63", "sum > 64")]),
    "overflow_one_lock_one_value": ("LOCK_OP_RESULT", [
        ("sum > 63;", "sum > 63 && !(op[i].id == 4'd9 && op[i].val == 7'sd33);")]),
    "first_kept_when_value_same": ("LOCK_UPDATE", [
        (NEXT, "(result[i] == lock_q[n]) ? first_q[n] : " + NEXT)]),
    "window_executes_as_second": ("LOCK_ONE_OP", [
        (EXEC, "value_wr ? '0 : winner | (lock_cand & 9'h100 & {9{first_q[n] == 4'd3}});")]),
    "search_starts_after_first": ("LOCK_RR", [("first_q[n] <= 4'(i);", "first_q[n] + 4'd1 <= 4'(i);")]),
    "port7_resets_rotation": ("LOCK_RR", [(NEXT, "(i >= 7) ? 4'd0 : 4'(i + 1)")]),
    "window_leaves_first_at_1": ("LOCK_RR", [(NEXT, "(i == WIN) ? 4'd1 : 4'(i + 1)")]),
    "direct_write_stalls_all_locks": ("LOCK_PARALLEL", [
        (CAND, CAND + " && !(cfg_wr && sel_value)")]),
    "grant_during_direct_write": ("LOCK_WR_PRIO", [(EXEC, "winner;")]),
    "direct_write_clears_first": ("LOCK_WR_PRIO", [
        ("            if (value_wr) begin\n", "            if (value_wr) begin\n                first_d[n] = '0;\n")]),
    "port7_acquire_no_grant": ("LOCK_GNT", [
        (GNT, "gnt_q       <= executed[NUM_PORTS-1:0] & {!op[7].acq, 7'h7f};")]),
    "executes_again_after_grant": ("LOCK_ONCE", [
        ("(done_q[i] || executed[i])", "((done_q[i] && !gnt_q[i]) || executed[i])")]),
    "withdrawn_request_executes": ("LOCK_CANCEL", [
        (PORT_VALID, "(lk_req_i[i].req || pend_q[i]) && !done_q[i];")]),
    "pend_drops_when_done": ("LOCK_PEND", [
        ("assign pend_d[i] = lk_req_i[i].req;", "assign pend_d[i] = lk_req_i[i].req && !done_q[i];")]),
    "tag_9_ignored": ("LOCK_TAG", [
        (PORT_VALID, "lk_req_i[i].req && !done_q[i] && lk_req_i[i].tag != 4'd9;")]),
    "read_sees_new_value": ("LOCK_REG_RD", [("= lock_q[value_id];", "= lock_d[value_id];")]),
    "read_sees_new_underflow": ("LOCK_REG_RD", [("cfg_rdata_d = unf_q;", "cfg_rdata_d = unf_d;")]),
    "direct_write_clears_overflow": ("LOCK_REG_WR", [
        ("(ovf_q[n] && !ovf_clear[n])", "(ovf_q[n] && !ovf_clear[n] && !value_wr)")]),
    "clear_wins_over_set": ("LOCK_W1C", [
        ("(unf_q[n] && !unf_clear[n]) || (exec[n] & sets_unf) != '0;",
         "(unf_q[n] || (exec[n] & sets_unf) != '0) && !unf_clear[n];")]),
    "clear_reaches_other_register": ("LOCK_W1C", [
        ("{NUM_LOCKS{cfg_wr && sel_unf}}", "{NUM_LOCKS{cfg_wr && (sel_unf || sel_ovf)}}")]),
    "window_never_waits": ("LOCK_WIN_RD", [
        ("cfg_active && !(cand[WIN] && !executed[WIN]);", "cfg_active;")]),
    "window_write_executes": ("LOCK_WIN_WR", [
        ("op[WIN].valid = cfg_rd && sel_window;", "op[WIN].valid = cfg_active && sel_window;")]),
    "value_alias_at_8": ("LOCK_RAZ_WI", [
        ("cfg_addr_i[3:0] == '0;", "cfg_addr_i[2:0] == '0;")]),
    "underflow_alias_at_12c": ("CFG_RAZ_WI", [
        ("cfg_addr_i == 20'(LOCKS_UNDERFLOW_OFFSET);",
         "{cfg_addr_i[19:3], 3'b0} == 20'(LOCKS_UNDERFLOW_OFFSET);")]),
    "error_misses_lock15_underflow": ("LOCK_ERR", [
        ("(ovf_q | unf_q) != '0;", "(ovf_q | (unf_q & 16'h7fff)) != '0;")]),
    "waiting_acquire_blocks": ("LOCK_ACQ_NO_BLOCK", [
        (CAND, "op[i].valid && op[i].id == 4'(n)"), (EXEC, "value_wr ? '0 : winner & cand;")]),
    "neg64_accepted_at_63": ("LOCK_ACQ_NEG64", [
        ("met = sum >= 0;", "met = sum >= 0 || (value == 6'd63 && op[i].val == 7'sh40);")]),
    "two_grants_one_lock": ("LOCK_GNT_EXCL", [
        (GNT, "gnt_q       <= executed[NUM_PORTS-1:0] | "
              "{6'b0, executed[0] && cand[1] && op[0].id == op[1].id, 1'b0};")]),
    "fixed_priority": ("LOCK_REL_BOUND", [(WINNER, "lowest_set(lock_cand)")]),
    "window_yields_to_ports": ("LOCK_WIN_BOUND", [
        (WINNER, "(lock_cand[7:0] == '0) ? lock_cand : (upper_cand[7:0] != '0) ? "
                 "lowest_set({1'b0, upper_cand[7:0]}) : lowest_set({1'b0, lock_cand[7:0]})")]),
    "first_survives_reset": ("LOCK_RST", [("first_q     <= '0;", "first_q     <= first_q;")]),
    "underflow_survives_reset": ("LOCK_RST", [("unf_q       <= '0;", "unf_q       <= unf_d;")]),
    "reset_hides_grant": ("LOCK_RST_MID", [
        ("lk_gnt_o    = gnt_q;", "lk_gnt_o    = gnt_q & {NUM_PORTS{rst_n}};")]),
    "reset_hides_read_data": ("LOCK_RST_MID", [
        ("{16'b0, cfg_rdata_q};", "{16'b0, cfg_rdata_q & {16{rst_n}}};")]),
    "done_survives_reset": ("LOCK_RST_FIRST", [("done_q      <= '0;", "done_q      <= done_d;")]),
    "window_write_no_ack": ("CFG_ACK", [
        ("cfg_active && !(cand[WIN] && !executed[WIN]);",
         "cfg_active && !(cand[WIN] && !executed[WIN]) && !(cfg_we_i && sel_window);")]),
    "access_accepted_during_ack": ("CFG_ONCE", [
        ("cfg_active = cfg_req_i && !cfg_ack_q;", "cfg_active = cfg_req_i;")]),
    "write_returns_data": ("CFG_RDATA", [("        if (cfg_rd) begin", "        if (cfg_active) begin")]),
    "idle_config_port_executes": ("LOCK_WIN_RD", [
        ("op[WIN].valid = cfg_rd && sel_window;",
         "op[WIN].valid = !cfg_ack_q && !cfg_we_i && sel_window;")]),
    "idle_request_port_executes": ("LOCK_CANCEL", [
        (PORT_VALID, "(lk_req_i[i].req || lk_req_i[i].val == 7'sd3) && !done_q[i];")]),
}

DETECTED = {
    "sim": re.compile(r"(?:AssertionError: scoreboard|SVA) ((?:[A-Z]+_[A-Z0-9_]+ ?)+)"),
    # Environment rules are checked on generated inputs and say nothing about the RTL.
    "formal": re.compile(r"Assert failed in [^:]+: (?:\S+\.)?((?!\w+_ENV_)(?:[A-Z]+_[A-Z0-9_]+|expected_ports))\b"),
}

# Proof tasks in the order of their run time. Later groups run only if the
# earlier ones pass, so most versions need the first group only.
STAGES = {
    "sim": [{}],
    "formal": [{"LOCK_TASKS": tasks} for tasks in (
        "local short deep", "stream window", "tags rel0 rel7")],
}


def run(kind, out, name):
    rule, edits = MUTANTS[name]
    text = RTL.read_text()
    for old, new in edits:
        if text.count(old) != 1:
            return name, rule, "STALE", f"edit matches {text.count(old)} times: {old[:60]}"
        text = text.replace(old, new)
    work = out / name
    work.mkdir(parents=True, exist_ok=True)
    source = work / "ct_lock.sv"
    source.write_text(text)
    for stage, extra in enumerate(STAGES[kind]):
        log = work / f"run{stage}.log"
        with log.open("w") as stream:
            code = subprocess.run(
                ["make", kind, "MODULE=ct_lock", f"RTL={source}", f"OUT={work}/out{stage}", "SEEDS=1"],
                env={**os.environ, **extra}, stdout=stream, stderr=subprocess.STDOUT).returncode
        found = [m.strip() for m in DETECTED[kind].findall(log.read_text()) if "ERROR" not in m]
        if code:
            break
    if code and found:
        return name, rule, "detected", " ".join(dict.fromkeys(found))
    return name, rule, "MISSED" if not code else "INVALID", str(log)


def sweep(kind, names, out):
    start = time.monotonic()
    detected = set()
    broken = []
    with ThreadPoolExecutor(int(os.environ.get("JOBS", "3"))) as pool:
        for name, rule, status, detail in pool.map(lambda name: run(kind, out / kind, name), names):
            print(f"{status:9} {rule:18} {name:32} {detail}", flush=True)
            if status == "detected":
                detected.add(name)
            elif status != "MISSED":
                broken.append(name)
    print(f"{kind}: detected {len(detected)}/{len(names)} in {time.monotonic() - start:.0f}s", flush=True)
    return detected, broken


def main():
    kinds = ["sim", "formal"] if sys.argv[1] == "all" else [sys.argv[1]]
    names = sys.argv[2:] or list(MUTANTS)
    if not names:
        sys.exit("No faulty version listed")
    out = Path(os.environ.get("OUT", "build/ct_lock"), "mutants")
    results = {kind: sweep(kind, names, out) for kind in kinds}
    for kind in kinds:
        print(f"Not detected by {kind}: {', '.join(n for n in names if n not in results[kind][0]) or 'none'}")
    broken = sorted({n for _, bad in results.values() for n in bad})
    missed = [n for n in names if not any(n in found for found, _ in results.values())]
    if broken or missed:
        sys.exit(f"Not usable: {', '.join(broken) or 'none'}. Not detected at all: {', '.join(missed) or 'none'}")


if __name__ == "__main__":
    main()
