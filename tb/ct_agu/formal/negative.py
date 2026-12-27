"""Fault matrix for the ct_agu formal contract."""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[2] / "lib" / "formal"))
from faults import run_faults

MUTANTS = {
    "mode_addr_dj": ("AGU_MODE_ADDR", "BUG_MODE_ADDR_DJ"),
    "mode_addr_imm": ("AGU_MODE_ADDR", "BUG_MODE_ADDR_IMM"),
    "mode_addr_post": ("AGU_MODE_ADDR", "BUG_MODE_ADDR_POST"),
    "mode_addr_sp": ("AGU_MODE_ADDR", "BUG_MODE_ADDR_SP"),
    "mode_we_2d": ("AGU_MODE_WE", "BUG_MODE_WE_2D"),
    "mode_ptr_post": ("AGU_MODE_PTR", "BUG_MODE_PTR_POST"),
    "mode_ptr_sp": ("AGU_MODE_PTR", "BUG_MODE_PTR_SP"),
    "step_ptr_2d": ("AGU_STEP_PTR", "BUG_STEP_PTR_DJ"),
    "step_ptr_3d_low": ("AGU_STEP_PTR", "BUG_STEP_PTR_DJ_3D"),
    "step_ptr_3d_mid": ("AGU_STEP_PTR", "BUG_STEP_PTR_DJH"),
    "step_dc_2d_inc": ("AGU_STEP_DC", "BUG_STEP_DC_INC"),
    "step_dc_2d_reset": ("AGU_STEP_DC", "BUG_STEP_DC_RESET"),
    "step_dc_3d_inc": ("AGU_STEP_DC", "BUG_STEP_DC_INC_3D"),
    "step_dch_inc": ("AGU_STEP_DCH", "BUG_STEP_DCH_INC"),
    "step_dch_reset": ("AGU_STEP_DCH", "BUG_STEP_DCH_RESET"),
    "step_dnh_compare": ("AGU_STEP_DCH", "BUG_3D_DNH_CMP"),
    "step_signed_compare": ("AGU_STEP_PTR", "BUG_3D_SIGNED_CMP"),
    "wr_idx_p": ("AGU_WR_IDX_P", "BUG_WR_IDX_P"),
    "wr_idx_m": ("AGU_WR_IDX_M", "BUG_WR_IDX_M"),
    "empty_we": ("AGU_MODE_WE", "BUG_EMPTY_WE"),
    "reset_stalled": ("AGU_RST_WE", "BUG_RESET_STALLED"),
    "stall_3d_third": ("AGU_MODE_WE", "BUG_STALL_3D_THIRD"),
    "empty_accepts_control": ("AGU_MODE_WE", "BUG_ISS0_ACCEPT"),
}


if __name__ == "__main__":
    if not run_faults(
        "ct_agu",
        MUTANTS,
        Path(os.environ.get("OUT", "build/ct_agu")) / "negative_formal",
        public_files=["rtl/common/oxd_pkg.sv", "rtl/ct/ct_pkg.sv"],
    ):
        raise SystemExit(1)
