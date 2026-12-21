#pragma once
// Internal: small integer helpers that pin the Python/C++ semantic differences
// frozen by tests/schema/golden/python_cpp_diff.json (M5 P1.1/P1.2).
#include <gmpxx.h>

#include <string>

namespace affinity_engine::detail {

// Python ``//``: floor division (C++ ``/`` truncates toward zero).
inline mpz_class floor_div(const mpz_class& numerator, const mpz_class& denominator) {
    mpz_class quotient, remainder;
    mpz_tdiv_qr(quotient.get_mpz_t(), remainder.get_mpz_t(), numerator.get_mpz_t(),
                denominator.get_mpz_t());
    if (remainder != 0 && ((remainder < 0) != (denominator < 0))) --quotient;
    return quotient;
}

// Python ``%``: non-negative result for a positive modulus.
inline mpz_class nonneg_mod(const mpz_class& value, const mpz_class& modulus) {
    mpz_class result;
    mpz_mod(result.get_mpz_t(), value.get_mpz_t(), modulus.get_mpz_t());
    return result;
}

}  // namespace affinity_engine::detail
