# Ports with another budget than io_budget, in ns after the clock edge. Both ends of a
# connection use the same number, so the two module checks together cover the whole path.

# The cascade data comes straight from a read port of the vector register file. The
# receiver only writes it into a buffer.
set cascade_out {casc_s_data_o 1.25 casc_e_data_o 1.25}
set cascade_in {casc_n_data_i 1.25 casc_w_data_i 1.25}
array set budgets [list \
    ct_casc_if $cascade_in \
    ct_core [concat $cascade_out $cascade_in] \
    ct_tile [concat $cascade_out $cascade_in]]
