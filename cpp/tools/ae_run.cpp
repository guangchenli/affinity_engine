// Thin C++ driver for the M5 P4 4.7 hybrid proof drivers (detail/run.hpp).
//
// ``with-lean`` mirrors search/run_with_lean.py and ``word`` mirrors
// search/run_word.py.  ``--native-runner`` selects the pure C++ search chain;
// without it the historical Python front end is used.  Proof generation uses
// the ported C++ emitters and the
// independent audit uses the *out-of-library* ``ae-audit`` (interface v3, kernel
// type exactly ``AEAudit.Claim R``), which links nothing from libaffinity_engine.
#include "affinity_engine/detail/run.hpp"

#include <cstdlib>
#include <iostream>
#include <string>
#include <unistd.h>
#include <vector>

namespace run = affinity_engine::detail::run;
namespace fs = std::filesystem;

namespace {

std::string shell_quote(const std::string& value) {
    std::string out = "'";
    for (char c : value) out += (c == '\'') ? "'\\''" : std::string(1, c);
    out += "'";
    return out;
}

[[noreturn]] void usage(const std::string& message) {
    std::cerr << message << '\n'
              << "usage:\n"
                 "  ae-run with-lean RAW --input-spec SPEC --out DIR --search-dir DIR "
                 "[--module-prefix P] [--solver S] [--affine-extractor A] [--model M] "
                 "[--solver-seconds N] [--conflicts N] [--recovery-rounds N] [--refine-attempts N] "
                 "[--jobs N] [--cpus N] [--lean L] [--lean-path D]... [--lean-seconds N] "
                 "[--lean-memory-mib N] [--no-cert] [--resume-lean] [--python PY] "
                 "[--search-python PY] [--native-runner PATH]\n"
                 "  ae-run word AIG WORD_SPEC --out DIR --search-dir DIR [--model M] [--solver S] "
                 "[--affine-extractor A] [--solver-seconds N] [--conflicts N] [--recovery-rounds N] "
                 "[--refine-attempts N] [--jobs N] [--cpus N] [--lean L] [--lean-path D]... "
                 "[--lean-seconds N] [--lean-memory-mib N] [--no-cert] [--aggregate] [--continue] "
                 "[--report R] [--python PY] [--search-python PY] [--native-runner PATH]\n";
    std::exit(2);
}

std::string env_or(const char* name, const std::string& fallback) {
    const char* value = std::getenv(name);
    return (value && *value) ? std::string(value) : fallback;
}

std::string which(const char* name) {
    const char* path = std::getenv("PATH");
    if (path == nullptr) return {};
    std::string paths(path);
    std::size_t start = 0;
    while (start <= paths.size()) {
        const std::size_t colon = paths.find(':', start);
        std::string dir = paths.substr(start, colon - start);
        if (!dir.empty()) {
            std::string candidate = dir + "/" + name;
            if (::access(candidate.c_str(), X_OK) == 0) return candidate;
        }
        if (colon == std::string::npos) break;
        start = colon + 1;
    }
    return {};
}

struct Common {
    std::string search_dir;
    std::string prefix;
    std::string solver;
    std::string affine_extractor;
    std::string model;
    std::string python = "python3";
    std::string search_python = "python3";
    std::string native_runner;
    std::string lean;
    std::string ae_audit;
    std::string policy;
    std::string schema;
    std::string trusted_lean;
    std::vector<fs::path> lean_paths;
    int solver_seconds = 16;
    long long conflicts = 5000000;
    int recovery_rounds = 4;
    int refine_attempts = 1;
    int jobs = 1;
    int cpus = 1;
    int lean_seconds = 225;
    int lean_memory_mib = 4160;
    bool no_cert = false;
};

void fill_common(Common& c, bool& resume_lean) {
    (void)resume_lean;
    if (c.search_dir.empty()) usage("--search-dir is required");
    if (c.solver.empty()) c.solver = env_or("CADICAL", which("cadical"));
    if (c.solver.empty()) usage("set CADICAL or --solver to the CaDiCaL executable");
    const fs::path search = c.search_dir;
    if (c.affine_extractor.empty()) {
        const fs::path candidate = search.parent_path() / "affine-extract";
        c.affine_extractor = candidate.string();
        if (!fs::exists(candidate)) {
            const fs::path build = search.parent_path() / "scripts" / "build_affine.sh";
            if (fs::exists(build)) {
                const std::string cmd = "bash " + shell_quote(build.string());
                if (std::system(cmd.c_str()) != 0)
                    usage("could not build the affine extractor");
            }
        }
    }
    if (!fs::exists(c.affine_extractor))
        usage("cannot find the affine extractor at " + c.affine_extractor);
    if (c.model.empty()) c.model = "auto";
    if (c.no_cert) return;
    if (c.lean.empty()) c.lean = env_or("LEAN", which("lean"));
    if (c.lean.empty()) usage("set LEAN or --lean to the Lean executable, or pass --no-cert");
    // The out-of-library independent auditor and its trusted inputs default
    // relative to the repository (the parent of --search-dir).
    const fs::path repo = search.parent_path();
    if (c.ae_audit.empty()) {
        for (const fs::path p : {repo / "build" / "audit" / "ae-audit",
                                 repo / "audit" / "build" / "ae-audit"})
            if (fs::exists(p)) { c.ae_audit = p.string(); break; }
        if (c.ae_audit.empty()) c.ae_audit = (repo / "build" / "audit" / "ae-audit").string();
    }
    if (c.policy.empty()) c.policy = (repo / "schemas" / "axiom-policy.json").string();
    if (c.schema.empty()) c.schema = (repo / "audit" / "statement-schema.json").string();
    if (c.trusted_lean.empty()) c.trusted_lean = (repo / "audit" / "lean").string();
}

}  // namespace

