set period $::env(PERIOD)
if {![string is double -strict $period] || $period <= 0} {
    error "PERIOD must be positive (ns)"
}
read_liberty $::env(LIBERTY)
read_verilog "$::env(OUT)/mapped.v"
link_design $::env(MODULE)
create_clock -name clk -period $period [get_ports clk]
# Interface budgets in ns, shared by all modules: inputs arrive and outputs settle
# within io_budget after the clock edge. Ideal clock, no extracted parasitics.
set io_budget 0.50
set_input_delay -clock clk $io_budget [all_inputs -no_clock]
set_output_delay -clock clk -max [expr {$period - $io_budget}] [all_outputs]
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
