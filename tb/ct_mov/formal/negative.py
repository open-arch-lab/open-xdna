"""Fault regression for the ct_mov formal contract."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[2] / "lib" / "formal"))
from faults import run_faults


MUTANTS = {
    "port_vx_priority": ("MOV_PORT", "BUG_PORT_VX_PRIORITY"),
    "port_oldest": ("MOV_PORT", "BUG_PORT_OLDEST"),
    "val_imm": ("MOV_VAL", "BUG_VAL_IMM"),
    "val_add": ("MOV_VAL", "BUG_VAL_ADD"),
    "src_core": ("MOV_SRC", "BUG_SRC_CORE"),
    "src_cr": ("MOV_SRC", "BUG_SRC_CR"),
    "src_issue": ("MOV_STAGE", "BUG_SRC_ISSUE"),
    "src_ss0_swap": ("MOV_SRC", "BUG_SR_SS0_SWAP"),
    "src_spc_zero": ("MOV_SRC", "BUG_SPC_ZERO"),
    "cntr_high": ("MOV_CNTR", "BUG_CNTR_HIGH"),
    "cntr_low": ("MOV_CNTR", "BUG_CNTR_LOW"),
    "pair_dst": ("MOV_PAIR", "BUG_PAIR_DST"),
    "pair_we": ("MOV_PAIR", "BUG_PAIR_WE"),
    "stage_dly": ("MOV_STAGE", "BUG_STAGE_DLY"),
    "stage_data": ("MOV_STAGE", "BUG_STAGE_DATA"),
    "vx_low": ("MOV_PORT_VX", "BUG_VX_LOW"),
    "vx_stg": ("MOV_PORT_VX", "BUG_VX_STG"),
    "vx_to_late_stage": ("MOV_PORT_VX", "BUG_VX_E3"),
    "vx_nop_drop": ("MOV_PORT_VX", "BUG_VX_NOP_DROP"),
    "vx_dst_conflict": ("MOV_PORT_VX", "BUG_VX_DST_CONFLICT"),
    "conflict_step": ("MOV_CONFLICT", "BUG_CONFLICT_STEP"),
    "conflict_count": ("MOV_CONFLICT", "BUG_CONFLICT_COUNT"),
    "mova_imm": ("MOV_MOVA_DATA", "BUG_MOVA_IMM"),
    "mova_we": ("MOV_MOVA", "BUG_MOVA_WE"),
    "nop_write": ("MOV_PORT", "BUG_NOP_WRITE"),
    "rst_late": ("MOV_RST", "BUG_RST_LATE"),
    "rst_mova": ("MOV_RST_MOVA", "BUG_RST_MOVA"),
}


def main():
    ok = run_faults(
        "ct_mov",
        MUTANTS,
        "build/negative",
        jobs=3,
        memory_limit_mb=1792,
        public_files=["rtl/common/oxd_pkg.sv", "rtl/ct/ct_pkg.sv"],
    )
    raise SystemExit(0 if ok else 1)


if __name__ == "__main__":
    main()
