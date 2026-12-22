#include "Vtop__Dpi.h"
#include <aie2/sync_stream_ops.hpp>

extern "C" svBit model_acquire(unsigned char* count, unsigned char amount) {
    return aie2::acquire_at_least(*count, amount);
}
