// Thin C++ driver for the M5 P4 proof-source generators (detail/emit.hpp).
//
// Subcommands mirror the individual search/emit_*.py reference scripts.  The
// output is the same Lean module the Python emitter writes; it is audited
// independently by lean_build_graph.py (M5-plan P4).
#include "affinity_engine/detail/emit.hpp"
#include "affinity_engine/detail/io.hpp"

#include <cstdlib>
#include <iostream>
#include <string>
#include <vector>

namespace ae = affinity_engine::detail;
namespace emit = affinity_engine::detail::emit;
namespace fs = std::filesystem;
using Json = affinity_engine::detail::Json;

namespace {

[[noreturn]] void usage(const std::string& message) {
    std::cerr << message << '\n'
              << "usage:\n"
                 "  ae-emit screen CNF PROOF.lrat\n"
                 "  ae-emit leaf-name DIR\n"
                 "  ae-emit route EVIDENCE OUT.json\n"
                 "  ae-emit screened-lrat FOLDER OUT RAW [--module-prefix P]\n"
                 "  ae-emit weighted-chain EVIDENCE OUT [--module-prefix P]\n"
                 "  ae-emit terminal-bound RESULT FRONTIER.json CNF_MODULE OUT [--module-prefix P]\n"
                 "  ae-emit frontier-bound ORIGINAL FRONTIER_DIR OUT [--module-prefix P]\n"
                 "  ae-emit edge-composition FOLDER FRONTIER LO_MODULE HI_MODULE OUT [--module-prefix P]\n"
                 "  ae-emit edge-bound FOLDER CNF_MODULE OUT RULES... [--bind-only] [--base-aig A] "
                 "[--module-prefix P]\n"
                 "  ae-emit direct-chain DIRECT_PATHS FRONTIER OUT RULES... [--module-prefix P]\n"
                 "  ae-emit guard-selectors REFINEMENT OUT RULES... [--module-prefix P]\n"
                 "  ae-emit guard-bridge EVIDENCE OUT [--endpoint-path NAME] "
                 "[--frontier-module M] [--module-prefix P]\n";
    std::exit(2);
}

struct Opts {
    std::string prefix;
};

Opts parse_opts(int argc, char** argv, int from) {
    Opts o;
    for (int i = from; i < argc; ++i) {
        const std::string flag = argv[i];
        auto next = [&]() -> std::string {
            if (i + 1 >= argc) usage("missing value for " + flag);
            return argv[++i];
        };
        if (flag == "--module-prefix") o.prefix = next();
        else if (flag.starts_with("--")) usage("unknown flag " + flag);
        else usage("unexpected argument " + flag);
    }
    o.prefix = emit::validated_prefix(o.prefix);
    return o;
}

std::string route_dump(const emit::Route& route) {
    std::vector<Json> steps;
    for (const auto& step : route.steps) {
        steps.push_back(Json::object({
            {"folder", Json::string(step.folder.string())},
            {"bridge", Json::boolean(step.bridge)},
        }));
    }
    std::vector<std::pair<std::string, Json>> root;
    root.emplace_back("steps", Json::array(std::move(steps)));
    return Json::object(std::move(root)).canonical_dump();
}

}  // namespace

