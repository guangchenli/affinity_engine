// Thin CLI for the weighted-frontier / row-geometry front end (M5 line F).
//
// Consumes the raw AIG plus the frozen candidate-stage artefacts (splice and
// repair summaries, the affine banks from the in-process extractor) and
// reconstructs the frontier evidence pack byte for byte:
//
//   weighted-frontiers.json, row-aliases.json, augmented.aig, compressors.json,
//   affine.jsonl, affine-four.jsonl, affine-repair.jsonl, arithmetic-rows.json,
//   input-spec.json and summary.json.
//
// The driver never changes the working directory, never calls exit() for control
// flow and has no mutable global configuration (M5 P1.3).  The SAT-screened
// record sets are the *inputs* (M5 P2.1 fixed upstream); the deterministic
// geometry, weighted frontier, compressor trace and augmented reconstruction are
// recomputed in C++.
#include "affinity_engine/detail/aig.hpp"
#include "affinity_engine/detail/affine.hpp"
#include "affinity_engine/detail/frontier.hpp"
#include "affinity_engine/detail/io.hpp"
#include "affinity_engine/detail/json.hpp"
#include "affinity_engine/detail/sha256.hpp"
#include "affinity_engine/detail/search.hpp"
#include "affinity_engine/detail/spec.hpp"

#include <cstdlib>
#include <iostream>
#include <limits>
#include <set>
#include <stdexcept>
#include <string>
#include <vector>

namespace ae = affinity_engine::detail;
namespace aig = affinity_engine::detail::aig;
namespace aff = affinity_engine::detail::affine;
namespace fr = affinity_engine::detail::frontier;
namespace sp = affinity_engine::detail::spec;

namespace {

struct Args {
    std::string raw;
    std::string input_spec;
    std::string splice;
    std::string repairs;
    std::string recover;
    std::string solver;
    std::string checker;
    long long conflicts = 5000000;
    int seconds = 16;
    std::string out;
    long a_width = -1;
    long b_width = -1;
    long c_width = -1;
    long product_bit = -1;
    long output_index = 0;
    std::string model = "auto";
    long rule_budget = 7000;
    std::string rank = "column";
};

[[noreturn]] void usage(const std::string& message) {
    std::cerr << message << '\n'
              << "usage: ae-frontier RAW.aig --out DIR --splice splice/summary.json\n"
                 "                   [--input-spec spec.json | --a-width N --b-width N "
                 "--product-bit N [--c-width N --output-index N]]\n"
                 "                   [--repairs repairs/summary.json] [--recover affine-recover.jsonl]\n"
                 "                   [--solver CADICAL --checker CMD] [--conflicts N] [--seconds N]\n"
                 "                   [--model auto|simple|radix2|radix4|radix8] "
                 "[--rule-budget N] [--rank column|...] [--jobs 1] [--cpus 1]\n"
                 "\n"
                 "With no --repairs the row-slot repairs are discovered from the\n"
                 "splice by signature pairing and re-screened (row_pairs.py); this\n"
                 "needs --solver (and optionally --checker).\n";
    std::exit(2);
}

// Reject a non-integer or trailing-garbage argument instead of silently
// truncating it (audit N7/N8; run_search.py:76,83-84 rejects the same values).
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
        if (flag == "--input-spec") args.input_spec = next();
        else if (flag == "--splice") args.splice = next();
        else if (flag == "--repairs") args.repairs = next();
        else if (flag == "--recover") args.recover = next();
        else if (flag == "--solver") args.solver = next();
        else if (flag == "--checker") args.checker = next();
        else if (flag == "--conflicts") args.conflicts = parse_ll(flag, next());
        else if (flag == "--seconds") {
            const long long seconds = parse_ll(flag, next());
            if (seconds < 0 || seconds > std::numeric_limits<int>::max())
                usage("integer out of range for --seconds");
            args.seconds = static_cast<int>(seconds);
        }
        else if (flag == "--out") args.out = next();
        else if (flag == "--a-width") args.a_width = parse_ll(flag, next());
        else if (flag == "--b-width") args.b_width = parse_ll(flag, next());
        else if (flag == "--c-width") args.c_width = parse_ll(flag, next());
        else if (flag == "--product-bit") args.product_bit = parse_ll(flag, next());
        else if (flag == "--output-index") args.output_index = parse_ll(flag, next());
        else if (flag == "--model") args.model = next();
        else if (flag == "--rule-budget") args.rule_budget = parse_ll(flag, next());
        else if (flag == "--rank") args.rank = next();
        else if (flag == "--jobs" || flag == "--cpus") { (void)next(); }
        else if (flag.starts_with("--")) usage("unknown flag " + flag);
        else positional.push_back(flag);
    }
    if (positional.size() != 1) usage("expected exactly one RAW.aig path");
    args.raw = positional[0];
    if (args.out.empty() || (args.splice.empty() && args.solver.empty()))
        usage("--out and (--splice, or --solver for the auto front end) are required");
    // Reject unknown enumeration values instead of silently falling back to a
    // default while keeping the bad name (audit L4; run_raw_frontier.py:140 and
    // column_peel.py:72 constrain these with argparse choices).
    static const std::set<std::string> models{"auto", "radix8", "radix4", "radix2", "simple"};
    static const std::set<std::string> ranks{"column", "reverse", "topology", "high-output",
                                             "reuse", "half-first"};
    if (!models.count(args.model)) usage("unknown --model " + args.model);
    if (!ranks.count(args.rank)) usage("unknown --rank " + args.rank);
    // run_search.py rejects a negative conflict budget; the front end previously
    // accepted ``--conflicts -1`` and then silently fell back to the environment
    // (audit R5).
    if (args.conflicts < 0) usage("--conflicts must be nonnegative");
    return args;
}

