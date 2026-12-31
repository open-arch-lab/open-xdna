set period $::env(PERIOD)
if {![string is double -strict $period] || $period <= 0} {
    error "PERIOD must be positive (ns)"
}
foreach file [concat $::env(LIBERTY) $::env(SRAM_LIBERTY)] { read_liberty $file }
read_verilog "$::env(OUT)/mapped.v"
link_design $::env(MODULE)
# A module without registers is timed against a clock that no port carries.
if {[llength [get_ports -quiet clk]]} {
    create_clock -name clk -period $period [get_ports clk]
} else {
    create_clock -name clk -period $period
}
# Interface budgets in ns, shared by all modules: inputs arrive and outputs settle
# within io_budget after the clock edge. Ideal clock, no extracted parasitics.
set io_budget 0.50
set_input_delay -clock clk $io_budget [all_inputs -no_clock]
set_output_delay -clock clk -max [expr {$period - $io_budget}] [all_outputs]
# Outputs that depend on inputs in the same cycle may use the cycle up to the budget
# of the receiver. The module that contains the whole path checks its real length.
proc port_bits {name} {
    set bits [get_ports -quiet $name]
    if {![llength $bits]} { set bits [get_ports -quiet "$name\[*\]"] }
    if {![llength $bits]} { error "No port $name" }
    return $bits
}
foreach name $::env(COMB_OUTPUTS) {
    set_output_delay -clock clk -max $io_budget [port_bits $name]
}
source scripts/budgets.tcl
if {[info exists budgets($::env(MODULE))]} {
    foreach {name budget} $budgets($::env(MODULE)) {
        set bits [port_bits $name]
        if {[get_property [lindex $bits 0] direction] eq "input"} {
            set_input_delay -clock clk -max $budget $bits
            set_input_delay -clock clk -min 0.00 $bits
        } else {
            set_output_delay -clock clk -max [expr {$period - $budget}] $bits
        }
    }
}
# The chip ties static inputs to fixed values, so no path starts there.
foreach name $::env(STATIC_INPUTS) { set_false_path -from [port_bits $name] }
set_output_delay -clock clk -min 0.00 [all_outputs]
check_setup -verbose
puts "Clock period $period ns"
report_checks -path_delay max -format full_clock_expanded -digits 4
report_worst_slack -max -digits 4
report_worst_slack -min -digits 4
# Physical design repairs what is left here, so the counts do not fail the run.
foreach limit {slew capacitance fanout} {
    puts "max $limit violations [sta::max_${limit}_violation_count]"
}
foreach analysis {max min} {
    if {![llength [find_timing_paths -path_delay $analysis]]} {
        error "No constrained $analysis paths"
    }
    set slack [sta::worst_slack -$analysis]
    if {$slack < 0} {
        puts stderr "Timing violation ($analysis) [format %.5f $slack] ns"
        exit 1
    }
}