int main(int argc, char** argv) {
    try {
        if (argc < 2) usage("missing subcommand");
        const std::string cmd = argv[1];
        if (cmd != "with-lean" && cmd != "word") usage("unknown subcommand " + cmd);
        const int positional = cmd == "with-lean" ? 1 : 2;
        if (argc < 2 + positional) usage(cmd + " needs " + std::to_string(positional) + " path(s)");
        Common c;
        std::string input_spec, out, report, word_spec;
        bool resume_lean = false;
        bool aggregate = false;
        bool keep_going = false;
        for (int i = 2 + positional; i < argc; ++i) {
            const std::string flag = argv[i];
            auto next = [&]() -> std::string {
                if (i + 1 >= argc) usage("missing value for " + flag);
                return argv[++i];
            };
            if (flag == "--input-spec") input_spec = next();
            else if (flag == "--word-spec") word_spec = next();
            else if (flag == "--out") out = next();
            else if (flag == "--report") report = next();
            else if (flag == "--search-dir") c.search_dir = next();
            else if (flag == "--module-prefix") c.prefix = next();
            else if (flag == "--solver") c.solver = next();
            else if (flag == "--affine-extractor") c.affine_extractor = next();
            else if (flag == "--model") c.model = next();
            else if (flag == "--python") c.python = next();
            else if (flag == "--search-python") c.search_python = next();
            else if (flag == "--native-runner") c.native_runner = next();
            else if (flag == "--lean") c.lean = next();
            else if (flag == "--ae-audit") c.ae_audit = next();
            else if (flag == "--policy") c.policy = next();
            else if (flag == "--schema") c.schema = next();
            else if (flag == "--trusted-lean") c.trusted_lean = next();
            else if (flag == "--lean-path") c.lean_paths.emplace_back(next());
            else if (flag == "--solver-seconds") c.solver_seconds = std::stoi(next());
            else if (flag == "--conflicts") c.conflicts = std::stoll(next());
            else if (flag == "--recovery-rounds") c.recovery_rounds = std::stoi(next());
            else if (flag == "--refine-attempts") c.refine_attempts = std::stoi(next());
            else if (flag == "--jobs") c.jobs = std::stoi(next());
            else if (flag == "--cpus") c.cpus = std::stoi(next());
            else if (flag == "--lean-seconds") c.lean_seconds = std::stoi(next());
            else if (flag == "--lean-memory-mib") c.lean_memory_mib = std::stoi(next());
            else if (flag == "--no-cert") c.no_cert = true;
            else if (flag == "--resume-lean") resume_lean = true;
            else if (flag == "--aggregate") aggregate = true;
            else if (flag == "--continue") keep_going = true;
            else usage("unknown flag " + flag);
        }
        if (out.empty()) usage("--out is required");
        const fs::path search = c.search_dir;
        fill_common(c, resume_lean);

        if (cmd == "with-lean") {
            if (input_spec.empty()) usage("with-lean needs --input-spec");
            run::WithLeanInputs in;
            in.raw = argv[2];
            in.input_spec = input_spec;
            in.out = out;
            in.module_prefix = c.prefix;
            in.solver = c.solver;
            in.affine_extractor = c.affine_extractor;
            in.model = c.model;
            in.solver_seconds = c.solver_seconds;
            in.conflicts = c.conflicts;
            in.recovery_rounds = c.recovery_rounds;
            in.refine_attempts = c.refine_attempts;
            in.jobs = c.jobs;
            in.cpus = c.cpus;
            in.lean_seconds = c.lean_seconds;
            in.lean_memory_mib = c.lean_memory_mib;
            in.no_cert = c.no_cert;
            in.resume_lean = resume_lean;
            in.lean = c.lean;
            in.lean_paths = c.lean_paths;
            in.ae_audit = c.ae_audit;
            in.policy = c.policy;
            in.schema = c.schema;
            in.trusted_lean = c.trusted_lean;
            in.support_dir = search;
            in.search_python = c.search_python;
            in.run_search_py = search / "run_search.py";
            in.native_runner = c.native_runner;
            in.python = c.python;
            in.lean_build_graph = search / "lean_build_graph.py";
            const run::WithLeanOutcome r = run::run_with_lean(in);
            if (r.audited) std::cout << "audited: " << r.audit_theorem << "\n";
            else std::cout << (r.screened ? "screened" : "unclosed") << ": " << r.detail << "\n";
            return r.audited || (c.no_cert && r.screened) ? 0 : 2;
        }
        if (word_spec.empty()) word_spec = argv[3];
        run::WordRunInputs in;
        in.aig = argv[2];
        in.word_spec = word_spec;
        in.out = out;
        in.model = c.model;
        in.solver_seconds = c.solver_seconds;
        in.conflicts = c.conflicts;
        in.recovery_rounds = c.recovery_rounds;
        in.refine_attempts = c.refine_attempts;
        in.jobs = c.jobs;
        in.cpus = c.cpus;
        in.lean_seconds = c.lean_seconds;
        in.lean_memory_mib = c.lean_memory_mib;
        in.no_cert = c.no_cert;
        in.keep_going = keep_going;
        in.aggregate = aggregate;
        in.solver = c.solver;
        in.affine_extractor = c.affine_extractor;
        in.lean = c.lean;
        in.lean_paths = c.lean_paths;
        in.ae_audit = c.ae_audit;
        in.policy = c.policy;
        in.schema = c.schema;
        in.trusted_lean = c.trusted_lean;
        in.support_dir = search;
        in.search_python = c.search_python;
        in.run_search_py = search / "run_search.py";
        in.native_runner = c.native_runner;
        in.python = c.python;
        in.lean_build_graph = search / "lean_build_graph.py";
        in.report = report;
        const run::WordRunOutcome r = run::run_word(in);
        std::cout << "{\"claim\": \"" << r.claim << "\", \"complete\": "
                  << (r.complete ? "true" : "false") << ", \"aggregate_audited\": "
                  << (r.aggregate_audited ? "true" : "false") << ", \"audited\": " << r.audited
                  << ", \"bits\": " << r.bit_count << "}\n";
        const bool ok = r.complete && (!aggregate || r.aggregate_audited);
        return ok ? 0 : 2;
    } catch (const std::exception& exc) {
        std::cerr << "ae-run: " << exc.what() << "\n";
        return 2;
    }
}
