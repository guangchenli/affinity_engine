// Thin C++ search driver for the M5 P2 hybrid flow.
//
// Runs the C++ carry-edge search (carry_edges.run_edge) and terminal check
// (check_terminal.py) over a frontier directory produced by the Python
// front-end (run_raw_frontier.py), and writes the same evidence bundle the
// Python `prepare_lean.py` consumes: edges/index.json, tail/index.json and
// terminal/result.json.  Candidate *fitting* stays in Python (the frozen
// roster); this binary turns it into screened carry edges.
#include "affinity_engine/detail/aig.hpp"
#include "affinity_engine/detail/io.hpp"
#include "affinity_engine/detail/json.hpp"
#include "affinity_engine/detail/search.hpp"
#include "affinity_engine/detail/sha256.hpp"

#include <algorithm>
#include <cstdlib>
#include <iostream>
#include <map>
#include <optional>
#include <set>
#include <string>
#include <vector>

namespace ae = affinity_engine::detail;
namespace search = affinity_engine::detail::search;
using ae::Json;
using search::Carry;
using search::Column;
using search::Int;
using search::Rewriter;
using search::Row;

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
                 "                --solver CADICAL --checker screen_rup.py\n"
                 "                [--seconds N] [--conflicts N] [--max-window N] [--no-cert]\n";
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
    if (args.frontier.empty() || args.roster.empty() || args.out.empty() || args.solver.empty() ||
        args.checker.empty())
        usage("--frontier, --roster, --out, --solver and --checker are required");
    return args;
}

Json identity_of(const Json& summary) {
    std::vector<std::pair<std::string, Json>> members;
    for (const char* key : {"raw_sha256", "spec_sha256", "spec_version"})
        if (const Json* value = summary.find(key); value && !value->is_null())
            members.emplace_back(key, *value);
    return Json::object(std::move(members));
}

std::string carry_key(const Carry& carry) { return carry.key(); }
Carry state_of(const Json& record) { return Carry::from_record(record); }

}  // namespace

