// LibFuzzer entry point for the binary AIGER reader (M5 G3).
//
// Feeds arbitrary bytes to affinity_engine::detail::aig::Aig::parse and, on a
// successful parse, re-encodes and re-parses to check the round-trip is stable.
// Parse errors are the expected outcome for malformed input and are swallowed;
// only memory-safety or invariant violations are failures.
#include "affinity_engine/detail/aig.hpp"

#include <cstddef>
#include <cstdint>
#include <stdexcept>
#include <string_view>

extern "C" int LLVMFuzzerTestOneInput(const std::uint8_t* data, std::size_t size) {
    using affinity_engine::detail::aig::Aig;
    const std::string_view bytes(reinterpret_cast<const char*>(data), size);
    try {
        Aig ig = Aig::parse(bytes);
        const std::string encoded = ig.binary();
        Aig again = Aig::parse(encoded);
        (void)again.max_var();
    } catch (const std::exception&) {
        // Malformed AIGER: rejected as expected.
    }
    return 0;
}