int main(int argc, char** argv) {
    try {
        if (argc < 2) usage("missing subcommand");
        const std::string cmd = argv[1];
        if (cmd == "screen") {
            if (argc != 4) usage("screen needs CNF and PROOF.lrat");
            const bool ok = emit::screen_rup_check(argv[2], ae::read_file(argv[3]));
            if (ok) std::cout << "VERIFIED RUP UNSAT\n";
            return ok ? 0 : 1;
        }
        if (cmd == "leaf-name") {
            if (argc != 3) usage("leaf-name needs DIR");
            std::cout << emit::leaf_name(argv[2]) << "\n";
            return 0;
        }
        if (cmd == "route") {
            if (argc != 4) usage("route needs EVIDENCE and OUT.json");
            const emit::Route route = emit::read_route(argv[2]);
            ae::write_file(argv[3], route_dump(route) + "\n");
            std::cout << "route steps: " << route.steps.size() << "\n";
            return 0;
        }
        if (cmd == "screened-lrat") {
            if (argc < 5) usage("screened-lrat needs FOLDER OUT RAW");
            Opts o = parse_opts(argc, argv, 5);
            auto src = emit::emit_screened_lrat_artifact(argv[2], argv[3], argv[4], o.prefix);
            if (!src) {
                std::cerr << "receipt is not rup_checked\n";
                return 1;
            }
            std::cout << src->string() << "\n";
            return 0;
        }
        if (cmd == "weighted-chain") {
            if (argc < 4) usage("weighted-chain needs EVIDENCE and OUT");
            Opts o = parse_opts(argc, argv, 4);
            emit::emit_weighted_chain(argv[2], argv[3], "FreshRawInput", "GuardBridge", "RawTerminal",
                                      o.prefix);
            std::cout << argv[3] << "\n";
            return 0;
        }
        if (cmd == "terminal-bound") {
            if (argc < 6) usage("terminal-bound needs RESULT FRONTIER CNF_MODULE OUT");
            Opts o = parse_opts(argc, argv, 6);
            emit::emit_terminal_bound(argv[2], argv[3], argv[4], argv[5], o.prefix);
            std::cout << argv[5] << "\n";
            return 0;
        }
        if (cmd == "frontier-bound") {
            if (argc < 5) usage("frontier-bound needs ORIGINAL FRONTIER_DIR OUT");
            Opts o = parse_opts(argc, argv, 5);
            emit::emit_frontier_bound(argv[2], argv[3], argv[4], o.prefix);
            std::cout << argv[4] << "\n";
            return 0;
        }
        if (cmd == "edge-composition") {
            if (argc < 7) usage("edge-composition needs FOLDER FRONTIER LO HI OUT");
            Opts o = parse_opts(argc, argv, 7);
            emit::emit_edge_composition(argv[2], argv[3], argv[4], argv[5], argv[6], "FreshRawInput",
                                        o.prefix);
            std::cout << argv[6] << "\n";
            return 0;
        }
        if (cmd == "edge-bound" || cmd == "direct-chain") {
            const int fixed = cmd == "edge-bound" ? 5 : 5;  // folder cnf out / paths frontier out
            if (cmd == "edge-bound" && argc < 6) usage("edge-bound needs FOLDER CNF_MODULE OUT RULES...");
            if (cmd == "direct-chain" && argc < 6) usage("direct-chain needs DIRECT_PATHS FRONTIER OUT RULES...");
            std::vector<std::string> rules;
            std::string prefix;
            bool bind_only = false;
            std::string base_aig;
            for (int i = fixed; i < argc; ++i) {
                const std::string flag = argv[i];
                if (flag == "--bind-only") {
                    if (cmd != "edge-bound") usage("--bind-only is edge-bound only");
                    bind_only = true;
                } else if (flag == "--base-aig") {
                    if (i + 1 >= argc) usage("missing value for --base-aig");
                    base_aig = argv[++i];
                } else if (flag == "--module-prefix") {
                    if (i + 1 >= argc) usage("missing value for --module-prefix");
                    prefix = argv[++i];
                } else if (flag.starts_with("--")) {
                    usage("unknown flag " + flag);
                } else {
                    rules.push_back(flag);
                }
            }
            prefix = emit::validated_prefix(prefix);
            std::vector<fs::path> rule_paths;
            for (const std::string& r : rules) rule_paths.emplace_back(r);
            if (cmd == "edge-bound") {
                std::optional<fs::path> base;
                if (!base_aig.empty()) base = fs::path(base_aig);
                emit::emit_edge_bound(argv[2], rule_paths, argv[3], argv[4], bind_only, base, prefix);
            } else {
                emit::emit_direct_chain(argv[2], argv[3], argv[4], rule_paths, prefix);
            }
            return 0;
        }
        if (cmd == "guard-selectors") {
            if (argc < 5) usage("guard-selectors needs REFINEMENT OUT RULES...");
            std::vector<fs::path> rules;
            std::string prefix;
            for (int i = 4; i < argc; ++i) {
                const std::string flag = argv[i];
                if (flag == "--module-prefix") {
                    if (i + 1 >= argc) usage("missing value for --module-prefix");
                    prefix = argv[++i];
                } else if (flag.starts_with("--")) {
                    usage("unknown flag " + flag);
                } else {
                    rules.emplace_back(flag);
                }
            }
            prefix = emit::validated_prefix(prefix);
            emit::emit_guard_selectors(argv[2], argv[3], rules, prefix);
            return 0;
        }
        if (cmd == "guard-bridge") {
            if (argc < 4) usage("guard-bridge needs EVIDENCE OUT");
            std::string prefix, endpoint_path, frontier_module = "FreshRawInput";
            for (int i = 4; i < argc; ++i) {
                const std::string flag = argv[i];
                auto next = [&]() -> std::string {
                    if (i + 1 >= argc) usage("missing value for " + flag);
                    return argv[++i];
                };
                if (flag == "--module-prefix") prefix = next();
                else if (flag == "--endpoint-path") endpoint_path = next();
                else if (flag == "--frontier-module") frontier_module = next();
                else usage("unknown flag " + flag);
            }
            prefix = emit::validated_prefix(prefix);
            emit::emit_guard_bridge(argv[2], argv[3], endpoint_path, frontier_module, prefix);
            return 0;
        }
        usage("unknown subcommand " + cmd);
    } catch (const std::exception& exc) {
        std::cerr << "ae-emit: " << exc.what() << "\n";
        return 2;
    }
}