aig::Aig graph_of(unsigned n, const std::vector<aig::Pair>& gates) {
    aig::Aig g;
    g.input_count = n;
    g.outputs.clear();
    g.ands = gates;
    return g;
}

// Parse a ``{"row":[[lit,coef],...],"leaves":[...]}`` JSONL bank into relations.
std::vector<aff::Relation> load_rule_file(const std::string& path) {
    std::vector<aff::Relation> relations;
    const std::string text = ae::read_file(path);
    std::string line;
    std::size_t pos = 0;
    while (pos <= text.size()) {
        std::size_t end = text.find('\n', pos);
        if (end == std::string::npos) end = text.size();
        line = text.substr(pos, end - pos);
        pos = end + 1;
        if (line.empty()) continue;
        const ae::Json object = ae::parse_json(line);
        aff::Relation relation;
        for (const ae::Json& pair : object.at("row").as_array())
            relation.terms[static_cast<int>(pair.as_array()[0].as_int().get_si())] =
                pair.as_array()[1].as_int();
        for (const ae::Json& leaf : object.at("leaves").as_array())
            relation.boundary.push_back(static_cast<aig::Lit>(leaf.as_int().get_si()));
        relations.push_back(std::move(relation));
    }
    return relations;
}

// A width/bit/index option is stored as ``unsigned`` in the InputSpec; reject a
// value that would wrap before the cast (audit N8: 2^32 was read as index 0).
unsigned as_unsigned(const char* name, long long value) {
    if (value < 0 || static_cast<unsigned long long>(value) >
                         static_cast<unsigned long long>(std::numeric_limits<unsigned>::max()))
        throw std::runtime_error(std::string(name) + " is out of range");
    return static_cast<unsigned>(value);
}

