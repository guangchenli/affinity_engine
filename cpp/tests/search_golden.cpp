// Golden differential for the C++ carry-search core (M5 P2).
//
// Reads the frozen Python oracles under tests/schema/golden/search_edge.json and
// checks the deterministic parts of the M5 P2.1 checkpoints: the linear algebra
// over the frontier, the carry-edge range claim
// `0 <= T < (width_b + 1)*D - width_a`, the beam rewriter trace and the terminal
// selection.  The Python side (tests/schema/test_cpp_search_golden.py) runs the
// same binary when built; CTest runs it directly.
#include "affinity_engine/detail/bitvec.hpp"
#include "affinity_engine/detail/io.hpp"
#include "affinity_engine/detail/json.hpp"
#include "affinity_engine/detail/search.hpp"

#include <algorithm>
#include <cstdio>
#include <iostream>
#include <map>
#include <string>
#include <vector>

namespace {

namespace search = affinity_engine::detail::search;
namespace aig = affinity_engine::detail::aig;
using search::Carry;
using search::Column;
using search::Int;
using search::Row;
using search::Rule;
using Json = affinity_engine::detail::Json;
using BitVec = affinity_engine::detail::BitVec;

int g_failures = 0;

void check(bool ok, const std::string& message) {
    if (!ok) {
        ++g_failures;
        std::cerr << "FAIL: " << message << '\n';
    }
}

Row row_of_object(const Json& object) {
    Row row;
    for (const auto& [key, value] : object.members()) row[std::stoll(key)] = value.as_int();
    return row;
}

// Encoded carries carry an explicit ``width`` (unlike roster records, whose
// bracket width lives in ``bracket_only``); decode that field for the oracle.
Carry carry_of(const Json& record) {
    Carry carry = Carry::from_record(record);
    if (const Json* width = record.find("width"); width && !width->is_null())
        carry.width = static_cast<int>(width->as_int().get_si());
    return carry;
}

std::vector<search::Column> columns_of(const Json& array) {
    std::vector<Column> columns;
    for (const Json& item : array.as_array())
        columns.push_back({static_cast<int>(item.as_array()[0].as_int().get_si()),
                           item.as_array()[1].as_int().get_si(), item.as_array()[2].as_int()});
    return columns;
}

std::vector<Rule> bank_of(const Json& array) {
    std::vector<Rule> bank;
    for (const Json& item : array.as_array()) {
        Rule rule;
        for (const Json& pair : item.at("row").as_array())
            rule.row.emplace_back(pair.as_array()[0].as_int().get_si(), pair.as_array()[1].as_int());
        for (const Json& leaf : item.at("leaves").as_array())
            rule.leaves.push_back(leaf.as_int().get_si());
        bank.push_back(std::move(rule));
    }
    return bank;
}

void check_linear(const Json& doc) {
    for (const Json& item : doc.at("linear").as_array()) {
        std::vector<std::pair<long long, Int>> terms;
        for (const Json& pair : item.at("terms").as_array())
            terms.emplace_back(pair.as_array()[0].as_int().get_si(), pair.as_array()[1].as_int());
        const Row row = search::linear(terms);
        const Row want = row_of_object(item.at("linear"));
        check(row == want, "linear map");
        check(search::lin_offset(row) == item.at("offset").as_int(), "linear offset");
        auto [lo, hi] = search::bounds(row);
        check(lo == item.at("bounds").as_array()[0].as_int() &&
              hi == item.at("bounds").as_array()[1].as_int(), "linear bounds");
    }
}

void check_edges(const Json& doc) {
    for (const Json& item : doc.at("edges").as_array()) {
        const Carry source = carry_of(item.at("source"));
        const Carry dest = carry_of(item.at("dest"));
        const auto columns = columns_of(item.at("columns"));
        const Row target = search::delta(source, dest, columns);
        const Row want = row_of_object(item.at("target"));
        check(target == want, "delta target");
        const auto range = search::edge_range(source, dest, columns);
        check(range.denominator == item.at("denominator").as_int(), "edge denominator");
        check(range.limit == item.at("limit").as_int(), "edge limit");
        check(range.lower == item.at("bounds").as_array()[0].as_int() &&
              range.upper == item.at("bounds").as_array()[1].as_int(), "edge bounds");
        check(range.arithmetic_lower == item.at("arithmetic_lower").as_bool(), "edge lower claim");
        check(range.arithmetic_upper == item.at("arithmetic_upper").as_bool(), "edge upper claim");
    }
}

void check_limits(const Json& doc) {
    for (const Json& item : doc.at("limits").as_array()) {
        const auto bank = bank_of(item.at("bank"));
        const Row row = row_of_object(item.at("row"));
        const Int threshold = item.at("threshold").as_int();
        const bool lower = item.at("side").as_string() == "lower";
        const int width = static_cast<int>(item.at("width").as_int().get_si());
        const int depth = static_cast<int>(item.at("depth").as_int().get_si());
        const int actions = static_cast<int>(item.at("actions").as_int().get_si());
        const Int max_scale = item.at("max_scale").as_int();
        const search::Rewriter rewriter(bank);
        auto [reduced, trace] =
            rewriter.limit(row, threshold, lower, width, depth, actions, max_scale);
        check(reduced == row_of_object(item.at("reduced")), "limit reduced row");
        std::vector<std::pair<long long, Int>> want;
        for (const Json& step : item.at("trace").as_array())
            want.emplace_back(step.as_array()[0].as_int().get_si(), step.as_array()[1].as_int());
        check(trace == want, "limit trace");
    }
}

void check_terminals(const Json& doc) {
    for (const Json& item : doc.at("terminals").as_array()) {
        const Carry product = carry_of(item.at("product"));
        std::vector<Carry> states;
        for (const Json& state : item.at("states").as_array()) states.push_back(carry_of(state));
        const int window = static_cast<int>(item.at("window").as_int().get_si());
        const auto selection = search::select_terminal(product, states, window);
        std::vector<Carry> want;
        for (const Json& candidate : item.at("candidates").as_array()) want.push_back(carry_of(candidate));
        check(selection.candidates.size() == want.size(), "terminal candidate count");
        for (std::size_t i = 0; i < want.size() && i < selection.candidates.size(); ++i)
            check(selection.candidates[i].cut == want[i].cut &&
                  selection.candidates[i].width == want[i].width, "terminal candidate order");
        if (item.at("reason").is_null())
            check(selection.reason.empty(), "terminal reason empty");
        else
            check(selection.reason == item.at("reason").as_string(), "terminal reason");
    }
}

void check_sampling(const Json& doc) {
    for (const Json& item : doc.at("sampling").as_array()) {
        const unsigned n = static_cast<unsigned>(item.at("n").as_int().get_si());
        if (item.has("special")) {
            std::vector<mpz_class> special;
            for (const Json& value : item.at("special").as_array()) special.push_back(value.as_int());
            check(search::special_vectors(n) == special, "special_vectors " + std::to_string(n));
        }
        if (item.has("dim")) {
            const int dim = static_cast<int>(item.at("dim").as_int().get_si());
            const unsigned long seed = static_cast<unsigned long>(item.at("seed").as_int().get_si());
            const auto points = search::make_points(n, dim, seed);
            check(static_cast<int>(points.size()) == dim, "make_points count");
            const std::size_t special_count =
                static_cast<std::size_t>(item.at("special_count").as_int().get_si());
            const auto special = search::special_vectors(n);
            for (std::size_t i = 0; i < special_count && i < points.size(); ++i)
                check(points[i] == special[i], "make_points special prefix");
        }
    }
}

std::string unhex(const std::string& hex) {
    std::string out;
    out.reserve(hex.size() / 2);
    for (std::size_t i = 0; i + 1 < hex.size(); i += 2) {
        int value = 0;
        std::sscanf(hex.c_str() + i, "%2x", &value);
        out.push_back(static_cast<char>(value));
    }
    return out;
}

void check_cut_leaves(const Json& doc) {
    for (const Json& item : doc.at("cut_leaves").as_array()) {
        const unsigned n = static_cast<unsigned>(item.at("n").as_int().get_si());
        std::vector<aig::Pair> gates;
        for (const Json& gate : item.at("gates").as_array())
            gates.push_back({static_cast<aig::Lit>(gate.as_array()[0].as_int().get_si()),
                             static_cast<aig::Lit>(gate.as_array()[1].as_int().get_si())});
        const long long literal = item.at("literal").as_int().get_si();
        const int limit = static_cast<int>(item.at("limit").as_int().get_si());
        std::vector<long long> want;
        for (const Json& value : item.at("leaves").as_array()) want.push_back(value.as_int().get_si());
        const auto got = search::conjunction_leaves(n, gates, literal, limit);
        check(got == want, "conjunction_leaves");
    }
}

void check_implied(const Json& doc) {
    for (const Json& item : doc.at("implied").as_array()) {
        const unsigned n = static_cast<unsigned>(item.at("n").as_int().get_si());
        std::vector<aig::Pair> gates;
        for (const Json& gate : item.at("gates").as_array())
            gates.push_back({static_cast<aig::Lit>(gate.as_array()[0].as_int().get_si()),
                             static_cast<aig::Lit>(gate.as_array()[1].as_int().get_si())});
        const long long literal = item.at("literal").as_int().get_si();
        const auto trail = search::implied(gates, n, literal);
        std::map<long long, int> want_values;
        for (const auto& [key, value] : item.at("values").members())
            want_values[std::stoll(key)] = static_cast<int>(value.as_int().get_si());
        check(trail.values == want_values, "implied values");
        std::vector<long long> want_trail;
        for (const Json& value : item.at("trail").as_array()) want_trail.push_back(value.as_int().get_si());
        std::vector<long long> got_trail;
        for (const auto& [lit, id] : trail.reasons) got_trail.push_back(lit);
        check(got_trail == want_trail, "implied trail");
        check(trail.conflict == item.at("conflict").as_bool(), "implied conflict");
    }
}

void check_substitute(const Json& doc) {
    for (const Json& item : doc.at("substitute").as_array()) {
        search::Row row;
        for (const Json& pair : item.at("row").as_array())
            row[pair.as_array()[0].as_int().get_si()] = pair.as_array()[1].as_int();
        std::map<long long, int> known;
        for (const auto& [key, value] : item.at("known").members())
            known[std::stoll(key)] = static_cast<int>(value.as_int().get_si());
        const auto result = search::substitute(row, known);
        search::Row want;
        for (const Json& pair : item.at("result").as_array())
            want[pair.as_array()[0].as_int().get_si()] = pair.as_array()[1].as_int();
        check(result.row == want, "substitute row");
        std::vector<std::pair<long long, int>> want_uses;
        for (const Json& pair : item.at("uses").as_array())
            want_uses.emplace_back(pair.as_array()[0].as_int().get_si(),
                                   static_cast<int>(pair.as_array()[1].as_int().get_si()));
        check(result.uses == want_uses, "substitute uses");
    }
}

void check_cubes(const Json& doc) {
    for (const Json& item : doc.at("cubes").as_array()) {
        const unsigned n = static_cast<unsigned>(item.at("n").as_int().get_si());
        const std::size_t size = static_cast<std::size_t>(item.at("size").as_int().get_si());
        search::SampleSet sample;
        sample.n = n;
        sample.size = size;
        sample.mask = BitVec::from_lsb_bytes(unhex(item.at("mask").as_string()), size);
        for (const Json& hex : item.at("signatures").as_array())
            sample.signatures.push_back(BitVec::from_lsb_bytes(unhex(hex.as_string()), size));
        const BitVec wanted = BitVec::from_lsb_bytes(unhex(item.at("wanted").as_string()), size);
        const BitVec wrong = BitVec::from_lsb_bytes(unhex(item.at("wrong").as_string()), size);
        std::vector<unsigned> nodes;
        for (const Json& value : item.at("nodes").as_array())
            nodes.push_back(static_cast<unsigned>(value.as_int().get_si()));
        const int beam = static_cast<int>(item.at("beam").as_int().get_si());
        const long long limit_node =
            static_cast<long long>(n) + static_cast<long long>(item.at("gates").as_array().size());
        const auto got = search::guard_cubes(sample, n, limit_node, wanted, wrong, nodes, beam);
        std::vector<std::vector<long long>> want;
        for (const Json& cube : item.at("expected").as_array()) {
            std::vector<long long> one;
            for (const Json& value : cube.as_array()) one.push_back(value.as_int().get_si());
            want.push_back(std::move(one));
        }
        check(got == want, "guard_cubes");
    }
}

void check_probe_cuts(const Json& doc) {
    if (!doc.has("probe_cuts")) return;
    for (const Json& item : doc.at("probe_cuts").as_array()) {
        std::vector<search::Carry> states;
        for (const Json& cut : item.at("states").as_array()) {
            search::Carry carry;
            carry.cut = static_cast<int>(cut.as_int().get_si());
            states.push_back(carry);
        }
        std::set<int> probed;
        for (const Json& cut : item.at("probed").as_array()) probed.insert(static_cast<int>(cut.as_int().get_si()));
        std::vector<int> want;
        for (const Json& cut : item.at("expected").as_array()) want.push_back(static_cast<int>(cut.as_int().get_si()));
        const auto got = search::probe_cuts(states, static_cast<int>(item.at("target").as_int().get_si()), probed);
        check(got == want, "probe_cuts");
    }
}

void check_relax(const Json& doc) {
    if (!doc.has("relax")) return;
    for (const Json& item : doc.at("relax").as_array()) {
        const unsigned n = static_cast<unsigned>(item.at("n").as_int().get_si());
        std::vector<aig::Pair> gates;
        for (const Json& gate : item.at("gates").as_array())
            gates.push_back({static_cast<aig::Lit>(gate.as_array()[0].as_int().get_si()),
                             static_cast<aig::Lit>(gate.as_array()[1].as_int().get_si())});
        std::vector<Json> exact;
        for (const Json& row : item.at("exact").as_array()) exact.push_back(row);
        std::vector<search::Carry> states;
        for (const Json& cut : item.at("states").as_array()) {
            search::Carry carry;
            carry.cut = static_cast<int>(cut.as_int().get_si());
            states.push_back(carry);
        }
        const auto got = search::relax_exact_candidates(n, gates, exact, states);
        const Json& want = item.at("expected");
        check(got.size() == want.as_array().size(), "relax count");
        for (std::size_t i = 0; i < got.size() && i < want.as_array().size(); ++i) {
            const Json& g = got[i];
            const Json& w = want.as_array()[i];
            check(g.at("cut").as_int() == w.at("cut").as_int(), "relax cut");
            check(g.at("offset").as_int() == w.at("offset").as_int(), "relax offset");
            check(g.at("relaxed_from_exact").as_int() == w.at("relaxed_from_exact").as_int(),
                  "relax lit");
            check(g.at("terms").as_array().size() == w.at("terms").as_array().size(), "relax terms");
        }
    }
}

void check_cofactor(const Json& doc) {
    if (!doc.has("cofactor")) return;
    const Json& item = doc.at("cofactor");
    const unsigned n = static_cast<unsigned>(item.at("n").as_int().get_si());
    std::vector<aig::Pair> gates;
    for (const Json& gate : item.at("gates").as_array())
        gates.push_back({static_cast<aig::Lit>(gate.as_array()[0].as_int().get_si()),
                         static_cast<aig::Lit>(gate.as_array()[1].as_int().get_si())});
    std::vector<aig::Lit> outputs;
    for (const Json& out : item.at("outputs").as_array())
        outputs.push_back(static_cast<aig::Lit>(out.as_int().get_si()));
    std::map<unsigned, int> pi_values;
    for (const auto& [key, value] : item.at("pi_values").members())
        pi_values.emplace(static_cast<unsigned>(std::stoul(key)), static_cast<int>(value.as_int().get_si()));
    const auto cof = search::build_cofactor(n, gates, outputs, pi_values);
    std::vector<aig::Pair> want_gates;
    for (const Json& gate : item.at("cofactor_gates").as_array())
        want_gates.push_back({static_cast<aig::Lit>(gate.as_array()[0].as_int().get_si()),
                              static_cast<aig::Lit>(gate.as_array()[1].as_int().get_si())});
    check(cof.gates == want_gates, "cofactor gates");
    std::vector<aig::Lit> want_outputs;
    for (const Json& out : item.at("cofactor_outputs").as_array())
        want_outputs.push_back(static_cast<aig::Lit>(out.as_int().get_si()));
    check(cof.outputs == want_outputs, "cofactor outputs");
    const Json& query = item.at("query");
    const auto built = search::build_query(
        n, cof.gates, static_cast<aig::Lit>(query.at("orig_po").as_int().get_si()),
        static_cast<aig::Lit>(query.at("cof_po").as_int().get_si()), pi_values);
    check(built.root == query.at("root").as_int().get_si(), "transfer root");
    check(built.good == query.at("good").as_int().get_si(), "transfer good");
    check(built.xor_ == query.at("xor").as_int().get_si(), "transfer xor");
    check(built.p == query.at("p").as_int().get_si(), "transfer p");
    check(built.q == query.at("q").as_int().get_si(), "transfer q");
    check(built.good_lits.size() == query.at("good_lits").as_array().size(), "transfer good_lits");
}

// Audit #3 R2/R8 regressions.  These are self-contained (no frozen fixture): the
// span must not lose an exact solution when a redundant rule is added, and must
// keep the initial row when no rule can match; the terminal must preserve the
// insertion order of equal-cut candidates.
void check_audit3_regressions() {
    std::vector<aig::Pair> gates{{4, 2}, {6, 2}, {11, 9}, {13, 4}, {4, 2}, {4, 2}, {4, 2}};
    const auto groups = search::carry_groups(3, gates, Carry{1, 0, 0, {{8, -1}}},
                                             Carry{2, 0, 0, {{14, -1}}});
    check(!groups.empty(), "R2 carry_groups");
    const Row initial{{2, -1}, {6, -1}, {8, -2}, {14, 2}, {16, 1}};
    std::vector<Rule> two{{{{8, 1}, {20, -1}}, {2, 4}}, {{{16, 1}, {20, -1}}, {2, 4}}};
    std::vector<Rule> three = two;
    three.push_back({{{16, 1}, {18, -1}}, {2, 4}});
    const auto rec_two =
        search::recover_group_expression(3, gates, initial, groups.at(0), search::Rewriter(two, 3, &gates));
    const auto rec_three = search::recover_group_expression(3, gates, initial, groups.at(0),
                                                            search::Rewriter(three, 3, &gates));
    check(rec_two.has_value() && rec_three.has_value(), "R2 recovery exists");
    if (rec_two && rec_three) {
        const std::vector<std::pair<long long, Int>> want{{0, 1}, {1, -1}};
        check(rec_two->steps == want, "R2 two-rule exact trace");
        check(rec_three->steps == rec_two->steps, "R2 redundant rule keeps the trace");
        check(rec_three->rewritten == rec_two->rewritten, "R2 redundant rule keeps the result");
    }
    std::vector<Rule> rule16{{{{8, 1}, {16, -1}}, {2, 4}}};
    const auto exact16 = search::recover_group_expression(3, gates, initial, groups.at(0),
                                                          search::Rewriter(rule16, 3, &gates));
    check(exact16 && exact16->steps == std::vector<std::pair<long long, Int>>{{0, 1}},
          "R2 v8-v16 exact trace");
    std::vector<Rule> rule18{{{{8, 1}, {18, -1}}, {2, 4}}};
    const auto residual18 = search::recover_group_expression(3, gates, initial, groups.at(0),
                                                             search::Rewriter(rule18, 3, &gates));
    check(residual18 && residual18->steps.empty() && residual18->rewritten == initial,
          "R2 v8-v18 residual fallback keeps the initial row");

    const Carry product{2, 0, 0, {}};
    const std::vector<Carry> states{Carry{1, 0, 0, {}}, Carry{1, 0, 0, {{6, 1}}},
                                    Carry{1, 0, 0, {{8, 1}}}, Carry{1, 0, 0, {{10, 1}}}};
    const auto selection = search::select_terminal(product, states, 13);
    check(selection.candidates.size() == 3, "R8 terminal candidate cap");
    check(!selection.candidates.empty() && selection.candidates[0].terms.empty(),
          "R8 equal-cut candidates preserve insertion order");

    // R3: an integer that does not fit ``int`` must be rejected, not narrowed.
    bool rejected = false;
    try {
        (void)search::json_as_int(Json::integer(4294967296LL));
    } catch (const std::exception&) {
        rejected = true;
    }
    check(rejected, "R3 json_as_int rejects 2^32");
    check(search::json_as_int(Json::integer(7LL)) == 7, "R3 json_as_int passes in-range");
}

// Audit #4 F4: the rational span must not lose the one-step exact solution when
// the direct rule is linearly dependent on an earlier rule and enters last (the
// triangular basis dropped it).  Every rule order must reach the target exactly
// with scale 1 -- no missed solution for any of the 7! orderings.
void check_audit4_regressions() {
    std::vector<aig::Pair> gates{{4, 2}, {6, 2}, {11, 9}, {13, 4}};
    for (int i = 0; i < 6; ++i) gates.push_back({4, 2});
    const auto groups = search::carry_groups(3, gates, Carry{1, 0, 0, {{8, -1}}},
                                             Carry{2, 0, 0, {{14, -1}}});
    check(!groups.empty(), "F4 carry_groups");
    const Row initial{{2, -1}, {6, -1}, {8, -2}, {14, 2}, {16, 1}};
    const Row target{{2, -1}, {6, -1}, {8, -1}, {14, 2}};
    std::vector<Rule> base{{{{8, 1}, {18, -1}}, {2, 4}}};
    for (int k = 18; k <= 26; k += 2)
        base.push_back({{{k, 2}, {k == 26 ? 18 : k + 2, -1}, {16, -1}}, {2, 4}});
    const Rule direct{{{8, 1}, {16, -1}}, {2, 4}};

    for (int at = 0; at <= 6; ++at) {
        std::vector<Rule> rules = base;
        rules.insert(rules.begin() + at, direct);
        const auto z = search::recover_group_expression(3, gates, initial, groups.at(0),
                                                        search::Rewriter(rules, 3, &gates));
        check(z.has_value(), "F4 direct-at-" + std::to_string(at) + " recovers");
        if (z) {
            check(z->scale == 1, "F4 direct-at-" + std::to_string(at) + " scale 1");
            check(z->rewritten == target, "F4 direct-at-" + std::to_string(at) + " reaches target");
            check(z->steps == std::vector<std::pair<long long, Int>>{{at, 1}},
                  "F4 direct-at-" + std::to_string(at) + " uses the direct rule");
        }
    }

    std::vector<Rule> all = base;
    all.push_back(direct);
    std::vector<int> perm{0, 1, 2, 3, 4, 5, 6};
    int misses = 0, inexact = 0, count = 0;
    do {
        std::vector<Rule> rules;
        for (int j : perm) rules.push_back(all[static_cast<std::size_t>(j)]);
        const auto z = search::Rewriter(rules, 3, &gates).span(3, gates, initial, target);
        ++count;
        if (!z) { ++misses; continue; }
        if (z->scale != 1 || z->rewritten != target) ++inexact;
    } while (std::next_permutation(perm.begin(), perm.end()));
    check(count == 5040, "F4 7! orderings counted");
    check(misses == 0, "F4 no ordering misses the exact solution");
    check(inexact == 0, "F4 every ordering is a scale-1 exact solution");
}

// Audit #5 G4: the span must try *every* proportional rule (not just the first)
// and small bounded combinations.  A single over-large rule (denominator 17 > 16)
// must not hide a later rule that expresses the difference exactly, and two
// correlated bridge rules placed last must still yield the scale-1 two-step
// trace (the triangular basis alone forces a denominator above 16 there).
void check_audit5_regressions() {
    std::vector<aig::Pair> gates{{4, 2}, {6, 2}, {11, 9}, {13, 4}};
    for (int i = 0; i < 6; ++i) gates.push_back({4, 2});
    const Row initial{{2, -1}, {6, -1}, {8, -2}, {14, 2}, {16, 1}};
    const Row target{{2, -1}, {6, -1}, {8, -1}, {14, 2}};
    const Rule direct{{{8, 1}, {16, -1}}, {2, 4}};
    auto mult = [](int k) { return Rule{{{8, k}, {16, -k}}, {2, 4}}; };
    for (int k : {17, -17, 31}) {
        const auto single = search::Rewriter({mult(k)}, 3, &gates).span(3, gates, initial, target);
        check(!single.has_value(),
              "G4 k=" + std::to_string(k) + " alone is not representable (scale > 16)");
        std::vector<Rule> rules{mult(k), direct};
        const auto z = search::Rewriter(rules, 3, &gates).span(3, gates, initial, target);
        check(z.has_value(), "G4 k=" + std::to_string(k) + " + direct recovers");
        if (z) {
            check(z->scale == 1, "G4 k=" + std::to_string(k) + " scale 1");
            check(z->rewritten == target, "G4 k=" + std::to_string(k) + " reaches target");
        }
    }

    std::vector<aig::Pair> chain_gates = gates;
    chain_gates.push_back({4, 2});  // node 14 == v28
    std::vector<Rule> base{{{{8, 1}, {18, -1}}, {2, 4}}};
    for (int k = 18; k <= 26; k += 2)
        base.push_back({{{k, 2}, {k == 26 ? 18 : k + 2, -1}, {16, -1}}, {2, 4}});
    const Rule bridge_a{{{8, 1}, {28, -1}}, {2, 4}};
    const Rule bridge_b{{{28, 1}, {16, -1}}, {2, 4}};
    std::vector<Rule> last = base;
    last.push_back(bridge_a);
    last.push_back(bridge_b);
    const auto zl =
        search::Rewriter(last, 3, &chain_gates).span(3, chain_gates, initial, target);
    check(zl.has_value(), "G4 chain-last recovers");
    if (zl) {
        check(zl->scale == 1, "G4 chain-last scale 1");
        check(zl->rewritten == target, "G4 chain-last reaches target");
        check(zl->steps.size() == 2, "G4 chain-last two-step trace");
    }
    std::vector<Rule> first = base;
    first.insert(first.begin(), bridge_a);
    first.insert(first.begin() + 1, bridge_b);
    const auto zf =
        search::Rewriter(first, 3, &chain_gates).span(3, chain_gates, initial, target);
    check(zf.has_value() && zf->scale == 1 && zf->rewritten == target,
          "G4 chain-first recovers with scale 1");
}

}  // namespace

int main(int argc, char** argv) {    if (argc != 2) {
        std::cerr << "usage: affinity-search-golden GOLDEN.json\n";
        return 2;
    }
    try {
        const Json doc =
            affinity_engine::detail::parse_json(affinity_engine::detail::read_file(argv[1]));
        check_linear(doc);
        check_edges(doc);
        check_limits(doc);
        check_terminals(doc);
        check_sampling(doc);
        check_cut_leaves(doc);
        check_implied(doc);
        check_substitute(doc);
        check_cubes(doc);
        check_probe_cuts(doc);
        check_relax(doc);
        check_cofactor(doc);
        check_audit3_regressions();
        check_audit4_regressions();
        check_audit5_regressions();
    } catch (const std::exception& error) {
        std::cerr << "error: " << error.what() << '\n';
        return 3;
    }
    if (g_failures == 0) std::cout << "search golden: OK\n";
    return g_failures == 0 ? 0 : 1;
}
