// M5 P4 4.6: the whole-word aggregate (search/emit_word_aggregate.py port).
//
// Assembles a whole-word theorem from independently audited per-bit proofs.  The
// per-bit certificate chain (request -> saved status -> emitted manifest ->
// audited index -> imported olean) is bound to the requested WordSpec, the
// spec-dependent modules are regenerated from the requested spec and compared to
// the resolved sources byte for byte, and the imported proof is recompiled from
// those verified sources by the out-of-library auditor (lean_build_graph.py),
// exactly as the Python reference does.  A complete bijection yields word/wordMac
// (the modular wraparound result); a partial map yields conjunction only.
#include "affinity_engine/detail/emit.hpp"
#include "affinity_engine/detail/io.hpp"
#include "affinity_engine/detail/sha256.hpp"

#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <fcntl.h>
#include <map>
#include <regex>
#include <set>
#include <signal.h>
#include <sstream>
#include <stdexcept>
#include <string>
#include <sys/wait.h>
#include <thread>
#include <unistd.h>
#include <vector>

namespace affinity_engine::detail::emit {
namespace {

using spec::BitSource;
using spec::InputSpec;
using spec::Operand;
using spec::WordSpec;

constexpr const char* kEnd2End = "End2End";

// Names the generated aggregate resolves relative to its own namespace or
// through the opened foundation namespaces.  Rewriting them to their absolute
// ``_root_`` names makes the reference immune to same-suffix shadowing.
const char* const kDirectivePrefixes[] = {"import ", "open ", "namespace ", "end ", "set_option "};

const char* const kAggregateNamespaceGuard =
    "open Lean Elab Command in\n"
    "def aeGuardAggregateNamespace (root : Name) (expected : List Name) : CommandElabM Unit := do\n"
    "  let env \u2190 getEnv\n"
    "  let mut foreign : List Name := []\n"
    "  for (n, _) in env.constants.toList do\n"
    "    if root.isPrefixOf n then\n"
    "      unless expected.any (fun b => b.isPrefixOf n) do\n"
    "        foreign := n :: foreign\n"
    "  unless foreign.isEmpty do\n"
    "    throwError m!\"AE_AGGREGATE_NAMESPACE_SHADOW foreign declaration(s) under {root}: "
    "{foreign}\"\n";

std::string joinstr(const std::vector<std::string>& items, const std::string& sep) {
    std::string out;
    for (std::size_t i = 0; i < items.size(); ++i) {
        if (i) out += sep;
        out += items[i];
    }
    return out;
}

std::string jstr(const Json& j, const char* key) {
    const Json* p = j.find(key);
    return (p && p->is_string()) ? p->as_string() : std::string();
}

long long jint(const Json& j, const char* key) {
    const Json* p = j.find(key);
    return (p && p->is_int()) ? p->as_int().get_si() : 0;
}

bool jbool(const Json& j, const char* key) {
    const Json* p = j.find(key);
    return p && p->is_bool() && p->as_bool();
}

std::string json_string_escape(const std::string& value) {
    std::string out = "\"";
    for (unsigned char c : value) {
        switch (c) {
            case '"': out += "\\\""; break;
            case '\\': out += "\\\\"; break;
            case '\b': out += "\\b"; break;
            case '\f': out += "\\f"; break;
            case '\n': out += "\\n"; break;
            case '\r': out += "\\r"; break;
            case '\t': out += "\\t"; break;
            default:
                if (c < 0x20) {
                    char buf[8];
                    std::snprintf(buf, sizeof(buf), "\\u%04x", c);
                    out += buf;
                } else if (c < 0x80) {
                    out += static_cast<char>(c);
                } else {
                    char buf[8];
                    std::snprintf(buf, sizeof(buf), "\\u%04x", c);
                    out += buf;
                }
        }
    }
    out += "\"";
    return out;
}

// Python ``json.dumps(obj, indent=2)`` (insertion order, ensure_ascii=True).
std::string json_pretty(const Json& value, int level) {
    const std::string indent(static_cast<std::size_t>(level) * 2, ' ');
    const std::string inner(static_cast<std::size_t>(level + 1) * 2, ' ');
    switch (value.kind()) {
        case Json::Kind::Null: return "null";
        case Json::Kind::Bool: return value.as_bool() ? "true" : "false";
        case Json::Kind::Int: return value.as_int().get_str();
        case Json::Kind::Real: return value.as_real().get_str();
        case Json::Kind::String: return json_string_escape(value.as_string());
        case Json::Kind::Array: {
            const auto& items = value.as_array();
            if (items.empty()) return "[]";
            std::vector<std::string> parts;
            for (const Json& item : items) parts.push_back(inner + json_pretty(item, level + 1));
            return "[\n" + joinstr(parts, ",\n") + "\n" + indent + "]";
        }
        case Json::Kind::Object: {
            const auto& members = value.members();
            if (members.empty()) return "{}";
            std::vector<std::string> parts;
            for (const auto& [key, item] : members)
                parts.push_back(inner + json_string_escape(key) + ": " + json_pretty(item, level + 1));
            return "{\n" + joinstr(parts, ",\n") + "\n" + indent + "}";
        }
    }
    return "null";
}

std::string root_qualify(const std::string& text) {
    struct Sub {
        std::regex pattern;
        std::string replacement;
    };
    static const std::vector<Sub> subs = {
        {std::regex("\\bOption\\.some\\.inj\\b"), "_root_.Option.some.inj"},
        {std::regex("\\bAig\\.denote_zero\\b"), "_root_.PacSat.Aig.denote_zero"},
        {std::regex("\\bAig\\.denote_one\\b"), "_root_.PacSat.Aig.denote_one"},
        {std::regex("\\bList\\.map_cons\\b"), "_root_.List.map_cons"},
        {std::regex("\\bList\\.map_nil\\b"), "_root_.List.map_nil"},
        {std::regex("\\bList\\.cons\\.inj\\b"), "_root_.List.cons.inj"},
        {std::regex("\\bList\\.getD_cons_zero\\b"), "_root_.List.getD_cons_zero"},
        {std::regex("\\bList\\.getD_cons_succ\\b"), "_root_.List.getD_cons_succ"},
        {std::regex("\\bif_true\\b"), "_root_.if_true"},
        {std::regex("\\bif_false\\b"), "_root_.if_false"},
        {std::regex("\\bmod_pow_eq_wordOfBits\\b"),
         "_root_.AffinityEngine.WordAggregation.mod_pow_eq_wordOfBits"},
        {std::regex("\\boutputWord\\b"), "_root_.AffinityEngine.WordAggregation.outputWord"},
        {std::regex("\\baigEq_sound\\b"), "_root_.PacSat.aigEq_sound"},
        {std::regex("\\bReqSource\\.source\\b"), "_root_.AffinityEngine.ReqSource.source"},
    };
    std::vector<std::string> out;
    std::istringstream stream(text);
    std::string line;
    while (std::getline(stream, line)) {
        std::size_t start = 0;
        while (start < line.size() && std::isspace(static_cast<unsigned char>(line[start]))) ++start;
        const std::string stripped = line.substr(start);
        bool skip = stripped.rfind("--", 0) == 0;
        for (const char* directive : kDirectivePrefixes)
            if (stripped.rfind(directive, 0) == 0) { skip = true; break; }
        if (!skip) {
            std::size_t pos = 0;
            const std::string from = "AffinityEngine.";
            const std::string to = "_root_.AffinityEngine.";
            while ((pos = line.find(from, pos)) != std::string::npos) {
                line.replace(pos, from.size(), to);
                pos += to.size();
            }
            for (const Sub& sub : subs) line = std::regex_replace(line, sub.pattern, sub.replacement);
        }
        out.push_back(line);
    }
    std::string result = joinstr(out, "\n");
    if (!text.empty() && text.back() == '\n') result += "\n";
    return result;
}

// ---- evidence binding helpers -----------------------------------------------

std::string module_path_of(const std::string& name) {
    std::string rel;
    std::string part;
    std::istringstream stream(name);
    bool first = true;
    while (std::getline(stream, part, '.')) {
        if (!first) rel += "/";
        rel += part;
        first = false;
    }
    return rel + ".lean";
}

struct BitMeta {
    std::string model;
    bool swap{false};
    std::vector<long> math_sign;
};

BitMeta bit_meta(const fs::path& run_dir) {
    const fs::path path = run_dir / "search" / "frontier" / "summary.json";
    if (!fs::is_regular_file(path))
        throw std::runtime_error(run_dir.string() +
                                 ": no search summary; cannot bind the search model metadata");
    const Json summary = parse_json(read_file(path), true);
    const std::string model = jstr(summary, "model");
    static const std::set<std::string> models = {"radix8", "radix4", "radix2", "simple"};
    if (!models.count(model))
        throw std::runtime_error(run_dir.string() + ": missing or unknown search model " + model);
    BitMeta meta;
    meta.model = model;
    meta.swap = jbool(summary, "swap_operands");
    if (const Json* rows = summary.find("math_sign_rows"); rows && rows->is_array())
        for (const Json& value : rows->as_array()) meta.math_sign.push_back(value.as_int().get_si());
    return meta;
}

std::string operand_signature(const Json& spec_obj) {
    std::vector<std::pair<std::string, Json>> kept;
    for (const auto& [key, value] : spec_obj.members())
        if (key != "result_bit" && key != "output_index") kept.emplace_back(key, value);
    return Json::object(std::move(kept)).canonical_dump();
}

std::pair<fs::path, Json> find_manifest(const fs::path& run_dir, const std::string& prefix) {
    if (!fs::exists(run_dir))
        throw std::runtime_error("no End2End manifest for " + prefix + " under " + run_dir.string());
    std::vector<fs::path> paths;
    for (fs::recursive_directory_iterator it(run_dir), end; it != end; ++it)
        if (it->is_regular_file() && it->path().filename() == "build-manifest.json")
            paths.push_back(it->path());
    std::sort(paths.begin(), paths.end());
    const std::string want = "AffinityEngine." + prefix + ".End2End.";
    for (const fs::path& path : paths) {
        Json manifest;
        try {
            manifest = parse_json(read_file(path), true);
        } catch (const std::exception&) {
            continue;
        }
        if (manifest.is_object() && jstr(manifest, "audit_theorem").rfind(want, 0) == 0)
            return {path, manifest};
    }
    throw std::runtime_error("no End2End manifest for " + prefix + " under " + run_dir.string());
}

std::string module_name_of_entry(const fs::path& entry_in, const std::vector<fs::path>& roots) {
    const fs::path entry = fs::weakly_canonical(entry_in);
    for (const fs::path& root_in : roots) {
        const fs::path root = fs::weakly_canonical(root_in);
        auto e = entry.begin();
        auto r = root.begin();
        bool inside = true;
        for (; r != root.end(); ++r, ++e) {
            if (e == entry.end() || *e != *r) { inside = false; break; }
        }
        if (!inside) continue;
        fs::path rel = entry.lexically_relative(root);
        rel.replace_extension();
        std::string name;
        for (const auto& part : rel) name += (name.empty() ? "" : ".") + part.string();
        return name;
    }
    throw std::runtime_error(entry.string() + " is outside the manifest roots");
}

fs::path make_temp_dir() {
    std::string templ = "/tmp/ae-regen-XXXXXX";
    std::vector<char> buffer(templ.begin(), templ.end());
    buffer.push_back('\0');
    if (::mkdtemp(buffer.data()) == nullptr)
        throw std::runtime_error("could not create a temporary directory");
    return fs::path(buffer.data());
}

std::map<std::string, std::string> bind_imported_sources(const fs::path& run_dir,
                                                         const std::string& prefix,
                                                         const InputSpec& per, const BitMeta& meta,
                                                         const Json& audit,
                                                         const std::vector<fs::path>& roots) {
    const fs::path ar = run_dir / "search" / "frontier" / "augmented.aig";
    const fs::path ir = run_dir / "proof-source" / prefix / "arithmetic-rows.json";
    if (!fs::is_regular_file(ar))
        throw std::runtime_error(prefix + ": the saved search evidence augmented.aig is missing; "
                                 "refusing to bind the imported proof to the requested word spec");
    if (!fs::is_regular_file(ir))
        throw std::runtime_error(prefix + ": the saved search evidence arithmetic-rows.json is "
                                 "missing; refusing to bind the imported proof to the requested word spec");
    const fs::path tmp = make_temp_dir();
    struct Cleanup {
        fs::path path;
        ~Cleanup() { std::error_code ec; fs::remove_all(path, ec); }
    } cleanup{tmp};
    const fs::path d = prefixed_dir(tmp, prefix);
    const fs::path spec_file = d / "input-spec.json";
    write_file(spec_file, per.canonical_json() + "\n");
    // The audited reference for the alias/row modules: the recorded certificate
    // compiled ``FreshRows`` from the resolved row directory (``emit_row_aliases``
    // bakes that directory into every ``include_str``), so the regeneration must
    // name the same directory to reproduce the sources byte for byte.  Resolving
    // it through the manifest roots (not a fixed ``proof-source/rows`` path)
    // keeps the same source-root-shadowing guarantee as the other modules.
    const fs::path audited_rows = find_source(module_name("FreshRows", prefix), roots);
    if (audited_rows.empty())
        throw std::runtime_error(prefix + ": the audited FreshRows source is not present under the "
                                 "manifest roots");
    const fs::path reference_base = audited_rows.parent_path();
    emit_booth_math(ar, ir, d, per, "FreshRawInput", "F", meta.model, meta.math_sign, meta.swap,
                    prefix);
    emit_math_join(per, d / "InputSpec.lean", "FreshRawInput", per.result_bit, meta.model, meta.swap,
                   prefix);
    // Regenerate the per-row alias modules (they carry the signed Booth row
    // evidence) so ``combine_row_modules`` can rebuild ``FreshRows``; the previous
    // code skipped this and ``combine_row_modules`` then refused the missing
    // ``FreshAlias{j}`` modules ("cannot combine incomplete FreshAlias/FreshRow
    // modules").  The reference base keeps the generated evidence references
    // pointing at the audited directory.
    emit_row_aliases(ir, ar, tmp, "", "FreshRawInput", "F", prefix, reference_base);
    std::size_t row_count = 0;
    for (const auto& entry : fs::directory_iterator(d)) {
        const std::string name = entry.path().filename().string();
        if (name.starts_with("FreshRow") && name.ends_with(".lean")) ++row_count;
    }
    combine_row_modules(d, d / "InputSpec.lean", row_count, prefix);
    std::vector<std::string> modules = {"FreshWord", "FreshRows", "InputSpec"};

    const Json artifacts =
        audit.find("proof_artifacts") ? audit.at("proof_artifacts") : Json::object({});
    std::map<std::string, std::string> expected;
    for (const std::string& name : modules) {
        const std::string digest = sha256_hex(read_file(d / (name + ".lean")));
        const std::string module = prefix + "." + name;
        const fs::path disk = find_source(module, roots);
        if (disk.empty())
            throw std::runtime_error(prefix + ": the audited spec module " + module +
                                     " is not present under the manifest roots");
        if (sha256_hex(read_file(disk)) != digest)
            throw std::runtime_error(prefix + ": the resolved audited " + name + " source " +
                                     disk.string() +
                                     " was built for a different specification than the requested "
                                     "word spec");
        const Json* record = artifacts.is_object() ? artifacts.find(module) : nullptr;
        if (record == nullptr)
            throw std::runtime_error(prefix + ": the audit index does not cover the spec module " +
                                     name);
        if (jstr(*record, "source_sha256") != digest)
            throw std::runtime_error(prefix + ": the audited " + name +
                                     " source was built for a different specification than the "
                                     "requested word spec");
        expected[name] = digest;
    }
    return expected;
}

void check_rebuilt_sources(const std::string& prefix, const Json& rebuild,
                           const std::map<std::string, std::string>& expected) {
    const Json* artifacts = rebuild.find("proof_artifacts");
    for (const auto& [name, digest] : expected) {
        const std::string module = prefix + "." + name;
        const Json* record = artifacts ? artifacts->find(module) : nullptr;
        if (record == nullptr || !record->find("status") ||
            record->at("status").as_string() != "pass" || !record->find("source_sha256") ||
            record->at("source_sha256").as_string() != digest)
            throw std::runtime_error(prefix + ": the rebuilt proof compiled a different " + name +
                                     " source than the verified requested specification");
    }
}

std::string shell_quote(const std::string& value) {
    std::string out = "'";
    for (char c : value) out += (c == '\'') ? "'\\''" : std::string(1, c);
    out += "'";
    return out;
}

int run_command(const std::vector<std::string>& argv, const fs::path& log_path, int timeout_seconds) {
    std::string command;
    for (std::size_t i = 0; i < argv.size(); ++i) {
        if (i) command += ' ';
        command += shell_quote(argv[i]);
    }
    const int fd = ::open(log_path.c_str(), O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (fd < 0) throw std::runtime_error("cannot open audit log " + log_path.string());
    const pid_t pid = ::fork();
    if (pid < 0) {
        ::close(fd);
        throw std::runtime_error("fork failed");
    }
    if (pid == 0) {
        ::dup2(fd, 1);
        ::dup2(fd, 2);
        ::close(fd);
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

struct BitEvidence {
    fs::path manifest_path;
    Json manifest;
    std::map<std::string, std::string> expected;
};

BitEvidence verify_bit_evidence(const fs::path& run_dir, const std::string& prefix,
                                const InputSpec& per, const std::string& raw_sha,
                                const BitMeta& meta) {
    const fs::path status_path = run_dir / "status.json";
    if (!fs::is_regular_file(status_path))
        throw std::runtime_error(prefix + ": no status.json under " + run_dir.string());
    const Json status = parse_json(read_file(status_path), true);
    if (jstr(status, "lean_end_to_end") != "audited")
        throw std::runtime_error(prefix + ": not audited (" + jstr(status, "lean_end_to_end") + ")");
    if (jstr(status, "raw_sha256") != raw_sha)
        throw std::runtime_error(prefix + ": raw_sha256 disagrees with the aggregate AIG");
    if (status.find("spec") == nullptr)
        throw std::runtime_error(prefix + ": the status carries no saved specification");
    const InputSpec status_spec = spec::input_spec_from_obj(status.at("spec"));
    if (status_spec.canonical_json() != per.canonical_json())
        throw std::runtime_error(prefix + ": status.spec disagrees with the word spec");
    if (status_spec.spec_sha256() != per.spec_sha256())
        throw std::runtime_error(prefix + ": status.spec re-hash disagrees with the word spec");
    if (status_spec.spec_version != per.spec_version)
        throw std::runtime_error(prefix + ": status.spec version disagrees with the word spec");
    if (jstr(status, "spec_sha256") != per.spec_sha256())
        throw std::runtime_error(prefix + ": spec_sha256 disagrees with the word spec");
    if (jint(status, "spec_version") != per.spec_version)
        throw std::runtime_error(prefix + ": spec_version disagrees with the word spec");
    auto [manifest_path, manifest] = find_manifest(run_dir, prefix);
    if (jstr(manifest, "audit_theorem") != jstr(status, "audit_theorem"))
        throw std::runtime_error(prefix + ": manifest and status theorem names disagree");
    for (const char* field : {"raw_sha256", "spec_sha256", "spec_version"}) {
        if (manifest.find(field) != nullptr) {
            const Json* want = status.find(field);
            const std::string lhs = manifest.at(field).canonical_dump();
            const std::string rhs = want ? want->canonical_dump() : std::string("null");
            if (lhs != rhs)
                throw std::runtime_error(prefix + ": manifest " + field +
                                         " disagrees with the status");
        }
    }
    if (jstr(manifest, "status") != "sources_generated_not_audited")
        throw std::runtime_error(prefix + ": the manifest is not a freshly generated source index");
    if (jstr(manifest, "entry").empty() || manifest.find("roots") == nullptr ||
        !manifest.at("roots").is_array() || manifest.at("roots").as_array().empty())
        throw std::runtime_error(prefix + ": the manifest has no entry/roots");
    const fs::path entry = fs::path(jstr(manifest, "entry"));
    if (!fs::is_regular_file(entry))
        throw std::runtime_error(prefix + ": the manifest entry " + entry.string() + " is missing");
    std::vector<fs::path> roots;
    for (const Json& root : manifest.at("roots").as_array()) roots.emplace_back(root.as_string());
    const std::string entry_module = module_name_of_entry(entry, roots);
    const std::string theorem = jstr(status, "audit_theorem");
    if (theorem.rfind("AffinityEngine." + entry_module + ".", 0) != 0)
        throw std::runtime_error(prefix + ": the audited theorem " + theorem +
                                 " does not belong to " + entry_module);
    if (jstr(status, "lean_audit").empty())
        throw std::runtime_error(prefix + ": the status carries no audit index path");
    const fs::path audit_path = fs::path(jstr(status, "lean_audit"));
    if (!fs::is_regular_file(audit_path))
        throw std::runtime_error(prefix + ": the audit index " + audit_path.string() + " is missing");
    const Json audit = parse_json(read_file(audit_path), true);
    if (!jbool(audit, "independently_audited"))
        throw std::runtime_error(prefix + ": the audit index is not independently audited");
    if (jstr(audit, "entry") != entry_module)
        throw std::runtime_error(prefix + ": the audit index entry disagrees with the manifest");
    const Json* artifact = audit.find("proof_artifacts")
                               ? audit.at("proof_artifacts").find(entry_module)
                               : nullptr;
    if (artifact == nullptr || jstr(*artifact, "status") != "pass")
        throw std::runtime_error(prefix + ": the audit index did not pass the entry module " +
                                 entry_module);
    if (!artifact->find("source_sha256") ||
        artifact->at("source_sha256").as_string() != sha256_hex(read_file(entry)))
        throw std::runtime_error(prefix + ": the audited source differs from the proof source on disk");
    // M5 design §3.5: the per-bit entry is audited by the out-of-library
    // ``ae-audit`` (interface v3), which compiles the generated graph into its
    // own exclusive object directory ``<audit out>/ae-oleans`` -- not under a
    // legacy ``oleans`` directory.
    const fs::path olean =
        run_dir / "lean-audit" / "ae-oleans" /
        fs::path(module_path_of(entry_module)).replace_extension(".olean");
    if (!fs::is_regular_file(olean))
        throw std::runtime_error(prefix + ": the audited olean " + olean.string() + " is missing");
    const std::string recorded_olean = jstr(*artifact, "olean_sha256");
    if (recorded_olean.empty())
        throw std::runtime_error(prefix + ": the audit index did not record the compiled olean hash");
    if (sha256_hex(read_file(olean)) != recorded_olean)
        throw std::runtime_error(prefix +
                                 ": the compiled olean on disk is not the one the audit index recorded");
    BitEvidence evidence;
    evidence.manifest_path = manifest_path;
    evidence.manifest = manifest;
    evidence.expected = bind_imported_sources(run_dir, prefix, per, meta, audit, roots);
    return evidence;
}

struct RebuildResult {
    fs::path oleans;
    Json index;
};

RebuildResult rebuild_bit_proof(const std::string& prefix, const Json& manifest,
                                const fs::path& run_dir, const fs::path& out_root, const fs::path& lean,
                                const std::vector<fs::path>& lean_paths,
                                const fs::path& lean_build_graph, const std::string& python,
                                int cpus, int seconds) {
    if (lean.empty())
        throw std::runtime_error(prefix + ": no Lean executable supplied; cannot rebuild the "
                                 "imported proof from the verified sources");
    const fs::path entry = fs::weakly_canonical(fs::path(jstr(manifest, "entry")));
    const fs::path oleans = out_root / "rebuild-oleans" / prefix;
    const fs::path logs = out_root / "rebuild-logs" / prefix;
    std::vector<std::string> argv = {python, lean_build_graph.string(), entry.string(), "--roots"};
    for (const Json& root : manifest.at("roots").as_array()) argv.push_back(root.as_string());
    argv.push_back("--lean");
    // ``absolute`` (not ``weakly_canonical``): elan dispatches by executable
    // name, so the ``lean`` symlink must be preserved (lean_build_graph.py).
    argv.push_back(fs::absolute(lean).string());
    argv.push_back("--oleans");
    argv.push_back(oleans.string());
    argv.push_back("--logs");
    argv.push_back(logs.string());
    argv.push_back("--audit");
    argv.push_back(jstr(manifest, "audit_theorem"));
    argv.push_back("--jobs");
    argv.push_back("1");
    argv.push_back("--cpus");
    argv.push_back(std::to_string(cpus));
    argv.push_back("--seconds");
    argv.push_back(std::to_string(seconds));
    for (const fs::path& path : lean_paths) {
        argv.push_back("--lean-path");
        argv.push_back(fs::weakly_canonical(path).string());
    }
    // M5 design §2/§3: the generated proof sources import the trusted
    // ``AEAudit`` canonical semantics and the fixed arithmetic support, which
    // the independent auditor compiled into its own ``ae-support`` snapshot.
    // The v3 entry cannot rebuild without these on LEAN_PATH (D6 audit §3.4).
    const fs::path ae_support = run_dir / "lean-audit" / "ae-support";
    if (fs::is_directory(ae_support)) {
        argv.push_back("--lean-path");
        argv.push_back(fs::weakly_canonical(ae_support).string());
    }
    fs::create_directories(logs);
    if (run_command(argv, logs / "rebuild.log", 0) != 0)
        throw std::runtime_error(prefix + ": rebuilding the imported proof from the verified "
                                 "sources did not audit (the imported certificate disagrees with "
                                 "the requested specification)");
    const fs::path index = logs / "index.json";
    if (!fs::is_regular_file(index))
        throw std::runtime_error(prefix + ": the rebuilt proof wrote no audit index");
    const Json rebuild = parse_json(read_file(index), true);
    if (!jbool(rebuild, "independently_audited"))
        throw std::runtime_error(prefix + ": the proof rebuilt from the verified sources was not "
                                 "independently audited");
    return {oleans, rebuild};
}

std::string generate_request_spec(const fs::path& out_root, const std::string& ref,
                                  const InputSpec& per, const std::string& model, bool swap) {
    const fs::path target = dest(out_root / "ReqSpec", "ReqInputSpec", ref);
    const fs::path spec_file = fs::path(target).replace_extension(".spec.json");
    write_file(spec_file, per.canonical_json() + "\n");
    emit_math_join(per, target, "FreshRawInput", per.result_bit, model, swap, ref);
    // The per-bit proof compiled its row modules through the combined
    // ``FreshRows`` module (``prepare_lean`` -> ``combine_row_modules``), so the
    // individual ``FreshRow{j}`` oleans are not part of the rebuilt graph the
    // aggregate imports.  Mirror the combined import here as well, or the freshly
    // emitted request-spec module cannot resolve the shared row definitions.
    std::istringstream input(read_file(target));
    std::string line, text;
    bool inserted = false;
    const std::string row_prefix = "import " + ref + ".FreshRow";
    while (std::getline(input, line)) {
        if (line.rfind(row_prefix, 0) == 0) {
            if (!inserted) {
                text += "import " + ref + ".FreshRows\n";
                inserted = true;
            }
            continue;
        }
        text += line + "\n";
    }
    write_file(target, text);
    return "ReqSpec." + ref + ".ReqInputSpec";
}

std::string generate_request_source(const fs::path& out_root, const fs::path& aig) {
    const fs::path hex_path = out_root / "ReqSource.hex";
    write_file(hex_path, hex_encode(read_file(aig)));
    const fs::path target = out_root / "ReqSource.lean";
    const std::string source =
        "import PacSat.Aiger\n"
        "namespace AffinityEngine.ReqSource\n"
        "opaque source : _root_.PacSat.Aig := _root_.PacSat.fromFile (include_str \"" +
        hex_path.string() + "\") #[] #[]\n"
        "end AffinityEngine.ReqSource\n";
    write_file(target, source);
    return "ReqSource";
}

// ---- Lean theorem fragments -------------------------------------------------

std::vector<std::string> pi_facts(const std::string& prefix, const std::vector<Lit>& literals) {
    std::vector<std::string> out;
    for (Lit literal : literals)
        if (literal > 1)
            out.push_back("AffinityEngine." + prefix + ".FreshWord.pi i " +
                          std::to_string(literal) + " (by decide) (by decide) (by decide)");
    return out;
}

const char* const kReadGetdCongr =
    "private theorem read_getD_congr (f g : Nat \u2192 Bool) (ls : List Nat)\n"
    "    (hm : ls.map f = ls.map g) (h0 : f 0 = g 0) :\n"
    "    \u2200 k, f (ls.getD k 0) = g (ls.getD k 0) := by\n"
    "  induction ls with\n"
    "  | nil => intro k; simpa using h0\n"
    "  | cons l ls ih =>\n"
    "    have hp : f l = g l \u2227 ls.map f = ls.map g := List.cons.inj hm\n"
    "    intro k\n"
    "    cases k with\n"
    "    | zero => simpa only [List.getD_cons_zero] using hp.1\n"
    "    | succ k => simpa only [List.getD_cons_succ] using ih hp.2 k\n";

std::string ref_equality(const std::string& prefix, const std::string& ref,
                         const std::string& top_ref, const InputSpec& sp,
                         const std::string& ref_leaf) {
    std::vector<std::string> names = {"product"};
    if (top_ref == "result") names.push_back("addend");
    std::vector<std::string> unfold = {"AffinityEngine." + prefix + ".InputSpec." + top_ref,
                                       "AffinityEngine." + ref + "." + ref_leaf + "." + top_ref};
    for (const std::string& name : names) {
        unfold.push_back("AffinityEngine." + prefix + ".InputSpec." + name);
        unfold.push_back("AffinityEngine." + ref + "." + ref_leaf + "." + name);
    }
    bool sparse = false;
    for (const Operand* op : sp.operands()) {
        if (!operand_is_contiguous(*op)) sparse = true;
        for (const auto& bit : op->bits)
            if (bit.kind == BitSource::Kind::Const) sparse = true;
    }
    if (!sparse) {
        unfold.push_back("AffinityEngine." + prefix + ".FreshWord.inputNat");
        unfold.push_back("AffinityEngine." + ref + ".FreshWord.inputNat");
        return "private theorem refEq" + prefix + " (i : Nat \u2192 Bool) :\n"
               "    AffinityEngine." + prefix + ".InputSpec." + top_ref + " i = "
               "AffinityEngine." + ref + "." + ref_leaf + "." + top_ref + " i := by\n"
               "  simp only [" + joinstr(unfold, ", ") + "]\n";
    }
    std::set<Lit> literal_set;
    for (const Operand* op : sp.operands())
        for (Lit literal : operand_literals(*op))
            if (literal > 1) literal_set.insert(literal);
    std::vector<Lit> literals(literal_set.begin(), literal_set.end());
    const std::vector<std::pair<std::string, std::string>> leaves = {{prefix, "InputSpec"},
                                                                     {ref, ref_leaf}};
    for (const auto& [p, leaf] : leaves) {
        unfold.push_back("AffinityEngine." + p + ".FreshWord.wordOf");
        unfold.push_back("AffinityEngine." + p + ".FreshWord.inputNat");
        if (sp.c.has_value()) unfold.push_back("AffinityEngine." + p + "." + leaf + ".cNat");
    }
    std::vector<std::string> body = unfold;
    for (const char* shared : {"AffinityEngine.FreshBoothBase.wh", "AffinityEngine.FreshBoothBase.val",
                               "Aig.denote_zero", "Aig.denote_one", "List.map_cons", "List.map_nil"})
        body.push_back(shared);
    for (const std::string& p : {prefix, ref})
        for (Lit literal : literals)
            body.push_back("AffinityEngine." + p + ".FreshWord.pi i " + std::to_string(literal) +
                           " (by decide) (by decide) (by decide)");
    const std::string finish = sp.c.has_value() ? "  ring\n" : "  try ring\n";
    return "private theorem refEq" + prefix + " (i : Nat \u2192 Bool) :\n"
           "    AffinityEngine." + prefix + ".InputSpec." + top_ref + " i = "
           "AffinityEngine." + ref + "." + ref_leaf + "." + top_ref + " i := by\n"
           "  simp only [\n    " + joinstr(body, ",\n    ") + "]\n" + finish;
}

std::vector<Lit> sorted_operand_literals(const InputSpec& sp) {
    std::set<Lit> literal_set;
    for (const Operand* op : sp.operands())
        for (Lit literal : operand_literals(*op))
            if (literal > 1) literal_set.insert(literal);
    return std::vector<Lit>(literal_set.begin(), literal_set.end());
}

std::string signed_aInput_eq(const std::string& prefix, const std::string& ref, const InputSpec& sp,
                             bool swap) {
    const auto [recoder_ptr, data_ptr] = operand_roles(sp, swap);
    const Operand& recoder = *recoder_ptr;
    const long nr = static_cast<long>(recoder.width);
    if (operand_is_contiguous(recoder)) {
        return "private theorem aInputEq" + prefix + " (i : Nat \u2192 Bool) :\n"
               "    AffinityEngine." + prefix + ".FreshWord.aInput i = "
               "AffinityEngine." + ref + ".FreshWord.aInput i := by\n"
               "  funext k\n"
               "  simp only [AffinityEngine." + prefix + ".FreshWord.aInput, "
               "AffinityEngine." + ref + ".FreshWord.aInput]\n"
               "  split_ifs <;> rfl\n";
    }
    std::vector<Lit> literals = sorted_operand_literals(sp);
    std::vector<std::string> facts = pi_facts(prefix, literals);
    for (const std::string& fact : pi_facts(ref, literals)) facts.push_back(fact);
    const std::string fact_list = joinstr(facts, ",\n      ");
    const std::string p = "AffinityEngine." + prefix + ".FreshWord";
    const std::string r = "AffinityEngine." + ref + ".FreshWord";
    std::string tail;
    if (recoder.signed_) {
        tail = "  funext k\n"
               "  by_cases hk : k < " + std::to_string(nr) + "\n"
               "  \u00b7 simp only [" + p + ".aInput, " + r + ".aInput, hk, if_true]\n"
               "    rw [hrec]\n"
               "    exact hd k\n"
               "  \u00b7 simp only [" + p + ".aInput, " + r + ".aInput, hk, if_false]\n"
               "    rw [hrec]\n"
               "    exact hd (" + std::to_string(nr) + " - 1)\n";
    } else {
        tail = "  funext k\n"
               "  simp only [" + p + ".aInput, " + r + ".aInput]\n"
               "  rw [hrec]\n"
               "  exact hd k\n";
    }
    return "private theorem aInputEq" + prefix + " (i : Nat \u2192 Bool) :\n"
           "    " + p + ".aInput i = " + r + ".aInput i := by\n"
           "  have hrec : " + r + ".recoderLits = " + p + ".recoderLits := by decide\n"
           "  have hm : " + p + ".recoderLits.map (" + p + ".F.denote i) = "
           + p + ".recoderLits.map (" + r + ".F.denote i) := by\n"
           "    simp only [" + p + ".recoderLits, List.map_cons, List.map_nil,\n"
           "      Aig.denote_zero, Aig.denote_one,\n      " + fact_list + "]\n"
           "  have hd := read_getD_congr _ _ " + p + ".recoderLits hm "
           "(by simp only [Aig.denote_zero])\n" + tail;
}

std::string signed_ref_equality(const std::string& prefix, const std::string& ref,
                                const InputSpec& sp, const std::string& model, bool swap,
                                bool with_addend, const std::string& top_ref,
                                const std::string& ref_leaf) {
    const auto [recoder_ptr, data_ptr] = operand_roles(sp, swap);
    (void)data_ptr;
    const bool sparse = !operand_is_contiguous(*recoder_ptr);
    const std::vector<std::string> kinds = row_kinds(model, sp, swap);
    std::optional<long> corr_data;
    for (std::size_t i = 0; i < kinds.size(); ++i)
        if (kinds[i] == "corr_data") corr_data = static_cast<long>(i);
    const bool ab_signed = sp.a.signed_ || sp.b.signed_;
    std::vector<Lit> literals = sorted_operand_literals(sp);
    std::vector<std::string> opens, unfolds, pi;
    const std::vector<std::pair<std::string, std::string>> leaves = {{prefix, "InputSpec"},
                                                                     {ref, ref_leaf}};
    for (const auto& [p, leaf] : leaves) {
        opens.push_back("AffinityEngine." + p + "." + leaf + "." + top_ref);
        opens.push_back("AffinityEngine." + p + "." + leaf + ".resultS");
        opens.push_back("AffinityEngine." + p + "." + leaf + ".productS");
        opens.push_back("AffinityEngine." + p + ".FreshWord.w1");
        if (ab_signed) opens.push_back("AffinityEngine." + p + ".FreshWord.wRec");
        if (corr_data) {
            opens.push_back("AffinityEngine." + p + ".FreshRow" + std::to_string(*corr_data) +
                            ".control");
            opens.push_back("AffinityEngine." + p + ".FreshRow" + std::to_string(*corr_data) +
                            ".ctlLit");
        }
        if (with_addend) {
            opens.push_back("AffinityEngine." + p + "." + leaf + ".addendS");
            opens.push_back("AffinityEngine." + p + "." + leaf + ".cLinear");
            opens.push_back("AffinityEngine." + p + "." + leaf + ".cNat");
        }
        if (!sparse) unfolds.push_back("AffinityEngine." + p + ".FreshWord.aInput");
        for (Lit literal : literals)
            pi.push_back("AffinityEngine." + p + ".FreshWord.pi i " + std::to_string(literal) +
                         " (by decide) (by decide) (by decide)");
    }
    std::vector<std::string> body = opens;
    for (const char* shared : {"AffinityEngine.FiniteMux.QuadLit.read",
                               "AffinityEngine.SignedArithmetic.codeNeg",
                               "AffinityEngine.FreshBoothBase.wh", "AffinityEngine.FreshBoothBase.val",
                               "AffinityEngine.FreshBoothBase.bi", "Aig.denote_zero",
                               "Aig.denote_one", "List.map_cons", "List.map_nil"})
        body.push_back(shared);
    if (with_addend)
        for (const char* shared :
             {"AffinityEngine.LinearTrace.valuation", "AffinityEngine.LinearTrace.eval",
              "AffinityEngine.LinearTrace.wpSound", "AffinityEngine.LinearTrace.evalAppend",
              "AffinityEngine.FreshBoothBase.cols", "AffinityEngine.WeightedTraceGeneric.total",
              "AffinityEngine.WeightedTraceGeneric.weightAt"})
            body.push_back(shared);
    for (const std::string& item : pi) body.push_back(item);
    const std::string tail = sparse ? ("  rw [aInputEq" + prefix + " i]\n  all_goals ring\n")
                                    : ("  unfold " + joinstr(unfolds, " ") + "\n  ring\n");
    return "private theorem refEq" + prefix + " (i : Nat \u2192 Bool) :\n"
           "    AffinityEngine." + prefix + ".InputSpec." + top_ref + " i = "
           "AffinityEngine." + ref + "." + ref_leaf + "." + top_ref + " i := by\n"
           "  simp only [\n    " + joinstr(body, ",\n    ") + "]\n" + tail;
}

std::string req_equality(const std::string& ref, const InputSpec& sp, const std::string& model,
                         bool swap, bool with_addend, const std::string& top_ref) {
    std::vector<std::string> body;
    if (sp.any_signed()) {
        const std::vector<std::string> kinds = row_kinds(model, sp, swap);
        std::optional<long> corr_data;
        for (std::size_t i = 0; i < kinds.size(); ++i)
            if (kinds[i] == "corr_data") corr_data = static_cast<long>(i);
        const bool ab_signed = sp.a.signed_ || sp.b.signed_;
        std::vector<Lit> literals = sorted_operand_literals(sp);
        for (const std::string& leaf : {"InputSpec", "ReqInputSpec"}) {
            body.push_back("AffinityEngine." + ref + "." + leaf + "." + top_ref);
            body.push_back("AffinityEngine." + ref + "." + leaf + ".resultS");
            body.push_back("AffinityEngine." + ref + "." + leaf + ".productS");
            if (with_addend) {
                body.push_back("AffinityEngine." + ref + "." + leaf + ".addendS");
                body.push_back("AffinityEngine." + ref + "." + leaf + ".cLinear");
                body.push_back("AffinityEngine." + ref + "." + leaf + ".cNat");
            }
        }
        body.push_back("AffinityEngine." + ref + ".FreshWord.w1");
        if (ab_signed) body.push_back("AffinityEngine." + ref + ".FreshWord.wRec");
        if (corr_data) {
            body.push_back("AffinityEngine." + ref + ".FreshRow" + std::to_string(*corr_data) +
                           ".control");
            body.push_back("AffinityEngine." + ref + ".FreshRow" + std::to_string(*corr_data) +
                           ".ctlLit");
        }
        for (const char* shared : {"AffinityEngine.FiniteMux.QuadLit.read",
                                   "AffinityEngine.SignedArithmetic.codeNeg",
                                   "AffinityEngine.FreshBoothBase.wh",
                                   "AffinityEngine.FreshBoothBase.val",
                                   "AffinityEngine.FreshBoothBase.bi", "Aig.denote_zero",
                                   "Aig.denote_one", "List.map_cons", "List.map_nil"})
            body.push_back(shared);
        if (with_addend)
            for (const char* shared :
                 {"AffinityEngine.LinearTrace.valuation", "AffinityEngine.LinearTrace.eval",
                  "AffinityEngine.LinearTrace.wpSound", "AffinityEngine.LinearTrace.evalAppend",
                  "AffinityEngine.FreshBoothBase.cols", "AffinityEngine.WeightedTraceGeneric.total",
                  "AffinityEngine.WeightedTraceGeneric.weightAt"})
                body.push_back(shared);
        for (Lit literal : literals)
            body.push_back("AffinityEngine." + ref + ".FreshWord.pi i " + std::to_string(literal) +
                           " (by decide) (by decide) (by decide)");
    } else {
        std::vector<std::string> names = {"product"};
        if (top_ref == "result") names.push_back("addend");
        for (const std::string& leaf : {"InputSpec", "ReqInputSpec"}) {
            body.push_back("AffinityEngine." + ref + "." + leaf + "." + top_ref);
            for (const std::string& name : names)
                body.push_back("AffinityEngine." + ref + "." + leaf + "." + name);
        }
        bool sparse = false;
        for (const Operand* op : sp.operands()) {
            if (!operand_is_contiguous(*op)) sparse = true;
            for (const auto& bit : op->bits)
                if (bit.kind == BitSource::Kind::Const) sparse = true;
        }
        if (sparse) {
            std::vector<Lit> literals = sorted_operand_literals(sp);
            body.push_back("AffinityEngine." + ref + ".FreshWord.wordOf");
            body.push_back("AffinityEngine." + ref + ".FreshWord.inputNat");
            for (const std::string& leaf : {"InputSpec", "ReqInputSpec"})
                if (sp.c.has_value()) body.push_back("AffinityEngine." + ref + "." + leaf + ".cNat");
            for (const char* shared : {"AffinityEngine.FreshBoothBase.wh",
                                       "AffinityEngine.FreshBoothBase.val", "Aig.denote_zero",
                                       "Aig.denote_one", "List.map_cons", "List.map_nil"})
                body.push_back(shared);
            for (Lit literal : literals)
                body.push_back("AffinityEngine." + ref + ".FreshWord.pi i " +
                               std::to_string(literal) + " (by decide) (by decide) (by decide)");
        } else {
            body.push_back("AffinityEngine." + ref + ".FreshWord.inputNat");
        }
    }
    return "private theorem reqEq (i : Nat \u2192 Bool) :\n"
           "    AffinityEngine." + ref + ".InputSpec." + top_ref + " i = "
           "AffinityEngine." + ref + ".ReqInputSpec." + top_ref + " i := by\n"
           "  simp only [\n    " + joinstr(body, ",\n    ") + "]\n"
           "  try ring\n";
}

std::string bit_theorem(const std::string& prefix, const std::string& ref, unsigned k,
                        unsigned order, Lit literal, const std::string& top_name,
                        const std::string& top_ref, const std::string& ref_leaf, unsigned width) {
    const std::string src = "AffinityEngine." + prefix + ".WeightedChain.source";
    const std::string refsrc = "AffinityEngine." + ref + ".WeightedChain.source";
    const std::string rhs = "AffinityEngine." + ref + "." + ref_leaf + "." + top_ref + " i";
    const std::string e2e = "AffinityEngine." + prefix + ".End2End";
    const std::string input = "AffinityEngine." + prefix + ".InputSpec." + top_ref;
    const std::string ref_line = (prefix == ref) ? "  rw [reqEq i] at h\n"
                                                 : ("  rw [refEq" + prefix + " i] at h\n");
    std::string proof =
        "  have h := " + e2e + "." + top_name + " i\n"
        "  unfold AEAudit.po at h\n"
        "  rw [" + e2e + ".graphEq, show " + e2e + ".R.outputIndex = " + std::to_string(order) +
        " by native_decide] at h\n"
        "  rw [show " + src + ".outputs[" + std::to_string(order) + "]? = some " +
        std::to_string(literal) + " by native_decide] at h\n"
        "  simp only [Option.map_some, Option.some.injEq] at h\n"
        "  rw [AEAudit.bit, " + e2e + ".resultRes, show " + e2e + ".R.resultBit = " +
        std::to_string(k) + " by native_decide] at h\n";
    if (top_ref != "resultNat") {
        proof +=
            "  have hmod : (" + input + " i % 2^" + std::to_string(width) + ") % 2^(" +
            std::to_string(k) + "+1) = " + input + " i % 2^(" + std::to_string(k) +
            "+1) := Nat.mod_mod_of_dvd _ (by norm_num)\n"
            "  have hbit := AEAudit.testBit_of_mod_eq hmod\n"
            "  rw [hbit] at h\n";
    }
    proof +=
        "  rw [Nat.testBit_eq_decide_div_mod_eq] at h\n" + ref_line +
        "  exact (AffinityEngine.Original.prefixDenote\n"
        "    (by native_decide : AffinityEngine.Original.prefixCheck " + refsrc + " " + src +
        " = true)\n"
        "    i " + std::to_string(literal) + " (by native_decide)).trans h\n";
    return "private theorem bit" + std::to_string(k) + " (i : Nat → Bool) :\n"
           "    AffinityEngine." + ref + ".WeightedChain.source.denote i " +
           std::to_string(literal) + " =\n"
           "      decide ((" + rhs + " / 2^" + std::to_string(k) + ") % 2 = 1) := by\n" + proof;
}

std::string conjunction_proof(const std::vector<std::string>& names, const std::string& i) {
    if (names.size() == 1) return names[0] + " " + i;
    std::vector<std::string> rest(names.begin() + 1, names.end());
    return "\u27e8" + names[0] + " " + i + ", " + conjunction_proof(rest, i) + "\u27e9";
}

}  // namespace

fs::path find_source(const std::string& name, const std::vector<fs::path>& roots) {
    const fs::path rel = module_path_of(name);
    std::vector<fs::path> found;
    for (const fs::path& root : roots) {
        const fs::path candidate = root / rel;
        if (fs::exists(candidate)) found.push_back(candidate);
    }
    if (found.size() > 1) {
        std::vector<std::string> paths;
        for (const fs::path& path : found) paths.push_back(path.string());
        throw std::runtime_error("the module " + name + " resolves to " +
                                 std::to_string(found.size()) + " sources [" + joinstr(paths, ", ") +
                                 "]; one logical module must resolve to exactly one source");
    }
    return found.empty() ? fs::path() : found[0];
}

WordAggregateResult emit_word_aggregate(const WordAggregateOptions& a) {
    WordAggregateResult result;
    const std::string P = validated_prefix(a.module_prefix);
    const std::string ns = namespace_name(kEnd2End, P);
    // Single-core budget: never let a missing ``--cpus`` fall through to the
    // auditor's "use AFFINITY_ENGINE_CPUS or unlimited" branch.
    int cpus = a.cpus;
    if (cpus <= 0) {
        const char* env = std::getenv("AFFINITY_ENGINE_CPUS");
        cpus = (env && *env) ? std::atoi(env) : 1;
    }
    if (cpus < 1) cpus = 1;
    const WordSpec word = spec::load_word_spec(read_file(a.word_spec));
    const aig::Aig graph = aig::Aig::parse(read_file(a.aig));
    word.validate(graph.input_count);
    const std::string raw_sha = sha256_hex(read_file(a.aig));
    const std::vector<spec::PoEntry>& entries = word.po_map;
    const std::string ref = "Bit" + std::to_string(entries.front().result_bit);

    struct Bit {
        unsigned result_bit;
        unsigned output_index;
        std::string prefix;
        Lit literal;
        fs::path manifest_path;
        Json manifest;
        std::map<std::string, std::string> expected;
        fs::path olean_dir;
        std::string raw_sha256;
        std::string spec_sha256;
        long long spec_version;
    };
    std::vector<Bit> bits;
    std::vector<BitMeta> metas;
    std::string signature;
    bool have_signature = false;

    for (const spec::PoEntry& entry : entries) {
        const std::string prefix = "Bit" + std::to_string(entry.result_bit);
        const fs::path run_dir = a.runs / prefix;
        const InputSpec per = word.per_bit(entry.result_bit);
        const BitMeta meta = bit_meta(run_dir);
        const BitEvidence evidence = verify_bit_evidence(run_dir, prefix, per, raw_sha, meta);
        const RebuildResult rebuilt =
            rebuild_bit_proof(prefix, evidence.manifest, run_dir, a.out, a.lean, a.lean_paths,
                              a.lean_build_graph, a.python, cpus, a.lean_seconds);
        check_rebuilt_sources(prefix, rebuilt.index, evidence.expected);
        const Json status = parse_json(read_file(run_dir / "status.json"), true);
        const std::string sig = operand_signature(status.at("spec"));
        if (!have_signature) {
            signature = sig;
            have_signature = true;
        } else if (sig != signature) {
            throw std::runtime_error(prefix +
                                     ": operand specification differs from the reference bit");
        }
        metas.push_back(meta);
        Bit bit;
        bit.result_bit = entry.result_bit;
        bit.output_index = entry.output_index;
        bit.prefix = prefix;
        bit.literal = graph.outputs.at(entry.output_index);
        bit.manifest_path = evidence.manifest_path;
        bit.manifest = evidence.manifest;
        bit.expected = evidence.expected;
        bit.olean_dir = rebuilt.oleans;
        bit.raw_sha256 = jstr(status, "raw_sha256");
        bit.spec_sha256 = jstr(status, "spec_sha256");
        bit.spec_version = jint(status, "spec_version");
        bits.push_back(std::move(bit));
    }

    const bool with_addend = word.base.c.has_value();
    const bool is_signed = word.base.any_signed();
    for (const BitMeta& meta : metas)
        if (meta.model != metas.front().model || meta.swap != metas.front().swap)
            throw std::runtime_error("whole-word aggregation needs one search model and operand "
                                     "swap for every bit (pass an explicit --model); cross-model "
                                     "aggregation is not audited");
    const std::string model = metas.front().model;
    const bool swap = metas.front().swap;
    const std::string top_name = with_addend ? "mac" : "mult";
    const std::string top_ref = is_signed ? "resultNat" : (with_addend ? "result" : "product");
    const unsigned width = word.base.result_width;
    const bool full = word.is_full_word();
    const std::string theorem_name =
        (full && with_addend) ? "wordMac" : (full ? "word" : "conjunction");

    const InputSpec base = word.base;
    const std::string req_module =
        generate_request_spec(a.out, ref, word.per_bit(entries.front().result_bit), model, swap);
    const std::string req_source_module = generate_request_source(a.out, a.aig);
    const std::string ref_leaf = "ReqInputSpec";

    std::string refeqs;
    if (is_signed) {
        const auto [recoder_ptr, data_ptr] = operand_roles(base, swap);
        (void)data_ptr;
        const bool sparse = !operand_is_contiguous(*recoder_ptr);
        std::vector<std::string> head;
        if (sparse) {
            head.push_back(kReadGetdCongr);
            for (const Bit& bit : bits)
                if (bit.prefix != ref)
                    head.push_back(signed_aInput_eq(bit.prefix, ref, base, swap));
        }
        for (const Bit& bit : bits)
            if (bit.prefix != ref)
                head.push_back(signed_ref_equality(bit.prefix, ref, base, model, swap, with_addend,
                                                   top_ref, ref_leaf));
        head.push_back(req_equality(ref, base, model, swap, with_addend, top_ref));
        refeqs = joinstr(head, "\n");
    } else {
        std::vector<std::string> head;
        for (const Bit& bit : bits)
            if (bit.prefix != ref)
                head.push_back(ref_equality(bit.prefix, ref, top_ref, base, ref_leaf));
        head.push_back(req_equality(ref, base, model, swap, with_addend, top_ref));
        refeqs = joinstr(head, "\n");
    }
    std::vector<std::string> bit_theorems;
    for (const Bit& bit : bits)
        bit_theorems.push_back(bit_theorem(bit.prefix, ref, bit.result_bit, bit.output_index,
                                           bit.literal, top_name, top_ref, ref_leaf, width));
    const std::string bittheorems = joinstr(bit_theorems, "\n");
    const std::string rhs = "AffinityEngine." + ref + "." + ref_leaf + "." + top_ref + " i";
    std::vector<std::string> names;
    for (const Bit& bit : bits) names.push_back("bit" + std::to_string(bit.result_bit));

    std::string body;
    if (full) {
        std::vector<std::string> rewrites;
        for (const std::string& name : names)
            rewrites.push_back("nth_rewrite 1 [" + name + " i]");
        body = "theorem " + theorem_name + " (i : Nat \u2192 Bool) :\n"
               "    outputWord reqSource poLits i = (" + rhs + ") % 2^" + std::to_string(width) +
               " := by\n"
               "  rw [reqSourceEq]\n"
               "  rw [outputWord]\n"
               "  simp only [poLits, List.map_cons, List.map_nil]\n"
               "  " + joinstr(rewrites, "\n  ") + "\n"
               "  exact mod_pow_eq_wordOfBits (" + rhs + ") " + std::to_string(width) + "\n\n"
               "#print axioms " + theorem_name + "\n";
    } else {
        std::vector<std::string> parts;
        for (const Bit& bit : bits)
            parts.push_back("    (reqSource.denote i " + std::to_string(bit.literal) +
                            " = decide (((" + rhs + ") / 2^" + std::to_string(bit.result_bit) +
                            ") % 2 = 1))");
        body = "theorem conjunction (i : Nat \u2192 Bool) :\n" + joinstr(parts, " \u2227\n") +
               " := by\n"
               "  rw [reqSourceEq]\n"
               "  exact " + conjunction_proof(names, "i") + "\n\n"
               "#print axioms conjunction\n";
    }

    std::vector<std::string> literals_str;
    for (const Bit& bit : bits) literals_str.push_back(std::to_string(bit.literal));
    const std::string plits = joinstr(literals_str, ", ");
    const std::string guard_root = P.empty() ? ns : ("AffinityEngine." + P);
    std::vector<std::string> expected_names = {"source", "reqSource", "poLits", "reqSourceEq",
                                               theorem_name};
    std::vector<std::string> expected;
    for (const std::string& name : expected_names) expected.push_back("`" + ns + "." + name);
    const std::string guard = "run_cmd _root_.aeGuardAggregateNamespace `" + guard_root + " [" +
                              joinstr(expected, ", ") + "]\n";

    std::string inner = "abbrev source := AffinityEngine." + ref + ".WeightedChain.source\n"
                        "abbrev reqSource := ReqSource.source\n"
                        "def poLits : List Nat := [" + plits + "]\n\n"
                        "-- The requested raw AIG must be the imported proof's circuit, proved in Lean.\n"
                        "theorem reqSourceEq : reqSource = source := aigEq_sound (by native_decide)\n\n" +
                        refeqs + bittheorems + "\n" + body;
    inner = root_qualify(inner);

    std::vector<std::string> imports;
    for (const Bit& bit : bits) imports.push_back("import " + bit.prefix + ".End2End");
    imports.push_back("import " + req_module);
    imports.push_back("import " + req_source_module);
    const std::string source =
        joinstr(imports, "\n") + "\n"
        "import WordAggregation\n"
        "open PacSat AffinityEngine.FreeCutTruth\n"
        "open AffinityEngine.WordAggregation\n" +
        std::string(kAggregateNamespaceGuard) + "\nnamespace " + ns + "\n"
        "set_option maxRecDepth 60000\n\n" + inner + "\n" + guard + "end " + ns + "\n";
    const fs::path module_path = dest(a.out, kEnd2End, P);
    write_file(module_path, source);

    std::vector<std::pair<std::string, Json>> desc;
    desc.emplace_back("claim", Json::string(word.claim()));
    desc.emplace_back("full_word", Json::boolean(full));
    desc.emplace_back("aggregate_theorem", Json::string(ns + "." + theorem_name));
    desc.emplace_back("entry", Json::string(module_path.string()));
    desc.emplace_back("roots", Json::array({Json::string(fs::weakly_canonical(a.out).string())}));
    std::vector<Json> olean_dirs;
    for (const Bit& bit : bits) olean_dirs.push_back(Json::string(bit.olean_dir.string()));
    desc.emplace_back("olean_dirs", Json::array(std::move(olean_dirs)));
    desc.emplace_back("spec", word.obj());
    desc.emplace_back("word_sha256", Json::string(word.word_sha256()));
    desc.emplace_back("raw_sha256", Json::string(raw_sha));
    std::vector<Json> bit_json;
    for (const Bit& bit : bits) {
        std::vector<std::pair<std::string, Json>> entry;
        entry.emplace_back("result_bit", Json::integer(static_cast<long long>(bit.result_bit)));
        entry.emplace_back("output_index", Json::integer(static_cast<long long>(bit.output_index)));
        entry.emplace_back("module_prefix", Json::string(bit.prefix));
        entry.emplace_back("literal", Json::integer(bit.literal));
        entry.emplace_back("manifest", Json::string(bit.manifest_path.string()));
        entry.emplace_back("roots", bit.manifest.at("roots"));
        entry.emplace_back("olean_dir", Json::string(bit.olean_dir.string()));
        entry.emplace_back("raw_sha256", Json::string(bit.raw_sha256));
        entry.emplace_back("spec_sha256", Json::string(bit.spec_sha256));
        entry.emplace_back("spec_version", Json::integer(bit.spec_version));
        bit_json.push_back(Json::object(std::move(entry)));
    }
    desc.emplace_back("bits", Json::array(std::move(bit_json)));
    desc.emplace_back("status", Json::string("sources_generated_not_audited"));
    const fs::path report =
        a.report.empty() ? (a.out / "word-aggregate-manifest.json") : a.report;
    write_file(report, json_pretty(Json::object(std::move(desc)), 0) + "\n");
    result.manifest = report;
    result.aggregate_theorem = ns + "." + theorem_name;
    result.claim = word.claim();
    result.theorem = theorem_name;
    return result;
}

}  // namespace affinity_engine::detail::emit
