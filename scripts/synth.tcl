set lib $::env(LIBERTY)
set top $::env(MODULE)
set params {}
foreach p $::env(PARAMS) { lappend params -G $p }
# The SRAM macros are placed as they are, so only their ports are read.
set srams $::env(SRAM_LIBERTY)
foreach file $srams { lappend params --blackboxed-module [file rootname [file tail $file]] }
yosys read_slang --top $top {*}$params {*}$::env(DESIGN_SOURCES)
# An incomplete case statement turns into a loop of multiplexers. Mapping removes it, so check here.
yosys proc
yosys check -assert
yosys synth -top $top -noabc
yosys dfflibmap -liberty $lib
# Buffer and size the logic for most of the clock period, in ps. The rest is left
# for the register and for wires, which this flow does not model.
yosys abc -liberty $lib -constr scripts/abc.constr -D [expr {int(800 * $::env(PERIOD))}]
yosys clean
yosys read_liberty -lib -ignore_miss_func $lib
foreach file $srams { yosys read_liberty -lib -overwrite $file }
yosys check -assert -mapped
set libs [list -liberty $lib]
foreach file $srams { lappend libs -liberty $file }
yosys stat {*}$libs
yosys write_verilog -noattr -noexpr "$::env(OUT)/mapped.v"
