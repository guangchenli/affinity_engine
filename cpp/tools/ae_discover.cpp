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

namespace {
// Parse an integer budget with a name in the diagnostic; a bare ``stoll``
// ``what()`` gave no signal about which flag was malformed (audit M8).
long long parse_int(const std::string& text, const std::string& name) {
    std::size_t pos = 0;
    long long value = 0;
    try {
        value = std::stoll(text, &pos);
    } catch (const std::exception&) {
        throw std::runtime_error(name + " expects an integer");
    }
    if (pos != text.size()) throw std::runtime_error(name + " expects an integer");
    return value;
}
}  // namespace

int main(int argc, char** argv) {
    std::vector<std::string> positional;
    std::string out;
    candidates::DiscoveryConfig config;
    config.jobs = 1;
    try {
        for (int i = 1; i < argc; ++i) {
            std::string arg = argv[i];
            auto value = [&]() -> std::string {
                if (i + 1 >= argc) throw std::runtime_error("missing value for " + arg);
                return argv[++i];
            };
            if (arg == "--out") out = value();
            else if (arg == "--jobs") config.jobs = parse_int(value(), "--jobs");
            else if (arg == "--exact-nodes") config.budget.exact_nodes = parse_int(value(), "--exact-nodes");
            else if (arg == "--retry-nodes") config.budget.retry_nodes = parse_int(value(), "--retry-nodes");
            else if (arg == "--bracket-nodes") config.budget.bracket_nodes = parse_int(value(), "--bracket-nodes");
            else if (arg == "--lp-iterations") config.budget.lp_iterations = parse_int(value(), "--lp-iterations");
            else positional.push_back(arg);
        }
        if (positional.size() != 2 || out.empty()) {
            std::cerr << "usage: ae-discover RAW FRONTIER_DIR --out OUT_DIR "
                         "[--exact-nodes N] [--retry-nodes N] [--bracket-nodes N]\n";
            return 2;
        }
        // A negative solver budget is rejected rather than silently ignored
        // (audit M8: the CLI previously exited 0 with an invalid limit).
        auto require_nonneg = [](long long v, const char* name) {
            if (v < 0) throw std::runtime_error(std::string(name) + " must be nonnegative");
        };
        require_nonneg(config.budget.exact_nodes, "--exact-nodes");
        require_nonneg(config.budget.retry_nodes, "--retry-nodes");
        require_nonneg(config.budget.bracket_nodes, "--bracket-nodes");
        require_nonneg(config.budget.lp_iterations, "--lp-iterations");
        if (config.jobs < 1) throw std::runtime_error("--jobs must be at least 1");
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
