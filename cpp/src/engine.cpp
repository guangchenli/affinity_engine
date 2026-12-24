#include "affinity_engine/engine.hpp"

#include "affinity_engine/detail/io.hpp"
#include "affinity_engine/detail/json.hpp"
#include "affinity_engine/detail/run.hpp"
#include "affinity_engine/detail/sha256.hpp"
#include "affinity_engine/detail/spec.hpp"
#include "affinity_engine/detail/workspace.hpp"

#include <algorithm>
#include <chrono>
#include <limits>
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

// The base single-bit InputSpec a request normalises to: a WordSpec/AssumedSpec
// wraps one (M5 word/assumed), otherwise the request is already an InputSpec.
detail::spec::InputSpec base_input_spec(const std::string& spec_json) {
    using detail::Json;
    const Json obj = detail::parse_json(spec_json);
    if (obj.has("word_version")) return detail::spec::load_word_spec(spec_json).base;
    if (obj.has("picks")) return detail::spec::load_assumed_spec(spec_json).base;
    return detail::spec::load_input_spec(spec_json);
}

// Cross-check the request identity against the *prepared* frontier bundle and
// candidate roster before any search runs.  Without this the public Engine could
// search a request's AIG/specification while submitting another specification's
// prepared frontier and record the success under the request (audit R1).  The
// prepared inputs must name the same raw AIG, the same base InputSpec and the
// same candidate raw digest as the request.
std::optional<Error> check_request_inputs(const std::filesystem::path& inputs,
                                          const std::string& raw_sha,
                                          const detail::spec::InputSpec& base_spec) {
    using detail::Json;
    const std::string base_sha = base_spec.spec_sha256();
    try {
        const Json roster = detail::parse_json(
            detail::read_file(inputs / "candidates" / "candidate-roster.json"), true);
        if (const Json* sha = roster.find("input_sha256");
            sha && !sha->is_null() && sha->as_string() != raw_sha)
            return Error{Stage::Search, "the candidate roster is for a different AIG",
                         {inputs / "candidates"}, {}};
        // The roster must also name the request's specification; a frontier with
        // one specification's roster under another's was accepted before (audit
        // F3).  An embedded specification is authoritative and must match the
        // request exactly; a null hash beside an embedded spec is an incomplete
        // modern record, not a legacy one (input_spec.py:775-798).
        if (const Json* sha = roster.find("spec_sha256");
            sha && !sha->is_null() && sha->as_string() != base_sha)
            return Error{Stage::Search, "the candidate roster is for a different specification",
                         {inputs / "candidates"}, {}};
        if (const Json* version = roster.find("spec_version");
            version && !version->is_null() && version->as_int().get_si() != static_cast<long long>(base_spec.spec_version))
            return Error{Stage::Search, "the candidate roster is for a different specification version",
                         {inputs / "candidates"}, {}};
        if (const Json* embedded = roster.find("spec"); embedded && !embedded->is_null()) {
            const auto parsed = detail::spec::input_spec_from_obj(*embedded);
            if (parsed.canonical_json() != base_spec.canonical_json())
                return Error{Stage::Search, "the candidate roster embeds a different specification",
                             {inputs / "candidates"}, {}};
            const Json* sha = roster.find("spec_sha256");
            if (sha && sha->is_null())
                return Error{Stage::Search, "the candidate roster is an incomplete modern record",
                             {inputs / "candidates"}, {}};
        }
    } catch (const std::exception& error) {
        return Error{Stage::Search, "cannot read the candidate roster", {inputs / "candidates"},
                     error.what()};
    }
    try {
        const Json summary =
            detail::parse_json(detail::read_file(inputs / "frontier" / "summary.json"), true);
        for (const char* key : {"raw_sha256", "original_sha256"})
            if (const Json* sha = summary.find(key); sha && !sha->is_null() &&
                                                     sha->as_string() != raw_sha)
                return Error{Stage::Search, "the prepared frontier is for a different AIG",
                             {inputs / "frontier"}, {}};
        if (const Json* sha = summary.find("spec_sha256");
            sha && !sha->is_null() && sha->as_string() != base_sha)
            return Error{Stage::Search, "the prepared frontier is for a different specification",
                         {inputs / "frontier"}, {}};
        if (const Json* version = summary.find("spec_version");
            version && !version->is_null() && version->as_int().get_si() != static_cast<long long>(base_spec.spec_version))
            return Error{Stage::Search, "the prepared frontier is for a different specification version",
                         {inputs / "frontier"}, {}};
        // A summary that embeds a specification must embed *this* one; a null
        // hash beside an embedded spec is an incomplete modern record, not a
        // legacy one (audit F3, input_spec.py:769-798).
        if (const Json* embedded = summary.find("spec"); embedded && !embedded->is_null()) {
            const auto parsed = detail::spec::input_spec_from_obj(*embedded);
            if (parsed.canonical_json() != base_spec.canonical_json())
                return Error{Stage::Search, "the prepared frontier embeds a different specification",
                             {inputs / "frontier"}, {}};
            const Json* sha = summary.find("spec_sha256");
            if (sha && sha->is_null())
                return Error{Stage::Search, "the prepared frontier is an incomplete modern record",
                             {inputs / "frontier"}, {}};
        }
        // The summary's own top-level product_bit/output_index must agree with
        // the base specification; an edited output_index was executed verbatim
        // while the receipt kept the request's identity (audit F3).
        if (const Json* v = summary.find("product_bit");
            v && !v->is_null() && v->as_int().get_si() != static_cast<long long>(base_spec.result_bit))
            return Error{Stage::Search, "the prepared frontier product bit does not match the request",
                         {inputs / "frontier"}, {}};
        if (const Json* v = summary.find("output_index");
            v && !v->is_null() && v->as_int().get_si() != static_cast<long long>(base_spec.output_index))
            return Error{Stage::Search, "the prepared frontier output index does not match the request",
                         {inputs / "frontier"}, {}};
    } catch (const std::exception& error) {
        return Error{Stage::Search, "cannot read the prepared frontier", {inputs / "frontier"},
                     error.what()};
    }
    // The frontier's own input-spec.json must be exactly the request's base spec,
    // so a matching summary digest cannot mask an inconsistent frontier bundle.
    if (std::filesystem::is_regular_file(inputs / "frontier" / "input-spec.json")) {
        try {
            const auto frontier_spec = detail::spec::load_input_spec(
                detail::read_file(inputs / "frontier" / "input-spec.json"));
            if (frontier_spec.canonical_json() != base_spec.canonical_json())
                return Error{Stage::Search, "the prepared frontier spec does not match the request",
                             {inputs / "frontier"}, {}};
        } catch (const std::exception& error) {
            return Error{Stage::Search, "cannot read the prepared frontier spec",
                         {inputs / "frontier"}, error.what()};
        }
    }
    return std::nullopt;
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

    // The public Engine searches a single result bit.  A whole-word (WordSpec)
    // or assumed-input (AssumedSpec) request must not be recorded as a success
    // from one bit's search: the aggregate identity would name a requirement no
    // single-bit run proves (audit F2).  Refuse before any search rather than
    // commit a single-bit result under the whole/assumed identity.
    {
        const detail::Json spec_obj = detail::parse_json(request.spec_json);
        if (spec_obj.has("word_version"))
            return Error{Stage::Request,
                         "a whole-word request needs per-result-bit binding, which the "
                         "single-bit Engine search does not implement",
                         {inputs}, "the independent word driver binds each result bit separately"};
        if (spec_obj.has("picks"))
            return Error{Stage::Request,
                         "an assumed-input request needs per-bit cofactor binding, which the "
                         "single-bit Engine search does not implement",
                         {inputs}, {}};
    }

    // The prepared frontier and roster must belong to *this* request before the
    // search runs (audit R1); otherwise a successful search for one
    // specification could be committed under another.
    try {
        if (auto mismatch = check_request_inputs(inputs, result.raw_sha256,
                                                 base_input_spec(request.spec_json)))
            return *mismatch;
    } catch (const std::exception& error) {
        return request_error("malformed specification", error.what());
    }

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
        // Range-check the caller's budgets *before* narrowing.  The public API
        // keeps ``conflicts == 0`` as "no cap"; a value outside the solver's
        // supported range (0..INT_MAX conflicts, 0..INT_MAX seconds) is rejected
        // instead of wrapping through ``int`` or being silently clamped by the
        // solver (audit G7).  The CLI keeps its separate "0 => resolve the
        // environment" semantics (ae-carry/ae-frontier call resolve_conflicts).
        if (config.budget.conflicts >
            static_cast<std::uint64_t>(std::numeric_limits<int>::max()))
            return Error{Stage::Request, "the conflict budget exceeds the solver's supported range",
                         {config.workspace}, {}};
        if (config.budget.solver_seconds) {
            const double seconds = *config.budget.solver_seconds;
            if (!(seconds >= 0) || seconds > static_cast<double>(std::numeric_limits<int>::max()))
                return Error{Stage::Request, "the solver time budget is out of range",
                             {config.workspace}, {}};
        }
        if (config.budget.wall_seconds && !(*config.budget.wall_seconds >= 0))
            return Error{Stage::Request, "the wall time budget is out of range",
                         {config.workspace}, {}};
        in.seconds = config.budget.solver_seconds;
        in.conflicts = static_cast<long long>(config.budget.conflicts);
        in.jobs = static_cast<int>(std::min<unsigned>(
            config.budget.jobs, static_cast<unsigned>(std::numeric_limits<int>::max())));
        // The caller's recovery-rounds budget is honoured by the search (audit
        // R6): without this the library silently ran the driver default of four
        // rounds even when the caller asked for none.
        in.recovery_rounds = static_cast<int>(std::min<unsigned>(
            config.budget.recovery_rounds, static_cast<unsigned>(std::numeric_limits<int>::max())));
        detail::run::CarrySearchOutcome outcome = detail::run::run_carry_search(in, control);

        if (outcome.cancelled) {
            stage.discard();
            return Error{Stage::Cancelled, outcome.detail, {}, {}};
        }
        if (outcome.timed_out) {
            stage.discard();
            return Error{Stage::Timeout, outcome.detail, {}, {}};
        }
        // Re-check the caller's cancel token and the shared deadline at the
        // commit point: the final evidence write can outlive the budget, and a
        // search that finished after the deadline must not be committed (audit
        // G6).
        if (control.cancelled && control.cancelled()) {
            stage.discard();
            return Error{Stage::Cancelled, "cancelled before commit", {}, {}};
        }
        if (control.remaining_seconds && control.remaining_seconds() <= 0) {
            stage.discard();
            return Error{Stage::Timeout, "deadline before commit", {}, {}};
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
