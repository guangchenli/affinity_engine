// M5 P1 regression-harness driver.  argv[1] is the reference runner name;
// the remaining arguments use that runner's command-line grammar.
#include "affinity_engine/detail/aig.hpp"
#include "affinity_engine/detail/emit.hpp"
#include "affinity_engine/detail/io.hpp"
#include "affinity_engine/detail/json.hpp"
#include "affinity_engine/detail/run.hpp"
#include "affinity_engine/detail/search.hpp"
#include "affinity_engine/detail/sha256.hpp"
#include "affinity_engine/detail/spec.hpp"

#include <algorithm>
#include <chrono>
#include <cerrno>
#include <cstdlib>
#include <filesystem>
#include <iostream>
#include <map>
#include <optional>
#include <stdexcept>
#include <string>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>
#include <vector>

namespace fs = std::filesystem;
namespace ae = affinity_engine::detail;
using ae::Json;

namespace {

struct Context {
    fs::path self;
    fs::path bin;
    fs::path repo;
};

struct Arguments {
    std::vector<std::string> positional;
    std::map<std::string, std::vector<std::string>> options;
    std::map<std::string, bool> flags;

    bool has(const std::string& key) const { return options.count(key) || flags.count(key); }
    std::string get(const std::string& key, const std::string& fallback = "") const {
        auto it = options.find(key);
        return it == options.end() || it->second.empty() ? fallback : it->second.back();
    }
    std::vector<std::string> all(const std::string& key) const {
        auto it = options.find(key);
        return it == options.end() ? std::vector<std::string>{} : it->second;
    }
    long long integer(const std::string& key, long long fallback) const {
        const std::string text = get(key);
        if (text.empty()) return fallback;
        std::size_t used = 0;
        long long value = 0;
        try { value = std::stoll(text, &used); }
        catch (const std::exception&) { throw std::runtime_error(key + " expects an integer"); }
        if (used != text.size()) throw std::runtime_error(key + " expects an integer");
        return value;
    }
};

const std::map<std::string, std::set<std::string>> kValueOptions = {
    {"run_search.py", {"--input-spec", "--a-width", "--b-width", "--c-width",
        "--output-index", "--product-bit", "--solver", "--affine-extractor", "--out", "--jobs",
        "--cpus", "--seconds", "--conflicts", "--pred-candidates", "--probe-conflicts",
        "--refine-attempts", "--recovery-rounds",
        "--early-terminal-seconds", "--model"}},
    {"run_with_lean.py", {"--solver", "--affine-extractor", "--lean", "--lean-path", "--out",
        "--a-width", "--b-width", "--c-width", "--input-spec", "--fixed", "--assume", "--layout",
        "--product-bit", "--output-index", "--jobs", "--cpus", "--solver-seconds", "--conflicts",
        "--refine-attempts", "--recovery-rounds", "--model", "--lean-seconds", "--lean-memory-mib",
        "--module-prefix", "--native-runner"}},
    {"run_word.py", {"--out", "--solver", "--affine-extractor", "--lean", "--lean-path", "--model",
        "--solver-seconds", "--lean-seconds", "--lean-memory-mib", "--conflicts", "--recovery-rounds",
        "--jobs", "--cpus", "--report", "--native-runner"}},
    {"prepare_lean.py", {"--solver", "--module-prefix"}},
    {"lean_build_graph.py", {"--roots", "--lean", "--oleans", "--logs", "--audit", "--jobs", "--cpus",
        "--seconds", "--memory-mib", "--lean-path", "--raw", "--spec", "--ae-audit", "--policy",
        "--schema", "--trusted-lean", "--module-prefix"}},
};

Arguments parse(int argc, char** argv, const std::string& script) {
    Arguments result;
    auto value_it = kValueOptions.find(script);
    const std::set<std::string> values = value_it == kValueOptions.end()
        ? std::set<std::string>{} : value_it->second;
    for (int i = 2; i < argc; ++i) {
        std::string arg = argv[i];
        if (!arg.starts_with("--")) {
            result.positional.push_back(std::move(arg));
            continue;
        }
        if (values.count(arg)) {
            if (i + 1 >= argc) throw std::runtime_error("missing value for " + arg);
            if (arg == "--roots") {
                while (i + 1 < argc && !std::string(argv[i + 1]).starts_with("--"))
                    result.options[arg].push_back(argv[++i]);
            } else {
                result.options[arg].push_back(argv[++i]);
            }
        } else {
            result.flags[arg] = true;
        }
    }
    return result;
}

std::string which(const std::string& name) {
    if (name.find('/') != std::string::npos) return name;
    const char* path = std::getenv("PATH");
    if (!path) return {};
    std::string dirs(path);
    std::size_t start = 0;
    while (start <= dirs.size()) {
        const std::size_t end = dirs.find(':', start);
        const fs::path candidate = fs::path(dirs.substr(start, end - start)) / name;
        if (::access(candidate.c_str(), X_OK) == 0) return candidate.string();
        if (end == std::string::npos) break;
        start = end + 1;
    }
    return {};
}

Context context_of(const char* argv0) {
    Context c;
    c.self = fs::weakly_canonical(argv0);
    c.bin = c.self.parent_path();
    if (c.bin.filename() == "cpp" && c.bin.parent_path().filename() == "build")
        c.repo = c.bin.parent_path().parent_path();
    else if (c.bin.parent_path().filename() == "cpp")
        c.repo = c.bin.parent_path().parent_path();
    else
        c.repo = fs::current_path();
    return c;
}

int execute(const std::vector<std::string>& argv,
            const std::vector<std::pair<std::string, std::string>>& environment = {}) {
    if (argv.empty()) throw std::runtime_error("empty child command");
    std::vector<char*> raw;
    raw.reserve(argv.size() + 1);
    for (const std::string& item : argv) raw.push_back(const_cast<char*>(item.c_str()));
    raw.push_back(nullptr);
    const pid_t pid = ::fork();
    if (pid < 0) throw std::runtime_error("fork failed");
    if (pid == 0) {
        for (const auto& [key, value] : environment) ::setenv(key.c_str(), value.c_str(), 1);
        ::execvp(raw[0], raw.data());
        std::cerr << "affinity-run: cannot execute " << argv[0] << "\n";
        ::_exit(127);
    }
    int status = 0;
    while (::waitpid(pid, &status, 0) < 0) {
        if (errno != EINTR) throw std::runtime_error("waitpid failed");
    }
    if (WIFEXITED(status)) return WEXITSTATUS(status);
    if (WIFSIGNALED(status)) return 128 + WTERMSIG(status);
    return 126;
}

double timed_execute(const std::vector<std::string>& argv, int& rc,
                     const std::vector<std::pair<std::string, std::string>>& environment = {}) {
    const auto start = std::chrono::steady_clock::now();
    rc = execute(argv, environment);
    return std::chrono::duration<double>(std::chrono::steady_clock::now() - start).count();
}

std::string solver_path(const Arguments& a) {
    std::string solver = a.get("--solver");
    if (solver.empty()) solver = std::getenv("CADICAL") ? std::getenv("CADICAL") : which("cadical");
    if (solver.empty()) throw std::runtime_error("set CADICAL or --solver to the CaDiCaL executable");
    return fs::weakly_canonical(solver).string();
}

std::vector<fs::path> lean_paths(const Context& c, const Arguments& a) {
    std::vector<fs::path> paths;
    for (const std::string& path : a.all("--lean-path")) paths.emplace_back(path);
    if (!paths.empty()) return paths;
    const char* lake_env = std::getenv("PAC_SAT_LEAN_DIR");
    const fs::path lake = lake_env ? fs::path(lake_env) : c.repo / "toolchain";
    paths.push_back(c.repo / "lean-foundation");
    paths.push_back(lake / ".lake" / "build" / "lib" / "lean");
    const fs::path packages = lake / ".lake" / "packages";
    if (fs::is_directory(packages))
        for (const auto& entry : fs::directory_iterator(packages)) {
            const fs::path lib = entry.path() / ".lake" / "build" / "lib" / "lean";
            if (fs::is_directory(lib)) paths.push_back(lib);
        }
    std::sort(paths.begin() + 1, paths.end());
    return paths;
}

ae::spec::InputSpec request_from(const Arguments& a, bool with_fixed = true) {
    if (a.has("--input-spec")) return ae::spec::load_input_spec(ae::read_file(a.get("--input-spec")));
    const long long na = a.integer("--a-width", 32), nb = a.integer("--b-width", 32);
    const long long nc = a.integer("--c-width", 0);
    if (na <= 0 || nb <= 0 || nc < 0) throw std::runtime_error("operand widths must be positive");
    const unsigned width = static_cast<unsigned>(nc ? std::max(na + nb, nc) + 1 : na + nb);
    const long long bit = a.integer("--product-bit", width - 1);
    const long long output = a.integer("--output-index", 0);
    const bool sa = a.has("--signed-a"), sb = a.has("--signed-b"), sc = a.has("--signed-c");
    if (with_fixed && a.has("--fixed")) {
        if (sa || sb || sc) throw std::runtime_error("signed --fixed is not supported by this adapter");
        return ae::spec::fixed_unsigned(na, nb, a.all("--fixed"),
            nc ? std::optional<unsigned>(nc) : std::nullopt, bit, output, a.get("--layout", "keep"));
    }
    if (nc) return sa || sb || sc
        ? ae::spec::mac_signed(na, nb, nc, sa, sb, bit, output, sc)
        : ae::spec::mac_unsigned(na, nb, nc, bit, output);
    return sa || sb ? ae::spec::signed_mult(na, nb, sa, sb, bit, output)
                    : ae::spec::legacy_unsigned(na, nb, bit, output);
}

Json jstr(const std::string& value) { return Json::string(value); }
Json jint(long long value) { return Json::integer(value); }
Json jseconds(double value) {
    mpq_class q;
    mpq_set_d(q.get_mpq_t(), value);
    char text[64];
    std::snprintf(text, sizeof(text), "%.6f", value);
    return Json::real_literal(q, text);
}

std::string hex_decode(const std::string& text) {
    auto nibble = [](char c) -> unsigned {
        if (c >= '0' && c <= '9') return static_cast<unsigned>(c - '0');
        if (c >= 'a' && c <= 'f') return static_cast<unsigned>(c - 'a' + 10);
        if (c >= 'A' && c <= 'F') return static_cast<unsigned>(c - 'A' + 10);
        throw std::runtime_error("invalid hex source");
    };
    std::string out;
    for (std::size_t i = 0; i + 1 < text.size(); i += 2)
        out.push_back(static_cast<char>((nibble(text[i]) << 4) | nibble(text[i + 1])));
    return out;
}

std::string jstring(const Json& object, const std::string& key) {
    const Json* value = object.find(key);
    return value && value->is_string() ? value->as_string() : "";
}

void set_member(std::vector<std::pair<std::string, Json>>& members,
                const std::string& key, Json value) {
    for (auto& [name, old] : members)
        if (name == key) { old = std::move(value); return; }
    members.emplace_back(key, std::move(value));
}

Json base_status(const fs::path& raw, const ae::spec::InputSpec& spec, bool no_cert) {
    const std::string raw_sha = ae::sha256_hex(ae::read_file(raw));
    std::vector<std::pair<std::string, Json>> status = {
        {"sha256", jstr(raw_sha)}, {"raw_sha256", jstr(raw_sha)},
        {"spec", spec.obj()}, {"spec_sha256", jstr(spec.spec_sha256())},
        {"spec_version", jint(spec.spec_version)},
        {"input_widths", Json::array({jint(spec.a.width), jint(spec.b.width)})},
        {"product_bit", jint(spec.result_bit)}, {"output_index", jint(spec.output_index)},
        {"external_terminal", jstr("not_run")}, {"lean_end_to_end", jstr("not_run")},
        {"cert_mode", jstr(no_cert ? "none" : "lrat")}, {"steps", Json::object({})},
    };
    if (spec.c) set_member(status, "c_width", jint(spec.c->width));
    return Json::object(std::move(status));
}

int run_search(const Context& c, const Arguments& a) {
    if (a.positional.size() != 1 || !a.has("--out"))
        throw std::runtime_error("run_search.py needs RAW and --out");
    const fs::path raw = fs::weakly_canonical(a.positional[0]);
    const fs::path out = fs::absolute(a.get("--out"));
    if (fs::exists(out)) throw std::runtime_error("search output already exists: " + out.string());
    fs::create_directories(out);
    const ae::spec::InputSpec spec = request_from(a, false);
    const ae::aig::Aig graph = ae::aig::Aig::parse(ae::read_file(raw));
    spec.validate(graph.input_count);
    if (spec.output_index >= graph.outputs.size()) throw std::runtime_error("output index outside AIG");
    const bool no_cert = a.has("--no-cert") || (std::getenv("AFFINITY_ENGINE_NO_CERT") &&
        std::string(std::getenv("AFFINITY_ENGINE_NO_CERT")) == "1");
    Json status = base_status(raw, spec, no_cert);
    const std::string solver = solver_path(a);
    const std::string jobs = std::to_string(a.integer("--jobs", 1));
    const std::string cpus = std::to_string(a.integer("--cpus", 1));
    const std::string seconds = std::to_string(a.integer("--seconds", 25));
    const std::string conflicts = std::to_string(a.integer("--conflicts", 5000000));
    const std::vector<std::pair<std::string, std::string>> env = {{"AFFINITY_ENGINE_CPUS", cpus}};
    std::vector<std::pair<std::string, Json>> steps;
    auto save = [&] {
        std::vector<std::pair<std::string, Json>> members;
        for (const auto& [key, value] : status.members()) members.emplace_back(key, value);
        set_member(members, "steps", Json::object(steps));
        ae::write_file(out / "status.json", ae::search::pretty_json(Json::object(std::move(members))) + "\n");
    };
    const fs::path spec_path = out / "request-spec.json";
    ae::write_file(spec_path, spec.canonical_json());
    int rc = 0;
    std::vector<std::string> frontier = {(c.bin / "ae-frontier").string(), raw.string(),
        "--input-spec", spec_path.string(), "--out", (out / "frontier").string(), "--solver", solver,
        "--checker", "", "--model", a.get("--model", "auto"), "--seconds", seconds,
        "--conflicts", conflicts, "--jobs", jobs, "--cpus", cpus};
    const double frontier_seconds = timed_execute(frontier, rc, env);
    steps.emplace_back("frontier", jseconds(frontier_seconds));
    save();
    if (rc != 0) {
        std::vector<std::pair<std::string, Json>> members;
        for (const auto& [key, value] : status.members()) members.emplace_back(key, value);
        set_member(members, "external_terminal", jstr("error"));
        status = Json::object(std::move(members));
        save();
        return rc;
    }
    const Json summary = ae::parse_json(ae::read_file(out / "frontier" / "summary.json"), true);
    std::vector<std::pair<std::string, Json>> smembers;
    for (const auto& [key, value] : status.members()) smembers.emplace_back(key, value);
    set_member(smembers, "model", summary.at("model"));
    if (const Json* value = summary.find("peel_applications"))
        set_member(smembers, "peel", Json::object({
            {"peel_applications", *value}, {"peel_slots", summary.at("peel_slots")},
            {"peel_recovered_identities", summary.at("peel_recovered_identities")}}));
    status = Json::object(std::move(smembers));
    std::vector<std::string> discover = {(c.bin / "ae-discover").string(), raw.string(),
        (out / "frontier").string(), "--out", (out / "candidates").string(), "--jobs", jobs};
    steps.emplace_back("candidates", jseconds(timed_execute(discover, rc, env)));
    if (rc != 0) {
        std::vector<std::pair<std::string, Json>> members;
        for (const auto& [key, value] : status.members()) members.emplace_back(key, value);
        set_member(members, "external_terminal", jstr("error"));
        status = Json::object(std::move(members));
    }
    save();
    if (rc != 0) return rc;
    std::vector<std::string> carry = {(c.bin / "ae-carry").string(), raw.string(),
        "--frontier", (out / "frontier").string(), "--roster",
        (out / "candidates" / "candidate-roster.json").string(), "--out", out.string(),
        "--solver", solver, "--checker", "", "--seconds", seconds, "--conflicts", conflicts,
        "--jobs", jobs, "--refine-attempts", std::to_string(a.integer("--refine-attempts", 2)),
        "--pred-candidates", std::to_string(a.integer("--pred-candidates", 3)),
        "--probe-conflicts", std::to_string(a.integer("--probe-conflicts", 50000)),
        "--recovery-rounds", std::to_string(a.integer("--recovery-rounds", 4)),
        "--early-terminal-seconds", std::to_string(a.integer("--early-terminal-seconds", 300))};
    if (no_cert) carry.push_back("--no-cert");
    steps.emplace_back("carry", jseconds(timed_execute(carry, rc, env)));
    const fs::path terminal_result = out / "terminal" / "result.json";
    std::string external = "error", reason;
    if (fs::is_regular_file(terminal_result)) {
        const Json terminal = ae::parse_json(ae::read_file(terminal_result), true);
        const Json* closed = terminal.find("closed_by_external_screen");
        if (closed && closed->as_bool()) external = "screened";
        else {
            external = "unclosed";
            reason = jstring(terminal, "status");
            if (reason.empty()) reason = "terminal_queries_unclosed";
        }
    }
    std::vector<std::pair<std::string, Json>> members;
    for (const auto& [key, value] : status.members()) members.emplace_back(key, value);
    set_member(members, "external_terminal", jstr(external));
    if (!reason.empty()) set_member(members, "terminal_reason", jstr(reason));
    status = Json::object(std::move(members));
    save();
    std::cout << status.canonical_dump() << "\n";
    return external == "screened" ? 0 : 2;
}

void append_common(std::vector<std::string>& argv, const Context& c, const Arguments& a,
                   const std::string& solver) {
    argv.insert(argv.end(), {"--solver", solver, "--search-dir", (c.repo / "search").string(),
        "--native-runner", c.self.string(), "--jobs", std::to_string(a.integer("--jobs", 1)),
        "--cpus", std::to_string(a.integer("--cpus", 1)),
        "--solver-seconds", std::to_string(a.integer("--solver-seconds", 16)),
        "--conflicts", std::to_string(a.integer("--conflicts", 5000000)),
        "--recovery-rounds", std::to_string(a.integer("--recovery-rounds", 4)),
        "--refine-attempts", std::to_string(a.integer("--refine-attempts", 1)),
        "--model", a.get("--model", "auto"), "--lean-seconds",
        std::to_string(a.integer("--lean-seconds", 225)), "--lean-memory-mib",
        std::to_string(a.integer("--lean-memory-mib", 4160))});
    const std::string lean = a.get("--lean", std::getenv("LEAN") ? std::getenv("LEAN") : which("lean"));
    if (!lean.empty()) argv.insert(argv.end(), {"--lean", lean});
    for (const fs::path& path : lean_paths(c, a))
        argv.insert(argv.end(), {"--lean-path", fs::weakly_canonical(path).string()});
}

int run_assumed(const Context& c, const Arguments& a);

int run_with_lean(const Context& c, const Arguments& a) {
    if (a.positional.size() != 1 || !a.has("--out"))
        throw std::runtime_error("run_with_lean.py needs RAW and --out");
    if (!a.has("--assume")) {
        const ae::spec::InputSpec spec = request_from(a);
        const fs::path out = fs::absolute(a.get("--out"));
        const fs::path spec_path = out.parent_path() /
            (".affinity-run-spec-" + std::to_string(::getpid()) + ".json");
        ae::write_file(spec_path, spec.canonical_json());
        std::vector<std::string> argv = {(c.bin / "ae-run").string(), "with-lean", a.positional[0],
            "--input-spec", spec_path.string(), "--out", out.string()};
        append_common(argv, c, a, solver_path(a));
        if (a.has("--module-prefix")) argv.insert(argv.end(), {"--module-prefix", a.get("--module-prefix")});
        if (a.has("--no-cert")) argv.push_back("--no-cert");
        if (a.has("--resume-lean")) argv.push_back("--resume-lean");
        const int rc = execute(argv);
        fs::remove(spec_path);
        return rc;
    }
    return run_assumed(c, a);
}

std::map<unsigned, int> forced_values(const ae::spec::InputSpec& spec,
                                      const std::vector<ae::spec::Pick>& picks) {
    std::map<unsigned, int> values;
    for (const auto& pick : picks) {
        const ae::spec::Operand& operand = pick.name == "a" ? spec.a : pick.name == "b" ? spec.b : *spec.c;
        const auto& source = operand.bits.at(pick.bit);
        if (!values.emplace(source.index, pick.value).second && values.at(source.index) != pick.value)
            throw std::runtime_error("contradictory assumptions on primary input");
    }
    return values;
}

int run_assumed(const Context& c, const Arguments& a) {
    const ae::spec::InputSpec base = request_from(a);
    std::vector<ae::spec::Pick> picks;
    for (const std::string& text : a.all("--assume")) picks.push_back(ae::spec::parse_fixed_assignment(text));
    const fs::path raw = fs::weakly_canonical(a.positional[0]);
    const fs::path out = fs::absolute(a.get("--out"));
    if (fs::exists(out)) throw std::runtime_error("proof-source output already exists: " + out.string());
    if (a.has("--fixed")) throw std::runtime_error("--fixed and --assume cannot be combined");
    fs::create_directories(out / "cofactor");
    const std::string raw_sha = ae::sha256_hex(ae::read_file(raw));
    const ae::aig::Aig original = ae::aig::Aig::parse(ae::read_file(raw));
    base.validate(original.input_count);
    const auto values = forced_values(base, picks);
    const auto cofactor = ae::search::build_cofactor(original.input_count, original.ands, original.outputs, values);
    ae::aig::Aig cof_graph{original.input_count, cofactor.outputs, cofactor.gates};
    const std::string cof_bytes = cof_graph.binary();
    const fs::path cof_path = out / "cofactor" / "cofactor.aig";
    ae::write_file(cof_path, cof_bytes);
    const std::string cof_sha = ae::sha256_hex(cof_bytes);
    ae::spec::InputSpec cof_spec = base;
    for (const auto& pick : picks) {
        ae::spec::Operand* operand = pick.name == "a" ? &cof_spec.a : pick.name == "b" ? &cof_spec.b : &*cof_spec.c;
        operand->bits[pick.bit] = ae::spec::BitSource::constant(pick.value);
    }
    const ae::spec::AssumedSpec assumed{base, picks, raw_sha, cof_sha};
    assumed.validate();
    ae::write_file(out / "input-spec.json", base.canonical_json());
    ae::write_file(out / "cofactor" / "input-spec.json", cof_spec.canonical_json());
    ae::write_file(out / "cofactor" / "assumption.json", assumed.canonical_json());
    Arguments search_args;
    search_args.positional = {cof_path.string()};
    search_args.options = a.options;
    search_args.options["--out"] = {(out / "search").string()};
    search_args.options["--input-spec"] = {(out / "cofactor" / "input-spec.json").string()};
    search_args.options["--seconds"] = {std::to_string(a.integer("--solver-seconds", 16))};
    if (a.has("--no-cert")) search_args.flags["--no-cert"] = true;
    else search_args.flags.erase("--no-cert");
    const int search_rc = run_search(c, search_args);
    const Json evidence = ae::parse_json(ae::read_file(out / "search" / "status.json"), true);
    const std::string terminal = jstring(evidence, "external_terminal");
    std::vector<std::pair<std::string, Json>> status = {
        {"scenario", jstr("B")}, {"sha256", jstr(raw_sha)}, {"raw_sha256", jstr(raw_sha)},
        {"spec", base.obj()}, {"spec_sha256", jstr(base.spec_sha256())}, {"spec_version", jint(base.spec_version)},
        {"input_widths", Json::array({jint(base.a.width), jint(base.b.width)})},
        {"product_bit", jint(base.result_bit)}, {"output_index", jint(base.output_index)},
        {"assumption", assumed.obj()}, {"assumption_sha256", jstr(assumed.assumption_sha256())},
        {"cofactor_sha256", jstr(cof_sha)},
        {"cofactor", Json::object({{"raw_sha256", jstr(cof_sha)}, {"spec", cof_spec.obj()},
            {"spec_sha256", jstr(cof_spec.spec_sha256())}, {"spec_version", jint(cof_spec.spec_version)}})},
        {"cofactor_terminal", jstr(terminal)},
        {"external_terminal", jstr(a.has("--no-cert") ? "conditional_frontend_only" :
            terminal == "screened" ? "screened" : "unclosed")},
        {"cert_mode", jstr(a.has("--no-cert") ? "none" : "lrat")},
        {"lean_end_to_end", jstr(a.has("--no-cert") ? "skipped_no_cert" : "not_run")},
    };
    if (base.c) set_member(status, "c_width", jint(base.c->width));
    auto save_status = [&] { ae::write_file(out / "status.json", Json::object(status).canonical_dump() + "\n"); };
    save_status();
    if (search_rc != 0 || terminal != "screened" || a.has("--no-cert")) return terminal == "screened" ? 0 : 2;

    // One C++ transfer query: good /\ (origPO xor cofPO).
    const fs::path transfer = out / "transfer";
    fs::create_directories(transfer);
    const auto query = ae::search::build_query(original.input_count, cofactor.gates,
        original.outputs.at(base.output_index), cofactor.outputs.at(base.output_index), values);
    // Rebuild exactly to retain the appended gates for graph.hex and the solver.
    ae::aig::Builder qb(original.input_count);
    qb.set_gates_with_canon(cofactor.gates);
    std::vector<ae::aig::Lit> good_lits;
    for (const auto& [pi, value] : values) good_lits.push_back(2 * (pi + 1) ^ (value ? 0 : 1));
    ae::aig::Lit good = good_lits.back();
    for (auto it = good_lits.rbegin() + 1; it != good_lits.rend(); ++it) good = qb.land(*it, good);
    const ae::aig::Lit p = qb.land(original.outputs.at(base.output_index), cofactor.outputs.at(base.output_index) ^ 1);
    const ae::aig::Lit q = qb.land(original.outputs.at(base.output_index) ^ 1, cofactor.outputs.at(base.output_index));
    const ae::aig::Lit root = qb.land(good, qb.lor(p, q));
    if (root != query.root) throw std::runtime_error("internal transfer query construction mismatch");
    ae::aig::Aig query_graph{original.input_count, {root}, qb.gates()};
    ae::write_file(transfer / "graph.hex", ae::hex_encode(query_graph.binary()));
    ae::write_file(transfer / "mismatch.cnf", ae::aig::dimacs(qb.gates(), original.input_count, root));
    const auto live = ae::aig::cone(qb.gates(), original.input_count, root);
    std::string nodes;
    for (unsigned node : live) nodes += (nodes.empty() ? "" : " ") + std::to_string(node - original.input_count - 1);
    ae::write_file(transfer / "nodes", nodes);
    ae::search::SolverConfig sc;
    sc.solver_path = solver_path(a);
    sc.inproc_rup = true;
    sc.conflicts = a.integer("--conflicts", 5000000);
    const std::string verdict = ae::search::run_solver(sc, transfer, a.integer("--solver-seconds", 30), 64, sc.conflicts);
    std::vector<Json> good_json, chain_json;
    for (auto lit : query.good_lits) good_json.push_back(jint(lit));
    for (const auto& row : query.good_chain) chain_json.push_back(Json::array({jint(row[0]), jint(row[1]), jint(row[2])}));
    std::vector<std::pair<std::string, Json>> receipt = {
        {"root", jint(query.root)}, {"status", jstr(verdict)}, {"live_nodes", jint(live.size())},
        {"good", jint(query.good)}, {"xor", jint(query.xor_)}, {"p", jint(query.p)}, {"q", jint(query.q)},
        {"orig_po", jint(query.orig_po)}, {"cof_po", jint(query.cof_po)},
        {"good_lits", Json::array(std::move(good_json))}, {"good_chain", Json::array(std::move(chain_json))},
        {"raw_sha256", jstr(raw_sha)}, {"spec_sha256", jstr(base.spec_sha256())},
        {"spec_version", jint(base.spec_version)}, {"assumption_sha256", jstr(assumed.assumption_sha256())},
        {"cofactor_sha256", jstr(cof_sha)},
    };
    ae::write_file(transfer / "receipt.json", Json::object(std::move(receipt)).canonical_dump() + "\n");
    if (verdict != "rup_checked") {
        set_member(status, "external_terminal", jstr("conditional_transfer_unproved"));
        set_member(status, "lean_end_to_end", jstr("failed"));
        save_status();
        return 2;
    }
    // The existing ported emitter consumes the verified receipt directly.  Audit the
    // conditional theorem with the frozen independent graph runner; the ordinary
    // run_search/prepare_lean/lean_build_graph mappings themselves use ae-audit v3.
    ae::emit::prepare_lean_assumed(raw, cof_path, out / "search", transfer,
        out / "proof-source", assumed, solver_path(a), c.repo / "search", a.get("--module-prefix"));
    const fs::path datadir = ae::emit::prefixed_dir(out / "proof-source", a.get("--module-prefix"));
    const Json manifest = ae::parse_json(ae::read_file(datadir / "build-manifest.json"), true);
    std::vector<std::string> support = {"python3", (c.repo / "search" / "ae_reference_support.py").string(),
        cof_path.string(), (out / "cofactor" / "input-spec.json").string(), "--out",
        (out / "ae-reference-support").string(), "--lean", a.get("--lean", which("lean")),
        "--trusted-lean", (c.repo / "audit" / "lean").string()};
    for (const fs::path& path : lean_paths(c, a)) support.insert(support.end(), {"--lean-path", path.string()});
    if (execute(support) != 0) return 2;
    std::vector<std::string> audit = {"python3", (c.repo / "search" / "lean_build_graph.py").string(),
        jstring(manifest, "entry"), "--roots"};
    for (const Json& root : manifest.at("roots").as_array()) audit.push_back(root.as_string());
    audit.insert(audit.end(), {"--lean", fs::absolute(a.get("--lean", which("lean"))).string(),
        "--oleans", (out / "oleans").string(), "--logs", (out / "lean-audit").string(), "--audit",
        jstring(manifest, "audit_theorem"), "--jobs", std::to_string(a.integer("--jobs", 1)), "--cpus",
        std::to_string(a.integer("--cpus", 1)), "--seconds", std::to_string(a.integer("--lean-seconds", 225))});
    for (const fs::path& path : lean_paths(c, a)) audit.insert(audit.end(), {"--lean-path", path.string()});
    audit.insert(audit.end(), {"--lean-path", (out / "ae-reference-support").string()});
    const int audit_rc = execute(audit);
    const fs::path index = out / "lean-audit" / "index.json";
    const bool audited = (audit_rc == 0 || audit_rc == 2) && fs::is_regular_file(index) &&
        ae::parse_json(ae::read_file(index), true).at("independently_audited").as_bool();
    set_member(status, "external_terminal", jstr(audited ? "screened" : "conditional_transfer_unproved"));
    set_member(status, "lean_end_to_end", jstr(audited ? "audited" : "failed"));
    set_member(status, "audit_theorem", jstr(jstring(manifest, "audit_theorem")));
    set_member(status, "lean_audit", jstr(index.string()));
    save_status();
    return audited ? 0 : 2;
}

int run_word(const Context& c, const Arguments& a) {
    if (a.positional.size() != 2 || !a.has("--out"))
        throw std::runtime_error("run_word.py needs AIG WORD_SPEC and --out");
    std::vector<std::string> argv = {(c.bin / "ae-run").string(), "word", a.positional[0], a.positional[1],
        "--out", a.get("--out")};
    append_common(argv, c, a, solver_path(a));
    if (a.has("--no-cert")) argv.push_back("--no-cert");
    if (a.has("--aggregate")) argv.push_back("--aggregate");
    if (a.has("--continue")) argv.push_back("--continue");
    if (a.has("--report")) argv.insert(argv.end(), {"--report", a.get("--report")});
    return execute(argv);
}

int prepare_lean(const Context& c, const Arguments& a) {
    if (a.positional.size() != 3) throw std::runtime_error("prepare_lean.py needs AIG EVIDENCE OUT");
    std::vector<std::string> argv = {(c.bin / "ae-emit").string(), "prepare-lean",
        a.positional[0], a.positional[1], a.positional[2], "--solver", solver_path(a),
        "--support-dir", (c.repo / "search").string()};
    if (a.has("--module-prefix")) argv.insert(argv.end(), {"--module-prefix", a.get("--module-prefix")});
    return execute(argv);
}

int lean_build_graph(const Context& c, const Arguments& a) {
    if (a.positional.empty() || !a.has("--logs")) throw std::runtime_error("lean_build_graph.py needs ENTRY and --logs");
    const fs::path entry = fs::weakly_canonical(a.positional[0]);
    const fs::path manifest_path = entry.parent_path() / "build-manifest.json";
    const Json manifest = ae::parse_json(ae::read_file(manifest_path), true);
    std::string prefix = a.get("--module-prefix");
    if (prefix.empty()) {
        const std::string theorem = jstring(manifest, "audit_theorem");
        const std::string root = "AffinityEngine.";
        const std::size_t end = theorem.find(".End2End");
        if (theorem.starts_with(root) && end != std::string::npos && end > root.size())
            prefix = theorem.substr(root.size(), end - root.size());
    }
    const fs::path proof = manifest_path.parent_path();
    fs::path rows_root = proof / "rows";
    if (const Json* roots = manifest.find("roots"); roots && roots->as_array().size() > 1)
        rows_root = roots->as_array()[1].as_string();
    fs::path spec_path = rows_root / "input-spec.json";
    if (!prefix.empty()) spec_path = rows_root / prefix / "input-spec.json";
    if (!fs::is_regular_file(spec_path))
        spec_path = rows_root / proof.filename() / "input-spec.json";
    if (!fs::is_regular_file(spec_path)) {
        const Json* embedded = manifest.find("spec");
        if (!embedded) throw std::runtime_error("cannot reconstruct trusted InputSpec for ae-audit");
        spec_path = proof / "audit-input-spec.json";
        ae::write_file(spec_path, ae::spec::input_spec_from_obj(*embedded).canonical_json());
    }
    std::string raw = a.get("--raw");
    if (raw.empty()) {
        const fs::path hex = proof / "original-source.hex";
        if (!fs::is_regular_file(hex)) throw std::runtime_error("lean_build_graph.py needs --raw or original-source.hex");
        raw = (fs::path(a.get("--logs")) / "original.aig").string();
        fs::create_directories(a.get("--logs"));
        ae::write_file(raw, hex_decode(ae::read_file(hex)));
    }
    std::string spec = a.get("--spec");
    if (spec.empty()) {
        spec = (fs::path(a.get("--logs")) / "input-spec.json").string();
        fs::create_directories(a.get("--logs"));
        ae::write_file(spec, ae::spec::load_input_spec(ae::read_file(spec_path)).canonical_json());
    }
    const std::string auditor = a.get("--ae-audit", (c.repo / "build" / "audit" / "ae-audit").string());
    std::vector<std::string> argv = {auditor, "--manifest", manifest_path.string(), "--raw", raw,
        "--spec", spec, "--policy", a.get("--policy", (c.repo / "schemas" / "axiom-policy.json").string()),
        "--schema", a.get("--schema", (c.repo / "audit" / "statement-schema.json").string()),
        "--out", a.get("--logs"), "--trusted-lean",
        a.get("--trusted-lean", (c.repo / "audit" / "lean").string()), "--lean", a.get("--lean", which("lean")),
        "--jobs", std::to_string(a.integer("--jobs", 1)), "--cpus", std::to_string(a.integer("--cpus", 1))};
    if (!prefix.empty()) argv.insert(argv.end(), {"--module-prefix", prefix});
    for (const fs::path& path : lean_paths(c, a)) argv.insert(argv.end(), {"--lean-path", path.string()});
    return execute(argv);
}

}  // namespace

int main(int argc, char** argv) {
    try {
        if (argc < 2) {
            std::cerr << "usage: affinity-run {run_search.py|prepare_lean.py|lean_build_graph.py|run_with_lean.py|run_word.py} ...\n";
            return 2;
        }
        const Context c = context_of(argv[0]);
        const std::string script = argv[1];
        const Arguments args = parse(argc, argv, script);
        if (script == "run_search.py") return run_search(c, args);
        if (script == "prepare_lean.py") return prepare_lean(c, args);
        if (script == "lean_build_graph.py") return lean_build_graph(c, args);
        if (script == "run_with_lean.py") return run_with_lean(c, args);
        if (script == "run_word.py") return run_word(c, args);
        throw std::runtime_error("unknown reference runner " + script);
    } catch (const std::exception& error) {
        std::cerr << "affinity-run: " << error.what() << "\n";
        return 2;
    }
}
