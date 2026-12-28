import os
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parents[2] / "lib" / "formal"))
from faults import run_faults

MUTANTS = {
    "rd_e1_a": ("RFS_RD_E1_ANY_A", "BUG_RD_E1_A"),
    "rd_e1_mv": ("RFS_RD_E1_ANY_MV_R", "BUG_RD_E1_MV"),
    "rd_e1_cm": ("RFS_RD_E1_ANY_CM", "BUG_WR_LOW"),
    "pair_high_half_adds_1": ("RFS_RD_PAIR_ANY_HIGH", "BUG_PAIR_HIGH_HALF_ADDS_1"),
    "rd_e7_sb": ("RFS_RD_E7_ANY_SB", "BUG_RD_E7_SB"),
    "lr_loses_bit_0": ("RFS_FIXED_ANY_LR", "BUG_LR_LOSES_BIT_0"),
    "ext_m_sign": ("RFS_EXT_ANY_MV_SIGN", "BUG_EXT_M_SIGN"),
    "ext_dn_zero": ("RFS_EXT_ANY_MV_DN", "BUG_EXT_DN_SIGN"),
    "rd_other": ("RFS_RD_OTHER", "BUG_RD_OTHER_ZERO"),
    "wr_low": ("RFS_WR_ANY_MV", "BUG_WR_LOW"),
    "hold_even_vp_high": ("PIPE_HOLD_ANY_VP_HIGH", "BUG_HOLD_EVEN_VP_HIGH"),
    "group_x_dest": ("RFS_GROUP", "BUG_GROUP_X_DEST"),
    "group_a_dest": ("RFS_GROUP", "BUG_GROUP_A_DEST"),
    "group_m_external": ("RFS_GROUP", "BUG_GROUP_M_EXTERNAL"),
    "group_dropped_cross": ("RFS_WR_ANY_MV", "BUG_GROUP_DROPPED_CROSS"),
    "cross_agu_stage": ("RFS_CROSS", "BUG_CROSS_AGU_STAGE"),
    "agu_dch_index": ("RFS_RD_AGU_ANY_DCH", "BUG_AGU_DCH_INDEX"),
    "agu_dch_nomod": ("RFS_RD_AGU_ANY_DCH", "BUG_AGU_DCH_NOMOD"),
    "agu_p_index": ("RFS_RD_AGU_ANY_P", "BUG_AGU_P_INDEX"),
    "agu_sp": ("RFS_RD_AGU_ANY_SP", "BUG_AGU_SP"),
    "agu_keep": ("RFS_RD_AGU_ANY_DCH", "BUG_AGU_KEEP"),
    "agu_s_reads_dn7_for_dnh": ("RFS_RD_AGU_ANY_DNH", "BUG_AGU_S_READS_DN7_FOR_DNH"),
    "conflict_drop": ("RFS_CONFLICT_DROP", "BUG_CONFLICT_MISS"),
    "conflict_stall": ("RFS_CONFLICT_STALL", "BUG_CONFLICT_STALL"),
    "conflict_miss": ("RFS_CONFLICT_NO_DROP", "BUG_CONFLICT_MISS"),
    "stall_write": ("PIPE_HOLD_ANY_SB", "BUG_STALL_WRITE"),
    "reset_late": ("RFS_RST", "BUG_RST_LATE"),
    "vp_high": ("RFS_RD_PAIR_ANY_HIGH", "BUG_VP_HIGH"),
    "we_zero_group": ("RFS_GROUP", "BUG_WR_WE0"),
    "group_same_level_diff_target": ("RFS_CONFLICT_DROP", "BUG_GROUP_SAME_LEVEL_DIFF_TARGET"),
    "ext_narrow_high": ("RFS_EXT_ANY_MV_SIGN", "BUG_EXT_NARROW_HIGH"),
    "fixed_agop_sp_empty": ("RFS_FIXED_ANY_AGOP_SP", "BUG_FIXED_AGOP_SP_EMPTY"),
    "wr7_stage_5_as_1": ("RFS_GROUP", "BUG_WR7_STAGE_5_AS_1"),
}

if __name__ == "__main__":
    ok = run_faults(
        "ct_rf_scalar", MUTANTS,
        Path(os.environ.get("OUT", "build/ct_rf_scalar")) / "negative_formal",
        jobs=min(4, int(os.environ.get("FORMAL_JOBS", "4"))), memory_limit_mb=1792,
        extra_defines=["CHECK_ANY_TARGET", "ANY_ALL"],
        public_files=["rtl/common/oxd_pkg.sv", "rtl/ct/ct_pkg.sv"],
        clean_rule="RFS_CONFLICT_STALL",
    )
    raise SystemExit(0 if ok else 1)
