#pragma once
// Internal: self-contained SHA-256 (no OpenSSL yet, M5 P1.1 step 1).
//
// This is the pure standard-library implementation used while the third-party
// dependencies are integrated stepwise.  A later step may switch the
// implementation to OpenSSL EVP without changing this interface.
#include <cstdint>
#include <string>
#include <string_view>

namespace affinity_engine::detail {

// Lowercase hex SHA-256 of the byte string.
[[nodiscard]] std::string sha256_hex(std::string_view bytes);

// Lowercase hex encoding of arbitrary bytes.
[[nodiscard]] std::string hex_encode(std::string_view bytes);

}  // namespace affinity_engine::detail
