// C interface to the AIE2 reference model in aie2-isa-spec (model/include/aie2), for use from Python.
// Vectors are little-endian byte arrays: lane 0 starts at byte 0.
#include "aie2/agu_mem_ops.hpp"
#include "aie2/matrix_vec_ops.hpp"
#include "aie2/shuffle_modes.hpp"
#include "aie2/vec_mv_ops.hpp"

#include <cstring>
#include <memory>

using namespace aie2;

namespace {
template<class T, size_t N>
std::array<T, N> get(const uint8_t* bytes) {
    std::array<T, N> value;
    std::memcpy(value.data(), bytes, sizeof value);
    return value;
}

template<class T>
void put(uint8_t* bytes, const T& value) {
    std::memcpy(bytes, value.data(), sizeof value);
}

template<class Acc, class Input, size_t N>
bool up(State& state, const uint8_t* source, unsigned shift, bool sign, uint8_t* result) {
    put(result, vups<Acc>(state, get<Input, N>(source), shift, sign));
    return state.status.ups_overflow;
}

template<class Output, class Acc, size_t N>
bool down(State& state, const uint8_t* source, unsigned shift, bool sign, uint8_t* result) {
    put(result, vsrs<Output>(state, get<Acc, N>(source), shift, sign));
    return state.status.srs_overflow;
}

State controls(unsigned rounding, unsigned saturation) {
    State state;
    state.control.rounding = Rounding(rounding);
    state.control.saturation = Saturation(saturation);
    return state;
}

// One 1D vector instruction. `op` is the 5-bit opcode of section 6.2.2 without its sign bit applied.
template<class T, size_t N>
uint64_t vector(unsigned op, const uint8_t* first, const uint8_t* second, uint64_t select, uint8_t* result) {
    const auto a = get<T, N>(first), b = get<T, N>(second);
    const auto both = [&](const auto& pair) {
        put(result, pair.first);
        return pair.second;
    };
    switch (op) {
    case 0x00: put(result, vadd(a, b)); return 0;
    case 0x02: put(result, vsub(a, b)); return 0;
    case 0x04: put(result, vsel(a, b, select)); return 0;
    case 0x05: put(result, vaddsub(a, b, select)); return 0;
    case 0x06: return both(vabs_gtz(a));
    case 0x08: return both(vmaxdiff_lt(a, b));
    case 0x0a: return both(vsub_with_mask(a, b, std::less<>{}));
    case 0x0c: return both(vsub_with_mask(a, b, std::greater_equal<>{}));
    case 0x0e: return both(vbneg_ltz(a));
    case 0x0f: return veqz(b);
    case 0x10: return both(vmin_ge(a, b));
    case 0x13: put(result, vector_binary(a, b, std::bit_and<>{})); return 0;
    case 0x14: return both(vmax_lt(a, b));
    case 0x17: put(result, vector_binary(a, b, std::bit_or<>{})); return 0;
    case 0x18: return compare_mask(a, b, std::less<>{});
    case 0x1b: return both(vneg_gtz(a));
    case 0x1c: return compare_mask(a, b, std::greater_equal<>{});
    default: throw std::invalid_argument("vector opcode");
    }
}

// Lane operations between a vector and a scalar.
template<class T>
void lane(unsigned op, unsigned index, uint64_t scalar, const uint8_t* source, uint8_t* result) {
    constexpr size_t lanes = 64 / sizeof(T);
    const auto value = get<T, lanes>(source);
    switch (op) {
    case 0: put(result, vbcst<T, lanes>(T(scalar))); return;
    case 1: put(result, vextbcst(value, index)); return;
    case 2: put(result, vinsert(value, index, T(scalar))); return;
    case 3: put(result, vpush_lo(value, T(scalar))); return;
    case 4: put(result, vpush_hi(value, T(scalar))); return;
    case 5: put(result, std::array{vextract(value, index)}); return;
    case 6: put(result, vbcstshfl(T(scalar), index)); return;
    default: throw std::invalid_argument("lane operation");
    }
}

struct Decompressor {
    State state;
    Word20 pointer;
};
} // namespace

