set lib $::env(LIBERTY)
set top $::env(MODULE)
yosys read_slang --top $top {*}$::env(DESIGN_SOURCES)
yosys synth -top $top -noabc
yosys dfflibmap -liberty $lib
yosys abc -liberty $lib
yosys clean
yosys read_liberty -lib -ignore_miss_func $lib
yosys check -assert -mapped
yosys stat -liberty $lib
yosys write_verilog -noattr -noexpr "$::env(OUT)/mapped.v"
