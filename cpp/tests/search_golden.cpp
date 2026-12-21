// Golden differential for the C++ carry-search core (M5 P2).
//
// Reads the frozen Python oracles under tests/schema/golden/search_edge.json and
// checks the deterministic parts of the M5 P2.1 checkpoints: the linear algebra
// over the frontier, the carry-edge range claim
// `0 <= T < (width_b + 1)*D - width_a`, the beam rewriter trace and the terminal
// selection.  The Python side (tests/schema/test_cpp_search_golden.py) runs the
// same binary when built; CTest runs it directly.
#include "affinity_engine/detail/io.hpp"
#include "affinity_engine/detail/json.hpp"
#include "affinity_engine/detail/search.hpp"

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

}  // namespace

int main(int argc, char** argv) {
    if (argc != 2) {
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
        check_cofactor(doc);
    } catch (const std::exception& error) {
        std::cerr << "error: " << error.what() << '\n';
        return 3;
    }
    if (g_failures == 0) std::cout << "search golden: OK\n";
    return g_failures == 0 ? 0 : 1;
}