int main(int argc, char** argv) {
    try {
        const Args args = parse_args(argc, argv);
        const Json summary = ae::parse_json(ae::read_file(std::filesystem::path(args.frontier) / "summary.json"), true);
        const Json identity = identity_of(summary);
        const Json roster = ae::parse_json(ae::read_file(args.roster), true);
        const std::filesystem::path out(args.out);
        std::filesystem::create_directories(out);

        const auto raw = ae::aig::Aig::parse(ae::read_file(args.raw));
        const auto augmented =
            ae::aig::Aig::parse(ae::read_file(std::filesystem::path(args.frontier) / "augmented.aig"));
        if (raw.input_count != augmented.input_count ||
            augmented.ands.size() < raw.ands.size() ||
            !std::equal(raw.ands.begin(), raw.ands.end(), augmented.ands.begin())) {
            std::cerr << "augmented graph does not extend the original graph\n";
            return 2;
        }
        const std::vector<Column> columns = search::load_weighted_frontier(args.frontier);
        const std::vector<search::Rule> banks = search::load_affine_banks(args.frontier);
        const Rewriter rewriter(banks, augmented.input_count, &augmented.ands);

        search::SolverConfig solver;
        solver.solver_path = args.solver;
        solver.checker_path = args.checker;
        solver.conflicts = args.conflicts;
        solver.no_cert = args.no_cert;

        // The candidate roster (exact carries width 0, intervals width 1).
        std::vector<Carry> candidates;
        for (const Json& record : roster.at("exact").as_array()) candidates.push_back(state_of(record));
        for (const Json& record : roster.at("interval").as_array()) candidates.push_back(state_of(record));
        std::sort(candidates.begin(), candidates.end(), [](const Carry& a, const Carry& b) {
            if (a.cut != b.cut) return a.cut < b.cut;
            if (a.width != b.width) return a.width < b.width;
            if (a.offset != b.offset) return a.offset < b.offset;
            return std::lexicographical_compare(a.terms.begin(), a.terms.end(), b.terms.begin(),
                                                b.terms.end());
        });

        const Carry start;
        std::map<std::string, std::optional<std::string>> latest;
        latest.emplace(carry_key(start), std::nullopt);
        std::vector<Json> attempts;
        std::set<std::string> attempted;

        const std::filesystem::path edges = out / "edges";
        std::filesystem::create_directories(edges);

        std::map<std::string, Json> carry_records;
        carry_records.emplace(carry_key(start), start.to_json());

        for (std::size_t j = 0; j < candidates.size(); ++j) {
            const Carry& target = candidates[j];
            if (latest.count(carry_key(target))) continue;
            // Most-preferred predecessors first: shortest window, then width.
            std::vector<std::pair<Carry, std::string>> opts;
            for (const auto& [key, path] : latest) {
                const Carry state = Carry::from_record(carry_records[key]);
                const int diff = target.cut - state.cut;
                if (diff <= 0 || diff > std::max(args.max_window, 16)) continue;
                if (diff > args.max_window) continue;  // no carry-group recovery in this cut
                if (attempted.count(carry_key(state) + "->" + carry_key(target))) continue;
                opts.emplace_back(state, key);
            }
            std::sort(opts.begin(), opts.end(), [&](const auto& a, const auto& b) {
                const int da = target.cut - a.first.cut + a.first.width * 3;
                const int db = target.cut - b.first.cut + b.first.width * 3;
                if (da != db) return da < db;
                if (a.first.width != b.first.width) return a.first.width < b.first.width;
                if (a.first.cut != b.first.cut) return a.first.cut > b.first.cut;
                return std::lexicographical_compare(a.first.terms.begin(), a.first.terms.end(),
                                                    b.first.terms.begin(), b.first.terms.end());
            });
            int k = 0;
            for (const auto& [source, key] : opts) {
                const std::string name =
                    "cut" + std::to_string(target.cut) + "-" + std::to_string(j) + "-via" +
                    std::to_string(source.cut) + "-" + std::to_string(k++);
                const std::filesystem::path folder = edges / name;
                search::EdgeOutcome outcome = search::run_edge(
                    raw.input_count, augmented.ands, columns, source, target, folder, rewriter,
                    solver, args.seconds, args.beam, &identity);
                attempted.insert(carry_key(source) + "->" + carry_key(target));
                std::vector<std::pair<std::string, Json>> row;
                row.emplace_back("base", source.to_json());
                row.emplace_back("target", target.to_json());
                row.emplace_back("path", Json::string(name));
                std::vector<std::pair<std::string, Json>> checks;
                for (const auto& [side, phase] : outcome.states) checks.emplace_back(side, Json::string(phase));
                row.emplace_back("checks", Json::object(std::move(checks)));
                row.emplace_back("status", Json::string(outcome.accepted ? "screened" : "unclosed"));
                attempts.push_back(Json::object(std::move(row)));
                if (outcome.accepted && !latest.count(carry_key(target))) {
                    latest.emplace(carry_key(target), name);
                    carry_records.emplace(carry_key(target), target.to_json());
                    std::cout << "cut " << target.cut << " width " << target.width << " accepted\n";
                    break;
                }
            }
            std::vector<std::pair<std::string, Json>> idx;
            idx.emplace_back("original_sha256", Json::string(ae::sha256_hex(ae::read_file(args.raw))));
            for (const auto& [k2, v] : identity.members()) idx.emplace_back(k2, v);
            std::vector<Json> verified;
            for (const auto& [key, path] : latest) {
                auto record = carry_records.at(key);
                std::vector<std::pair<std::string, Json>> with_path;
                for (const auto& [k3, v] : record.members()) with_path.emplace_back(k3, v);
                with_path.emplace_back("path", path ? Json::string(*path) : Json::null());
                verified.push_back(Json::object(std::move(with_path)));
            }
            idx.emplace_back("verified_up_to_screen_only", Json::array(std::move(verified)));
            idx.emplace_back("attempts", Json::array(attempts));
            idx.emplace_back("qualification", Json::string("carry arithmetic/RUP screening only; not Lean"));
            search::save_json(edges / "index.json", Json::object(std::move(idx)));
        }

        // Tail index: reflect the screened edge states (early-terminal path,
        // i.e. final_edges(connect_edges=False)).
        std::vector<std::pair<std::string, Json>> tail;
        tail.emplace_back("original_sha256", Json::string(ae::sha256_hex(ae::read_file(args.raw))));
        for (const auto& [k2, v] : identity.members()) tail.emplace_back(k2, v);
        std::vector<Json> verified;
        for (const auto& [key, path] : latest) {
            auto record = carry_records.at(key);
            std::vector<std::pair<std::string, Json>> with_path;
            for (const auto& [k3, v] : record.members()) with_path.emplace_back(k3, v);
            with_path.emplace_back("path", path ? Json::string(*path) : Json::null());
            verified.push_back(Json::object(std::move(with_path)));
        }
        tail.emplace_back("refinements_and_tail_edges", Json::array({}));
        tail.emplace_back("verified_up_to_screen_only", Json::array(std::move(verified)));
        const std::filesystem::path tail_dir = out / "tail";
        std::filesystem::create_directories(tail_dir);
        search::save_json(tail_dir / "index.json", Json::object(std::move(tail)));

        // Terminal check (check_terminal.py): the highest exact carry within the
        // window, up to three candidates, cut descending.
        const int product_bit = static_cast<int>(summary.at("product_bit").as_int().get_si());
        const int output_index = static_cast<int>(summary.at("output_index").as_int().get_si());
        std::vector<Carry> states;
        for (const auto& [key, path] : latest) states.push_back(Carry::from_record(carry_records[key]));
        const auto selection = search::select_terminal(Carry{product_bit, 0, 0, {}}, states, 13);
        const std::filesystem::path terminal = out / "terminal";
        std::filesystem::create_directories(terminal);
        if (selection.candidates.empty()) {
            std::vector<std::pair<std::string, Json>> result;
            result.emplace_back("status", Json::string(selection.reason));
            result.emplace_back("cut", Json::integer(product_bit));
            result.emplace_back("closed_by_external_screen", Json::boolean(false));
            result.emplace_back("attempts", Json::array({}));
            for (const auto& [k2, v] : identity.members()) result.emplace_back(k2, v);
            if (selection.highest_exact_cut)
                result.emplace_back("highest_exact_cut", Json::integer(*selection.highest_exact_cut));
            else
                result.emplace_back("highest_exact_cut", Json::null());
            search::save_json(terminal / "result.json", Json::object(std::move(result)));
            std::cout << "terminal: " << selection.reason << '\n';
            return 2;
        }

        std::vector<Json> records;
        bool closed = false;
        for (std::size_t j = 0; j < selection.candidates.size() && !closed; ++j) {
            const Carry& candidate = selection.candidates[j];
            const int dist = product_bit - candidate.cut;
            const int width = dist + 1;
            const Int modulus = Int(1) << width;
            Int constant = candidate.offset;
            Row weights;
            for (const auto& [l, c] : candidate.terms) weights[l] += c;
            for (const Column& col : columns)
                if (col.w >= candidate.cut && col.w <= product_bit)
                    weights[col.lit] += col.coef << (col.w - candidate.cut);
            std::vector<std::vector<long long>> heap(static_cast<std::size_t>(width) + 1);
            std::vector<std::pair<int, long long>> tokens;
            for (auto& [l, x] : weights) {
                long long lit = l;
                Int cx = x;
                mpz_fdiv_r(cx.get_mpz_t(), cx.get_mpz_t(), modulus.get_mpz_t());
                if (cx * 2 > modulus) cx -= modulus;
                if (cx < 0) { constant += cx; lit ^= 1; cx = -cx; }
                for (int w = 0; w < width; ++w)
                    if (mpz_tstbit(cx.get_mpz_t(), w) && lit) {
                        heap[static_cast<std::size_t>(w)].push_back(lit);
                        tokens.emplace_back(w, lit);
                    }
            }
            Int cwrap = constant;
            mpz_fdiv_r(cwrap.get_mpz_t(), cwrap.get_mpz_t(), modulus.get_mpz_t());
            for (int w = 0; w < width; ++w)
                if (mpz_tstbit(cwrap.get_mpz_t(), w)) {
                    heap[static_cast<std::size_t>(w)].push_back(1);
                    tokens.emplace_back(w, 1);
                }
            ae::aig::Builder b(augmented.input_count);
            b.set_gates_with_canon(augmented.ands);
            long long carry = 0;
            std::vector<std::array<long long, 6>> steps;
            std::vector<long long> sum_bits;
            for (int w = 0; w < width; ++w) {
                auto& h = heap[static_cast<std::size_t>(w)];
                while (h.size() > 2) {
                    long long x = h.back(); h.pop_back();
                    long long y = h.back(); h.pop_back();
                    long long z = h.back(); h.pop_back();
                    auto [s, k0] = b.full_adder(x, y, z);
                    if (s) h.push_back(s);
                    if (k0) heap[static_cast<std::size_t>(w) + 1].push_back(k0);
                    steps.push_back({static_cast<long long>(w), x, y, z, s, k0});
                }
                auto& q = heap[static_cast<std::size_t>(w)];
                long long x = q.empty() ? 0 : q[0];
                long long y = q.size() > 1 ? q[1] : 0;
                auto [s, k0] = b.full_adder(x, y, carry);
                steps.push_back({static_cast<long long>(w), x, y, carry, s, k0});
                sum_bits.push_back(s);
                carry = k0;
            }
            const long long level = sum_bits.back();
            const long long base = raw.outputs[static_cast<std::size_t>(output_index)];
            const long long root = b.lxor(level, base);
            const std::filesystem::path cand = terminal / ("candidate-" + std::to_string(j));
            std::filesystem::create_directories(cand);
            ae::write_file(cand / "mismatch.cnf", ae::aig::dimacs(b.gates(), augmented.input_count, root));
            ae::write_file(cand / "graph.hex", ae::hex_encode(b.encode({root})));
            const std::vector<unsigned> live = ae::aig::cone(b.gates(), augmented.input_count, root);
            std::string nodes;
            for (auto v : live) nodes += std::to_string(static_cast<long long>(v) - augmented.input_count - 1) + " ";
            ae::write_file(cand / "nodes", nodes);
            const std::string status = search::run_solver(solver, cand, args.seconds, 32, args.conflicts);

            std::vector<std::pair<std::string, Json>> rec;
            rec.emplace_back("status", Json::string(status));
            rec.emplace_back("source", Json::string(ae::sha256_hex(ae::read_file(args.raw))));
            rec.emplace_back("output_index", Json::integer(output_index));
            rec.emplace_back("orig", Json::integer(base));
            rec.emplace_back("window_width", Json::integer(width));
            rec.emplace_back("candidate", candidate.to_json());
            rec.emplace_back("expected", Json::integer(level));
            rec.emplace_back("normalized_const", Json::integer(cwrap));
            std::vector<Json> token_json;
            for (const auto& [c, l] : tokens) token_json.push_back(Json::array({Json::integer(c), Json::integer(l)}));
            rec.emplace_back("normalized_terms", Json::array(std::move(token_json)));
            std::vector<Json> trace_json;
            for (const auto& s : steps) trace_json.push_back(Json::array({Json::integer(s[0]), Json::integer(s[1]),
                Json::integer(s[2]), Json::integer(s[3]), Json::integer(s[4]), Json::integer(s[5])}));
            rec.emplace_back("pack_trace", Json::array(std::move(trace_json)));
            std::vector<Json> word_json;
            for (long long s : sum_bits) word_json.push_back(Json::integer(s));
            rec.emplace_back("word", Json::array(std::move(word_json)));
            rec.emplace_back("root", Json::integer(root));
            rec.emplace_back("path", Json::string(cand.filename().string()));
            rec.emplace_back("qualification", Json::string("external RUP checked, not Lean"));
            for (const auto& [k2, v] : identity.members()) rec.emplace_back(k2, v);
            const Json receipt = Json::object(std::move(rec));
            search::save_json(cand / "receipt.json", receipt);
            records.push_back(receipt);
            if (status == "rup_checked") closed = true;
        }
        std::vector<std::pair<std::string, Json>> result;
        result.emplace_back("attempts", Json::array(records));
        result.emplace_back("closed_by_external_screen", Json::boolean(closed));
        for (const auto& [k2, v] : identity.members()) result.emplace_back(k2, v);
        search::save_json(terminal / "result.json", Json::object(std::move(result)));
        std::cout << "terminal: " << (closed ? "screened" : "unclosed") << '\n';
        return closed ? 0 : 2;
    } catch (const std::exception& error) {
        std::cerr << "error: " << error.what() << '\n';
        return 3;
    }
}
