#include "affinity_engine/detail/pyrng.hpp"

namespace affinity_engine::detail {
namespace {
constexpr std::uint32_t kMatrixA = 0x9908b0dfu;
constexpr std::uint32_t kUpperMask = 0x80000000u;
constexpr std::uint32_t kLowerMask = 0x7fffffffu;
}  // namespace

void PyRandom::init_genrand(std::uint32_t s) {
    state_[0] = s;
    for (int i = 1; i < kStateWords; ++i)
        state_[i] = 1812433253u * (state_[i - 1] ^ (state_[i - 1] >> 30)) + static_cast<std::uint32_t>(i);
    index_ = kStateWords;
}

void PyRandom::init_by_array(const std::uint32_t* key, std::size_t key_length) {
    init_genrand(19650218u);
    std::size_t i = 1, j = 0;
    std::size_t k = (kStateWords > key_length) ? kStateWords : key_length;
    for (; k; --k) {
        state_[i] = (state_[i] ^ ((state_[i - 1] ^ (state_[i - 1] >> 30)) * 1664525u)) +
                    key[j] + static_cast<std::uint32_t>(j);
        ++i;
        ++j;
        if (i >= kStateWords) {
            state_[0] = state_[kStateWords - 1];
            i = 1;
        }
        if (j >= key_length) j = 0;
    }
    for (k = kStateWords - 1; k; --k) {
        state_[i] = (state_[i] ^ ((state_[i - 1] ^ (state_[i - 1] >> 30)) * 1566083941u)) -
                    static_cast<std::uint32_t>(i);
        ++i;
        if (i >= kStateWords) {
            state_[0] = state_[kStateWords - 1];
            i = 1;
        }
    }
    state_[0] = 0x80000000u;
}

void PyRandom::reseed(const mpz_class& seed) {
    mpz_class key = abs(seed);
    std::size_t bits = 0;
    if (mpz_sgn(key.get_mpz_t()) != 0) bits = mpz_sizeinbase(key.get_mpz_t(), 2);
    const std::size_t keyused = (bits == 0) ? 1 : ((bits - 1) / 32 + 1);
    std::vector<std::uint32_t> words(keyused, 0);
    mpz_class remaining = key;
    for (std::size_t w = 0; w < keyused; ++w) {
        mpz_class low = remaining & 0xffffffffu;
        words[w] = static_cast<std::uint32_t>(mpz_get_ui(low.get_mpz_t()));
        remaining >>= 32;
    }
    init_by_array(words.data(), keyused);
}

void PyRandom::reseed(unsigned long long seed) {
    reseed(mpz_class(static_cast<unsigned long>(seed)));
}

std::uint32_t PyRandom::genrand_uint32() {
    std::uint32_t y;
    if (index_ >= kStateWords) {
        int kk;
        for (kk = 0; kk < kStateWords - kMiddleWord; ++kk) {
            y = (state_[kk] & kUpperMask) | (state_[kk + 1] & kLowerMask);
            state_[kk] = state_[kk + kMiddleWord] ^ (y >> 1) ^ (y & 1u ? kMatrixA : 0u);
        }
        for (; kk < kStateWords - 1; ++kk) {
            y = (state_[kk] & kUpperMask) | (state_[kk + 1] & kLowerMask);
            state_[kk] = state_[kk + (kMiddleWord - kStateWords)] ^ (y >> 1) ^ (y & 1u ? kMatrixA : 0u);
        }
        y = (state_[kStateWords - 1] & kUpperMask) | (state_[0] & kLowerMask);
        state_[kStateWords - 1] = state_[kMiddleWord - 1] ^ (y >> 1) ^ (y & 1u ? kMatrixA : 0u);
        index_ = 0;
    }
    y = state_[index_++];
    y ^= (y >> 11);
    y ^= (y << 7) & 0x9d2c5680u;
    y ^= (y << 15) & 0xefc60000u;
    y ^= (y >> 18);
    return y;
}

std::uint64_t PyRandom::getrandbits(unsigned n) {
    unsigned words = (n - 1) / 32 + 1;
    std::uint64_t result = 0;
    for (unsigned i = 0; i < words; ++i) {
        std::uint32_t r = genrand_uint32();
        if (i == words - 1) r >>= (32 * words - n);
        result |= static_cast<std::uint64_t>(r) << (32 * i);
    }
    return result;
}

mpz_class PyRandom::getrandbits_mpz(unsigned n) {
    mpz_class result = 0;
    unsigned done = 0;
    while (done < n) {
        const unsigned chunk = std::min(64u, n - done);
        result |= mpz_class(getrandbits(chunk)) << done;
        done += chunk;
    }
    return result;
}

}  // namespace affinity_engine::detail
