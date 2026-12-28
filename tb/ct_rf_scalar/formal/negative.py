import os
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parents[2] / "lib" / "formal"))
from faults import run_faults

MUTANTS = {
    "rd_e1_a": ("RFS_RD_E1_A", "BUG_RD_E1_A"),
    "rd_e1_mv": ("RFS_RD_E1_MV_R", "BUG_RD_E1_MV"),
    "rd_e1_cm": ("RFS_RD_E1_CM", "BUG_WR_LOW"),
    "rd_pair_high": ("RFS_RD_PAIR", "BUG_RD_PAIR_HIGH"),
    "rd_agu_dch": ("RFS_RD_AGU_DCH", "BUG_RD_AGU_DCH"),
    "rd_e7_sb": ("RFS_RD_E7_SB", "BUG_RD_E7_SB"),
    "fixed_lr": ("RFS_FIXED_LR", "BUG_FIXED_LR"),
    "ext_m_sign": ("RFS_EXT", "BUG_EXT_M_SIGN"),
    "ext_dn_zero": ("RFS_EXT_MV_DN", "BUG_EXT_DN_SIGN"),
    "rd_other": ("RFS_RD_OTHER", "BUG_RD_OTHER_ZERO"),
    "wr_low": ("RFS_WR_M", "BUG_WR_LOW"),
    "wr_hold": ("RFS_WR_HOLD", "BUG_WR_HOLD"),
    "group_x_dest": ("RFS_GROUP", "BUG_GROUP_X_DEST"),
    "group_a_dest": ("RFS_GROUP", "BUG_GROUP_A_DEST"),
    "group_m_external": ("RFS_GROUP", "BUG_GROUP_M_EXTERNAL"),
    "group_dropped_cross": ("RFS_CROSS", "BUG_GROUP_DROPPED_CROSS"),
    "cross_agu_stage": ("RFS_CROSS", "BUG_CROSS_AGU_STAGE"),
    "agu_dch_index": ("RFS_RD_AGU_DCH", "BUG_AGU_DCH_INDEX"),
    "agu_dch_nomod": ("RFS_AGU_WR_DCH", "BUG_AGU_DCH_NOMOD"),
    "agu_p_index": ("RFS_AGU_WR", "BUG_AGU_P_INDEX"),
    "agu_sp": ("RFS_AGU_WR_SP", "BUG_AGU_SP"),
    "agu_keep": ("RFS_AGU_WR_DCH", "BUG_AGU_KEEP"),
    "conflict_drop": ("RFS_CONFLICT_DROP", "BUG_CONFLICT_MISS"),
    "conflict_stall": ("RFS_CONFLICT_STALL", "BUG_CONFLICT_STALL"),
    "conflict_miss": ("RFS_CONFLICT_NO_DROP", "BUG_CONFLICT_MISS"),
    "stall_write": ("PIPE_OPND_HOLD_A", "BUG_STALL_WRITE"),
    "reset_late": ("RFS_RST", "BUG_RST_LATE"),
    "vp_high": ("RFS_RD_PAIR", "BUG_VP_HIGH"),
    "we_zero_group": ("RFS_GROUP", "BUG_WR_WE0"),
    "group_same_level_diff_target": ("RFS_CONFLICT_DROP", "BUG_GROUP_SAME_LEVEL_DIFF_TARGET"),
    "ext_narrow_high": ("RFS_EXT", "BUG_EXT_NARROW_HIGH"),
    "fixed_agop_sp_empty": ("RFS_FIXED_AGOP_SP", "BUG_FIXED_AGOP_SP_EMPTY"),
    "wr7_high_stage": ("RFS_CONFLICT_DROP", "BUG_WR7_HIGH_STAGE", "", True),
}

if __name__ == "__main__":
    ok = run_faults(
        "ct_rf_scalar", MUTANTS,
        Path(os.environ.get("OUT", "build/ct_rf_scalar")) / "negative_formal",
        jobs=4, memory_limit_mb=1792,
        public_files=["rtl/common/oxd_pkg.sv", "rtl/ct/ct_pkg.sv"],
        clean_rule="RFS_CONFLICT_STALL",
    )
    raise SystemExit(0 if ok else 1)
