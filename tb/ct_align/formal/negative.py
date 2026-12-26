import os
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parents[2] / "lib" / "formal"))
from faults import run_faults

MUTANTS = {
    "len_prefix1": ("ALIGN_LEN", "BUG_LEN_PREFIX1"),
    "len_prefix9": ("ALIGN_LEN", "BUG_LEN_PREFIX9"),
    "ok_vld0": ("ALIGN_OK", "BUG_OK_VLD0"),
    "ok_cross": ("ALIGN_OK", "BUG_OK_CROSS"),
    "pkt_shift1": ("ALIGN_PKT", "BUG_PKT_SHIFT1"),
    "pkt_mask": ("ALIGN_PKT", "BUG_PKT_MASK"),
    "pkt_prefix11": ("ALIGN_PKT", "BUG_PKT_PREFIX11"),
    "pkt_offset7": ("ALIGN_PKT", "BUG_PKT_OFFSET7"),
    "invalid_high": ("ALIGN_INVALID", "BUG_INVALID_HIGH"),
    "invalid_vld1": ("ALIGN_INVALID", "BUG_INVALID_VLD1"),
    "invalid_data": ("ALIGN_INVALID", "BUG_INVALID_DATA"),
    "invalid_len": ("ALIGN_INVALID", "BUG_INVALID_LEN"),
}

if __name__ == "__main__":
    if not run_faults("ct_align", MUTANTS,
                      Path(os.environ.get("OUT", "build/ct_align")) / "negative_formal",
                      jobs=3, memory_limit_mb=1792):
        raise SystemExit(1)
