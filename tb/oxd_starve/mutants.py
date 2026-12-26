"""Faulty versions of oxd_starve, see scripts/mutate.py for the format and the usage."""

from mutate import main

CLEAR = "if (!wait_i || served_i)"
FORCE = "force_q <= cnt_d == CNT_MAX;"

MUTANTS = {
    "service_ignored_at_limit": ("STARVE_COUNT", [(CLEAR, "if (!wait_i || (served_i && cnt_q != CNT_MAX))")]),
    "service_ignored_at_first_beat": ("STARVE_COUNT", [(CLEAR, "if (!wait_i || (served_i && cnt_q != '0))")]),
    "withdrawal_keeps_count": ("STARVE_COUNT", [
        (CLEAR, "if (!wait_i)\n            cnt_d = cnt_q;\n        else if (served_i)")]),
    "withdrawal_at_15_keeps_count": ("STARVE_COUNT", [
        (CLEAR, "if (!wait_i && cnt_q == CNT_MAX - 1'b1)\n            cnt_d = cnt_q;\n        else " + CLEAR)]),
    "service_restarts_at_one": ("STARVE_COUNT", [
        (CLEAR, "if (wait_i && served_i)\n            cnt_d = CNT_W'(1);\n        else if (!wait_i)")]),
    "count_wraps_at_limit": ("STARVE_COUNT", [("cnt_d = CNT_MAX;", "cnt_d = '0;")]),
    "count_survives_reset": ("STARVE_COUNT", [("cnt_q   <= '0;", "cnt_q   <= cnt_d;")]),
    "force_one_beat_early": ("STARVE_FORCE", [(FORCE, "force_q <= cnt_d >= CNT_MAX - 1'b1;")]),
    "force_one_beat_late": ("STARVE_FORCE", [(FORCE, "force_q <= cnt_q == CNT_MAX && cnt_d == CNT_MAX;")]),
    "force_only_first_beat": ("STARVE_FORCE", [(FORCE, "force_q <= cnt_d == CNT_MAX && cnt_q != CNT_MAX;")]),
    "force_survives_reset": ("STARVE_FORCE", [("force_q <= 1'b0;", "force_q <= force_q;")]),
    "force_drops_with_service": ("STARVE_FORCE", [("force_o = force_q;", "force_o = force_q && !served_i;")]),
    "idle_service_counts": ("STARVE_COUNT", [("cnt_d = '0;", "cnt_d = CNT_W'(served_i && !wait_i);")]),
}

if __name__ == "__main__":
    main(MUTANTS)
