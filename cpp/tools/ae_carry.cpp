// Thin CLI adapter for the in-process carry search (detail::run).
//
// The algorithm lives in the library so the public Engine and this tool share
// one implementation (M5 plan P5a).  The CLI only parses arguments; it never
// changes the working directory, calls exit() for control flow or depends on
// mutable global configuration.
#include "affinity_engine/detail/io.hpp"
#include "affinity_engine/detail/run.hpp"

#include <cstdlib>
#include <iostream>
#include <limits>
#include <string>
#include <vector>

namespace run = affinity_engine::detail::run;

namespace {

struct Args {
    std::string raw;
    std::string frontier;
    std::string roster;
    std::string out;
    std::string solver;
    std::string checker;
    int seconds = 16;
    long long conflicts = 5000000;
    int max_window = 13;
    int beam = 16;
    int jobs = 1;
    int pred_candidates = 3;
    long long probe_conflicts = 50000;
    bool allow_relaxed_window = false;
    bool refine = false;
    int refine_attempts = 2;
    int refine_samples = 65536;
    bool prefer_short_chain = false;
    int recovery_rounds = 4;
    std::vector<int> exclude_cuts;
    int early_terminal_seconds = 300;
    bool no_cert = false;
};

[[noreturn]] void usage(const std::string& message) {
    std::cerr << message << '\n'
              << "usage: ae-carry RAW.aig --frontier DIR --roster roster.json --out DIR\n"
                 "                --solver CADICAL --checker CMD\n"
                 "                [--seconds N] [--conflicts N] [--max-window N] [--beam N]\n"
                 "                [--jobs N] [--pred-candidates N] [--probe-conflicts N]\n"
                 "                [--allow-relaxed-window]\n"
                 "                [--refine] [--refine-attempts N] [--refine-samples N]\n"
                 "                [--prefer-short-chain] [--recovery-rounds N]\n"
                 "                [--early-terminal-seconds N]\n"
                 "                [--exclude-cut C...] [--no-cert]\n";
    std::exit(2);
}

// Reject a non-integer or trailing-garbage value instead of silently reading a
// prefix (``-1`` was skipped, ``1junk`` became 1); run_search.py:76,83-84 rejects
// the same inputs (audit N7/N8).
int parse_int(const std::string& flag, const std::string& text) {
    std::size_t pos = 0;
    long long value = 0;
    try {
        value = std::stoll(text, &pos);
    } catch (const std::exception&) {
        usage("invalid integer for " + flag + ": " + text);
    }
    if (pos != text.size()) usage("invalid integer for " + flag + ": " + text);
    if (value < std::numeric_limits<int>::min() || value > std::numeric_limits<int>::max())
        usage("integer out of range for " + flag);
    return static_cast<int>(value);
}

// Parse a possibly-64-bit value without narrowing it (the solver budget is
// range-checked by ``resolve_conflicts``; audit F7).
long long parse_ll(const std::string& flag, const std::string& text) {
    std::size_t pos = 0;
    long long value = 0;
    try {
        value = std::stoll(text, &pos);
    } catch (const std::exception&) {
        usage("invalid integer for " + flag + ": " + text);
    }
    if (pos != text.size()) usage("invalid integer for " + flag + ": " + text);
    return value;
}

Args parse_args(int argc, char** argv) {
    Args args;
    std::vector<std::string> positional;
    for (int i = 1; i < argc; ++i) {
        const std::string flag = argv[i];
        auto next = [&]() -> std::string {
            if (i + 1 >= argc) usage("missing value for " + flag);
            return argv[++i];
        };
        if (flag == "--frontier") args.frontier = next();
        else if (flag == "--roster") args.roster = next();
        else if (flag == "--out") args.out = next();
        else if (flag == "--solver") args.solver = next();
        else if (flag == "--checker") args.checker = next();
        else if (flag == "--seconds") args.seconds = parse_int(flag, next());
        else if (flag == "--conflicts") args.conflicts = parse_ll(flag, next());
        else if (flag == "--max-window") args.max_window = parse_int(flag, next());
        else if (flag == "--beam") args.beam = parse_int(flag, next());
        else if (flag == "--jobs") args.jobs = parse_int(flag, next());
        else if (flag == "--pred-candidates") args.pred_candidates = parse_int(flag, next());
        else if (flag == "--probe-conflicts") args.probe_conflicts = parse_ll(flag, next());
        else if (flag == "--allow-relaxed-window") args.allow_relaxed_window = true;
        else if (flag == "--refine") args.refine = true;
        else if (flag == "--refine-attempts") args.refine_attempts = parse_int(flag, next());
        else if (flag == "--refine-samples") args.refine_samples = parse_int(flag, next());
        else if (flag == "--prefer-short-chain") args.prefer_short_chain = true;
        else if (flag == "--recovery-rounds") args.recovery_rounds = parse_int(flag, next());
        else if (flag == "--early-terminal-seconds") args.early_terminal_seconds = parse_int(flag, next());
        else if (flag == "--exclude-cut") {
            const std::string first = next();
            if (first.starts_with("--")) usage("missing value for --exclude-cut");
            args.exclude_cuts.push_back(parse_int(flag, first));
            while (i + 1 < argc && !std::string(argv[i + 1]).starts_with("--"))
                args.exclude_cuts.push_back(parse_int(flag, argv[++i]));
        } else if (flag == "--no-cert") args.no_cert = true;
        else if (flag.starts_with("--")) usage("unknown flag " + flag);
        else positional.push_back(flag);
    }
    if (positional.size() != 1) usage("expected exactly one RAW.aig path");
    args.raw = positional[0];
    if (args.frontier.empty() || args.roster.empty() || args.out.empty() || args.solver.empty())
        usage("--frontier, --roster, --out and --solver are required");
    // run_search.py:83-84 rejects a negative recovery-rounds / conflicts budget.
    if (args.recovery_rounds < 0) usage("--recovery-rounds must be nonnegative");
    if (args.conflicts < 0) usage("--conflicts must be nonnegative");
    if (args.seconds < 0) usage("--seconds must be nonnegative");
    if (args.probe_conflicts < 0) usage("--probe-conflicts must be nonnegative");
    if (args.pred_candidates < 1) usage("--pred-candidates must be positive");
    return args;
}

}  // namespace

