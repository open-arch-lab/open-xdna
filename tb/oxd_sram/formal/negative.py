import os
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parents[2] / "lib" / "formal"))
from faults import run_faults

MUTANTS = {
    "wr_mask": ("SRAM_WR", "BUG_WR_MASK", "DEPTH=512 ADDR_W=9 WIDTH=128 MASK_W=4"),
    "wr_last": ("SRAM_WR", "BUG_WR_LAST", "DEPTH=512 ADDR_W=9 WIDTH=128 MASK_W=4"),
    "wr_repeat": ("SRAM_WR", "BUG_WR_REPEAT", "DEPTH=512 ADDR_W=9 WIDTH=128 MASK_W=4"),
    "rd_addr": ("SRAM_RD", "BUG_RD_ADDR", "DEPTH=512 ADDR_W=9 WIDTH=128 MASK_W=4"),
    "rd_mask": ("SRAM_RD", "BUG_RD_MASK", "DEPTH=512 ADDR_W=9 WIDTH=128 MASK_W=4"),
    "idle": ("SRAM_IDLE", "BUG_IDLE", "DEPTH=512 ADDR_W=9 WIDTH=128 MASK_W=4"),
    "idle_last": ("SRAM_IDLE", "BUG_IDLE_LAST", "DEPTH=512 ADDR_W=9 WIDTH=128 MASK_W=4"),
    "depth": ("SRAM_WR", "BUG_DEPTH", "DEPTH=1024 ADDR_W=10 WIDTH=128 MASK_W=4"),
    "unmasked": ("SRAM_WR", "BUG_UNMASKED", "DEPTH=512 ADDR_W=9 WIDTH=128 MASK_W=4"),
}
if __name__ == "__main__":
    if not run_faults("oxd_sram", MUTANTS,
                      Path(os.environ.get("OUT", "build/oxd_sram")) / "negative_formal",
                      jobs=2, memory_limit_mb=5120,
                      clean_params="DEPTH=512 ADDR_W=9 WIDTH=128 MASK_W=4"):
        raise SystemExit(1)
