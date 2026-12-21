// LibFuzzer entry point for the LRAT proof reader used by the RUP screen (M5 G3).
//
// A fixed, valid one-variable CNF is written once per process; the fuzz bytes
// become the LRAT proof text.  This exercises the clause / hint / deletion /
// empty-clause parsing and the unit-propagation checker against untrusted proof
// text.
#include "affinity_engine/detail/emit.hpp"

#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <stdexcept>
#include <string>
#include <string_view>

namespace {
std::filesystem::path cnf_path() {
    static const std::filesystem::path p = [] {
        const std::filesystem::path path =
            std::filesystem::temp_directory_path() / "ae-fuzz-lrat.cnf";
        std::ofstream out(path, std::ios::binary | std::ios::trunc);
        out << "p cnf 1 1\n1 0\n";
        return path;
    }();
    return p;
}
}  // namespace

extern "C" int LLVMFuzzerTestOneInput(const std::uint8_t* data, std::size_t size) {
    const std::string_view proof(reinterpret_cast<const char*>(data), size);
    try {
        (void)affinity_engine::detail::emit::screen_rup_check(cnf_path(), proof);
    } catch (const std::exception&) {
        // I/O errors are the only documented throw.
    }
    return 0;
}
