# Ports whose latest arrival or settling time is not io_budget, in ns after the clock edge.
# Both ends of a connection use the same number, so the setup checks of the two modules
# together cover the whole path. For hold, such an input may change right after the clock
# edge, which is the earliest that sta.tcl allows an output to change.

# The cascade data comes straight from a read port of the vector register file. The
# receiver only writes it into a buffer, so the sender gets most of the cycle. In
# ct_casc_if these outputs are combinational and use the budget for that, ct_core times
# the whole path from the register file.
set cascade_out {casc_s_data_o 1.75 casc_e_data_o 1.75}
set cascade_in {casc_n_data_i 1.75 casc_w_data_i 1.75}
# A DMA channel asks for a release in the cycle in which the last access of a BD is known
# to be finished, so the request settles late. The lock module has margin at this input.
set lock_out {lk_req_o 0.60}
array set budgets [list \
    ct_casc_if $cascade_in \
    dma_chan_ctrl $lock_out \
    dma_engine $lock_out \
    ct_lock {lk_req_i 0.60} \
    ct_core [concat $cascade_out $cascade_in] \
    ct_tile [concat $cascade_out $cascade_in]]
