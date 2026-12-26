# oxd_sram simulation environment

`sram_model.py` implements masked writes and one-cycle reads. Unknown bits are
represented by a value and a validity mask, and `bench.py` compares only valid
bits. `sram_stimulus.py` provides deterministic coverage traffic followed by
independent write/read probability phases and concentrated random addresses.

`sram_coverage.py` registers every write mask, address-bit distinguishing write,
first/last row, same-row write, write/read, different-row reads, partial reads,
and `ce_i=0,we_i=1`. `negative.py` compiles the synthesizable stand-in and runs
the six hidden faults against the expected rule names.

Run `make MODULE=oxd_sram sim PARAMS='DEPTH=512 ADDR_W=9'` or use
`make MODULE=oxd_sram check-negative FORMAL_TB=tb/oxd_sram/sim`.