sp::InputSpec resolve_spec(const Args& args, const ae::Json& splice, unsigned n) {
    if (!args.input_spec.empty()) return sp::load_input_spec(ae::read_file(args.input_spec));
    if (splice.has("spec")) return sp::input_spec_from_obj(splice.at("spec"));
    if (args.a_width > 0 && args.b_width > 0 && args.product_bit >= 0) {
        const unsigned output_index = as_unsigned("--output-index", args.output_index);
        if (args.c_width > 0)
            return sp::mac_unsigned(as_unsigned("--a-width", args.a_width),
                                    as_unsigned("--b-width", args.b_width),
                                    as_unsigned("--c-width", args.c_width),
                                    as_unsigned("--product-bit", args.product_bit), output_index);
        return sp::legacy_unsigned(as_unsigned("--a-width", args.a_width),
                                   as_unsigned("--b-width", args.b_width),
                                   as_unsigned("--product-bit", args.product_bit), output_index);
    }
    throw std::runtime_error("pass --input-spec or the width flags (or a splice with a spec)");
}

}  // namespace

int main(int argc, char** argv) {
    try {
        Args args = parse_args(argc, argv);
        // Resolve the conflict budget once at the shared entry so a fixed
        // --splice/--repairs run (which never calls the solver) still rejects an
        // out-of-range value and honours ``0 => environment`` the same way the
        // solver-calling paths do (audit G7).
        args.conflicts = affinity_engine::detail::search::resolve_conflicts(args.conflicts);
        const std::string raw_bytes = ae::read_file(args.raw);
        const aig::Aig raw = aig::Aig::parse(raw_bytes);
        const unsigned n = raw.input_count;
        const std::string raw_sha = ae::sha256_hex(raw_bytes);
        ae::Json splice;
        if (!args.splice.empty()) {
            splice = ae::parse_json(ae::read_file(args.splice), true);
            if (splice.has("original_sha256") &&
                splice.at("original_sha256").as_string() != raw_sha)
                throw std::runtime_error("the splice summary names a different raw AIG");
        } else {
            // Auto front end (booth_candidates.py + booth_splice.py): enumerate
            // the partial-product feature families from the raw AIG, pick the
            // model/swap/sign rows by coverage and screen the row groups.
            const sp::InputSpec spec0 = resolve_spec(args, ae::Json::object({}), n);
            spec0.validate(n);
            // Bound the output index *before* the auto front end reads
            // ``outputs[s.output_index]`` deep in booth_splice; otherwise a bad
            // index reads out of range and the auto entry crashes (audit N5).
            if (spec0.output_index >= raw.outputs.size())
                throw std::runtime_error("--output-index is outside the AIG output list");
            const ae::Json candidates = fr::booth_candidates_results(spec0, n, raw.ands, raw.outputs,
                                                                     raw_sha, args.model, 384);
            std::filesystem::create_directories(std::filesystem::path(args.out) / "candidates");
            ae::write_file(std::filesystem::path(args.out) / "candidates" / "results.json",
                           fr::pretty_dump(candidates, false) + "\n");
            splice = fr::booth_splice(spec0, n, raw.ands, raw.outputs, candidates,
                                      std::filesystem::path(args.out) / "splice", args.solver,
                                      args.checker, args.conflicts, args.seconds);
            ae::write_file(std::filesystem::path(args.out) / "splice" / "summary.json",
                           fr::pretty_dump(splice, false) + "\n");
        }

        // A reused --out must not keep subdirectories this run will not
        // regenerate: an explicit --splice front end no longer writes the auto
        // front end's candidates/splice/repairs, so a reused output directory
        // could otherwise present another graph's stale evidence (audit F9).
        // Delete *after* the splice has been read, so a --splice located inside
        // those directories is consumed before it is cleared.
        if (!args.splice.empty())
            for (const char* sub : {"candidates", "splice", "repairs"})
                std::filesystem::remove_all(std::filesystem::path(args.out) / sub);

        const sp::InputSpec spec = resolve_spec(args, splice, n);
        spec.validate(n);
        if (spec.output_index >= raw.outputs.size())
            throw std::runtime_error("--output-index is outside the AIG output list");
        const std::string model =
            args.model == "auto" && splice.has("model") ? splice.at("model").as_string() : args.model;
        const bool swap = splice.has("swap_operands") && splice.at("swap_operands").as_bool();
        const long width = static_cast<long>(spec.result_bit) + 1;
        const long output_index = static_cast<long>(spec.output_index);

        // 1. The frontier builder holds the raw gates plus their structural canon;
        //    make_rows / apply_repairs append the reference literals through it.
        aig::Builder b(n);
        b.set_gates_with_canon(raw.ands);

        // 2. The certified repairs, built on a separate raw+repair graph so the
        //    repair bank is mined exactly as run_raw_frontier.py:186-191 does.
        ae::Json repairs;
        bool have_repairs = false;
        std::vector<aig::Pair> repair_gates;
        if (!args.repairs.empty()) {
            repairs = ae::parse_json(ae::read_file(args.repairs), true);
            have_repairs = true;
        } else if (!args.solver.empty() && splice.has("product_bit") && splice.has("group_records")) {
            // row_pairs.py: signature-pair the unnamed row slots against the splice
            // groups and re-screen each row's miter with the external RUP check.
            const std::filesystem::path repairs_dir = std::filesystem::path(args.out) / "repairs";
            repairs = fr::row_pairs(spec, n, raw.ands, splice, repairs_dir, args.solver,
                                    args.checker, args.conflicts, args.seconds);
            ae::write_file(repairs_dir / "summary.json", fr::pretty_dump(repairs, false) + "\n");
            have_repairs = true;
        }
        if (have_repairs) {
            aig::Builder rb(n);
            rb.set_gates_with_canon(raw.ands);
            fr::apply_repairs(rb, repairs);
            repair_gates = rb.gates();
        }

        // 3. Rule banks: compressor_relations(raw) then compressor_relations(raw+repair),
        //    then the optional recovered bank (simple model).
        std::vector<aff::Relation> banks = aff::compressor_relations(raw);
        const std::size_t base_bank = banks.size();
        if (have_repairs) {
            const auto repair_relations = aff::compressor_relations(graph_of(n, repair_gates));
            banks.insert(banks.end(), repair_relations.begin(), repair_relations.end());
        }
        const std::size_t repair_bank = banks.size();
        std::vector<aff::Relation> external_recovered;
        if (!args.recover.empty()) {
            external_recovered = load_rule_file(args.recover);
            banks.insert(banks.end(), external_recovered.begin(), external_recovered.end());
        }
        long recovered_count = static_cast<long>(banks.size()) - static_cast<long>(repair_bank);

        // 4. Peel (produces the compressor trace) and the frontier reconstruction.
        const ae::Json* repairs_ptr = have_repairs ? &repairs : nullptr;
        fr::FrontierRecords ft = fr::frontier_tokens(b, splice, repairs_ptr, spec, model, width);
        fr::PeelResult peel =
            fr::run_peel(b, splice, repairs_ptr, spec, model, width, banks, args.rule_budget, args.rank);
        // Aggressive AIG rewriting reassociates partial products so the peel
        // stalls; for the simple model recover the direct partial-product
        // full/half-adder identities (verified by the shared truth-table check)
        // and re-peel (run_raw_frontier.py:205-215).  Only runs when the peel is
        // weak and no explicit ``--recover`` bank was supplied.
        std::vector<aff::Relation> recovered_rules;
        if (model == "simple" && args.recover.empty() && fr::peel_is_weak(peel)) {
            recovered_rules = fr::recover_compressors(spec, n, raw.ands, 6);
            if (!recovered_rules.empty()) {
                banks.insert(banks.end(), recovered_rules.begin(), recovered_rules.end());
                recovered_count += static_cast<long>(recovered_rules.size());
                peel = fr::run_peel(b, splice, repairs_ptr, spec, model, width, banks, args.rule_budget,
                                    args.rank);
            }
        }

        ae::Json model_coverage = ae::Json::object({});
        if (splice.has("model_coverage")) model_coverage = splice.at("model_coverage");
        const fr::FrontierBuild build =
            fr::make_frontier(b, ft, peel, spec, width, output_index, raw.outputs, model_coverage,
                              raw_sha, model, swap, [&] {
                                  std::vector<long> rows;
                                  if (splice.has("math_sign_rows"))
                                      for (const ae::Json& v : splice.at("math_sign_rows").as_array())
                                          rows.push_back(v.as_int().get_si());
                                  return rows;
                              }(), recovered_count);

        // 5. Affine aggregates: the base banks on the raw graph, and the augmented
        //    additions (run_search.py:129-143 / run_hybrid.py:94-107).
        const aig::Aig augmented = graph_of(n, build.augmented_gates);
        std::vector<aff::Relation> affine = aff::compressor_relations(raw);
        const auto aug_base = aff::compressor_relations(augmented);
        affine.insert(affine.end(), aug_base.begin(), aug_base.end());
        std::vector<aff::Relation> affine_four = aff::four_input_relations(raw);
        const auto aug_four = aff::four_input_relations(augmented);
        affine_four.insert(affine_four.end(), aug_four.begin(), aug_four.end());
        std::vector<aff::Relation> affine_repair;
        if (have_repairs) affine_repair = aff::compressor_relations(graph_of(n, repair_gates));
        (void)base_bank;

        // 6. Write the evidence pack.
        const std::filesystem::path out = args.out;
        std::filesystem::create_directories(out);
        ae::write_file(out / "input-spec.json", spec.canonical_json() + "\n");
        ae::write_file(out / "weighted-frontiers.json", fr::pretty_dump(build.weighted, true) + "\n");
        ae::write_file(out / "row-aliases.json", fr::pretty_dump(build.row_aliases, true) + "\n");
        ae::write_file(out / "augmented.aig", build.augmented);
        ae::write_file(out / "compressors.json", fr::pretty_dump(fr::compressors_document(peel), false) + "\n");
        ae::write_file(out / "summary.json", fr::pretty_dump(build.summary, true) + "\n");
        ae::write_file(out / "affine.jsonl", fr::affine_jsonl(affine));
        ae::write_file(out / "affine-four.jsonl", fr::affine_jsonl(affine_four));
        ae::write_file(out / "affine-repair.jsonl", fr::affine_jsonl(affine_repair));
        // Publish the recovered peel bank on every run (empty when nothing was
        // recovered).  Writing it only when recovery fires left a reused output
        // directory holding the *previous* run's bank (audit R9): persist the
        // whole file set so a reused ``--out`` can never present stale evidence.
        // Publish the recovery bank this run *actually used*: the externally
        // supplied rules plus any auto-recovered ones.  Publishing only the auto
        // set left an explicit ``--recover`` library empty on disk -- and in an
        // in-place rerun overwrote the just-read input file with zero lines
        // (audit F9).  Since the used bank is written back verbatim, reusing the
        // same path as an input no longer truncates it.
        std::vector<aff::Relation> published_recovery = external_recovered;
        published_recovery.insert(published_recovery.end(), recovered_rules.begin(),
                                  recovered_rules.end());
        ae::write_file(out / "affine-recover.jsonl", fr::affine_jsonl(published_recovery));
        const ae::Json rows_json = fr::arithmetic_rows(
            build.augmented_gates, n, spec, swap, [&] {
                std::vector<long> rows;
                if (splice.has("math_sign_rows"))
                    for (const ae::Json& v : splice.at("math_sign_rows").as_array())
                        rows.push_back(v.as_int().get_si());
                return rows;
            }(), model, ae::parse_json(ae::read_file(out / "row-aliases.json")));
        ae::write_file(out / "arithmetic-rows.json", fr::compact_dump(rows_json));

        std::cout << fr::pretty_dump(build.summary, true) << '\n';
        return 0;
    } catch (const std::exception& error) {
        std::cerr << "ae-frontier: " << error.what() << '\n';
        return 3;
    }
}
