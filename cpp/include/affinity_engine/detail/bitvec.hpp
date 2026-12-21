#pragma once
// Internal: a dynamic bitset in little bit order.
//
// Replaces NumPy packbits/unpackbits/frombuffer hot paths (M5 P1.1).  Bit i is
// stored in word i/64 at offset i%64; bit i of a packed byte string is byte
// i/8, mask 1<<(i%8), with the tail padding of the last byte cleared.
#include <cstddef>
#include <cstdint>
#include <string>
#include <string_view>
#include <vector>

namespace affinity_engine::detail {

class BitVec {
public:
    BitVec() = default;
    explicit BitVec(std::size_t nbits, bool value = false);

    [[nodiscard]] std::size_t size() const { return nbits_; }
    [[nodiscard]] bool test(std::size_t i) const;
    [[nodiscard]] bool operator[](std::size_t i) const { return test(i); }
    void set(std::size_t i, bool value = true);
    void push_back(bool value);
    void resize(std::size_t nbits, bool value = false);

    [[nodiscard]] std::size_t count() const;  // number of set significant bits

    BitVec& operator&=(const BitVec& other);
    BitVec& operator|=(const BitVec& other);
    BitVec& operator^=(const BitVec& other);
    [[nodiscard]] BitVec operator~() const;

    // Little-order pack: bit i -> byte i/8 bit i%8; tail padding zeroed.
    [[nodiscard]] std::string pack_lsb_bytes() const;
    // Read nbits from a little-order byte string (tail bits ignored).
    [[nodiscard]] static BitVec from_lsb_bytes(std::string_view bytes, std::size_t nbits);

    [[nodiscard]] const std::vector<std::uint64_t>& words() const { return words_; }

private:
    void ensure(std::size_t nbits);
    std::vector<std::uint64_t> words_;
    std::size_t nbits_{0};
};

}  // namespace affinity_engine::detail
