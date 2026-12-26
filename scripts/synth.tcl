set lib $::env(LIBERTY)
set top $::env(MODULE)
set params {}
foreach p $::env(PARAMS) { lappend params -G $p }
yosys read_slang --top $top {*}$params {*}$::env(DESIGN_SOURCES)
yosys synth -top $top -noabc
yosys dfflibmap -liberty $lib
# Buffer and size the logic for most of the clock period, in ps. The rest is left
# for the register and for wires, which this flow does not model.
yosys abc -liberty $lib -constr scripts/abc.constr -D [expr {int(800 * $::env(PERIOD))}]
yosys clean
yosys read_liberty -lib -ignore_miss_func $lib
yosys check -assert -mapped
yosys stat -liberty $lib
yosys write_verilog -noattr -noexpr "$::env(OUT)/mapped.v"
