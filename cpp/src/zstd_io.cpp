#include "affinity_engine/detail/zstd_io.hpp"

#include "affinity_engine/detail/run.hpp"

#include <zstd.h>

#include <cstdio>
#include <memory>
#include <vector>

namespace affinity_engine::detail {
namespace {

struct FileCloser {
    void operator()(std::FILE* file) const {
        if (file) std::fclose(file);
    }
};
struct CctxDeleter {
    void operator()(ZSTD_CCtx* ctx) const { ZSTD_freeCCtx(ctx); }
};
struct DctxDeleter {
    void operator()(ZSTD_DCtx* ctx) const { ZSTD_freeDCtx(ctx); }
};

constexpr std::size_t kChunk = 1u << 20;

using FilePtr = std::unique_ptr<std::FILE, FileCloser>;

} // namespace

bool compress_to_zst(const std::filesystem::path& src, const std::filesystem::path& dst,
                     const run::RunControl* control) {
    std::error_code ec;
    const auto src_size = std::filesystem::file_size(src, ec);
    if (ec) return false;

    FilePtr in(std::fopen(src.c_str(), "rb"));
    if (!in) return false;
    FilePtr out(std::fopen(dst.c_str(), "wb"));
    if (!out) return false;

    std::unique_ptr<ZSTD_CCtx, CctxDeleter> cctx(ZSTD_createCCtx());
    if (!cctx) return false;
    // Parameters matching the standalone `zstd -3` CLI: level 3, XXH64 content
    // checksum, content size in the frame header, src-size-derived parameters.
    ZSTD_CCtx_setParameter(cctx.get(), ZSTD_c_compressionLevel, 3);
    ZSTD_CCtx_setParameter(cctx.get(), ZSTD_c_checksumFlag, 1);
    ZSTD_CCtx_setParameter(cctx.get(), ZSTD_c_contentSizeFlag, 1);
    ZSTD_CCtx_setPledgedSrcSize(cctx.get(), static_cast<unsigned long long>(src_size));

    std::vector<char> inbuf(kChunk), outbuf(kChunk);
    ZSTD_inBuffer input{inbuf.data(), 0, 0};
    bool eof = false;
    // Terminate on a finalized frame (``eof`` + nothing left to flush), not on
    // ``remaining == 0``: with ``ZSTD_e_continue`` that only means the current
    // input chunk was consumed and must not stop the outer read loop.
    while (true) {
        if (run::poll(control) != 0) return false;
        if (!eof && input.pos == input.size) {
            const std::size_t read = std::fread(inbuf.data(), 1, inbuf.size(), in.get());
            input = ZSTD_inBuffer{inbuf.data(), read, 0};
            if (read == 0 || std::feof(in.get())) eof = true;
        }
        ZSTD_outBuffer output{outbuf.data(), outbuf.size(), 0};
        const std::size_t remaining = ZSTD_compressStream2(cctx.get(), &output, &input,
                                                           eof ? ZSTD_e_end : ZSTD_e_continue);
        if (ZSTD_isError(remaining)) return false;
        if (output.pos && std::fwrite(outbuf.data(), 1, output.pos, out.get()) != output.pos)
            return false;
        if (eof && remaining == 0) break;
    }

    if (std::fflush(out.get()) != 0) return false;
    out.reset();
    in.reset();
    std::filesystem::remove(src, ec);
    return true;
}

bool decompress_zst(const std::filesystem::path& src, const std::filesystem::path& dst,
                    const run::RunControl* control) {
    FilePtr in(std::fopen(src.c_str(), "rb"));
    if (!in) return false;
    FilePtr out(std::fopen(dst.c_str(), "wb"));
    if (!out) return false;

    std::unique_ptr<ZSTD_DCtx, DctxDeleter> dctx(ZSTD_createDCtx());
    if (!dctx) return false;

    std::vector<char> inbuf(kChunk), outbuf(kChunk);
    ZSTD_inBuffer input{inbuf.data(), 0, 0};
    while (true) {
        if (run::poll(control) != 0) return false;
        if (input.pos == input.size) {
            const std::size_t read = std::fread(inbuf.data(), 1, inbuf.size(), in.get());
            if (read == 0) break;
            input = ZSTD_inBuffer{inbuf.data(), read, 0};
        }
        do {
            ZSTD_outBuffer output{outbuf.data(), outbuf.size(), 0};
            const std::size_t remaining = ZSTD_decompressStream(dctx.get(), &output, &input);
            if (ZSTD_isError(remaining)) return false;
            if (output.pos && std::fwrite(outbuf.data(), 1, output.pos, out.get()) != output.pos)
                return false;
        } while (input.pos < input.size);
    }
    return std::fflush(out.get()) == 0;
}

} // namespace affinity_engine::detail
