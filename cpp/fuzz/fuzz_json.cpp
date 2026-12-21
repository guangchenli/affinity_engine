// LibFuzzer entry point for the strict JSON reader/writer (M5 G3).
//
// Feeds arbitrary bytes to affinity_engine::detail::parse_json (strict and
// allow_real) and, on a successful parse, runs canonical_dump() to exercise the
// writer.  Syntax errors and duplicate keys are the expected rejection path.
#include "affinity_engine/detail/json.hpp"

#include <cstddef>
#include <cstdint>
#include <stdexcept>
#include <string_view>

extern "C" int LLVMFuzzerTestOneInput(const std::uint8_t* data, std::size_t size) {
    using affinity_engine::detail::parse_json;
    const std::string_view text(reinterpret_cast<const char*>(data), size);
    for (bool allow_real : {false, true}) {
        try {
            const auto value = parse_json(text, allow_real);
            (void)value.canonical_dump();
        } catch (const std::exception&) {
            // Malformed JSON: rejected as expected.
        }
    }
    return 0;
}
