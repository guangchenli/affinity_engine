// M5 P4 4.7: the run_with_lean / run_word hybrid drivers.
//
// The search front end is selected by ``native_runner``: the P1 affinity-run
// adapter uses the pure C++ chain, while an empty value preserves the historical
// Python subprocess.  Proof generation uses the ported C++ emitters.  The
// per-bit entry is
// adjudicated by the *out-of-library* ``ae-audit`` (interface v3, kernel type
// exactly ``AEAudit.Claim R``); the whole-word aggregate is the separate design
// boundary.  Everything the driver itself decides -- the request resolution, the
// identity binding, the manifest and module prefix, the fresh/resume handling
// and the crash-recovery contract -- is C++ and refuses a broken chain, a
// misaligned request or a stale artifact.
#include "affinity_engine/detail/run.hpp"

#include "affinity_engine/detail/aig.hpp"
#include "affinity_engine/detail/emit.hpp"
#include "affinity_engine/detail/io.hpp"
#include "affinity_engine/detail/json.hpp"
#include "affinity_engine/detail/sha256.hpp"
#include "affinity_engine/detail/spec.hpp"
#include "affinity_engine/detail/util.hpp"

#include <algorithm>
#include <chrono>
#include <cstdlib>
#include <fcntl.h>
#include <signal.h>
#include <sstream>
#include <stdexcept>
#include <string>
#include <sys/wait.h>
#include <thread>
#include <unistd.h>
#include <vector>

