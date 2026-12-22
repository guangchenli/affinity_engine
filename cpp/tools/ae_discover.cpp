// M5 G: process-in-library candidate discovery.
//
// The C++ replacement for the ``run_carry_discovery.py`` front end: it reads the
// same frozen frontier evidence package (original AIG + augmented reference +
// weighted-frontiers.json), fits the sampled carries with the in-process LP/MIP
// layer and writes the same ``candidate-roster.json`` (exact/interval records and
// status_by_job).  No Python, SciPy or subprocess is involved.
#include "affinity_engine/detail/candidates.hpp"
#include "affinity_engine/detail/io.hpp"
#include "affinity_engine/detail/search.hpp"

#include <iostream>
#include <string>
#include <vector>

namespace candidates = affinity_engine::detail::candidates;

int main(int argc, char** argv) {
    std::vector<std::string> positional;
    std::string out;
    candidates::DiscoveryConfig config;
    config.jobs = 1;
    for (int i = 1; i < argc; ++i) {
        std::string arg = argv[i];
        if (arg == "--out" && i + 1 < argc) out = argv[++i];
        else if (arg == "--jobs" && i + 1 < argc) config.jobs = std::stoi(argv[++i]);
        else if (arg == "--exact-nodes" && i + 1 < argc) config.budget.exact_nodes = std::stoll(argv[++i]);
        else if (arg == "--retry-nodes" && i + 1 < argc) config.budget.retry_nodes = std::stoll(argv[++i]);
        else if (arg == "--bracket-nodes" && i + 1 < argc) config.budget.bracket_nodes = std::stoll(argv[++i]);
        else if (arg == "--lp-iterations" && i + 1 < argc) config.budget.lp_iterations = std::stoll(argv[++i]);
        else positional.push_back(arg);
    }
    if (positional.size() != 2 || out.empty()) {
        std::cerr << "usage: ae-discover RAW FRONTIER_DIR --out OUT_DIR "
                     "[--exact-nodes N] [--retry-nodes N] [--bracket-nodes N]\n";
        return 2;
    }
    try {
        std::map<std::string, int> status;
        auto roster = candidates::run_carry_discovery(
            positional[0], positional[1], out, config, status);
        std::cout << "candidate roster: " << out << "/candidate-roster.json\n";
        (void)roster;
        for (const auto& [name, code] : status)
            if (code != 0) return 1;
        return 0;
    } catch (const std::exception& error) {
        std::cerr << "ae-discover: " << error.what() << '\n';
        return 2;
    }
}
