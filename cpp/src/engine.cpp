#include "affinity_engine/engine.hpp"

#include "affinity_engine/detail/io.hpp"
#include "affinity_engine/detail/json.hpp"
#include "affinity_engine/detail/run.hpp"
#include "affinity_engine/detail/sha256.hpp"
#include "affinity_engine/detail/spec.hpp"
#include "affinity_engine/detail/workspace.hpp"

#include <chrono>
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

detail::StageManifest make_manifest(const std::string& stage, const std::string& raw,
                                    const std::string& spec, int version, CertMode cert) {
    detail::StageManifest m;
    m.stage = stage;
    m.raw_sha256 = raw;
    m.spec_sha256 = spec;
    m.spec_version = version;
    m.cert_mode = cert == CertMode::None ? "none" : "lrat";
    return m;
}

// Open a run session: create the directory if absent, otherwise reopen it.  The
// run directory is exclusive: two fresh callers never both win (the loser's
// create() fails), and a reopened run still refuses to overwrite a committed
// stage unless recovery was requested.
detail::RunSession open_session(const std::filesystem::path& workspace) {
    if (std::filesystem::exists(workspace)) return detail::RunSession::reopen(workspace);
    return detail::RunSession::create(workspace);
}

detail::run::RunControl make_control(const RunConfig& config,
                                     std::chrono::steady_clock::time_point start) {
    detail::run::RunControl control;
    const CancelToken* token = &config.cancel;
    control.cancelled = [token]() { return token->cancelled(); };
    if (config.budget.wall_seconds) {
        const double total = *config.budget.wall_seconds;
        control.remaining_seconds = [start, total]() {
            const double elapsed =
                std::chrono::duration<double>(std::chrono::steady_clock::now() - start).count();
            return total - elapsed;
        };
    }
    return control;
}

void copy_tree(const std::filesystem::path& from, const std::filesystem::path& to) {
    if (!std::filesystem::exists(from)) return;
    std::filesystem::create_directories(to.parent_path());
    std::filesystem::copy(from, to,
                          std::filesystem::copy_options::recursive |
                              std::filesystem::copy_options::overwrite_existing);
}

// ---- internal operations (uknown to the installed ABI) --------------------
Result<SearchResult> do_search(const Request& request, const RunConfig& config,
                               const detail::run::RunControl& control) {
    if (config.cancel.cancelled()) return Error{Stage::Cancelled, "cancelled before search"};
    if (config.workspace.empty())
        return request_error("a workspace directory is required");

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

    const std::filesystem::path inputs =
        config.inputs.empty() ? config.workspace : config.inputs;
    if (!std::filesystem::is_directory(inputs / "frontier"))
        return Error{Stage::Search,
                     "the search needs a prepared frontier bundle (frontier/ + candidates/)",
                     {inputs},
                     "the model-dependent front end remains the Python reference (M5 P2/P4)"};
    if (!std::filesystem::is_regular_file(inputs / "candidates" / "candidate-roster.json"))
        return Error{Stage::Search, "candidate roster missing", {inputs / "candidates"}, {}};

    std::optional<detail::RunSession> session;
    try {
        session.emplace(open_session(config.workspace));
    } catch (const detail::WorkspaceError& error) {
        return Error{Stage::Search, "cannot open the run workspace", {config.workspace}, error.what()};
    }

    try {
        detail::StageWriter stage = session->begin_stage("search", config.recover);
        // Self-contained committed search stage: it carries the prepared
        // frontier and candidates so the proof emitters read evidence/frontier.
        copy_tree(inputs / "frontier", stage.temp_dir() / "frontier");
        copy_tree(inputs / "candidates", stage.temp_dir() / "candidates");

        detail::run::CarrySearchInputs in;
        in.raw_aig = request.aig_path;
        in.frontier = stage.temp_dir() / "frontier";
        in.roster = stage.temp_dir() / "candidates" / "candidate-roster.json";
        in.out = stage.temp_dir();
        in.solver_path = config.solver_path.string();
        in.checker_path = config.checker_path.string();
        in.seconds = static_cast<int>(config.budget.solver_seconds ? *config.budget.solver_seconds : 16);
        in.conflicts = static_cast<long long>(config.budget.conflicts);
        detail::run::CarrySearchOutcome outcome = detail::run::run_carry_search(in, control);

        if (outcome.cancelled) {
            stage.discard();
            return Error{Stage::Cancelled, outcome.detail, {}, {}};
        }
        if (outcome.timed_out) {
            stage.discard();
            return Error{Stage::Timeout, outcome.detail, {}, {}};
        }
        stage.commit(make_manifest("search", result.raw_sha256, result.spec_sha256,
                                   result.spec_version, config.cert_mode));
        result.evidence_dir = config.workspace / "search";
        result.closed = outcome.closed;
        return result;
    } catch (const detail::WorkspaceError& error) {
        return Error{Stage::Search, "search stage failed", {config.workspace}, error.what()};
    } catch (const std::exception& error) {
        return Error{Stage::Search, "search failed", {config.workspace}, error.what()};
    }
}

