import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from tb.lib.formal.faults import run_faults


MUTANTS = {
    "result_we": ("ALU_RESULT_WE", "BUG_RESULT_WE"),
    "result_dst": ("ALU_RESULT_DST", "BUG_RESULT_DST"),
    "result_stg": ("ALU_RESULT_STG", "BUG_RESULT_STG"),
    "add_data": ("ALU_RESULT_DATA_ADD", "BUG_ADD_CARRY"),
    "sub_borrow": ("ALU_CARRY_VAL", "BUG_SUB_BORROW"),
    "adc_data": ("ALU_RESULT_DATA_ADD", "BUG_ADC_CARRY"),
    "sbc_borrow": ("ALU_CARRY_VAL", "BUG_SBC_BORROW"),
    "jnzd_data": ("ALU_RESULT_DATA_ADD", "BUG_JNZD_RESULT"),
    "abs_data": ("ALU_RESULT_DATA_ADD", "BUG_ABS_RESULT"),
    "cmp_signed": ("ALU_RESULT_DATA_CMP", "BUG_CMP_SIGNED"),
    "cmp_ne": ("ALU_RESULT_DATA_CMP", "BUG_CMP_NE"),
    "shift_sign": ("ALU_RESULT_DATA_SHIFT", "BUG_SHIFT_SIGN"),
    "shift_amount": ("ALU_RESULT_DATA_SHIFT", "BUG_SHIFT_AMOUNT"),
    "ashl_logical": ("ALU_RESULT_DATA_SHIFT", "BUG_ASHL_LOGICAL"),
    "logic_xor": ("ALU_RESULT_DATA_LOGIC", "BUG_LOGIC_XOR"),
    "extend_sign": ("ALU_RESULT_DATA_LOGIC", "BUG_EXT_SIGN"),
    "select_cond": ("ALU_RESULT_DATA_LOGIC", "BUG_SELECT_COND"),
    "clb_zero": ("ALU_RESULT_DATA_CLB", "BUG_CLB_ZERO"),
    "clz_sign": ("ALU_RESULT_DATA_CLB", "BUG_CLZ_SIGN"),
    "divs_shift": ("ALU_RESULT_DATA_DIVS", "BUG_DIVS_SHIFT"),
    "divs_r31": ("ALU_DIVS_DATA", "BUG_DIVS_R31"),
    "divs_dst": ("ALU_DIVS_DST", "BUG_DIVS_DST"),
    "divs_we": ("ALU_DIVS_WE", "BUG_DIVS_DST_WE"),
    "divs31_or": ("ALU_DIVS31", "BUG_DIVS31_OR"),
    "carry_we": ("ALU_CARRY_WE", "BUG_CARRY_WE"),
    "carry_val": ("ALU_CARRY_VAL", "BUG_CARRY_VAL"),
    "idle": ("ALU_IDLE", "BUG_IDLE"),
    "reset_we": ("ALU_RST_WE", "BUG_RESET_WE"),
    "mul_we": ("ALU_MUL_WE", "BUG_MUL_WE"),
    "mul_dst": ("ALU_MUL_DST", "BUG_MUL_DST"),
    "mul_stg": ("ALU_MUL_STG", "BUG_MUL_STG"),
    "mul_data": ("ALU_MUL_DATA_LOW4", "BUG_MUL_DATA"),
    "mul_issue_operands": ("ALU_MUL_DATA_LOW4", "BUG_MUL_USE_D"),
    "mul_stall_operands": ("ALU_MUL_DATA_LOW4", "BUG_MUL_STALL_RECAP"),
    "mul_high24": ("ALU_MUL_DATA_A_ONEHOT", "BUG_MUL_HIGH24"),
    "mul_b_high24": ("ALU_MUL_DATA_B_ONEHOT", "BUG_MUL_B_HIGH24"),
}


if __name__ == "__main__":
    raise SystemExit(not run_faults("ct_alu", MUTANTS, "build/ct_alu_negative", jobs=4, public_files=["rtl/common/oxd_pkg.sv", "rtl/ct/ct_pkg.sv"]))