int main(int argc, char** argv) {
    try {
        Args args = parse_args(argc, argv);
        // solver_budget.resolve_conflicts: a zero ``--conflicts`` falls back to
        // AFFINITY_ENGINE_CONFLICTS (carry_edges.py's ``conflicts or
        // conflict_limit()``), so the CLI's terminal queries honour the
        // environment exactly like the Python reference (audit R5).  The value
        // stays 64-bit and is range-checked against the solver's 32-bit limit
        // (a wider value is an error, never a silent wrap; audit F7).
        args.conflicts = affinity_engine::detail::search::resolve_conflicts(args.conflicts);
        run::CarrySearchInputs in;
        in.raw_aig = args.raw;
        in.frontier = args.frontier;
        in.roster = args.roster;
        in.out = args.out;
        in.solver_path = args.solver;
        in.checker_path = args.checker;  // empty => in-process C++ RUP screen
        in.seconds = args.seconds;
        in.conflicts = args.conflicts;
        in.max_window = args.max_window;
        in.beam = args.beam;
        in.jobs = args.jobs;
        in.pred_candidates = args.pred_candidates;
        in.probe_conflicts = args.probe_conflicts;
        in.allow_relaxed_window = args.allow_relaxed_window;
        in.refine = args.refine;
        in.refine_attempts = args.refine_attempts;
        in.refine_samples = args.refine_samples;
        in.prefer_short_chain = args.prefer_short_chain;
        in.recovery_rounds = args.recovery_rounds;
        in.exclude_cuts = args.exclude_cuts;
        in.early_terminal_seconds = args.early_terminal_seconds;
        in.no_cert = args.no_cert;
        const run::CarrySearchOutcome outcome = run::run_carry_search(in, run::RunControl{});
        if (outcome.closed) {
            std::cout << "terminal: screened\n";
            return 0;
        }
        std::cerr << "terminal: " << outcome.detail << '\n';
        return 2;
    } catch (const std::exception& error) {
        std::cerr << "ae-carry: " << error.what() << '\n';
        return 3;
    }
}