Result<UnauditedProof> do_emit(const Request& request, const std::filesystem::path& evidence_dir,
                               const RunConfig& config, const detail::run::RunControl& control) {
    if (config.cancel.cancelled()) return Error{Stage::Cancelled, "cancelled before emit"};
    if (config.cert_mode == CertMode::None)
        return Error{Stage::Emit, "no-cert runs carry no proof evidence", {}, {}};
    if (!std::filesystem::is_regular_file(evidence_dir / "terminal" / "result.json") ||
        !std::filesystem::is_regular_file(evidence_dir / "frontier" / "summary.json"))
        return Error{Stage::Emit, "the committed search evidence is incomplete", {evidence_dir}, {}};

    std::string raw;
    try {
        raw = detail::read_file(request.aig_path);
    } catch (const std::exception& error) {
        return request_error("cannot read the raw AIG", error.what());
    }
    const std::string raw_sha = detail::sha256_hex(raw);
    int spec_version = 0;
    std::string spec_sha;
    try {
        spec_sha = spec_digest(request.spec_json, spec_version);
    } catch (const std::exception& error) {
        return request_error("malformed specification", error.what());
    }

    // Recompute the identity and require the evidence to be for this request.
    try {
        const detail::Json summary = detail::parse_json(
            detail::read_file(evidence_dir / "frontier" / "summary.json"), true);
        if (const detail::Json* v = summary.find("raw_sha256");
            v && !v->is_null() && v->as_string() != raw_sha)
            return Error{Stage::Emit, "the search evidence was produced for a different AIG",
                         {evidence_dir}, {}};
        if (const detail::Json* v = summary.find("spec_sha256");
            v && !v->is_null() && v->as_string() != spec_sha)
            return Error{Stage::Emit, "the search evidence was produced for a different specification",
                         {evidence_dir}, {}};
    } catch (const std::exception& error) {
        return Error{Stage::Emit, "cannot read the search evidence", {evidence_dir}, error.what()};
    }

    try {
        detail::RunSession session = open_session(config.workspace);
        // In-place: the generated modules embed their final absolute paths, so
        // they are written directly into the committed proof stage; the stage
        // manifest is published last (M5 P5.1).
        detail::StageWriter stage = session.begin_stage("proof", config.recover, /*in_place=*/true);
        detail::run::ProofSourceInputs in;
        in.raw_aig = request.aig_path;
        in.evidence = evidence_dir;
        in.out = stage.temp_dir();
        in.prefix = config.module_prefix;
        detail::run::ProofSourceResult proof = detail::run::generate_proof_source(in, control);

        const std::string content = detail::sha256_hex(detail::read_file(proof.manifest_path));
        stage.commit(make_manifest("proof", raw_sha, spec_sha, spec_version, config.cert_mode));

        // Publish the run-level manifest last, over every committed stage.
        std::vector<std::string> stages;
        if (session.has_stage("search")) stages.push_back("search");
        stages.push_back("proof");
        detail::publish_run_manifest(config.workspace,
                                     make_manifest("run", raw_sha, spec_sha, spec_version,
                                                   config.cert_mode),
                                     stages);

        UnauditedProof result;
        result.entry_module = proof.entry_module;
        result.manifest_path = config.workspace / "proof" / "build-manifest.json";
        result.content_sha256 = content;
        return result;
    } catch (const detail::WorkspaceError& error) {
        return Error{Stage::Emit, "proof stage failed", {config.workspace}, error.what()};
    } catch (const std::exception& error) {
        return Error{Stage::Emit, "proof generation failed", {evidence_dir}, error.what()};
    }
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
    return do_search(request, config, make_control(config, std::chrono::steady_clock::now()));
}

Result<UnauditedProof> Engine::emit_proof(const Request& request,
                                          const std::filesystem::path& evidence_dir,
                                          const RunConfig& config) const {
    return do_emit(request, evidence_dir, config,
                   make_control(config, std::chrono::steady_clock::now()));
}

Result<UnauditedProof> Engine::prove_unaudited(const Request& request,
                                               const RunConfig& config) const {
    // One deadline shared across search and emit (M5 P5).
    const auto start = std::chrono::steady_clock::now();
    const detail::run::RunControl control = make_control(config, start);

    Result<SearchResult> searched = do_search(request, config, control);
    if (std::holds_alternative<Error>(searched)) return std::get<Error>(searched);
    const SearchResult& found = std::get<SearchResult>(searched);
    return do_emit(request, found.evidence_dir, config, control);
}


}  // namespace affinity_engine
