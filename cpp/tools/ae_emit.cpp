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
namespace spec = affinity_engine::detail::spec;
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
                 "[--frontier-module M] [--module-prefix P]\n"
                 "  ae-emit row-aliases MANIFEST AIG OUT SOLVER [--base-module M] "
                 "[--base-field F] [--module-prefix P]\n"
                 "  ae-emit booth-math AUGMENTED ROWS OUT [--input-spec S | --a-width N --b-width N "
                 "[--c-width N]] [--model M] [--base-module M] [--base-field F] "
                 "[--math-sign-rows N...] [--swap-operands] [--module-prefix P]\n"
                 "  ae-emit math-join OUT [--input-spec S | --a-width N --b-width N [--c-width N]] "
                 "[--fresh-input-module M] [--product-bit N] [--model M] [--swap-operands] "
                 "[--module-prefix P]\n"
                 "  ae-emit cofactor-transfer OUTDIR --transfer-dir D --namespace NS [--core-name N] "
                 "[--core-ns NS] [--module-prefix P]\n"
                 "  ae-emit cofactor-top OUTDIR --base-spec B --cofactor-spec C --transfer-dir D "
                 "--namespace NS --transfer-ns TNS --model M [--swap-operands] [--module-prefix P]\n"
                 "  ae-emit prepare-lean AIG EVIDENCE OUT --solver S --support-dir DIR "
                 "[--module-prefix P]\n"
                 "  ae-emit prepare-lean-assumed RAW COFACTOR EVIDENCE OUT --assumption A "
                 "--transfer-dir D --solver S --support-dir DIR [--module-prefix P]\n"
                 "  ae-emit word-aggregate AIG WORD_SPEC --runs DIR --out DIR --lean LEAN "
                 "--lean-build-graph LBG.py [--report R] [--lean-path D]... [--python PY] "
                 "[--cpus N] [--lean-seconds N] [--module-prefix P]\n";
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
        if (cmd == "row-aliases") {
            if (argc < 6) usage("row-aliases needs MANIFEST AIG OUT SOLVER");
            std::string prefix, base_module = "CarryCut9Final", base_field = "frontier";
            for (int i = 6; i < argc; ++i) {
                const std::string flag = argv[i];
                auto next = [&]() -> std::string {
                    if (i + 1 >= argc) usage("missing value for " + flag);
                    return argv[++i];
                };
                if (flag == "--module-prefix") prefix = next();
                else if (flag == "--base-module") base_module = next();
                else if (flag == "--base-field") base_field = next();
                else usage("unknown flag " + flag);
            }
            prefix = emit::validated_prefix(prefix);
            emit::emit_row_aliases(argv[2], argv[3], argv[4], argv[5], base_module, base_field,
                                   prefix);
            return 0;
        }
        if (cmd == "booth-math" || cmd == "math-join") {
            const int from = cmd == "booth-math" ? 5 : 3;
            const std::string spec_file = [&] {
                for (int i = 2; i < argc; ++i) {
                    if (std::string(argv[i]) == "--input-spec" && i + 1 < argc) return std::string(argv[i + 1]);
                }
                return std::string();
            }();
            std::string a_w, b_w, c_w, model = "radix8", base_module = "CarryCut9Final",
                        base_field = "frontier", fresh_input_module, prefix;
            std::vector<long> math_sign_rows;
            bool swap = false;
            bool have_pb = false;
            long product_bit = 0;
            for (int i = from; i < argc; ++i) {
                const std::string flag = argv[i];
                auto next = [&]() -> std::string {
                    if (i + 1 >= argc) usage("missing value for " + flag);
                    return argv[++i];
                };
                if (flag == "--input-spec") { next(); }
                else if (flag == "--a-width") a_w = next();
                else if (flag == "--b-width") b_w = next();
                else if (flag == "--c-width") c_w = next();
                else if (flag == "--model") model = next();
                else if (flag == "--base-module") base_module = next();
                else if (flag == "--base-field") base_field = next();
                else if (flag == "--fresh-input-module") fresh_input_module = next();
                else if (flag == "--product-bit") { product_bit = std::stol(next()); have_pb = true; }
                else if (flag == "--swap-operands") swap = true;
                else if (flag == "--module-prefix") prefix = next();
                else if (flag == "--math-sign-rows") {
                    while (i + 1 < argc && !std::string(argv[i + 1]).starts_with("--"))
                        math_sign_rows.push_back(std::stol(argv[++i]));
                } else if (flag.starts_with("--")) usage("unknown flag " + flag);
                else usage("unexpected argument " + flag);
            }
            prefix = emit::validated_prefix(prefix);
            spec::InputSpec sp;
            if (!spec_file.empty()) {
                sp = spec::load_input_spec(ae::read_file(spec_file));
            } else {
                if (a_w.empty() || b_w.empty()) usage("pass --input-spec or --a-width and --b-width");
                const unsigned na = std::stoul(a_w), nb = std::stoul(b_w);
                const unsigned nc = c_w.empty() ? 0u : std::stoul(c_w);
                sp = nc ? spec::mac_unsigned(na, nb, nc, 0, 0) : spec::legacy_unsigned(na, nb, 0, 0);
            }
            if (cmd == "booth-math") {
                if (argc < 5) usage("booth-math needs AUGMENTED ROWS OUT");
                emit::emit_booth_math(argv[2], argv[3], argv[4], sp, base_module, base_field, model,
                                      math_sign_rows, swap, prefix);
            } else {
                if (argc < 3) usage("math-join needs OUT");
                const long bit = have_pb ? product_bit : static_cast<long>(sp.result_bit);
                emit::emit_math_join(sp, argv[2], fresh_input_module, bit, model, swap, prefix);
            }
            return 0;
        }
        if (cmd == "cofactor-transfer") {
            if (argc < 3) usage("cofactor-transfer needs OUT");
            std::string transfer_dir, ns, core_name, core_ns, prefix;
            for (int i = 3; i < argc; ++i) {
                const std::string flag = argv[i];
                auto next = [&]() -> std::string {
                    if (i + 1 >= argc) usage("missing value for " + flag);
                    return argv[++i];
                };
                if (flag == "--transfer-dir") transfer_dir = next();
                else if (flag == "--namespace") ns = next();
                else if (flag == "--core-name") core_name = next();
                else if (flag == "--core-ns") core_ns = next();
                else if (flag == "--module-prefix") prefix = next();
                else usage("unknown flag " + flag);
            }
            if (transfer_dir.empty() || ns.empty())
                usage("cofactor-transfer needs --transfer-dir and --namespace");
            prefix = emit::validated_prefix(prefix);
            if (core_name.empty()) core_name = emit::leaf_name(transfer_dir);
            if (core_ns.empty()) core_ns = emit::namespace_name(core_name, prefix);
            const Json receipt = ae::parse_json(ae::read_file(fs::path(transfer_dir) / "receipt.json"),
                                                true);
            emit::emit_cofactor_transfer(argv[2], receipt, core_name, core_ns, ns, prefix);
            std::cout << argv[2] << "\n";
            return 0;
        }
        if (cmd == "cofactor-top") {
            if (argc < 3) usage("cofactor-top needs OUT");
            std::string base_spec, cof_spec, transfer_dir, ns, transfer_ns, model = "radix8", prefix;
            bool swap = false;
            for (int i = 3; i < argc; ++i) {
                const std::string flag = argv[i];
                auto next = [&]() -> std::string {
                    if (i + 1 >= argc) usage("missing value for " + flag);
                    return argv[++i];
                };
                if (flag == "--base-spec") base_spec = next();
                else if (flag == "--cofactor-spec") cof_spec = next();
                else if (flag == "--transfer-dir") transfer_dir = next();
                else if (flag == "--namespace") ns = next();
                else if (flag == "--transfer-ns") transfer_ns = next();
                else if (flag == "--model") model = next();
                else if (flag == "--swap-operands") swap = true;
                else if (flag == "--module-prefix") prefix = next();
                else usage("unknown flag " + flag);
            }
            if (base_spec.empty() || cof_spec.empty() || transfer_dir.empty() || ns.empty() ||
                transfer_ns.empty())
                usage("cofactor-top needs --base-spec --cofactor-spec --transfer-dir --namespace "
                      "--transfer-ns");
            prefix = emit::validated_prefix(prefix);
            const spec::InputSpec base = spec::load_input_spec(ae::read_file(base_spec));
            const spec::InputSpec cof = spec::load_input_spec(ae::read_file(cof_spec));
            const Json receipt = ae::parse_json(ae::read_file(fs::path(transfer_dir) / "receipt.json"),
                                                true);
            emit::emit_cofactor_top(argv[2], static_cast<long>(base.output_index),
                                    static_cast<long>(base.result_bit),
                                    receipt.at("orig_po").as_int().get_si(),
                                    receipt.at("cof_po").as_int().get_si(), ns, transfer_ns, base, cof,
                                    model, swap, prefix);
            std::cout << argv[2] << "\n";
            return 0;
        }
        if (cmd == "prepare-lean") {
            if (argc < 5) usage("prepare-lean needs AIG EVIDENCE OUT");
            std::string solver, support_dir, prefix;
            for (int i = 5; i < argc; ++i) {
                const std::string flag = argv[i];
                auto next = [&]() -> std::string {
                    if (i + 1 >= argc) usage("missing value for " + flag);
                    return argv[++i];
                };
                if (flag == "--solver") solver = next();
                // M5 design §2: the fixed arithmetic support is owned by the
                // trusted audit installation and no longer copied into the proof
                // bundle, so --support-dir is accepted for compatibility but is
                // not required and is ignored.
                else if (flag == "--support-dir") support_dir = next();
                else if (flag == "--module-prefix") prefix = next();
                else usage("unknown flag " + flag);
            }
            if (solver.empty())
                usage("prepare-lean needs --solver");
            prefix = emit::validated_prefix(prefix);
            const emit::PrepareResult r =
                emit::prepare_lean(argv[2], argv[3], argv[4], solver, support_dir, prefix);
            std::cout << r.manifest.string() << "\n";
            return 0;
        }
        if (cmd == "prepare-lean-assumed") {
            if (argc < 6) usage("prepare-lean-assumed needs RAW COFACTOR EVIDENCE OUT");
            std::string assumption, transfer_dir, solver, support_dir, prefix;
            for (int i = 6; i < argc; ++i) {
                const std::string flag = argv[i];
                auto next = [&]() -> std::string {
                    if (i + 1 >= argc) usage("missing value for " + flag);
                    return argv[++i];
                };
                if (flag == "--assumption") assumption = next();
                else if (flag == "--transfer-dir") transfer_dir = next();
                else if (flag == "--solver") solver = next();
                else if (flag == "--support-dir") support_dir = next();
                else if (flag == "--module-prefix") prefix = next();
                else usage("unknown flag " + flag);
            }
            if (assumption.empty() || transfer_dir.empty() || solver.empty())
                usage("prepare-lean-assumed needs --assumption --transfer-dir --solver");
            prefix = emit::validated_prefix(prefix);
            const spec::AssumedSpec assumed = spec::load_assumed_spec(ae::read_file(assumption));
            const emit::AssumedResult r =
                emit::prepare_lean_assumed(argv[2], argv[3], argv[4], transfer_dir, argv[5], assumed,
                                           solver, support_dir, prefix);
            std::cout << r.manifest.string() << "\n";
            return 0;
        }
        if (cmd == "word-aggregate") {
            if (argc < 4) usage("word-aggregate needs AIG and WORD_SPEC");
            emit::WordAggregateOptions o;
            o.aig = argv[2];
            o.word_spec = argv[3];
            std::string runs, out, report, lbg, python;
            for (int i = 4; i < argc; ++i) {
                const std::string flag = argv[i];
                auto next = [&]() -> std::string {
                    if (i + 1 >= argc) usage("missing value for " + flag);
                    return argv[++i];
                };
                if (flag == "--runs") runs = next();
                else if (flag == "--out") out = next();
                else if (flag == "--report") report = next();
                else if (flag == "--lean") o.lean = next();
                else if (flag == "--lean-path") o.lean_paths.emplace_back(next());
                else if (flag == "--lean-build-graph") lbg = next();
                else if (flag == "--python") python = next();
                else if (flag == "--cpus") o.cpus = std::stoi(next());
                else if (flag == "--lean-seconds") o.lean_seconds = std::stoi(next());
                else if (flag == "--module-prefix") o.module_prefix = next();
                else usage("unknown flag " + flag);
            }
            if (runs.empty() || out.empty()) usage("word-aggregate needs --runs and --out");
            if (lbg.empty()) usage("word-aggregate needs --lean-build-graph");
            o.runs = runs;
            o.out = out;
            o.report = report;
            o.lean_build_graph = lbg;
            if (!python.empty()) o.python = python;
            o.module_prefix = emit::validated_prefix(o.module_prefix);
            const emit::WordAggregateResult r = emit::emit_word_aggregate(o);
            std::cout << r.manifest.string() << "\n";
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
