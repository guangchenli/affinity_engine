#pragma once
// Internal: explicit filesystem helpers.  No implicit working directory and no
// global configuration; callers pass absolute or workspace-relative paths
// (M5 plan section 7.4 / P1.3).
#include <filesystem>
#include <string>

namespace affinity_engine::detail {

// Read a whole file as bytes; throws std::runtime_error on failure.
[[nodiscard]] std::string read_file(const std::filesystem::path& path);

// Write bytes, creating parent directories; throws std::runtime_error on error.
void write_file(const std::filesystem::path& path, const std::string& contents);

}  // namespace affinity_engine::detail
