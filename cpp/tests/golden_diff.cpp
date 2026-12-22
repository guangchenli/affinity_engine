// Golden differential skeleton (M5 P1).
//
// Reads the frozen Python oracles under tests/schema/golden/ and checks the C++
// library reproduces them.  The Python side (tests/schema/test_cpp_golden.py)
// runs the same binary when it is built; the CTest target runs it directly, so
// the differential works with or without Python present.
#include "affinity_engine/detail/aig.hpp"
#include "affinity_engine/detail/affine.hpp"
#include "affinity_engine/detail/bitvec.hpp"
#include "affinity_engine/detail/io.hpp"
#include "affinity_engine/detail/json.hpp"
#include "affinity_engine/detail/sha256.hpp"
#include "affinity_engine/detail/spec.hpp"
#include "affinity_engine/detail/util.hpp"

#include <algorithm>
#include <iostream>
#include <map>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

namespace {

using affinity_engine::detail::Json;
namespace aig = affinity_engine::detail::aig;
namespace aff = affinity_engine::detail::affine;
namespace spec = affinity_engine::detail::spec;

int g_failures = 0;

void check(bool ok, const std::string& message) {
    if (!ok) {
        ++g_failures;
        std::cerr << "FAIL: " << message << '\n';
    }
}

long long as_ll(const Json& value) { return value.as_int().get_si(); }

std::string unhex(const std::string& text) {
    static const auto nibble = [](char c) -> int {
        if (c >= '0' && c <= '9') return c - '0';
        if (c >= 'a' && c <= 'f') return c - 'a' + 10;
        if (c >= 'A' && c <= 'F') return c - 'A' + 10;
        return -1;
    };
    std::string out;
    for (std::size_t i = 0; i + 1 < text.size(); i += 2)
        out.push_back(static_cast<char>((nibble(text[i]) << 4) | nibble(text[i + 1])));
    return out;
}

std::string to_hex(const std::string& bytes) { return affinity_engine::detail::hex_encode(bytes); }

int check_aiger(const std::string& path) {
    const Json doc = affinity_engine::detail::parse_json(affinity_engine::detail::read_file(path));
    for (const auto& [name, value] : doc.at("cases").members()) {
        const std::string blob = unhex(value.at("aiger_hex").as_string());
        const aig::Aig graph = aig::Aig::parse(blob);
        check(graph.input_count == static_cast<unsigned>(as_ll(value.at("n"))),
              name + ": input count");
        std::vector<aig::Pair> gates;
        for (const Json& gate : value.at("gates").as_array())
            gates.push_back({static_cast<aig::Lit>(as_ll(gate.as_array()[0])),
                             static_cast<aig::Lit>(as_ll(gate.as_array()[1]))});
        check(graph.ands == gates, name + ": gates");
        std::vector<aig::Lit> outputs;
        for (const Json& output : value.at("outputs").as_array())
            outputs.push_back(static_cast<aig::Lit>(as_ll(output)));
        check(graph.outputs == outputs, name + ": outputs");
        check(to_hex(graph.binary()) == value.at("aiger_hex").as_string(),
              name + ": re-encode");
    }

    for (const char* header : {"aig 9223372036854775807 9223372036854775807 0 0 0",
                               "aig 0 9223372036854775807 0 0 1"}) {
        try {
            (void)aig::Aig::parse(header);
            check(false, "oversized AIGER header accepted");
        } catch (const std::runtime_error&) {
            // Expected rejection before literal arithmetic.
        }
    }

    // DIMACS variable/root mapping, mirroring test_aiger_cnf.test_root_and_variable_mapping.
    aig::Builder builder(3);
    const aig::Lit inner = builder.land(2, 4);
    const aig::Lit root = builder.land(inner, 6);
    const std::string cnf = aig::dimacs(builder.gates(), builder.input_count(), root);
    std::istringstream lines(cnf);
    std::string line;
    std::getline(lines, line);
    std::istringstream header(line);
    std::string kind;
    unsigned maxvar = 0, count = 0;
    header >> kind >> kind >> maxvar >> count;
    check(kind == "cnf", "dimacs header kind");
    check(maxvar == builder.input_count() + builder.gates().size() + 1,
          "dimacs variable count");
    const auto enc = [](aig::Lit l) -> long long {
        return (static_cast<long long>(l >> 1) + 1) * ((l & 1u) ? -1 : 1);
    };
    std::vector<std::vector<long long>> clauses;
    while (std::getline(lines, line)) {
        std::istringstream row(line);
        std::vector<long long> clause;
        long long value = 0;
        while (row >> value) clause.push_back(value);
        if (!clause.empty() && clause.back() == 0) clause.pop_back();
        if (!clause.empty()) clauses.push_back(clause);
    }
    check(clauses.size() == count, "dimacs clause count");
    const std::vector<long long> root_unit{enc(root)};
    const std::vector<long long> false_unit{-1};
    check(std::find(clauses.begin(), clauses.end(), root_unit) != clauses.end(),
          "dimacs root unit clause");
    check(std::find(clauses.begin(), clauses.end(), false_unit) != clauses.end(),
          "dimacs constant-false clause");
    return g_failures;
}

int check_affine(const std::string& path) {
    const Json doc = affinity_engine::detail::parse_json(affinity_engine::detail::read_file(path));
    for (const Json& pair : doc.at("pairs").as_array()) {
        aff::Row row;
        for (const Json& term : pair.at("terms").as_array()) {
            const long long literal = as_ll(term.as_array()[0]);
            const mpz_class coefficient = term.as_array()[1].as_int();
            // Python's ``linear`` uses the sentinel literal -1 for the constant
            // term; add_literal uses the node index, so fold it directly.
            if (literal < 0) {
                row[-1] += coefficient;
                if (row[-1] == 0) row.erase(-1);
                continue;
            }
            aff::add_literal(row, static_cast<aig::Lit>(literal), coefficient);
        }
        std::map<int, mpz_class> want;
        for (const auto& [key, value] : pair.at("linear").members())
            want.emplace(std::stoi(key), value.as_int());
        check(row == want, "affine linear map");
        mpz_class offset = row.count(-1) ? row[-1] : mpz_class(0);
        mpz_class lo = offset, hi = offset;
        for (const auto& [literal, coefficient] : row) {
            if (literal == -1) continue;
            if (coefficient < 0) lo += coefficient;
            else hi += coefficient;
        }
        const auto& bounds = pair.at("bounds").as_array();
        check(lo == bounds[0].as_int() && hi == bounds[1].as_int(), "affine bounds");
    }
    return g_failures;
}

int check_spec(const std::string& path) {
    const Json doc = affinity_engine::detail::parse_json(affinity_engine::detail::read_file(path));
    for (const auto& [name, value] : doc.at("fixtures").members()) {
        spec::InputSpec made;
        if (name == "legacy_unsigned_8x5_b11")
            made = spec::legacy_unsigned(8, 5, 11, 2);
        else if (name == "legacy_unsigned_1x1_b0")
            made = spec::legacy_unsigned(1, 1, 0, 0);
        else if (name == "mac_unsigned_4x4_c8_b8")
            made = spec::mac_unsigned(4, 4, 8, 8, 8);
        else if (name == "signed_mult_4x4_both_b7")
            made = spec::signed_mult(4, 4, true, true, 7, 0);
        else if (name == "mixed_signed_4x3_b6")
            made = spec::signed_mult(4, 3, true, false, 6, 0);
        else if (name == "c_only_signed_4x4_c4")
            made = spec::mac_signed(4, 4, 4, false, false, 4, 0, true);
        else if (name == "fixed_unsigned_4x3_a0_b5")
            made = spec::fixed_unsigned(4, 3, {"a:0=0"}, std::nullopt, 5, 5, "keep");
        else {
            check(false, "unknown fixture " + name);
            continue;
        }
        check(made.canonical_json() == value.at("spec").canonical_dump(),
              name + ": canonical bytes");
        check(made.spec_sha256() == value.at("spec_sha256").as_string(), name + ": sha256");
        const auto reparsed = spec::input_spec_from_obj(value.at("spec"));
        check(reparsed.spec_sha256() == value.at("spec_sha256").as_string(),
              name + ": reparse sha256");
    }

    // Strict-loading negatives from the M5 P1 boundary list: unknown version,
    // boolean impersonating an integer, explicit ``"c": null``, duplicate keys
    // and an out-of-order word map must all be rejected.
    const std::string valid =
        "{\"spec_version\":1,\"semantics\":\"mod\",\"result_width\":2,\"result_bit\":0,"
        "\"output_index\":0,\"a\":{\"width\":1,\"signed\":false,\"bits\":"
        "[{\"kind\":\"pi\",\"index\":0}]},\"b\":{\"width\":1,\"signed\":false,\"bits\":"
        "[{\"kind\":\"pi\",\"index\":1}]}}";
    const auto expect_throw = [](const auto& fn, const std::string& message) {
        bool threw = false;
        try {
            fn();
        } catch (const std::exception&) {
            threw = true;
        }
        check(threw, message);
    };
    check([&] {
              try {
                  (void)spec::load_input_spec(valid);
                  return true;
              } catch (const std::exception&) {
                  return false;
              }
          }(),
          "valid spec accepted");
    std::string unknown = valid;
    unknown.replace(unknown.find("\"spec_version\":1"), std::string("\"spec_version\":1").size(),
                    "\"spec_version\":2");
    expect_throw([&] { (void)spec::load_input_spec(unknown); }, "unknown version rejected");
    std::string boolean = valid;
    boolean.replace(boolean.find("\"spec_version\":1"), std::string("\"spec_version\":1").size(),
                    "\"spec_version\":true");
    expect_throw([&] { (void)spec::load_input_spec(boolean); }, "boolean version rejected");
    expect_throw([&] { (void)spec::load_input_spec(valid.substr(0, valid.size() - 1) + ",\"c\":null}"); },
                 "explicit null addend rejected");
    expect_throw(
        [&] {
            (void)affinity_engine::detail::parse_json(
                "{\"spec_version\":1,\"spec_version\":1}");
        },
        "duplicate key rejected");
    const std::string word =
        "{\"word_version\":1,\"base\":" + valid +
        ",\"po_map\":[{\"output_index\":1,\"result_bit\":1},"
        "{\"output_index\":0,\"result_bit\":0}]}";
    expect_throw([&] { (void)spec::load_word_spec(word); }, "out-of-order word map rejected");
    return g_failures;
}

int check_diff(const std::string& path) {
    using affinity_engine::detail::floor_div;
    using affinity_engine::detail::nonneg_mod;
    const Json doc = affinity_engine::detail::parse_json(affinity_engine::detail::read_file(path));
    std::map<std::string, const Json*> items;
    for (const Json& item : doc.at("items").as_array())
        items.emplace(item.at("id").as_string(), &item);

    check(floor_div(-7, 2) == -4 && floor_div(-1, 2) == -1,
          "negative_floor_division: floor helper");
    check(nonneg_mod(-7, 3) == 2 && nonneg_mod(-1, 2) == 1,
          "nonnegative_modulo: non-negative helper");
    check((mpz_class(1) << 80) == mpz_class("1208925819614629174706176"),
          "shift_wider_than_64: 1<<80");
    check(((mpz_class(1) << 64) >> 64) == 1, "shift_wider_than_64: (1<<64)>>64");
    check(((mpz_class(1) << 130) + 5 - (mpz_class(1) << 130)) == 5,
          "arbitrary_precision_coefficients");
    check(((mpz_class(1) << 63) + 1) == mpz_class("9223372036854775809"),
          "integer_overflow");
    check(affinity_engine::detail::parse_json("9007199254740993").as_int() ==
              mpz_class("9007199254740993"),
          "json_integer_precision: exact integer");

    // Dynamic bitset: little bit order pack/unpack round-trip and popcount at
    // the widths the Python reference pins (1, 7, 8, 63, 64, 65).
    for (std::size_t width : {std::size_t{1}, std::size_t{7}, std::size_t{8},
                              std::size_t{63}, std::size_t{64}, std::size_t{65}}) {
        affinity_engine::detail::BitVec bits(width);
        for (std::size_t i = 0; i < width; ++i)
            if (i % 3 == 0) bits.set(i, true);
        const auto packed = bits.pack_lsb_bytes();
        const auto round = affinity_engine::detail::BitVec::from_lsb_bytes(packed, width);
        check(round.words() == bits.words(), "bitvec round-trip " + std::to_string(width));
        check(round.count() == bits.count(), "bitvec popcount " + std::to_string(width));
    }
    return g_failures;
}

}  // namespace

int main(int argc, char** argv) {
    if (argc != 3) {
        std::cerr << "usage: affinity-golden-diff {aiger|affine|spec|diff} GOLDEN.json\n";
        return 2;
    }
    const std::string mode = argv[1];
    int result = 0;
    try {
        if (mode == "aiger") result = check_aiger(argv[2]);
        else if (mode == "affine") result = check_affine(argv[2]);
        else if (mode == "spec") result = check_spec(argv[2]);
        else if (mode == "diff") result = check_diff(argv[2]);
        else {
            std::cerr << "unknown mode " << mode << '\n';
            return 2;
        }
    } catch (const std::exception& error) {
        std::cerr << "error: " << error.what() << '\n';
        return 3;
    }
    if (g_failures == 0) std::cout << "golden " << mode << ": OK\n";
    return result == 0 ? 0 : 1;
}
