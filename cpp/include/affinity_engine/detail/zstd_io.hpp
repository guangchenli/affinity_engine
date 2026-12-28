#pragma once
// Internal: in-process Zstandard I/O (M5 deps phase3).  Replaces the external
// `zstd` CLI (`zstd -q --rm` / `zstd -dc`) with the pinned libzstd, using the
// same parameters as the CLI (level 3, content size, XXH64 checksum,
// src-size-derived compression parameters) so the compressed frame is
// byte-identical to `zstd` 1.5.7.
#include <filesystem>

namespace affinity_engine::detail::run {
struct RunControl;
}

namespace affinity_engine::detail {

// Compress `src` into a Zstandard frame at `dst`, then remove `src` (the CLI
// `zstd -q -3 --rm`).  `control` (optional) is polled for cancellation between
// chunks.  Returns false on I/O error.
bool compress_to_zst(const std::filesystem::path& src, const std::filesystem::path& dst,
                     const run::RunControl* control = nullptr);

// Decompress the Zstandard frame `src` into `dst` (the CLI `zstd -dc`).
// `control` (optional) is polled between chunks.  Returns false on I/O error.
bool decompress_zst(const std::filesystem::path& src, const std::filesystem::path& dst,
                    const run::RunControl* control = nullptr);

} // namespace affinity_engine::detail
