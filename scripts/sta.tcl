set period $::env(PERIOD)
if {![string is double -strict $period] || $period <= 0} {
    error "PERIOD must be positive (ns)"
}
read_liberty $::env(LIBERTY)
read_verilog "$::env(OUT)/mapped.v"
link_design $::env(MODULE)
create_clock -name clk -period $period [get_ports clk]
# Fixed interface budgets in ns, ideal clock, no extracted parasitics.
set_input_delay -clock clk 0.10 [all_inputs -no_clock]
set_output_delay -clock clk -max 0.10 [all_outputs]
set_output_delay -clock clk -min 0.00 [all_outputs]
check_setup -verbose
puts "Clock period $period ns"
report_checks -path_delay max -format full_clock_expanded -digits 4
report_worst_slack -max -digits 4
report_worst_slack -min -digits 4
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
