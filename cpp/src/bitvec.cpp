#include "affinity_engine/detail/bitvec.hpp"

#include <bit>
#include <stdexcept>

namespace affinity_engine::detail {
namespace {
constexpr std::size_t word_index(std::size_t i) { return i >> 6; }
constexpr std::uint64_t bit_mask(std::size_t i) {
    return std::uint64_t{1} << (i & 63u);
}
}  // namespace

BitVec::BitVec(std::size_t nbits, bool value) { resize(nbits, value); }

void BitVec::ensure(std::size_t nbits) {
    const std::size_t words = (nbits + 63) / 64;
    if (words_ .size() < words) words_.resize(words, 0);
}

void BitVec::resize(std::size_t nbits, bool value) {
    ensure(nbits);
    if (value) {
        for (std::size_t i = nbits_; i < nbits; ++i) words_[word_index(i)] |= bit_mask(i);
    } else {
        for (std::size_t i = nbits; i < nbits_; ++i) words_[word_index(i)] &= ~bit_mask(i);
    }
    nbits_ = nbits;
}

bool BitVec::test(std::size_t i) const {
    if (i >= nbits_) throw std::out_of_range("BitVec::test out of range");
    return (words_[word_index(i)] & bit_mask(i)) != 0;
}

void BitVec::set(std::size_t i, bool value) {
    if (i >= nbits_) resize(i + 1);
    if (value) words_[word_index(i)] |= bit_mask(i);
    else words_[word_index(i)] &= ~bit_mask(i);
}

void BitVec::push_back(bool value) {
    const std::size_t i = nbits_;
    resize(nbits_ + 1);
    if (value) words_[word_index(i)] |= bit_mask(i);
}

std::size_t BitVec::count() const {
    std::size_t total = 0;
    const std::size_t full = nbits_ / 64;
    for (std::size_t w = 0; w < full; ++w) total += std::popcount(words_[w]);
    for (std::size_t i = full * 64; i < nbits_; ++i) total += test(i) ? 1 : 0;
    return total;
}

BitVec& BitVec::operator&=(const BitVec& other) {
    if (nbits_ != other.nbits_) throw std::invalid_argument("BitVec size mismatch");
    for (std::size_t w = 0; w < words_.size(); ++w) words_[w] &= other.words_[w];
    return *this;
}

BitVec& BitVec::operator|=(const BitVec& other) {
    if (nbits_ != other.nbits_) throw std::invalid_argument("BitVec size mismatch");
    for (std::size_t w = 0; w < words_.size(); ++w) words_[w] |= other.words_[w];
    return *this;
}

BitVec& BitVec::operator^=(const BitVec& other) {
    if (nbits_ != other.nbits_) throw std::invalid_argument("BitVec size mismatch");
    for (std::size_t w = 0; w < words_.size(); ++w) words_[w] ^= other.words_[w];
    return *this;
}

BitVec BitVec::operator~() const {
    BitVec out(nbits_);
    for (std::size_t w = 0; w < words_.size(); ++w) out.words_[w] = ~words_[w];
    out.resize(nbits_, false);  // clear any padding above nbits
    return out;
}

std::string BitVec::pack_lsb_bytes() const {
    const std::size_t nbytes = (nbits_ + 7) / 8;
    std::string out(nbytes, '\0');
    for (std::size_t i = 0; i < nbits_; ++i)
        if (test(i)) out[i / 8] = static_cast<char>(out[i / 8] | (1 << (i % 8)));
    return out;
}

BitVec BitVec::from_lsb_bytes(std::string_view bytes, std::size_t nbits) {
    BitVec out(nbits);
    for (std::size_t i = 0; i < nbits; ++i) {
        const std::size_t byte = i / 8;
        const bool bit = byte < bytes.size() &&
                         ((static_cast<unsigned char>(bytes[byte]) >> (i % 8)) & 1u);
        if (bit) out.set(i, true);
    }
    return out;
}

}  // namespace affinity_engine::detail
