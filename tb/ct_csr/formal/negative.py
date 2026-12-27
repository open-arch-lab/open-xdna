"""Fault matrix for the ct_csr formal contract."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from tb.lib.formal.faults import run_faults


MUTANTS = {
    "wr_low4": ("CSR_WR_NONE", "BUG_WR_LOW4"),
    "cr_class0": ("CSR_WR_NONE", "BUG_CR_CLASS0"),
    "cr_p0": ("CSR_WR_CR_P0", "BUG_WR_CR_P0"),
    "cr_p1": ("CSR_WR_CR_P1", "BUG_WR_CR_P1"),
    "cr_rnd3": ("CSR_WR_CR_P1", "BUG_CR_RND3"),
    "cr_sat_bit": ("CSR_WR_CR_P1", "BUG_CR_SAT_BIT"),
    "conflict_stg7": ("CSR_CONFLICT", "BUG_CONFLICT_STG7"),
    "sr_class0": ("CSR_WR_NONE", "BUG_SR_CLASS0"),
    "sr_write": ("CSR_WR_SR", "BUG_WR_SR"),
    "sr_f2f_high": ("CSR_WR_SR", "BUG_SR_F2F_HIGH"),
    "sr_fp_clear_carry": ("CSR_WR_NONE", "BUG_SR_FP_CLEAR_CARRY"),
    "ss0_swap": ("CSR_WR_SR", "BUG_SS0_SWAP"),
    "upd_carry": ("CSR_UPD_CARRY", "BUG_UPD_CARRY_INVERT"),
    "upd_carry_touch_ms0": ("CSR_WR_NONE", "BUG_UPD_CARRY_TOUCH_MS0"),
    "upd_ms0": ("CSR_UPD_MS0", "BUG_UPD_MS0_INVERT"),
    "upd_ss0": ("CSR_UPD_SS0", "BUG_UPD_SS0_ORDER"),
    "upd_conflict_carry": ("CSR_UPD_CONFLICT_CARRY", "BUG_UPD_CONFLICT_CARRY"),
    "upd_conflict_ms0": ("CSR_UPD_CONFLICT_MS0", "BUG_UPD_CONFLICT_MS0"),
    "upd_conflict_ss0": ("CSR_UPD_CONFLICT_SS0", "BUG_UPD_CONFLICT_SS0"),
    "sticky_src3": ("CSR_STICKY_SET", "BUG_STICKY_SRC3"),
    "sticky_src2": ("CSR_STICKY_SET", "BUG_STICKY_SRC2"),
    "sticky_write0": ("CSR_STICKY_WRITE", "BUG_STICKY_WRITE0"),
    "stall_flags": ("CSR_STEP", "BUG_STALL_FLAGS"),
    "reset_scd0": ("CSR_RST", "BUG_RESET_SCD0"),
    "reset_step_only": ("CSR_RST", "BUG_RESET_STEP_ONLY"),
}


if __name__ == "__main__":
    raise SystemExit(not run_faults(
        "ct_csr", MUTANTS, "build/ct_csr_negative", jobs=4,
        public_files=["rtl/common/oxd_pkg.sv", "rtl/ct/ct_pkg.sv"],
    ))