namespace affinity_engine::detail::run {
namespace {

namespace emit = affinity_engine::detail::emit;
using spec::InputSpec;

const char* const kIdentityFields[] = {"raw_sha256", "spec_sha256", "spec_version"};

std::string jstr(const Json& j, const char* key) {
    const Json* p = j.find(key);
    return (p && p->is_string()) ? p->as_string() : std::string();
}

long long jint(const Json& j, const char* key) {
    const Json* p = j.find(key);
    return (p && p->is_int()) ? p->as_int().get_si() : 0;
}

std::string shell_quote(const std::string& value) {
    std::string out = "'";
    for (char c : value) out += (c == '\'') ? "'\\''" : std::string(1, c);
    out += "'";
    return out;
}

// A JSON-safe rendering of an exact rational: the decimal expansion when the
// denominator is 2^a*5^b (every value these drivers read was a finite decimal
// literal), else a double fallback.  ``Json::canonical_dump`` renders an mpq as
// ``p/q``, which is not valid JSON, so the driver must not use it for a status
// record that embeds the search's ``steps`` floats.
std::string real_text(const mpq_class& value) {
    mpz_class numerator = value.get_num();
    const mpz_class denominator = value.get_den();
    const bool negative = numerator < 0;
    if (negative) numerator = -numerator;
    mpz_class reduced = denominator;
    int twos = 0, fives = 0;
    while (mpz_divisible_ui_p(reduced.get_mpz_t(), 2)) { reduced /= 2; ++twos; }
    while (mpz_divisible_ui_p(reduced.get_mpz_t(), 5)) { reduced /= 5; ++fives; }
    if (reduced != 1) {
        char buffer[64];
        std::snprintf(buffer, sizeof(buffer), "%.17g", value.get_d());
        return buffer;
    }
    const int places = std::max(twos, fives);
    mpz_class ten_pow;
    mpz_ui_pow_ui(ten_pow.get_mpz_t(), 10, static_cast<unsigned long>(places));
    mpz_class scaled = numerator * ten_pow / denominator;
    std::string digits = scaled.get_str();
    std::string result;
    if (negative) result += "-";
    if (places == 0) {
        result += digits;
        return result;
    }
    while (static_cast<int>(digits.size()) <= places) digits.insert(digits.begin(), '0');
    result += digits.substr(0, digits.size() - static_cast<std::size_t>(places));
    result += ".";
    result += digits.substr(digits.size() - static_cast<std::size_t>(places));
    return result;
}

std::string json_escape(const std::string& value) {
    std::string out = "\"";
    for (unsigned char c : value) {
        switch (c) {
            case '"': out += "\\\""; break;
            case '\\': out += "\\\\"; break;
            case '\n': out += "\\n"; break;
            case '\r': out += "\\r"; break;
            case '\t': out += "\\t"; break;
            default:
                if (c < 0x20) {
                    char buffer[8];
                    std::snprintf(buffer, sizeof(buffer), "\\u%04x", c);
                    out += buffer;
                } else {
                    out += static_cast<char>(c);
                }
        }
    }
    out += "\"";
    return out;
}

std::string dump_json(const Json& value) {
    switch (value.kind()) {
        case Json::Kind::Null: return "null";
        case Json::Kind::Bool: return value.as_bool() ? "true" : "false";
        case Json::Kind::Int: return value.as_int().get_str();
        case Json::Kind::Real: return real_text(value.as_real());
        case Json::Kind::String: return json_escape(value.as_string());
        case Json::Kind::Array: {
            std::string out = "[";
            bool first = true;
            for (const Json& item : value.as_array()) {
                if (!first) out += ",";
                first = false;
                out += dump_json(item);
            }
            return out + "]";
        }
        case Json::Kind::Object: {
            std::string out = "{";
            bool first = true;
            for (const auto& [key, item] : value.members()) {
                if (!first) out += ",";
                first = false;
                out += json_escape(key) + ":" + dump_json(item);
            }
            return out + "}";
        }
    }
    return "null";
}

std::string which(const char* name) {
    const char* path = std::getenv("PATH");
    if (path == nullptr) return {};
    std::istringstream stream(path);
    std::string dir;
    while (std::getline(stream, dir, ':')) {
        std::string candidate = (dir.empty() ? std::string(".") : dir) + "/" + name;
        if (::access(candidate.c_str(), X_OK) == 0) return candidate;
    }
    return {};
}

// Run a command with a wall-clock timeout (0 = none), redirecting stdout/stderr
// into ``log``.  ``env_extra`` entries are added to the child's environment.
int run_command(const std::vector<std::string>& argv, const fs::path& log_path,
                int timeout_seconds, const std::vector<std::pair<std::string, std::string>>& env_extra) {
    std::string command;
    for (std::size_t i = 0; i < argv.size(); ++i) {
        if (i) command += ' ';
        command += shell_quote(argv[i]);
    }
    const int fd = ::open(log_path.c_str(), O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (fd < 0) throw std::runtime_error("cannot open log " + log_path.string());
    const pid_t pid = ::fork();
    if (pid < 0) {
        ::close(fd);
        throw std::runtime_error("fork failed");
    }
    if (pid == 0) {
        ::dup2(fd, 1);
        ::dup2(fd, 2);
        ::close(fd);
        for (const auto& [key, value] : env_extra) ::setenv(key.c_str(), value.c_str(), 1);
        ::execl("/bin/sh", "sh", "-c", command.c_str(), static_cast<char*>(nullptr));
        ::_exit(127);
    }
    ::close(fd);
    const auto deadline =
        std::chrono::steady_clock::now() + std::chrono::seconds(timeout_seconds > 0 ? timeout_seconds : 1);
    int status = 0;
    while (true) {
        const pid_t done = ::waitpid(pid, &status, WNOHANG);
        if (done == pid || done < 0) break;
        if (timeout_seconds > 0 && std::chrono::steady_clock::now() >= deadline) {
            ::kill(pid, SIGKILL);
            ::waitpid(pid, &status, 0);
            return -1;
        }
        std::this_thread::sleep_for(std::chrono::milliseconds(1));
    }
    if (WIFEXITED(status)) return WEXITSTATUS(status);
    if (WIFSIGNALED(status)) return -WTERMSIG(status);
    return -2;
}

bool identity_matches(const Json& record, const std::string& raw_sha, const InputSpec& spec) {
    if (jstr(record, "raw_sha256") != raw_sha) return false;
    if (jstr(record, "spec_sha256") != spec.spec_sha256()) return false;
    if (jint(record, "spec_version") != spec.spec_version) return false;
    if (const Json* embedded = record.find("spec"); embedded && !embedded->is_null()) {
        const InputSpec parsed = spec::input_spec_from_obj(*embedded);
        if (parsed.canonical_json() != spec.canonical_json()) return false;
        if (parsed.spec_sha256() != jstr(record, "spec_sha256")) return false;
    }
    return true;
}

// The specification ``prepare_lean`` emits from a search summary (a modern
// summary embeds the resolved spec; a legacy one is reconstructed unsigned).
InputSpec proof_spec_from_floor(const Json& floor) {
    if (const Json* embedded = floor.find("spec"); embedded && !embedded->is_null())
        return spec::input_spec_from_obj(*embedded);
    const auto& widths = floor.at("input_widths").as_array();
    const unsigned na = static_cast<unsigned>(widths.at(0).as_int().get_si());
    const unsigned nb = static_cast<unsigned>(widths.at(1).as_int().get_si());
    const Json* c = floor.find("c_width");
    const long nc = (c && c->is_int()) ? c->as_int().get_si() : 0;
    const unsigned bit = static_cast<unsigned>(jint(floor, "product_bit"));
    const unsigned order = static_cast<unsigned>(jint(floor, "output_index"));
    return nc ? spec::mac_unsigned(na, nb, static_cast<unsigned>(nc), bit, order)
              : spec::legacy_unsigned(na, nb, bit, order);
}

fs::path make_temp_dir_in(const fs::path& parent) {
    std::string templ = (parent / "lean-rebuild-XXXXXX").string();
    std::vector<char> buffer(templ.begin(), templ.end());
    buffer.push_back('\0');
    if (::mkdtemp(buffer.data()) == nullptr)
        throw std::runtime_error("could not create a replay directory under " + parent.string());
    return fs::path(buffer.data());
}

bool path_under(const fs::path& path, const fs::path& root) {
    const fs::path p = fs::weakly_canonical(path);
    const fs::path r = fs::weakly_canonical(root);
    auto a = p.begin();
    auto b = r.begin();
    for (; b != r.end(); ++b, ++a) {
        if (a == p.end() || *a != *b) return false;
    }
    return true;
}

void write_status(const fs::path& path, const Json& evidence, const InputSpec& request,
                  const std::string& raw_sha, const std::string& state) {
    std::vector<std::pair<std::string, Json>> members;
    for (const auto& [key, value] : evidence.members()) members.emplace_back(key, value);
    // Overwrite the identity fields with the request's and set the final state.
    auto set = [&](const std::string& key, Json value) {
        for (auto& [k, v] : members)
            if (k == key) { v = std::move(value); return; }
        members.emplace_back(key, std::move(value));
    };
    set("raw_sha256", Json::string(raw_sha));
    set("spec_sha256", Json::string(request.spec_sha256()));
    set("spec_version", Json::integer(request.spec_version));
    set("spec", request.obj());
    set("input_widths", Json::array({Json::integer(static_cast<long long>(request.a.width)),
                                     Json::integer(static_cast<long long>(request.b.width))}));
    set("product_bit", Json::integer(static_cast<long long>(request.result_bit)));
    set("output_index", Json::integer(static_cast<long long>(request.output_index)));
    if (request.c) set("c_width", Json::integer(static_cast<long long>(request.c->width)));
    set("lean_end_to_end", Json::string(state));
    write_file(path, dump_json(Json::object(std::move(members))) + "\n");
}

}  // namespace

WithLeanOutcome run_with_lean(const WithLeanInputs& in) {
    WithLeanOutcome outcome;
    // Single-core budget: clamp so neither the search's ``--jobs`` nor the
    // child ``AFFINITY_ENGINE_CPUS`` can request more than one core.
    const int jobs = std::max(1, in.jobs);
    const int cpus = std::max(1, in.cpus);
    const std::string prefix = emit::validated_prefix(in.module_prefix);
    const fs::path raw = fs::weakly_canonical(in.raw);
    const InputSpec request = spec::load_input_spec(read_file(in.input_spec));
    const aig::Aig graph = aig::Aig::parse(read_file(raw));
    request.validate(graph.input_count);
    const std::string raw_sha = sha256_hex(read_file(raw));
    const fs::path d = in.out;
    if (!path_under(d, "/tmp"))
        throw std::runtime_error("use a fresh /tmp output directory for proof source generation");
    const fs::path search_out = d / "search";

    if (in.resume_lean) {
        const fs::path summary_path = search_out / "frontier" / "summary.json";
        if (!fs::is_regular_file(summary_path))
            throw std::runtime_error("there is no completed search to resume; see " +
                                     (search_out / "status.json").string());
        const Json floor = parse_json(read_file(summary_path), true);
        const InputSpec saved = proof_spec_from_floor(floor);
        if (saved.canonical_json() != request.canonical_json())
            throw std::runtime_error("the supplied --input-spec does not match the saved search "
                                     "(a different specification was proven)");
    } else {
        if (fs::exists(d))
            throw std::runtime_error("proof-source output already exists: " + d.string());
        fs::create_directories(d);
        write_file(d / "input-spec.json", request.canonical_json() + "\n");
        std::vector<std::string> argv = {
            in.native_runner.empty() ? in.search_python.string() : in.native_runner.string(),
            in.native_runner.empty() ? in.run_search_py.string() : "run_search.py", raw.string(),
            "--input-spec", (d / "input-spec.json").string(), "--solver", in.solver.string(),
            "--affine-extractor", in.affine_extractor.string(), "--jobs", std::to_string(jobs),
            "--seconds", std::to_string(in.solver_seconds), "--refine-attempts",
            std::to_string(in.refine_attempts), "--out", search_out.string(), "--recovery-rounds",
            std::to_string(in.recovery_rounds), "--conflicts", std::to_string(in.conflicts),
            "--model", in.model, "--external-only"};
        std::vector<std::pair<std::string, std::string>> search_env = {
            {"AFFINITY_ENGINE_CPUS", std::to_string(cpus)}};
        if (in.no_cert) search_env.emplace_back("AFFINITY_ENGINE_NO_CERT", "1");
        const int rc = run_command(argv, d / "search.log", 0, search_env);
        if (rc != 0 && !fs::is_regular_file(search_out / "status.json"))
            throw std::runtime_error("the search front end failed (exit " + std::to_string(rc) + ")");
    }

    const fs::path evidence_path = search_out / "status.json";
    if (!fs::is_regular_file(evidence_path))
        throw std::runtime_error("the external search wrote no status.json");
    Json evidence = parse_json(read_file(evidence_path), true);
    if (jstr(evidence, "sha256") != raw_sha)
        throw std::runtime_error("the external result was not linked to this raw AIG");
    if (!identity_matches(evidence, raw_sha, request))
        throw std::runtime_error("the external result was produced for a different proof specification");
    const auto& widths = evidence.at("input_widths").as_array();
    if (widths.at(0).as_int().get_si() != static_cast<long long>(request.a.width) ||
        widths.at(1).as_int().get_si() != static_cast<long long>(request.b.width) ||
        jint(evidence, "product_bit") != static_cast<long long>(request.result_bit) ||
        jint(evidence, "output_index") != static_cast<long long>(request.output_index))
        throw std::runtime_error("the external result does not match the requested operand widths "
                                 "and output selection");
    const std::string external = jstr(evidence, "external_terminal");
    if (external != "screened") {
        outcome.screened = false;
        outcome.detail = jstr(evidence, "terminal_reason").empty() ? external
                                                                   : jstr(evidence, "terminal_reason");
        return outcome;
    }
    if (in.no_cert) {
        write_status(d / "status.json", evidence, request, raw_sha, "skipped_no_cert");
        outcome.screened = true;
        outcome.status_path = d / "status.json";
        return outcome;
    }

    const fs::path replay = in.resume_lean ? make_temp_dir_in(d) : d;
    const fs::path proof = replay / "proof-source";
    emit::prepare_lean(raw, search_out, proof, in.solver.string(), in.support_dir, prefix);
    const Json floor = parse_json(read_file(search_out / "frontier" / "summary.json"), true);
    if (proof_spec_from_floor(floor).canonical_json() != request.canonical_json())
        throw std::runtime_error("the generated proof specification does not match the request; "
                                 "this receipt cannot be upgraded to a different signedness or layout");
    const fs::path manifest_path = emit::prefixed_dir(proof, prefix) / "build-manifest.json";
    const Json manifest = parse_json(read_file(manifest_path), true);
    // M5 §"生成端与验收": the independent verdict comes from the out-of-library
    // ``ae-audit`` (interface v3, kernel type exactly ``AEAudit.Claim R``), not
    // from the frozen Python reader.
    const fs::path audit_dir = replay / "lean-audit";
    const fs::path request_spec = d / "input-spec.json";
    // The auditor requires the trusted specification in its exact canonical
    // InputSpec form (no trailing newline); the manifest digest is over those
    // same bytes.
    write_file(request_spec, request.canonical_json());
    std::vector<std::string> argv = {in.ae_audit.string(),
                                     "--manifest", manifest_path.string(),
                                     "--raw", raw.string(),
                                     "--spec", request_spec.string(),
                                     "--policy", in.policy.string(),
                                     "--schema", in.schema.string(),
                                     "--out", audit_dir.string(),
                                     "--trusted-lean", in.trusted_lean.string(),
                                     "--lean", fs::absolute(in.lean).string(),
                                     "--jobs", std::to_string(jobs),
                                     "--cpus", std::to_string(cpus)};
    if (!prefix.empty()) {
        argv.push_back("--module-prefix");
        argv.push_back(prefix);
    }
    for (const fs::path& path : in.lean_paths) {
        argv.push_back("--lean-path");
        argv.push_back(fs::weakly_canonical(path).string());
    }
    const int audit_rc = run_command(argv, replay / "lean-audit.log", 0, {});
    const fs::path audit_index = audit_dir / "index.json";
    const fs::path stage_manifest = audit_dir / "stage-manifest.json";
    // Design §5 line 160: the driver must check the audit process's *exit code*
    // and re-verify the committed stage manifest and binding record; a bare
    // ``true`` in an index is not sufficient evidence.
    if (audit_rc != 0)
        throw std::runtime_error("the independent audit exited " + std::to_string(audit_rc) +
                                 "; see " + (replay / "lean-audit.log").string());
    if (!fs::is_regular_file(audit_index))
        throw std::runtime_error("the independent audit wrote no index.json");
    if (!fs::is_regular_file(stage_manifest))
        throw std::runtime_error("the independent audit published no stage-manifest.json");
    const Json audit = parse_json(read_file(audit_index), true);
    if (!(audit.find("independently_audited") && audit.at("independently_audited").as_bool())) {
        outcome.screened = false;
        outcome.detail = "lean_audit_failed";
        return outcome;
    }
    {
        const Json stage = parse_json(read_file(stage_manifest), true);
        if (jstr(stage, "raw_sha256") != raw_sha)
            throw std::runtime_error("the stage manifest records a different raw request");
        if (jstr(stage, "spec_sha256") != sha256_hex(read_file(request_spec)))
            throw std::runtime_error("the stage manifest records a different specification");
        const Json artifacts = audit.at("proof_artifacts");
        const std::string entry_mod = jstr(audit, "entry");
        if (!artifacts.find(entry_mod) || !artifacts.find("audit"))
            throw std::runtime_error("the audit index omits the entry/audit artifact record");
        const Json& audit_rec = artifacts.at("audit");
        if (jstr(audit_rec, "status") != "pass")
            throw std::runtime_error("the audit artifact is not a committed pass");
        // The entry artifact's hash must be the *delivered entry source* itself.
        const fs::path entry_source = emit::prefixed_dir(proof, prefix) / "End2End.lean";
        if (jstr(artifacts.at(entry_mod), "source_sha256") != sha256_hex(read_file(entry_source)))
            throw std::runtime_error("the audit entry hash is not the delivered entry source");
        // The binding must name the request the auditor rebuilt from *this* raw
        // and specification.
        const std::string expected_request =
            "AEAudit.Request.r_" + raw_sha + "_" + sha256_hex(read_file(request_spec));
        const Json binding = audit_rec.at("statement_binding");
        if (jstr(binding, "request") != expected_request)
            throw std::runtime_error("the audit binding does not name this run's request");
    }
    write_status(d / "status.json", evidence, request, raw_sha, "audited");
    Json final_status = parse_json(read_file(d / "status.json"), true);
    std::vector<std::pair<std::string, Json>> members;
    for (const auto& [key, value] : final_status.members()) members.emplace_back(key, value);
    members.emplace_back("audit_theorem", Json::string(jstr(manifest, "audit_theorem")));
    members.emplace_back("lean_audit", Json::string((replay / "lean-audit" / "index.json").string()));
    write_file(d / "status.json", dump_json(Json::object(std::move(members))) + "\n");
    outcome.audited = true;
    outcome.screened = true;
    outcome.audit_theorem = jstr(manifest, "audit_theorem");
    outcome.detail = "audited";
    outcome.status_path = d / "status.json";
    return outcome;
}

WordRunOutcome run_word(const WordRunInputs& in) {
    WordRunOutcome outcome;
    const int jobs = std::max(1, in.jobs);
    const int cpus = std::max(1, in.cpus);
    const fs::path aig = fs::weakly_canonical(in.aig);
    const fs::path out = in.out;
    if (!path_under(out, "/tmp"))
        throw std::runtime_error("use a fresh /tmp output directory");
    const spec::WordSpec word = spec::load_word_spec(read_file(in.word_spec));
    const aig::Aig graph = aig::Aig::parse(read_file(aig));
    word.validate(graph.input_count);
    for (const auto& entry : word.po_map)
        if (entry.output_index >= graph.outputs.size())
            throw std::runtime_error("output_index " + std::to_string(entry.output_index) +
                                     " exceeds the AIG outputs");
    if (fs::exists(out)) throw std::runtime_error("word run output already exists: " + out.string());
    fs::create_directories(out);
    write_file(out / "word-spec.json", word.canonical_json() + "\n");
    const fs::path specs = out / "specs";
    fs::create_directories(specs);

    bool stopped = false;
    std::vector<Json> bits;
    for (const auto& entry : word.po_map) {
        const std::string label = "Bit" + std::to_string(entry.result_bit);
        std::vector<std::pair<std::string, Json>> bit;
        bit.emplace_back("result_bit", Json::integer(static_cast<long long>(entry.result_bit)));
        bit.emplace_back("output_index", Json::integer(static_cast<long long>(entry.output_index)));
        bit.emplace_back("module_prefix", Json::string(label));
        if (stopped) {
            bit.emplace_back("status", Json::string("skipped"));
            bits.push_back(Json::object(std::move(bit)));
            continue;
        }
        const fs::path spec_path = specs / (label + ".json");
        write_file(spec_path, word.per_bit(entry.result_bit).canonical_json() + "\n");
        WithLeanInputs wi;
        wi.raw = aig;
        wi.input_spec = spec_path;
        wi.out = out / label;
        wi.module_prefix = label;
        wi.solver = in.solver;
        wi.affine_extractor = in.affine_extractor;
        wi.model = in.model;
        wi.solver_seconds = in.solver_seconds;
        wi.conflicts = in.conflicts;
        wi.recovery_rounds = in.recovery_rounds;
        wi.refine_attempts = in.refine_attempts;
        wi.jobs = jobs;
        wi.cpus = cpus;
        wi.lean_seconds = in.lean_seconds;
        wi.lean_memory_mib = in.lean_memory_mib;
        wi.no_cert = in.no_cert;
        wi.lean = in.lean;
        wi.lean_paths = in.lean_paths;
        wi.support_dir = in.support_dir;
        wi.search_python = in.search_python;
        wi.run_search_py = in.run_search_py;
        wi.native_runner = in.native_runner;
        wi.python = in.python;
        wi.lean_build_graph = in.lean_build_graph;
        wi.ae_audit = in.ae_audit;
        wi.policy = in.policy;
        wi.schema = in.schema;
        wi.trusted_lean = in.trusted_lean;
        const auto bit_started = std::chrono::steady_clock::now();
        const WithLeanOutcome r = run_with_lean(wi);
        const double bit_seconds = std::chrono::duration<double>(
            std::chrono::steady_clock::now() - bit_started).count();
        std::string state = "failed";
        const fs::path status_path = (out / label) / "status.json";
        if (fs::is_regular_file(status_path)) {
            const Json status = parse_json(read_file(status_path), true);
            state = jstr(status, "lean_end_to_end") == "audited" ? "audited"
                    : jstr(status, "external_terminal") == "screened" ? "screened"
                                                                      : "unclosed";
        }
        bit.emplace_back("status", Json::string(state));
        auto seconds_json = [](double value) {
            mpq_class q;
            mpq_set_d(q.get_mpq_t(), value);
            return Json::real(q);
        };
        bit.emplace_back("seconds", seconds_json(bit_seconds));
        if (fs::is_regular_file(status_path)) {
            const Json status = parse_json(read_file(status_path), true);
            double search_seconds = 0;
            if (const Json* steps = status.find("steps"))
                for (const auto& [_, value] : steps->members())
                    if (value.is_real()) search_seconds += value.as_real().get_d();
                    else if (value.is_int()) search_seconds += value.as_int().get_d();
            bit.emplace_back("search_seconds", seconds_json(search_seconds));
            for (const char* key : {"model", "cert_mode", "audit_theorem", "external_terminal"})
                if (const Json* value = status.find(key)) bit.emplace_back(key, *value);
            bit.emplace_back("lean_seconds", Json::null());
        } else {
            bit.emplace_back("search_seconds", Json::null());
            bit.emplace_back("lean_seconds", Json::null());
        }
        bit.emplace_back("out", Json::string((out / label).string()));
        bit.emplace_back("returncode", Json::integer(r.audited || (in.no_cert && r.screened) ? 0 : 2));
        bits.push_back(Json::object(std::move(bit)));
        if (!r.audited && !(in.no_cert && r.screened) && !in.keep_going) stopped = true;
    }

    const std::string good = in.no_cert ? "screened" : "audited";
    bool complete = true;
    for (const Json& bit : bits) {
        const std::string state = jstr(bit, "status");
        if (state != good) complete = false;
        if (state == "audited") ++outcome.audited;
    }
    outcome.complete = complete;
    outcome.bit_count = word.po_map.size();
    Json aggregate = Json::null();
    if (in.aggregate && !in.no_cert && complete) {
        emit::WordAggregateOptions wo;
        wo.aig = aig;
        wo.word_spec = in.word_spec;
        wo.runs = out;
        wo.out = out / "aggregate";
        wo.lean = in.lean;
        wo.lean_paths = in.lean_paths;
        wo.lean_build_graph = in.lean_build_graph;
        wo.python = in.python.string();
        wo.cpus = cpus;
        wo.lean_seconds = in.lean_seconds;
        const emit::WordAggregateResult r = emit::emit_word_aggregate(wo);
        const Json manifest = parse_json(read_file(r.manifest), true);
        // Interface v3 gives every bit its own AEAudit.Request.r_<raw>_<spec>
        // constant.  They live in modules with the same name, so a LEAN_PATH
        // containing all per-bit support directories can only expose one of
        // them.  Merge the request definitions into one module and put it first.
        const fs::path merged_support = out / "aggregate-ae-support";
        const fs::path first_support = out / ("Bit" + std::to_string(word.po_map.front().result_bit)) /
            "lean-audit" / "ae-support";
        if (fs::is_directory(first_support)) {
            fs::create_directories(merged_support);
            for (const auto& entry : fs::directory_iterator(first_support)) {
                if (entry.path().filename() == "AEAudit") continue;
                fs::copy(entry.path(), merged_support / entry.path().filename(),
                         fs::copy_options::recursive | fs::copy_options::overwrite_existing);
            }
        }
        fs::create_directories(merged_support / "AEAudit");
        if (fs::is_directory(first_support / "AEAudit"))
            for (const auto& entry : fs::directory_iterator(first_support / "AEAudit")) {
                if (entry.path().filename().string().starts_with("Request.")) continue;
                fs::copy_file(entry.path(), merged_support / "AEAudit" / entry.path().filename(),
                              fs::copy_options::overwrite_existing);
            }
        std::string requests = "import AEAudit.Semantics\n\nnamespace AEAudit.Request\n\n";
        for (const auto& entry : word.po_map) {
            const fs::path request = out / ("Bit" + std::to_string(entry.result_bit)) /
                "lean-audit" / "ae-support" / "AEAudit" / "Request.lean";
            const std::string text = read_file(request);
            const std::string begin_mark = "namespace AEAudit.Request";
            const std::string end_mark = "end AEAudit.Request";
            const std::size_t begin = text.find(begin_mark);
            const std::size_t end = text.rfind(end_mark);
            if (begin == std::string::npos || end == std::string::npos || end <= begin)
                throw std::runtime_error("malformed per-bit AEAudit.Request module");
            requests += text.substr(begin + begin_mark.size(), end - begin - begin_mark.size()) + "\n";
        }
        requests += "end AEAudit.Request\n";
        const fs::path request_source = merged_support / "AEAudit" / "Request.lean";
        write_file(request_source, requests);
        std::string lean_path;
        auto add_path = [&](const fs::path& path) {
            if (!lean_path.empty()) lean_path += ':';
            lean_path += fs::weakly_canonical(path).string();
        };
        for (const fs::path& path : in.lean_paths) add_path(path);
        if (fs::is_directory(first_support)) add_path(first_support);
        const int request_rc = run_command({fs::absolute(in.lean).string(), "-R", merged_support.string(), "-o",
                     (merged_support / "AEAudit" / "Request.olean").string(), request_source.string()},
                    out / "aggregate-request.log", 0, {{"LEAN_PATH", lean_path}});
        if (request_rc != 0) throw std::runtime_error("could not compile the merged AEAudit.Request module");
        std::vector<std::string> argv = {in.python.string(), in.lean_build_graph.string(),
                                         jstr(manifest, "entry"), "--roots"};
        // The aggregate manifest records the module root and the rebuilt oleans.
        for (const Json& root : manifest.at("roots").as_array()) argv.push_back(root.as_string());
        argv.push_back("--lean");
        argv.push_back(fs::absolute(in.lean).string());
        argv.push_back("--oleans");
        argv.push_back((out / "aggregate-oleans").string());
        argv.push_back("--logs");
        argv.push_back((out / "aggregate-logs").string());
        argv.push_back("--audit");
        argv.push_back(r.aggregate_theorem);
        argv.push_back("--jobs");
        argv.push_back("1");
        argv.push_back("--cpus");
        argv.push_back(std::to_string(cpus));
        argv.push_back("--seconds");
        argv.push_back(std::to_string(in.lean_seconds));
        argv.push_back("--lean-path");
        argv.push_back(fs::weakly_canonical(merged_support).string());
        for (const Json& dir : manifest.at("olean_dirs").as_array()) {
            argv.push_back("--lean-path");
            argv.push_back(dir.as_string());
        }
        for (const fs::path& path : in.lean_paths) {
            argv.push_back("--lean-path");
            argv.push_back(fs::weakly_canonical(path).string());
        }
        // The imported per-bit entries reference the trusted AEAudit canonical
        // semantics the independent auditor compiled into each bit's
        // ``lean-audit/ae-support`` snapshot (design §2/§3).
        for (const Json& bit : manifest.at("bits").as_array()) {
            const fs::path sup =
                out / bit.at("module_prefix").as_string() / "lean-audit" / "ae-support";
            if (fs::is_directory(sup)) {
                argv.push_back("--lean-path");
                argv.push_back(fs::weakly_canonical(sup).string());
            }
        }
        const int aggregate_rc = run_command(argv, out / "aggregate.log", 0, {});
        const fs::path index = out / "aggregate-logs" / "index.json";
        const bool audited = aggregate_rc == 0 && fs::is_regular_file(index) &&
                             parse_json(read_file(index), true).at("independently_audited").as_bool();
        std::vector<std::pair<std::string, Json>> agg;
        agg.emplace_back("status", Json::string(audited ? "audited" : "failed"));
        agg.emplace_back("theorem", Json::string(r.aggregate_theorem));
        agg.emplace_back("claim", Json::string(r.claim));
        agg.emplace_back("manifest", Json::string(r.manifest.string()));
        agg.emplace_back("returncode", Json::integer(aggregate_rc));
        aggregate = Json::object(std::move(agg));
        outcome.aggregate_audited = audited;
    }

    std::vector<std::pair<std::string, Json>> report;
    report.emplace_back("aig", Json::string(aig.string()));
    report.emplace_back("raw_sha256", Json::string(sha256_hex(read_file(aig))));
    report.emplace_back("word_sha256", Json::string(word.word_sha256()));
    report.emplace_back("claim", Json::string(word.claim()));
    report.emplace_back("full_word", Json::boolean(word.is_full_word()));
    report.emplace_back("result_width", Json::integer(static_cast<long long>(word.base.result_width)));
    report.emplace_back("bit_count", Json::integer(static_cast<long long>(word.po_map.size())));
    report.emplace_back("budget", Json::object({
        {"solver", Json::string(in.solver.string())}, {"model", Json::string(in.model)},
        {"solver_seconds", Json::integer(in.solver_seconds)}, {"lean_seconds", Json::integer(in.lean_seconds)},
        {"conflicts", Json::integer(in.conflicts)}, {"recovery_rounds", Json::integer(in.recovery_rounds)},
        {"cpus", Json::integer(cpus)}, {"cert_mode", Json::string(in.no_cert ? "none" : "lrat")}}));
    std::vector<std::pair<std::string, Json>> summary;
    for (const char* state : {"audited", "screened", "unclosed", "failed", "skipped"})
        summary.emplace_back(state, Json::integer(static_cast<long long>(
            std::count_if(bits.begin(), bits.end(), [&](const Json& bit) { return jstr(bit, "status") == state; }))));
    report.emplace_back("summary", Json::object(std::move(summary)));
    report.emplace_back("bits", Json::array(std::move(bits)));
    report.emplace_back("complete", Json::boolean(complete));
    report.emplace_back("aggregate", aggregate);
    const fs::path report_path = in.report.empty() ? (out / "word-report.json") : in.report;
    write_file(report_path, dump_json(Json::object(std::move(report))) + "\n");
    outcome.report = report_path;
    outcome.claim = word.claim();
    return outcome;
}

}  // namespace affinity_engine::detail::run
