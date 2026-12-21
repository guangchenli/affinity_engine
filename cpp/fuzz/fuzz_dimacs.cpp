// LibFuzzer entry point for the DIMACS CNF reader used by the RUP screen (M5 G3).
//
// The screen reads the CNF from a file, so the fuzz bytes are written to a
// per-process temporary path and passed with an empty proof; this exercises the
// header, clause and literal parsing without any LRAT text.
#include "affinity_engine/detail/emit.hpp"

#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <stdexcept>
#include <string>

namespace {
std::filesystem::path cnf_path() {
    static const std::filesystem::path p =
        std::filesystem::temp_directory_path() / "ae-fuzz-dimacs.cnf";
    return p;
}
}  // namespace

extern "C" int LLVMFuzzerTestOneInput(const std::uint8_t* data, std::size_t size) {
    const auto path = cnf_path();
    {
        std::ofstream out(path, std::ios::binary | std::ios::trunc);
        out.write(reinterpret_cast<const char*>(data), static_cast<std::streamsize>(size));
    }
    try {
        (void)affinity_engine::detail::emit::screen_rup_check(path, "");
    } catch (const std::exception&) {
        // I/O errors are the only documented throw.
    }
    return 0;
}
