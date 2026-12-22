#pragma once
// Internal: a byte-exact re-implementation of CPython ``random.Random``.
//
// ``carry_sampling.make_points`` mixes edge-case vectors with
// ``random.Random(seed).getrandbits(n)`` words.  M5 P1.1 recorded that the two
// languages may use different generators, but for the candidate differential a
// *replayable* sample vector is far more useful: this MT19937 with CPython's
// ``init_by_array`` seeding and ``getrandbits`` word assembly reproduces the
// exact sequence, so the C++ fitter can be compared against the Python roster on
// identical training/validation samples.
#include <gmpxx.h>

#include <array>
#include <cstdint>
#include <vector>

namespace affinity_engine::detail {

class PyRandom {
public:
    PyRandom() = default;
    explicit PyRandom(const mpz_class& seed) { reseed(seed); }

    // CPython ``Random.seed(a)`` for an integer ``a`` (``abs(a)``, little-endian
    // 32-bit key words, ``init_by_array``).
    void reseed(const mpz_class& seed);
    // CPython ``Random.seed(a)`` for a non-negative 64-bit word (test helpers).
    void reseed(unsigned long long seed);

    // CPython ``Random.getrandbits(n)`` for ``1 <= n <= 64``.
    [[nodiscard]] std::uint64_t getrandbits(unsigned n);
    // Arbitrary-width word, assembled exactly like the CPython word loop.
    [[nodiscard]] mpz_class getrandbits_mpz(unsigned n);

private:
    static constexpr int kStateWords = 624;
    static constexpr int kMiddleWord = 397;

    [[nodiscard]] std::uint32_t genrand_uint32();
    void init_genrand(std::uint32_t s);
    void init_by_array(const std::uint32_t* key, std::size_t key_length);

    std::array<std::uint32_t, kStateWords> state_{};
    int index_{kStateWords};
};

}  // namespace affinity_engine::detail