extern "C" {
// mode: 0 8->32, 1 16->64, 2 16->32, 3 32->64. Source 64 B, result 128 B. Returns the overflow flag.
int golden_ups(unsigned mode, int sign, unsigned saturation, unsigned shift, const uint8_t* source, uint8_t* result) {
    State state = controls(0, saturation);
    switch (mode) {
    case 0: return up<int32_t, int8_t, 32>(state, source, shift, sign, result);
    case 1: return up<int64_t, int16_t, 16>(state, source, shift, sign, result);
    case 2: return up<int32_t, int16_t, 32>(state, source, shift, sign, result);
    default: return up<int64_t, int32_t, 16>(state, source, shift, sign, result);
    }
}

// mode: 0 32->8, 1 64->16, 2 32->16, 3 64->32. Source 128 B, result up to 64 B. Returns the overflow flag.
int golden_srs(unsigned mode, int sign, unsigned saturation, unsigned rounding, unsigned shift,
               const uint8_t* source, uint8_t* result) {
    State state = controls(rounding, saturation);
    switch (mode) {
    case 0: return down<int8_t, int32_t, 32>(state, source, shift, sign, result);
    case 1: return down<int16_t, int64_t, 16>(state, source, shift, sign, result);
    case 2: return down<int16_t, int32_t, 32>(state, source, shift, sign, result);
    default: return down<int32_t, int64_t, 16>(state, source, shift, sign, result);
    }
}

// wide: 0 for 4<->8 bits, 1 for 8<->16 bits. The packed side has 32 B, the other one 64 B.
void golden_unpack(int wide, int sign, const uint8_t* source, uint8_t* result) {
    if (wide) put(result, vunpack<8, int16_t>(get<uint8_t, 32>(source), sign));
    else put(result, vunpack<4, int8_t>(get<uint8_t, 32>(source), sign));
}

void golden_pack(int wide, int sign, unsigned saturation, const uint8_t* source, uint8_t* result) {
    if (wide) put(result, vpack<8>(get<int16_t, 32>(source), Saturation(saturation), sign));
    else put(result, vpack<4>(get<int8_t, 64>(source), Saturation(saturation), sign));
}

// 16 x fp32 -> 16 x bf16. Returns the five flags before masking.
unsigned golden_to_bf16(unsigned rounding, const uint8_t* source, uint8_t* result) {
    const auto lanes = get<uint32_t, 16>(source);
    std::array<uint16_t, 16> out;
    unsigned flags = 0;
    for (size_t lane = 0; lane < lanes.size(); ++lane) {
        const auto value = fp32_to_bfloat_with_status(lanes[lane], Rounding(rounding));
        out[lane] = value.value;
        flags |= value.flags;
    }
    put(result, out);
    return flags;
}

// 16 x bf16 -> 16 x int32, rounded down. Returns the five flags before masking.
unsigned golden_floor(unsigned shift, const uint8_t* source, uint8_t* result) {
    const auto lanes = get<uint16_t, 16>(source);
    std::array<int32_t, 16> out;
    unsigned flags = 0;
    for (size_t lane = 0; lane < lanes.size(); ++lane) {
        const auto value = bfloat_floor_with_status(lanes[lane], int(shift));
        out[lane] = value.value;
        flags |= value.flags;
    }
    put(result, out);
    return flags;
}

// One instruction of section 6.2.2. `op` and `size` are the instruction fields, except that op[0] of the
// .d and .s pairs is cleared and `sign` gives the effective signedness. Returns the comparison mask.
uint64_t golden_vector(unsigned op, unsigned size, int sign, const uint8_t* first, const uint8_t* second,
                       uint64_t select, uint8_t* result) {
    if (op == 0x12 || op == 0x16 || op == 0x1a || op == 0x1e) {
        const auto a = get<uint16_t, 32>(first), b = get<uint16_t, 32>(second);
        const bool less = op == 0x16 || op == 0x1a;
        const auto mask = less ? compare_mask(a, b, bfloat_less) : compare_mask(a, b, bfloat_greater_equal);
        if (op < 0x18) put(result, vsel(a, b, mask));
        return mask;
    }
    switch (size) {
    case 0: return sign ? vector<int8_t, 64>(op, first, second, select, result)
                        : vector<uint8_t, 64>(op, first, second, select, result);
    case 1: return sign ? vector<int16_t, 32>(op, first, second, select, result)
                        : vector<uint16_t, 32>(op, first, second, select, result);
    default: return sign ? vector<int32_t, 16>(op, first, second, select, result)
                         : vector<uint32_t, 16>(op, first, second, select, result);
    }
}

void golden_shuffle(unsigned mode, const uint8_t* first, const uint8_t* second, uint8_t* result) {
    put(result, vshuffle(get<std::byte, 64>(first), get<std::byte, 64>(second), mode));
}

// alignment 0 is plain vshift.
void golden_shift(unsigned alignment, uint32_t amount, const uint8_t* first, const uint8_t* second, uint8_t* result) {
    put(result, vshift_align(get<std::byte, 64>(first), get<std::byte, 64>(second), alignment, amount));
}

// op: 0 vbcst, 1 vextbcst, 2 vinsert, 3 vpush.lo, 4 vpush.hi, 5 vextract (only the lane is written), 6 vbcstshfl.
// size: 0 to 3 for 8 to 64 bits.
void golden_lane(unsigned op, unsigned size, unsigned index, uint64_t scalar, const uint8_t* source, uint8_t* result) {
    switch (size) {
    case 0: lane<uint8_t>(op, index, scalar, source, result); return;
    case 1: lane<uint16_t>(op, index, scalar, source, result); return;
    case 2: lane<uint32_t>(op, index, scalar, source, result); return;
    default: lane<uint64_t>(op, index, scalar, source, result); return;
    }
}

// Integer matrix or accumulator instruction. x has 128 B, y 64 B, q 16 B, the accumulators 128 B.
// has: bit 0 product, bit 1 second accumulator. negate: bit 0 product, bit 1 first, bit 2 second accumulator.
// Returns 0 when the mode is not a legal one.
int golden_matrix(uint32_t conf, unsigned has, unsigned negate, const uint8_t* x, const uint8_t* y, const uint8_t* q,
                  const uint8_t* first, const uint8_t* second, uint8_t* result) {
    const auto config = decode_matrix_config(conf);
    const auto finish = [&]<class Acc>(const Acc& product) {
        using Lane = typename Acc::value_type;
        constexpr size_t lanes = std::tuple_size_v<Acc>;
        put(result, combine_matrix_acc(product, get<Lane, lanes>(first),
                                       has & 2 ? get<Lane, lanes>(second) : Acc{}, config,
                                       negate & 1, negate & 4, negate & 2));
        return 1;
    };
    if (!(has & 1)) {
        if (config.a_mode > 1) return 0;
        return config.a_mode ? finish(MatrixAcc64{}) : finish(MatrixAcc32{});
    }
    try {
        const auto mask = get<uint64_t, 2>(q);
        const auto product = matrix_integer_product(config, std::as_bytes(std::span(x, 128)),
                                                    std::as_bytes(std::span(y, 64)), &mask);
        return std::visit(finish, product);
    } catch (const std::invalid_argument&) {
        return 0;
    }
}

// The same for the floating-point forms; the accumulators have 64 B. Returns the flags before masking,
// or -1 when the mode is not a legal one.
int golden_matrix_float(uint32_t conf, unsigned has, unsigned negate, const uint8_t* x, const uint8_t* y,
                        const uint8_t* q, const uint8_t* first, const uint8_t* second, uint8_t* result) {
    auto config = decode_matrix_config(conf);
    const auto a = get<uint32_t, 16>(first);
    const auto b = has & 2 ? get<uint32_t, 16>(second) : std::array<uint32_t, 16>{};
    if (!(has & 1)) {
        const auto sum = combine_matrix_fp32_with_status(a, b, config, negate & 2, negate & 4);
        put(result, sum.value);
        return sum.flags;
    }
    config.sub0 ^= bool(negate & 1);
    config.sub1 ^= bool(negate & 2);
    config.sub2 ^= bool(negate & 4);
    try {
        const auto mask = get<uint64_t, 2>(q);
        const auto sum = matrix_float_operation(config, std::as_bytes(std::span(x, 128)),
                                                std::as_bytes(std::span(y, 64)), a, b, &mask);
        put(result, sum.value);
        return sum.flags;
    } catch (const std::invalid_argument&) {
        return -1;
    }
}

// The compressed and sparse loads, one instruction at a time.
void* golden_stream_new(const uint8_t* memory) {
    auto* stream = new Decompressor;
    std::memcpy(stream->state.local_sram.data(), memory, stream->state.local_sram.size());
    return stream;
}

void golden_stream_free(void* handle) { delete static_cast<Decompressor*>(handle); }

// element: 0 compressed, 1 to 3 sparse with 4, 8 and 16 bits. op: 0 fill, 1 pop, 2 reset, 3 peek.
// state: pointer, dp, srCompr_uf, srSparse_of, all read and written. result: 32 B data and 8 B mask.
// Returns 1 when the result is defined.
int golden_stream(void* handle, unsigned element, unsigned op, uint32_t* state, uint8_t* result) {
    auto& s = *static_cast<Decompressor*>(handle);
    s.pointer = state[0];
    s.state.dp = state[1];
    s.state.status.compression_underflow = state[2];
    s.state.status.sparse_overflow = state[3];
    bool valid = false;
    std::memset(result, 0, 40);
    if (op == 2) {
        compression_reset(s.state, s.pointer);
    } else if (op == 0) {
        compression_fill(s.state, s.pointer);
    } else if (element == 0) {
        if (const auto data = compression_read(s.state, s.pointer, op == 1)) {
            put(result, *data);
            valid = true;
        }
    } else if (const auto block = sparse_read(s.state, s.pointer, SparseElement(element - 1), op == 1)) {
        put(result, block->data);
        std::memcpy(result + 32, &block->mask, 8);
        valid = true;
    }
    state[0] = s.pointer.value();
    state[1] = s.state.dp.value();
    state[2] = s.state.status.compression_underflow;
    state[3] = s.state.status.sparse_overflow;
    return valid;
}

// vldb.4x: source is the 256-bit register, memory has 64 KiB.
void golden_gather(unsigned size, int high, const uint8_t* source, const uint8_t* memory, uint8_t* result) {
    const auto words = get<uint32_t, 8>(source);
    std::array<Word20, 8> addresses;
    std::copy(words.begin(), words.end(), addresses.begin());
    put(result, vldb_4x(std::as_bytes(std::span(memory, 64 * 1024)), addresses, GatherElement(2u << size), high));
}
}
