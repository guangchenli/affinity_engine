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
    bool no_cert = false;
};

[[noreturn]] void usage(const std::string& message) {
    std::cerr << message << '\n'
              << "usage: ae-carry RAW.aig --frontier DIR --roster roster.json --out DIR\n"
                 "                --solver CADICAL --checker CMD\n"
                 "                [--seconds N] [--conflicts N] [--max-window N] [--beam N]\n"
                 "                [--no-cert]\n";
    std::exit(2);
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
        else if (flag == "--seconds") args.seconds = std::stoi(next());
        else if (flag == "--conflicts") args.conflicts = std::stoll(next());
        else if (flag == "--max-window") args.max_window = std::stoi(next());
        else if (flag == "--beam") args.beam = std::stoi(next());
        else if (flag == "--no-cert") args.no_cert = true;
        else if (flag.starts_with("--")) usage("unknown flag " + flag);
        else positional.push_back(flag);
    }
    if (positional.size() != 1) usage("expected exactly one RAW.aig path");
    args.raw = positional[0];
    if (args.frontier.empty() || args.roster.empty() || args.out.empty() || args.solver.empty())
        usage("--frontier, --roster, --out and --solver are required");
    return args;
}

}  // namespace

int main(int argc, char** argv) {
    try {
        const Args args = parse_args(argc, argv);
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
