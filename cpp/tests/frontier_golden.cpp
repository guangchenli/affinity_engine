// Golden differential for the C++ weighted-frontier / row-geometry front end
// (M5 line F).  Replays the frozen Python oracle under
// tests/schema/golden/frontier.json: row geometry + make_rows rows, the signed
// addend tokens, normalize_weighted_frontier + modular_signature, the orient
// rule orientations and two frozen end-to-end pipelines (raw AIG, the candidate
// and repair records, the affine banks and the expected artefacts).  No Python,
// CaDiCaL or affine extractor is needed at test time.
#include "affinity_engine/detail/aig.hpp"
#include "affinity_engine/detail/frontier.hpp"
#include "affinity_engine/detail/io.hpp"
#include "affinity_engine/detail/json.hpp"
#include "affinity_engine/detail/spec.hpp"

#include <iostream>
#include <string>
#include <vector>

namespace {
namespace aig = affinity_engine::detail::aig;
namespace fr = affinity_engine::detail::frontier;
namespace sp = affinity_engine::detail::spec;
using Json = affinity_engine::detail::Json;
using fr::Row;
using fr::Tokens;

int g_failures = 0;
void check(bool ok, const std::string& message) {
    if (!ok) {
        ++g_failures;
        std::cerr << "FAIL: " << message << '\n';
    }
}

std::vector<aig::Pair> gates_of(const Json& array) {
    std::vector<aig::Pair> gates;
    for (const Json& g : array.as_array())
        gates.push_back({static_cast<aig::Lit>(g.as_array()[0].as_int().get_si()),
                         static_cast<aig::Lit>(g.as_array()[1].as_int().get_si())});
    return gates;
}

std::vector<long> longs_of(const Json& array) {
    std::vector<long> values;
    for (const Json& v : array.as_array()) values.push_back(v.as_int().get_si());
    return values;
}

sp::InputSpec spec_of(const Json& obj) { return sp::input_spec_from_obj(obj); }

std::string hex_decode(const std::string& hex) {
    auto nibble = [](char c) -> int {
        if (c >= '0' && c <= '9') return c - '0';
        if (c >= 'a' && c <= 'f') return c - 'a' + 10;
        if (c >= 'A' && c <= 'F') return c - 'A' + 10;
        return -1;
    };
    std::string out;
    out.reserve(hex.size() / 2);
    for (std::size_t i = 0; i + 1 < hex.size(); i += 2)
        out.push_back(static_cast<char>((nibble(hex[i]) << 4) | nibble(hex[i + 1])));
    return out;
}

void check_geometry(const Json& array) {
    int index = 0;
    for (const Json& item : array.as_array()) {
        const std::string tag = "[" + std::to_string(index++) + "] " + item.at("model").as_string() +
                                " a" + item.at("spec").at("a").at("width").as_int().get_str() +
                                " b" + item.at("spec").at("b").at("width").as_int().get_str();
        const sp::InputSpec spec = spec_of(item.at("spec"));
        const std::string model = item.at("model").as_string();
        const bool swap = item.at("swap").as_bool();
        const std::vector<long> math = longs_of(item.at("math_sign_rows"));
        unsigned n = 0;
        for (const sp::Operand* op : spec.operands()) n += op->width;
        aig::Builder b(n);
        b.set_gates_with_canon(gates_of(item.at("gates")));
        const std::vector<Row> rows = fr::make_rows(b, spec, swap, math, model);

        const auto kinds = fr::row_kinds(model, spec, swap);
        const auto layout = fr::row_layout(model, spec, swap);
        const auto geometry = fr::row_geometry(model, spec, swap);
        std::vector<Json> want_kinds;
        for (const std::string& k : kinds) want_kinds.push_back(Json::string(k));
        check(Json::array(std::move(want_kinds)).canonical_dump() ==
                  item.at("kinds").canonical_dump(), "row_kinds " + tag);
        std::vector<Json> want_geo;
        for (const auto& [s, w] : geometry) want_geo.push_back(Json::array({Json::integer(s), Json::integer(w)}));
        check(Json::array(std::move(want_geo)).canonical_dump() ==
                  item.at("geometry").canonical_dump(), "row_geometry " + tag);
        check(Json::array([&] {
                  std::vector<Json> v;
                  for (long s : layout) v.push_back(Json::integer(s));
                  return v;
              }()).canonical_dump() == item.at("layout").canonical_dump(), "row_layout " + tag);

        const Json& want = item.at("rows");
        check(static_cast<long>(rows.size()) == static_cast<long>(want.as_array().size()),
              "make_rows count " + tag);
        for (std::size_t i = 0; i < rows.size() && i < want.as_array().size(); ++i) {
            const Json& w = want.as_array()[i];
            check(rows[i].sign == w.as_array()[0].as_int().get_si(), "make_rows sign " + tag);
            check(static_cast<long>(rows[i].bits.size()) ==
                      static_cast<long>(w.as_array()[1].as_array().size()), "make_rows width " + tag);
            for (std::size_t k = 0; k < rows[i].bits.size() && k < w.as_array()[1].as_array().size(); ++k)
                check(rows[i].bits[k] == w.as_array()[1].as_array()[k].as_int().get_si(),
                      "make_rows bit " + tag);
        }
    }
}

void check_addend(const Json& array) {
    for (const Json& item : array.as_array()) {
        const sp::InputSpec spec = spec_of(item.at("spec"));
        const long width = item.at("width").as_int().get_si();
        const auto terms = fr::signed_addend_terms(spec, width);
        const Json& want = item.at("terms");
        check(static_cast<long>(terms.size()) == static_cast<long>(want.as_array().size()), "addend count");
        for (std::size_t i = 0; i < terms.size() && i < want.as_array().size(); ++i) {
            check(terms[i].first == want.as_array()[i].as_array()[0].as_int().get_si() &&
                  terms[i].second == want.as_array()[i].as_array()[1].as_int().get_si(),
                  "addend term");
        }
    }
}

Tokens tokens_of(const Json& array) {
    Tokens tokens;
    for (const Json& t : array.as_array())
        tokens[{t.as_array()[0].as_int().get_si(), t.as_array()[1].as_int().get_si()}] =
            t.as_array()[2].as_int().get_si();
    return tokens;
}

void check_normalize(const Json& array) {
    for (const Json& item : array.as_array()) {
        const long width = item.at("width").as_int().get_si();
        const Tokens before = tokens_of(item.at("before"));
        const Tokens after = fr::normalize_weighted_frontier(before, width);
        check(after == tokens_of(item.at("after")), "normalize weighted frontier");
        const auto signature = fr::modular_signature(after, width);
        check(item.at("signature").as_array()[0].as_int() == signature.first, "modular const");
        const Json& want_coeff = item.at("signature").as_array()[1];
        check(static_cast<long>(signature.second.size()) ==
                  static_cast<long>(want_coeff.as_array().size()), "modular coeff count");
        for (std::size_t i = 0; i < signature.second.size() && i < want_coeff.as_array().size(); ++i)
            check(signature.second[i].first == want_coeff.as_array()[i].as_array()[0].as_int() &&
                  signature.second[i].second == want_coeff.as_array()[i].as_array()[1].as_int(),
                  "modular coeff");
        const auto before_signature = fr::modular_signature(before, width);
        check(item.at("signature_before").as_array()[0].as_int() == before_signature.first,
              "modular before const");
        check(item.at("preserves").as_bool() == (signature == before_signature), "modular preserves");
    }
}

void check_orient(const Json& doc) {
    for (const Json& item : doc.at("rules").as_array()) {
        affinity_engine::detail::affine::Relation relation;
        for (const Json& pair : item.at("row").as_array())
            relation.terms[static_cast<int>(pair.as_array()[0].as_int().get_si())] =
                pair.as_array()[1].as_int();
        for (const Json& leaf : item.at("leaves").as_array())
            relation.boundary.push_back(static_cast<aig::Lit>(leaf.as_int().get_si()));
        const auto orientations = fr::orient(relation);
        const Json& want = item.at("orientations");
        check(static_cast<long>(orientations.size()) == static_cast<long>(want.as_array().size()),
              "orient count");
        for (std::size_t i = 0; i < orientations.size() && i < want.as_array().size(); ++i) {
            const Json& w = want.as_array()[i];
            const auto& ins = orientations[i].ins;
            check(static_cast<long>(ins.size()) == static_cast<long>(w.at("ins").as_array().size()) &&
                  [&] {
                      for (std::size_t k = 0; k < ins.size(); ++k)
                          if (ins[k] != w.at("ins").as_array()[k].as_int().get_si()) return false;
                      return true;
                  }(),
                  "orient ins");
            check(orientations[i].sum == w.at("sum").as_int().get_si(), "orient sum");
            const auto& ks = orientations[i].carries;
            check(static_cast<long>(ks.size()) == static_cast<long>(w.at("carries").as_array().size()) &&
                  [&] {
                      for (std::size_t k = 0; k < ks.size(); ++k)
                          if (ks[k] != w.at("carries").as_array()[k].as_int().get_si()) return false;
                      return true;
                  }(),
                  "orient carries");
        }
    }
}

void check_pipeline(const Json& item) {
    const aig::Aig raw = aig::Aig::parse(hex_decode(item.at("raw_hex").as_string()));
    const sp::InputSpec spec = spec_of(item.at("spec"));
    const std::string model = item.at("model").as_string();
    const bool swap = item.at("swap_operands").as_bool();
    const std::vector<long> math = longs_of(item.at("math_sign_rows"));

    Json splice = Json::object({
        {"group_records", item.at("splice_group_records")},
        {"swap_operands", Json::boolean(swap)},
        {"math_sign_rows", item.at("math_sign_rows")},
    });
    Json repairs = Json::object({
        {"group_records", item.at("repair_group_records")},
        {"candidates", item.at("repair_candidates")},
    });

    std::vector<affinity_engine::detail::affine::Relation> banks;
    for (const Json& r : item.at("banks").as_array()) {
        affinity_engine::detail::affine::Relation relation;
        for (const Json& pair : r.at("row").as_array())
            relation.terms[static_cast<int>(pair.as_array()[0].as_int().get_si())] =
                pair.as_array()[1].as_int();
        for (const Json& leaf : r.at("leaves").as_array())
            relation.boundary.push_back(static_cast<aig::Lit>(leaf.as_int().get_si()));
        banks.push_back(std::move(relation));
    }

    const long width = static_cast<long>(spec.result_bit) + 1;
    aig::Builder b(raw.input_count);
    b.set_gates_with_canon(raw.ands);
    fr::FrontierRecords ft = fr::frontier_tokens(b, splice, &repairs, spec, model, width);
    const fr::PeelResult peel = fr::run_peel(b, splice, &repairs, spec, model, width, banks);
    const fr::FrontierBuild build = fr::make_frontier(
        b, ft, peel, spec, width, spec.output_index, raw.outputs, Json::object({}),
        /*raw_sha256=*/"", model, swap, math);

    check(build.augmented == hex_decode(item.at("augmented_hex").as_string()),
          "pipeline augmented " + item.at("name").as_string());
    check(build.weighted.canonical_dump() == item.at("weighted").canonical_dump(),
          "pipeline weighted " + item.at("name").as_string());
    check(build.row_aliases.canonical_dump() == item.at("row_aliases").canonical_dump(),
          "pipeline row-aliases " + item.at("name").as_string());
    check(fr::compressors_document(peel).canonical_dump() == item.at("compressors").canonical_dump(),
          "pipeline compressors " + item.at("name").as_string());
}

}  // namespace

int main(int argc, char** argv) {
    if (argc != 2) {
        std::cerr << "usage: affinity-frontier-golden GOLDEN.json\n";
        return 2;
    }
    try {
        const Json doc = affinity_engine::detail::parse_json(
            affinity_engine::detail::read_file(argv[1]), true);
        check_geometry(doc.at("geometry"));
        check_addend(doc.at("addend"));
        check_normalize(doc.at("normalize"));
        check_orient(doc.at("orient"));
        for (const Json& item : doc.at("pipelines").as_array()) check_pipeline(item);
    } catch (const std::exception& error) {
        std::cerr << "error: " << error.what() << '\n';
        return 3;
    }
    if (g_failures == 0) std::cout << "frontier golden: OK\n";
    return g_failures == 0 ? 0 : 1;
}
