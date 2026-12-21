#include "affinity_engine/engine.hpp"

#include "affinity_engine/detail/io.hpp"
#include "affinity_engine/detail/json.hpp"
#include "affinity_engine/detail/sha256.hpp"
#include "affinity_engine/detail/spec.hpp"

#include <stdexcept>
#include <string>

namespace affinity_engine {
namespace {

std::string spec_digest(const std::string& spec_json, int& spec_version) {
    using detail::Json;
    const Json obj = detail::parse_json(spec_json);
    if (obj.has("word_version")) {
        const auto word = detail::spec::load_word_spec(spec_json);
        spec_version = word.base.spec_version;
        return word.word_sha256();
    }
    if (obj.has("picks")) {
        const auto assumed = detail::spec::load_assumed_spec(spec_json);
        spec_version = assumed.base.spec_version;
        return assumed.assumption_sha256();
    }
    const auto input = detail::spec::load_input_spec(spec_json);
    spec_version = input.spec_version;
    return input.spec_sha256();
}

Error request_error(const std::string& reason, const std::string& diagnostic = {}) {
    return Error{Stage::Request, reason, {}, diagnostic};
}

}  // namespace

const char* to_string(Stage stage) noexcept {
    switch (stage) {
        case Stage::Request: return "request";
        case Stage::Search: return "search";
        case Stage::Emit: return "emit";
        case Stage::Tool: return "tool";
        case Stage::Timeout: return "timeout";
        case Stage::Cancelled: return "cancelled";
    }
    return "unknown";
}

const char* to_string(Model model) noexcept {
    switch (model) {
        case Model::Auto: return "auto";
        case Model::Simple: return "simple";
        case Model::Radix2: return "radix2";
        case Model::Radix4: return "radix4";
        case Model::Radix8: return "radix8";
    }
    return "unknown";
}

const char* to_string(CertMode mode) noexcept {
    return mode == CertMode::None ? "none" : "lrat";
}

struct Engine::Impl {};

Engine::Engine() : impl_(std::make_unique<Impl>()) {}
Engine::~Engine() = default;
Engine::Engine(Engine&&) noexcept = default;
Engine& Engine::operator=(Engine&&) noexcept = default;

Result<SearchResult> Engine::search(const Request& request, const RunConfig& config) const {
    if (config.cancel.cancelled()) return Error{Stage::Cancelled, "cancelled before search"};

    std::string raw;
    try {
        raw = detail::read_file(request.aig_path);
    } catch (const std::exception& error) {
        return request_error("cannot read the raw AIG", error.what());
    }
    SearchResult result;
    result.raw_sha256 = detail::sha256_hex(raw);
    try {
        result.spec_sha256 = spec_digest(request.spec_json, result.spec_version);
    } catch (const std::exception& error) {
        return request_error("malformed specification", error.what());
    }
    result.evidence_dir = config.workspace;

    // The search backend is ported in M5 P2.  Until then the entry point is
    // wired, validates the request and reports a structured tool error so a
    // consumer can be built and linked against the frozen interface (P1.4).
    return Error{Stage::Tool,
                 "search backend is not implemented in M5 P1 (interface draft)",
                 {},
                 "raw_sha256=" + result.raw_sha256 + " spec_sha256=" + result.spec_sha256};
}

Result<UnauditedProof> Engine::emit_proof(const Request& request,
                                          const std::filesystem::path& evidence_dir,
                                          const RunConfig& config) const {
    if (config.cancel.cancelled()) return Error{Stage::Cancelled, "cancelled before emit"};
    if (config.cert_mode == CertMode::None)
        return Error{Stage::Emit, "no-cert runs carry no proof evidence", {}, {}};
    if (!std::filesystem::exists(evidence_dir))
        return Error{Stage::Emit, "evidence directory does not exist", {evidence_dir}, {}};

    int spec_version = 0;
    std::string digest;
    try {
        digest = spec_digest(request.spec_json, spec_version);
    } catch (const std::exception& error) {
        return request_error("malformed specification", error.what());
    }
    return Error{Stage::Emit,
                 "proof emitter is not implemented in M5 P1 (interface draft)",
                 {},
                 "spec_sha256=" + digest};
}

Result<UnauditedProof> Engine::prove_unaudited(const Request& request,
                                               const RunConfig& config) const {
    Result<SearchResult> searched = search(request, config);
    if (std::holds_alternative<Error>(searched))
        return std::get<Error>(searched);
    const SearchResult& result = std::get<SearchResult>(searched);
    return emit_proof(request, result.evidence_dir, config);
}

}  // namespace affinity_engine
