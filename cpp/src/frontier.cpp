#include "affinity_engine/detail/frontier.hpp"

#include "affinity_engine/detail/io.hpp"
#include "affinity_engine/detail/pyrng.hpp"
#include "affinity_engine/detail/search.hpp"
#include "affinity_engine/detail/util.hpp"

#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <set>
#include <sstream>
#include <stdexcept>
#include <tuple>

namespace affinity_engine::detail::frontier {
namespace {

using spec::BitSource;
using spec::Operand;

// gmpxx.h has no exact ``long long`` overload, so construct from text to avoid
// an ambiguous conversion (values here are small multiplicities and columns).
mpz_class mz(long long value) { return mpz_class(std::to_string(value)); }

// ---- small helpers ----------------------------------------------------------
long stride_of(const std::string& model) {
    if (model == "radix8") return 3;
    if (model == "radix4") return 2;
    return 1;  // radix2, simple
}

// solver_budget.resolve_conflicts: a positive ``--conflicts`` cap, otherwise the
// environment's AFFINITY_ENGINE_CONFLICTS (0 => use the time budget, not a fixed
// 5e6 cap).  The previous fallback silently replaced ``--conflicts 0`` with a
// deterministic cap (audit N7).
long long resolve_conflicts(long long value) {
    if (value > 0) return value;
    const char* env = std::getenv("AFFINITY_ENGINE_CONFLICTS");
    if (!env || !*env) return 0;
    std::size_t pos = 0;
    long long n = 0;
    try {
        n = std::stoll(env, &pos);
    } catch (const std::exception&) {
        throw std::runtime_error("AFFINITY_ENGINE_CONFLICTS must be an integer");
    }
    if (pos != std::strlen(env))
        throw std::runtime_error("AFFINITY_ENGINE_CONFLICTS must be an integer");
    if (n < 0) throw std::runtime_error("conflict budget must be nonnegative");
    return n;
}

// The positive variables set by the last CaDiCaL query (its ``v`` model lines);
// ``aig::dimacs`` maps AIG node ``v`` to variable ``v+1``.
std::set<long long> solver_model_vars(const std::filesystem::path& log_path) {
    std::set<long long> model;
    if (!std::filesystem::exists(log_path)) return model;
    std::istringstream stream(read_file(log_path));
    std::string line;
    while (std::getline(stream, line)) {
        if (line.size() < 2 || line[0] != 'v' || line[1] != ' ') continue;
        std::istringstream values(line.substr(2));
        long long value = 0;
        while (values >> value) {
            if (value > 0) model.insert(value);
            else if (value < 0) model.erase(-value);
        }
    }
    return model;
}

// The value of AIG literal ``l`` under a model: node bit XOR the inversion bit.
bool model_literal_value(const std::set<long long>& model, long long l) {
    return (model.count((l >> 1) + 1) > 0) != ((l & 1) != 0);
}

Json intj(long long value) { return Json::integer(value); }

Json array_of_ints(const std::vector<long long>& values) {
    std::vector<Json> items;
    items.reserve(values.size());
    for (long long value : values) items.push_back(Json::integer(value));
    return Json::array(std::move(items));
}

// ---- Python json.dumps ------------------------------------------------------
std::string real_text(const Json& value) {
    if (!value.real_literal().empty()) return value.real_literal();
    // Fallback: render a finite decimal (these artefacts only carry decimal
    // literals); a non-terminating rational is outside the contract.
    mpq_class v = value.as_real();
    mpz_class numerator = v.get_num();
    const mpz_class denominator = v.get_den();
    const bool negative = numerator < 0;
    if (negative) numerator = -numerator;
    mpz_class reduced = denominator;
    int twos = 0, fives = 0;
    while (mpz_divisible_ui_p(reduced.get_mpz_t(), 2)) { reduced /= 2; ++twos; }
    while (mpz_divisible_ui_p(reduced.get_mpz_t(), 5)) { reduced /= 5; ++fives; }
    if (reduced != 1) {
        char buffer[64];
        std::snprintf(buffer, sizeof(buffer), "%.17g", v.get_d());
        return buffer;
    }
    const int places = std::max(twos, fives);
    mpz_class ten_pow;
    mpz_ui_pow_ui(ten_pow.get_mpz_t(), 10, static_cast<unsigned long>(places));
    mpz_class scaled = numerator * ten_pow / denominator;
    std::string digits = scaled.get_str();
    std::string result;
    if (negative) result += "-";
    if (places == 0) {
        result += digits;
        return result;
    }
    while (static_cast<int>(digits.size()) <= places) digits.insert(digits.begin(), '0');
    result += digits.substr(0, digits.size() - static_cast<std::size_t>(places));
    result += ".";
    result += digits.substr(digits.size() - static_cast<std::size_t>(places));
    return result;
}

std::string scalar_text(const Json& value) {
    switch (value.kind()) {
        case Json::Kind::Null: return "null";
        case Json::Kind::Bool: return value.as_bool() ? "true" : "false";
        case Json::Kind::Int: return value.as_int().get_str();
        case Json::Kind::Real: return real_text(value);
        case Json::Kind::String: return Json::string(value.as_string()).canonical_dump();
        default: throw std::runtime_error("scalar_text: not a scalar");
    }
}

// ``sep`` is the item separator ("\n  ..." for indent, ", " for compact).
std::string dump_pretty(const Json& value, bool sort_keys, int level) {
    const std::string pad(static_cast<std::size_t>(level) * 2, ' ');
    const std::string inner(static_cast<std::size_t>(level + 1) * 2, ' ');
    switch (value.kind()) {
        case Json::Kind::Array: {
            const auto& items = value.as_array();
            if (items.empty()) return "[]";
            std::vector<std::string> parts;
            for (const Json& item : items) parts.push_back(inner + dump_pretty(item, sort_keys, level + 1));
            std::string out = "[\n";
            for (std::size_t i = 0; i < parts.size(); ++i) {
                if (i) out += ",\n";
                out += parts[i];
            }
            return out + "\n" + pad + "]";
        }
        case Json::Kind::Object: {
            std::vector<std::pair<std::string, const Json*>> members;
            for (const auto& [key, item] : value.members()) members.emplace_back(key, &item);
            if (sort_keys)
                std::sort(members.begin(), members.end(),
                          [](const auto& a, const auto& b) { return a.first < b.first; });
            if (members.empty()) return "{}";
            std::string out = "{\n";
            for (std::size_t i = 0; i < members.size(); ++i) {
                if (i) out += ",\n";
                out += inner + Json::string(members[i].first).canonical_dump() + ": " +
                       dump_pretty(*members[i].second, sort_keys, level + 1);
            }
            return out + "\n" + pad + "}";
        }
        default: return scalar_text(value);
    }
}

std::string dump_default(const Json& value) {
    switch (value.kind()) {
        case Json::Kind::Array: {
            std::vector<Json> items = value.as_array();
            std::string out = "[";
            for (std::size_t i = 0; i < items.size(); ++i) {
                if (i) out += ", ";
                out += dump_default(items[i]);
            }
            return out + "]";
        }
        case Json::Kind::Object: {
            std::string out = "{";
            std::size_t i = 0;
            for (const auto& [key, item] : value.members()) {
                if (i++) out += ", ";
                out += Json::string(key).canonical_dump() + ": " + dump_default(item);
            }
            return out + "}";
        }
        default: return scalar_text(value);
    }
}

// ---- signed_pow2 / constant_terms (sign_tail.py) ---------------------------
std::vector<std::pair<long long, long long>> signed_pow2(mpz_class value) {
    std::vector<std::pair<long long, long long>> digits;
    long long k = 0;
    while (value != 0) {
        if (nonneg_mod(value, 2) == 1) {
            long long d = 2 - nonneg_mod(value, 4).get_si();
            digits.emplace_back(k, d);
            value -= mz(d);
        }
        value = floor_div(value, 2);
        ++k;
    }
    return digits;
}

std::vector<std::pair<long long, Lit>> constant_terms(mpz_class offset, long width) {
    std::vector<std::pair<long long, Lit>> terms;
    offset = nonneg_mod(offset, mpz_class(1) << width);
    for (long col = 0; col < width; ++col)
        if (((offset >> col) & 1) == 1) terms.emplace_back(col, 1);
    return terms;
}

// ---- operand/result evaluation (input_spec.py) -----------------------------
mpz_class operand_value(const Operand& operand, const std::vector<int>& bits) {
    mpz_class unsigned_value = 0;
    for (unsigned k = 0; k < operand.bits.size(); ++k) {
        const BitSource& bit = operand.bits[k];
        int value = bit.kind == BitSource::Kind::Const ? bit.value : bits[bit.index];
        if (value & 1) unsigned_value += mpz_class(1) << k;
    }
    if (operand.signed_) {
        mpz_class top = mpz_class(1) << (operand.width - 1);
        return (unsigned_value ^ top) - top;
    }
    return unsigned_value;
}

mpz_class result_value(const InputSpec& spec, const std::vector<int>& bits) {
    std::vector<mpz_class> values;
    for (const Operand* operand : spec.operands()) values.push_back(operand_value(*operand, bits));
    mpz_class total = values[0] * values[1];
    if (spec.c.has_value()) total += values[2];
    return nonneg_mod(total, mpz_class(1) << spec.result_width);
}

int result_bit_value(const InputSpec& spec, const std::vector<int>& bits) {
    return ((result_value(spec, bits) >> spec.result_bit) & 1) == 1 ? 1 : 0;
}

// A lightweight evaluator that fills primary-input values from `bits`, then
// computes every gate; returns the packed bit of `literal`.
int eval_gate_value(unsigned n, const std::vector<Pair>& gates,
                    const std::vector<int>& pi_bits, Lit literal) {
    // Node v stores value at index v; literal l reads value[l>>1] ^ (l&1).
    std::vector<int> value(n + gates.size() + 1, 0);
    for (unsigned i = 1; i <= n; ++i) value[i] = pi_bits[i - 1];
    for (std::size_t index = 0; index < gates.size(); ++index) {
        const Pair& g = gates[index];
        const unsigned v = n + 1 + static_cast<unsigned>(index);
        value[v] = (value[g[0] >> 1] ^ static_cast<int>(g[0] & 1u)) &
                   (value[g[1] >> 1] ^ static_cast<int>(g[1] & 1u));
    }
    return value[literal >> 1] ^ static_cast<int>(literal & 1u);
}

}  // namespace

// ---- geometry ---------------------------------------------------------------
long row_count(const std::string& model, long width) {
    if (model == "simple") return width;
    const long stride = stride_of(model);
    return (width + stride) / stride;
}

long row_width(const std::string& model, long width) {
    if (model == "simple") return width;
    return width + stride_of(model);
}

bool cross_term_row(const InputSpec& s) {
    return s.a.signed_ && s.b.signed_ &&
           static_cast<long>(s.result_width) > static_cast<long>(s.a.width) + static_cast<long>(s.b.width);
}

std::vector<std::string> row_kinds(const std::string& model, const InputSpec& s, bool swap) {
    const Operand& recoder = swap ? s.b : s.a;
    const Operand& data = swap ? s.a : s.b;
    std::vector<std::string> kinds;
    const long data_rows = model == "simple" ? static_cast<long>(recoder.width)
                                             : row_count(model, static_cast<long>(recoder.width));
    for (long i = 0; i < data_rows; ++i) kinds.push_back("data");
    if (model == "simple" && recoder.signed_) kinds.push_back("corr_recoder");
    if (data.signed_) kinds.push_back("corr_data");
    if (cross_term_row(s)) kinds.push_back("cross");
    return kinds;
}

std::vector<std::pair<long, long>> row_geometry(const std::string& model, const InputSpec& s,
                                                bool swap) {
    const Operand& recoder = swap ? s.b : s.a;
    const Operand& data = swap ? s.a : s.b;
    const long nr = static_cast<long>(recoder.width);
    const long nd = static_cast<long>(data.width);
    std::vector<std::pair<long, long>> geometry;
    long data_index = 0;
    for (const std::string& kind : row_kinds(model, s, swap)) {
        if (kind == "data") {
            geometry.emplace_back(model == "simple" ? data_index : stride_of(model) * data_index,
                                  model == "simple" ? nd : row_width(model, nd));
            ++data_index;
        } else if (kind == "corr_recoder") {
            geometry.emplace_back(nr, nd);
        } else if (kind == "corr_data") {
            geometry.emplace_back(nd, nr);
        } else {
            geometry.emplace_back(nr + nd, 1);
        }
    }
    return geometry;
}

std::vector<long> row_layout(const std::string& model, const InputSpec& s, bool swap) {
    std::vector<long> shifts;
    for (const auto& [shift, width] : row_geometry(model, s, swap)) {
        (void)width;
        shifts.push_back(shift);
    }
    return shifts;
}

// ---- selectors (booth_splice.control_pins / booth_splice.selectors) ---------
namespace {
std::vector<Lit> control_pins(const Operand& operand, long row, int stride) {
    Lit msb = operand.signed_ ? operand.pu_literal(operand.width - 1) : 0;
    auto pin = [&](long index) -> Lit {
        if (index < 0) return 0;
        if (static_cast<unsigned>(index) < operand.width)
            return operand.pu_literal(static_cast<unsigned>(index));
        return msb;
    };
    std::vector<Lit> pins;
    for (long j = -1; j < stride; ++j) pins.push_back(pin(stride * row + j));
    if (stride == 1) return pins;
    if (stride == 3) return pins;
    return {pins[0], pins[1], 0, pins[2]};
}

std::pair<std::map<long long, Lit>, Lit> selectors(Builder& b, const Operand& operand, long row,
                                                   int stride) {
    std::vector<Lit> w = control_pins(operand, row, stride);
    if (stride == 2) w = {w[0], w[1], w[3]};
    const long limit = 1 << (stride - 1);
    std::map<long long, Lit> s;
    for (long long d = -limit; d <= limit; ++d) s[d] = 0;
    for (long long d = 0; d < (1 << (stride + 1)); ++d) {
        std::vector<long long> a(static_cast<std::size_t>(stride + 1));
        for (int j = 0; j < stride + 1; ++j) a[j] = (d >> j) & 1;
        Lit cell = 1;
        for (std::size_t l = 0; l < w.size(); ++l) cell = b.land(cell, w[l] ^ static_cast<Lit>(1 - a[l]));
        long long value = a[0];
        for (int k = 0; k < stride - 1; ++k) value += (1 << k) * a[k + 1];
        value -= limit * a[stride];
        s[value] = b.lor(s[value], cell);
    }
    return {s, w.back()};
}
}  // namespace

std::vector<Row> make_rows(Builder& b, const InputSpec& s, bool swap,
                           const std::vector<long>& math_sign_rows, const std::string& model) {
    const Operand& recoder = swap ? s.b : s.a;
    const Operand& data = swap ? s.a : s.b;
    const long na = static_cast<long>(recoder.width);
    const long nb = static_cast<long>(data.width);
    const long W = row_width(model, nb);
    std::vector<Lit> x(static_cast<std::size_t>(W), 0);
    for (long i = 0; i < W; ++i)
        x[i] = i < nb ? data.pu_literal(static_cast<unsigned>(i)) : 0;

    std::vector<Row> rows;
    if (model == "simple") {
        for (long j = 0; j < na; ++j) {
            Row r;
            r.sign = 0;
            for (Lit l : x) r.bits.push_back(b.land(recoder.pu_literal(j), l));
            rows.push_back(std::move(r));
        }
        if (recoder.signed_) {
            Lit sigma = recoder.pu_literal(na - 1);
            std::vector<Lit> mag;
            for (long k = 0; k < nb; ++k) mag.push_back(b.land(sigma, data.pu_literal(k)));
            Row r;
            r.sign = sigma;
            for (Lit l : mag) r.bits.push_back(b.lxor(l, sigma));
            rows.push_back(std::move(r));
        }
        if (data.signed_) {
            Lit sigma = data.pu_literal(nb - 1);
            std::vector<Lit> mag;
            for (long k = 0; k < na; ++k) mag.push_back(b.land(sigma, recoder.pu_literal(k)));
            Row r;
            r.sign = sigma;
            for (Lit l : mag) r.bits.push_back(b.lxor(l, sigma));
            rows.push_back(std::move(r));
        }
        if (cross_term_row(s)) {
            Row r;
            r.sign = 0;
            r.bits.push_back(b.land(recoder.pu_literal(na - 1), data.pu_literal(nb - 1)));
            rows.push_back(std::move(r));
        }
        return rows;
    }

    const int stride = static_cast<int>(stride_of(model));
    std::vector<Lit> x2(static_cast<std::size_t>(W), 0), x4(static_cast<std::size_t>(W), 0);
    for (long i = 1; i < W; ++i) x2[i] = x[i - 1];
    for (long i = 2; i < W; ++i) x4[i] = x[i - 2];
    std::vector<std::vector<Lit>> words;
    if (stride == 1) {
        words = {x};
    } else if (model == "radix8") {
        std::vector<Pair> pairs;
        for (long i = 0; i < W; ++i) pairs.push_back({x[i], x2[i]});
        words = {x, x2, b.ripple(pairs), x4};
    } else {
        words = {x, x2};
    }

    const long rc = row_count(model, na);
    for (long j = 0; j < rc; ++j) {
        auto [select, negative] = selectors(b, recoder, j, stride);
        if (std::find(math_sign_rows.begin(), math_sign_rows.end(), j) != math_sign_rows.end()) {
            negative = 0;
            for (long digit = -static_cast<long>(words.size()); digit < 0; ++digit)
                negative = b.lor(negative, select[digit]);
        }
        std::vector<Lit> mag(static_cast<std::size_t>(W), 0);
        for (std::size_t weight = 0; weight < words.size(); ++weight) {
            const std::vector<Lit>& word = words[weight];
            Lit pred = b.lor(select[static_cast<long>(weight) + 1], select[-static_cast<long>(weight) - 1]);
            for (std::size_t l = 0; l < mag.size(); ++l)
                mag[l] = b.lor(mag[l], b.land(pred, word[l]));
        }
        Row r;
        r.sign = negative;
        for (Lit l : mag) r.bits.push_back(b.lxor(l, negative));
        rows.push_back(std::move(r));
    }
    if (data.signed_) {
        Lit sigma = data.pu_literal(nb - 1);
        std::vector<Lit> mag;
        for (long k = 0; k < na; ++k) mag.push_back(b.land(sigma, recoder.pu_literal(k)));
        Row r;
        r.sign = sigma;
        for (Lit l : mag) r.bits.push_back(b.lxor(l, sigma));
        rows.push_back(std::move(r));
    }
    if (cross_term_row(s)) {
        Row r;
        r.sign = 0;
        r.bits.push_back(b.land(recoder.pu_literal(na - 1), data.pu_literal(nb - 1)));
        rows.push_back(std::move(r));
    }
    return rows;
}

std::map<std::pair<long, long>, Lit> apply_repairs(Builder& b, const Json& repairs) {
    std::map<std::pair<long, long>, Lit> repaired;
    if (!repairs.is_object()) return repaired;
    std::set<std::pair<long, long>> valid;
    for (const Json& gr : repairs.at("group_records").as_array()) {
        if (gr.at("status").as_string() != "exact_RUP") continue;
        for (const Json& entry : gr.at("group").as_array())
            valid.insert({entry.as_array()[0].as_int().get_si(), entry.as_array()[1].as_int().get_si()});
    }
    for (const Json& item : repairs.at("candidates").as_array()) {
        const long j = item.at("row").as_int().get_si();
        const long k = item.at("slot").as_int().get_si();
        if (valid.find({j, k}) == valid.end()) continue;
        const Json& choice = item.at("choice");
        const std::string kind = choice.as_array()[0].as_string();
        std::vector<Lit> args;
        for (std::size_t t = 1; t < choice.as_array().size(); ++t)
            args.push_back(static_cast<Lit>(choice.as_array()[t].as_int().get_si()));
        Lit literal = 0;
        if (kind == "wire") {
            literal = args[0];
        } else if (kind == "xor") {
            literal = b.lxor(args[0], args[1]);
        } else {
            throw std::runtime_error("Unsupported recertified expression " + kind);
        }
        repaired[{j, k}] = literal;
    }
    return repaired;
}

// ---- frontier_tokens -----------------------------------------------------------
FrontierRecords frontier_tokens(Builder& b, const Json& splice, const Json* repairs,
                                const InputSpec& s, const std::string& model, long bound) {
    std::map<std::pair<long, long>, Lit> physical;
    for (const Json& gr : splice.at("group_records").as_array()) {
        if (gr.at("status").as_string() != "exact_RUP") continue;
        for (const Json& entry : gr.at("group").as_array())
            physical[{entry.as_array()[0].as_int().get_si(), entry.as_array()[1].as_int().get_si()}] =
                static_cast<Lit>(entry.as_array()[2].as_int().get_si());
    }
    const bool swap = splice.has("swap_operands") && splice.at("swap_operands").as_bool();
    std::vector<long> math_sign_rows;
    if (splice.has("math_sign_rows"))
        for (const Json& value : splice.at("math_sign_rows").as_array())
            math_sign_rows.push_back(value.as_int().get_si());
    const std::map<std::pair<long, long>, Lit> repaired =
        repairs ? apply_repairs(b, *repairs) : std::map<std::pair<long, long>, Lit>{};

    const std::vector<Row> rows = make_rows(b, s, swap, math_sign_rows, model);
    const std::vector<long> shifts = row_layout(model, s, swap);

    FrontierRecords result;
    long unnamed = 0;
    for (long j = 0; j < static_cast<long>(rows.size()); ++j) {
        const long shift = shifts[j];
        if (shift >= bound) continue;
        Lit neg = rows[j].sign;
        Lit sign = neg;
        auto pit = physical.find({j, -1});
        if (pit != physical.end()) sign = pit->second;
        if (sign) result.tokens[{shift, static_cast<long long>(sign)}] += 1;
        std::vector<std::pair<Lit, Lit>> aliases;
        for (long k = 0; k < static_cast<long>(rows[j].bits.size()); ++k) {
            if (physical.find({j, k}) == physical.end() && repaired.find({j, k}) == repaired.end())
                ++unnamed;
            Lit source = rows[j].bits[k];
            Lit dst = source;
            auto p = physical.find({j, k});
            if (p != physical.end()) {
                dst = p->second;
            } else {
                auto rp = repaired.find({j, k});
                if (rp != repaired.end()) dst = rp->second;
            }
            if (source != dst) aliases.push_back({source, dst});
        }
        std::map<Lit, Lit> amap;
        for (const auto& [a, d] : aliases) amap[a] = d;
        for (long col = shift; col < bound; ++col) {
            const long k = col - shift;
            Lit lit;
            if (k >= static_cast<long>(rows[j].bits.size())) {
                lit = sign;
            } else {
                Lit b0 = rows[j].bits[k];
                auto it = amap.find(b0);
                lit = it == amap.end() ? b0 : it->second;
            }
            if (lit) result.tokens[{col, static_cast<long long>(lit)}] += 1;
        }
        result.records.push_back(Json::object({
            {"row", intj(j)},
            {"sign", intj(sign)},
            {"reference_sign", intj(neg)},
            {"reference_bits", array_of_ints([&] {
                 std::vector<long long> bits;
                 for (Lit l : rows[j].bits) bits.push_back(l);
                 return bits;
             }())},
            {"aliases", Json::array([&] {
                 std::vector<Json> items;
                 for (const auto& [a, d] : aliases) items.push_back(Json::array({intj(a), intj(d)}));
                 return items;
             }())},
        }));
    }
    result.stats.named = static_cast<long>([&] {
        std::set<std::pair<long, long>> keys;
        for (const auto& [k, v] : physical) { (void)v; keys.insert(k); }
        for (const auto& [k, v] : repaired) { (void)v; keys.insert(k); }
        return keys.size();
    }());
    result.stats.unnamed = unnamed;
    long physical_slots = 0;
    for (const auto& [k, v] : physical) {
        (void)v;
        if (k.second >= 0) ++physical_slots;
    }
    result.stats.physical_slots = physical_slots;
    result.stats.repaired_slots = static_cast<long>(repaired.size());
    return result;
}

std::vector<std::pair<long long, Lit>> signed_addend_terms(const InputSpec& s, long width) {
    std::vector<std::pair<long long, Lit>> terms;
    if (!s.c.has_value()) return terms;
    const Operand& c = *s.c;
    for (long k = 0; k < std::min<long>(c.width, width); ++k) {
        Lit lit = c.pu_literal(static_cast<unsigned>(k));
        if (lit) terms.emplace_back(k, lit);
    }
    if (c.signed_ && width > static_cast<long>(c.width)) {
        Lit sign_lit = c.pu_literal(c.width - 1);
        mpz_class margin = (mpz_class(1) << width) - (mpz_class(1) << c.width);
        terms.emplace_back(static_cast<long long>(c.width), static_cast<Lit>(sign_lit ^ 1u));
        for (long col = 0; col < width; ++col)
            if (((margin >> col) & 1) == 1) terms.emplace_back(col, 1);
    }
    return terms;
}

Tokens normalize_weighted_frontier(const Tokens& counts, long width) {
    const mpz_class modulus = mpz_class(1) << width;
    std::map<long long, mpz_class> coeff;
    mpz_class offset = 0;
    for (const auto& [key, multi] : counts) {
        const long long col = key.first, lit = key.second;
        mpz_class w = mz(multi) << col;
        if (lit & 1) {
            offset += w;
            coeff[lit ^ 1] -= w;
        } else {
            coeff[lit] += w;
        }
    }
    Tokens out;
    for (const auto& [v, c0] : coeff) {
        if (v == 0) continue;
        mpz_class c = nonneg_mod(c0, modulus);
        if (2 * c >= modulus) c -= modulus;
        for (const auto& [col, d] : signed_pow2(c)) {
            if (col < width) {
                out[{col, v ^ (d == -1 ? 1 : 0)}] += 1;
                if (d == -1) offset -= (mpz_class(1) << col);
            }
        }
    }
    for (const auto& [col, lit] : constant_terms(offset, width)) out[{col, static_cast<long long>(lit)}] += 1;
    return out;
}

std::pair<mpz_class, std::vector<std::pair<mpz_class, mpz_class>>> modular_signature(
    const Tokens& counts, long width) {
    const mpz_class modulus = mpz_class(1) << width;
    std::map<long long, mpz_class> coeff;
    mpz_class cst = 0;
    for (const auto& [key, multi] : counts) {
        const long long col = key.first, literal = key.second;
        mpz_class factor = mz(multi) << col;
        const long long var = literal >> 1;
        if (literal & 1) {
            cst += factor;
            if (var > 0) coeff[var] -= factor;
        } else if (var > 0) {
            coeff[var] += factor;
        }
    }
    std::vector<std::pair<mpz_class, mpz_class>> signature;
    for (const auto& [k, v] : coeff) {
        mpz_class m = nonneg_mod(v, modulus);
        if (m != 0) signature.emplace_back(mz(k), m);
    }
    return {nonneg_mod(cst, modulus), signature};
}

// ---- orient ------------------------------------------------------------------
std::vector<Orientation> orient(const affine::Relation& rule) {
    std::map<long long, mpz_class> t;
    for (const auto& [v, c] : rule.terms) t[v] = c;
    long constant = 0;
    auto cit = t.find(-1);
    if (cit != t.end()) {
        constant = cit->second.get_si();
        t.erase(cit);
    }
    auto abs_of = [](const mpz_class& c) {
        mpz_class copy = c;
        return copy < 0 ? -copy : copy;
    };
    std::vector<long long> cs;
    for (const auto& [v, c] : t)
        if (abs_of(c) == 2) cs.push_back(v);
    if (cs.size() != 1 && cs.size() != 2) return {};
    for (const auto& [v, c] : t)
        if (v <= 0 || (v & 1)) return {};
    for (const auto& [v, c] : t) {
        (void)v;
        if (abs_of(c) != 1 && abs_of(c) != 2) return {};
    }
    std::vector<Orientation> out;
    for (const auto& [sm, csm] : t) {
        if (abs_of(csm) != 1) continue;
        std::vector<long long> ins;
        for (const auto& [v, c] : t) {
            (void)c;
            if (v == sm) continue;
            if (std::find(cs.begin(), cs.end(), v) != cs.end()) continue;
            ins.push_back(v);
        }
        std::sort(ins.begin(), ins.end());
        const bool size_ok = cs.size() == 1 ? (ins.size() == 2 || ins.size() == 3)
                                            : (ins.size() == 4);
        if (!size_ok) continue;
        long long mn = sm;
        for (long long c : cs) mn = std::min(mn, c);
        const long long mx = ins.empty() ? -1 : *std::max_element(ins.begin(), ins.end());
        if (mn <= mx) continue;
        for (long phase : {-1, 1}) {
            std::vector<long long> il;
            for (long long l : ins) {
                const bool flipped = (phase * t.at(l) > 0);
                il.push_back(flipped ? (l ^ 1) : l);
            }
            std::vector<long long> outv;
            outv.push_back((phase * t.at(sm) < 0) ? (sm ^ 1) : sm);
            for (long long c : cs) outv.push_back((phase * t.at(c) < 0) ? (c ^ 1) : c);
            long long cst = (outv[0] & 1);
            for (std::size_t i = 1; i < outv.size(); ++i) cst += 2 * (outv[i] & 1);
            for (long long l : il) cst -= (l & 1);
            if (phase * constant != cst) continue;
            Orientation o;
            o.ins = il;
            o.sum = outv[0];
            o.carries.assign(outv.begin() + 1, outv.end());
            out.push_back(std::move(o));
        }
    }
    return out;
}

namespace {

// peel_miter.verify_step: an applied compressor step's arithmetic relation
// ``sum(consumed) == sum + 2*sum(carry_terms)`` must hold over every assignment
// of the rule's boundary leaves.  Without this check a rule supplied through
// ``--recover`` is replayed by shape and token availability alone and an
// incorrect receipt is silently accepted (audit H5).
bool verify_peel_step(unsigned n, const std::vector<Pair>& gates,
                      const std::vector<Lit>& leaves, const std::vector<long long>& consumed,
                      long long sum, const std::vector<long long>& carries) {
    if (leaves.empty() || leaves.size() > 7) return false;
    std::set<Lit> unique(leaves.begin(), leaves.end());
    if (unique.size() != leaves.size()) return false;
    std::vector<long long> literals(consumed.begin(), consumed.end());
    literals.push_back(sum);
    for (long long c : carries) literals.push_back(c);
    for (long long l : literals) {
        const long long node = l >> 1;
        if (node < 0 || node > static_cast<long long>(n) + static_cast<long long>(gates.size()))
            return false;
    }
    const std::size_t rows = std::size_t{1} << leaves.size();
    std::map<unsigned, std::vector<std::uint8_t>> memo;
    memo[0] = std::vector<std::uint8_t>(rows, 0);
    for (std::size_t j = 0; j < leaves.size(); ++j) {
        std::vector<std::uint8_t> mask(rows);
        for (std::size_t i = 0; i < rows; ++i)
            mask[i] = static_cast<std::uint8_t>((i >> j) & 1u);
        memo[static_cast<unsigned>(leaves[j] >> 1)] = std::move(mask);
    }
    std::set<unsigned> needed;
    std::vector<unsigned> stack;
    for (long long l : literals) stack.push_back(static_cast<unsigned>(l >> 1));
    for (Lit leaf : leaves) stack.push_back(static_cast<unsigned>(leaf >> 1));
    while (!stack.empty()) {
        const unsigned v = stack.back();
        stack.pop_back();
        if (v == 0 || memo.count(v) || v <= n) continue;
        if (!needed.insert(v).second) continue;
        for (Lit fanin : gates[v - n - 1]) stack.push_back(fanin >> 1);
    }
    for (unsigned v : needed) {
        const Pair& fanins = gates[v - n - 1];
        auto left = memo.find(fanins[0] >> 1);
        auto right = memo.find(fanins[1] >> 1);
        if (left == memo.end() || right == memo.end()) return false;
        const int left_complement = static_cast<int>(fanins[0] & 1);
        const int right_complement = static_cast<int>(fanins[1] & 1);
        std::vector<std::uint8_t> out(rows);
        for (std::size_t i = 0; i < rows; ++i)
            out[i] = static_cast<std::uint8_t>((left->second[i] ^ left_complement) &
                                               (right->second[i] ^ right_complement));
        memo[v] = std::move(out);
    }
    auto bit = [&](long long l, std::size_t i) -> int {
        auto it = memo.find(static_cast<unsigned>(l >> 1));
        if (it == memo.end()) return -1;
        return static_cast<int>(it->second[i]) ^ static_cast<int>(l & 1);
    };
    for (std::size_t i = 0; i < rows; ++i) {
        long long lhs = 0;
        for (long long l : consumed) {
            const int b = bit(l, i);
            if (b < 0) return false;
            lhs += b;
        }
        const int s = bit(sum, i);
        if (s < 0) return false;
        long long c = 0;
        for (long long l : carries) {
            const int b = bit(l, i);
            if (b < 0) return false;
            c += b;
        }
        if (lhs != s + 2 * c) return false;
    }
    return true;
}

}  // namespace

// ---- peel --------------------------------------------------------------------
PeelResult run_peel(Builder& b, const Json& splice, const Json* repairs, const InputSpec& s,
                    const std::string& model, long bound, const std::vector<affine::Relation>& banks,
                    long rule_budget, const std::string& rank) {
    const std::vector<Pair> verify_gates = b.gates();
    FrontierRecords ft = frontier_tokens(b, splice, repairs, s, model, bound);
    Tokens tokens = ft.tokens;

    struct Key {
        std::vector<long long> ins;
        long long sum{0};
        std::vector<long long> carries;
        bool operator<(const Key& other) const {
            if (ins != other.ins) return ins < other.ins;
            if (sum != other.sum) return sum < other.sum;
            return carries < other.carries;
        }
    };
    std::map<Key, long long> rules;
    for (long long j = 0; j < static_cast<long long>(banks.size()); ++j) {
        for (const Orientation& o : orient(banks[static_cast<std::size_t>(j)]))
            rules.emplace(Key{o.ins, o.sum, o.carries}, j);  // first (smallest j) wins
    }

    long long begin = 0;
    for (const auto& [k, v] : tokens) { (void)k; begin += v; }

    std::vector<PeelStep> steps;
    for (long long iter = 0; iter < rule_budget; ++iter) {
        std::map<long long, std::set<long long>> pos;
        for (const auto& [key, x] : tokens)
            if (x > 0) pos[key.second].insert(key.first);

        struct Cand {
            std::vector<long long> rankkey;
            std::vector<long long> ins;
            long long sum{0};
            std::vector<long long> carries;
            long long rule{0};
            long long column{0};
        };
        std::vector<Cand> candidates;
        for (const auto& [key, j] : rules) {
            const auto& ins = key.ins;
            const long long ss = key.sum;
            const auto& ks = key.carries;
            std::set<long long> columns;
            bool first = true;
            bool empty_definite = false;
            for (long long l : ins) {
                auto it = pos.find(l);
                if (it == pos.end() || it->second.empty()) { empty_definite = true; break; }
                if (first) {
                    columns = it->second;
                    first = false;
                } else {
                    std::set<long long> inter;
                    std::set_intersection(columns.begin(), columns.end(), it->second.begin(),
                                          it->second.end(), std::inserter(inter, inter.begin()));
                    columns = std::move(inter);
                }
                if (columns.empty()) { empty_definite = true; break; }
            }
            if (empty_definite || first || columns.empty()) continue;
            const long long mx_ins = *std::max_element(ins.begin(), ins.end());
            const long long mx_sk = std::max(ss, *std::max_element(ks.begin(), ks.end()));
            auto pos_size = [&](long long lit) {
                auto it = pos.find(lit);
                return it == pos.end() ? 0L : static_cast<long>(it->second.size());
            };
            for (long long col : columns) {
                std::map<long long, long long> need;
                for (long long l : ins) need[l] += 1;
                bool available = true;
                for (const auto& [l, m] : need) {
                    auto it = tokens.find({col, l});
                    if (it == tokens.end() || it->second < m) { available = false; break; }
                }
                if (!available) continue;
                std::vector<long long> rk;
                const long long n_ins = static_cast<long long>(ins.size());
                if (rank == "reverse") rk = {-n_ins, -col, mx_ins, mx_sk, j};
                else if (rank == "topology") rk = {-n_ins, mx_sk, col, mx_ins, j};
                else if (rank == "high-output") rk = {-n_ins, -mx_sk, col, mx_ins, j};
                else if (rank == "reuse") {
                    long long reuse = pos_size(ss);
                    for (long long k : ks) reuse += pos_size(k);
                    rk = {-n_ins, -reuse, col, mx_sk, j};
                } else if (rank == "half-first") rk = {n_ins, col, mx_ins, mx_sk, j};
                else rk = {-n_ins, col, mx_ins, mx_sk, j};  // column (default)
                candidates.push_back(Cand{rk, ins, ss, ks, j, col});
            }
        }
        if (candidates.empty()) break;
        auto lex = [](const std::vector<long long>& a, const std::vector<long long>& b) {
            return std::lexicographical_compare(a.begin(), a.end(), b.begin(), b.end());
        };
        auto less = [&](const Cand& a, const Cand& bq) {
            if (lex(a.rankkey, bq.rankkey)) return true;
            if (lex(bq.rankkey, a.rankkey)) return false;
            if (lex(a.ins, bq.ins)) return true;
            if (lex(bq.ins, a.ins)) return false;
            if (a.sum != bq.sum) return a.sum < bq.sum;
            if (lex(a.carries, bq.carries)) return true;
            if (lex(bq.carries, a.carries)) return false;
            if (a.rule != bq.rule) return a.rule < bq.rule;
            return a.column < bq.column;
        };
        const Cand best = *std::min_element(candidates.begin(), candidates.end(), less);
        // The rule must be a valid local identity over its boundary leaves before
        // it is replayed (audit H5: reject an incorrect recovered/external rule).
        if (!verify_peel_step(b.input_count(), verify_gates,
                              banks[static_cast<std::size_t>(best.rule)].boundary, best.ins,
                              best.sum, best.carries)) {
            std::ostringstream detail;
            detail << "Compressor rule " << best.rule << " (column " << best.column
                   << ") failed its local truth-table check";
            throw std::runtime_error(detail.str());
        }
        for (long long l : best.ins) tokens[{best.column, l}] -= 1;
        tokens[{best.column, best.sum}] += 1;
        if (best.column + 1 < bound)
            for (long long c : best.carries) tokens[{best.column + 1, c}] += 1;
        PeelStep step;
        step.source_rule = best.rule;
        step.column = best.column;
        step.consumed = best.ins;
        step.sum = best.sum;
        step.carry = best.carries.empty() ? 0 : best.carries[0];
        step.carry_terms = best.carries;
        step.drop_carry = (best.column + 1 >= bound);
        steps.push_back(std::move(step));
    }

    long long end = 0;
    for (const auto& [k, v] : tokens) { (void)k; end += v; }

    PeelResult result;
    result.tokens = std::move(tokens);
    result.steps = std::move(steps);
    result.booth_group_count = ft.stats.named;
    result.anchored_terms_initial = begin;
    result.anchored_terms_after = end;
    result.unnamed_reference_terms = ft.stats.unnamed;
    result.exact_local_candidates = static_cast<long long>(banks.size());
    result.oriented_rules = static_cast<long long>(rules.size());
    result.rank = rank;
    return result;
}

namespace {

// booth_candidates.signed_eval over a batch of simulation words (one word per
// primary input); a literal reads ``value[node] ^ (mask if complemented)``.
std::vector<mpz_class> signature_eval(unsigned n, const std::vector<Pair>& gates,
                                      const std::vector<mpz_class>& words,
                                      const mpz_class& mask) {
    std::vector<mpz_class> values(n + gates.size() + 1, mpz_class(0));
    for (unsigned j = 0; j < n; ++j) values[j + 1] = words[j];
    for (std::size_t idx = 0; idx < gates.size(); ++idx) {
        const Pair& g = gates[idx];
        mpz_class left = values[g[0] >> 1];
        if (g[0] & 1) left ^= mask;
        mpz_class right = values[g[1] >> 1];
        if (g[1] & 1) right ^= mask;
        values[n + 1 + idx] = left & right;
    }
    return values;
}

}  // namespace

bool peel_is_weak(const PeelResult& peel) {
    const long long slots = std::max<long long>(1, peel.booth_group_count);
    return static_cast<long long>(peel.steps.size()) < std::max<long long>(1, slots / 4);
}

std::vector<affine::Relation> recover_compressors(const InputSpec& s, unsigned n,
                                                   const std::vector<Pair>& gates, int max_leaves) {
    std::vector<affine::Relation> rules;
    if (gates.empty()) return rules;

    // canon: AND gate (sorted descending) -> its even literal 2*(n+i+1).
    std::map<std::pair<long long, long long>, long long> canon;
    for (std::size_t idx = 0; idx < gates.size(); ++idx) {
        const Pair& g = gates[idx];
        const long long ga = static_cast<long long>(g[0]);
        const long long gb = static_cast<long long>(g[1]);
        canon[{std::max(ga, gb), std::min(ga, gb)}] =
            2 * (static_cast<long long>(n) + static_cast<long long>(idx) + 1);
    }
    // Insertion-ordered like Python's ``defaultdict`` (a plain ``std::map``
    // sorted the columns, so the recovered rules -- and every later
    // ``source_rule`` index -- disagreed with recover_compressors.py:48-60,93-120;
    // audit N10).
    std::vector<std::pair<int, std::vector<long long>>> products;
    std::map<int, std::size_t> product_index;
    for (unsigned j = 0; j < s.a.width; ++j) {
        const long long a = static_cast<long long>(s.a.bits[j].literal());
        for (unsigned k = 0; k < s.b.width; ++k) {
            const long long b = static_cast<long long>(s.b.bits[k].literal());
            if (a <= 1 || b <= 1) continue;
            auto it = canon.find({std::max(a, b), std::min(a, b)});
            if (it == canon.end()) continue;
            const int column = static_cast<int>(j) + static_cast<int>(k);
            auto idx = product_index.find(column);
            if (idx == product_index.end()) {
                product_index.emplace(column, products.size());
                products.emplace_back(column, std::vector<long long>{});
            }
            products[product_index[column]].second.push_back(it->second);
        }
    }
    if (products.empty()) return rules;

    const mpz_class sim_mask = (mpz_class(1) << 256) - 1;
    PyRandom rng;
    rng.reseed(mpz_class(4913));
    std::vector<mpz_class> words(n);
    for (unsigned i = 0; i < n; ++i) words[i] = rng.getrandbits_mpz(256);
    const std::vector<mpz_class> values = signature_eval(n, gates, words, sim_mask);

    // _supports: primary-input support of every node (bit ``2*j`` for PI ``j``).
    std::vector<mpz_class> sup(n + gates.size() + 1, mpz_class(0));
    for (unsigned j = 1; j <= n; ++j) mpz_setbit(sup[j].get_mpz_t(), 2 * j);
    for (std::size_t idx = 0; idx < gates.size(); ++idx) {
        const Pair& g = gates[idx];
        sup[n + 1 + idx] = sup[g[0] >> 1] | sup[g[1] >> 1];
    }
    std::map<mpz_class, std::vector<long long>> by_signature;
    for (std::size_t idx = 0; idx < gates.size(); ++idx) {
        const unsigned node = n + 1 + static_cast<unsigned>(idx);
        if (mpz_popcount(sup[node].get_mpz_t()) <= static_cast<unsigned long>(max_leaves)) {
            by_signature[values[node]].push_back(2 * static_cast<long long>(node));
            by_signature[values[node] ^ sim_mask].push_back(2 * static_cast<long long>(node) + 1);
        }
    }

    std::set<std::tuple<std::vector<long long>, mpz_class, mpz_class>> seen;
    for (const auto& [column, literals] : products) {
        (void)column;
        for (int size : {2, 3}) {
            if (static_cast<int>(literals.size()) < size) continue;
            std::vector<int> index(static_cast<std::size_t>(size));
            for (int t = 0; t < size; ++t) index[static_cast<std::size_t>(t)] = t;
            while (true) {
                std::vector<long long> ins;
                for (int t = 0; t < size; ++t) ins.push_back(literals[static_cast<std::size_t>(index[static_cast<std::size_t>(t)])]);
                std::vector<mpz_class> abc;
                for (long long t : ins) abc.push_back(values[t >> 1]);
                while (abc.size() < 3) abc.push_back(mpz_class(0));
                const mpz_class sum_sig = abc[0] ^ abc[1] ^ abc[2];
                const mpz_class carry_sig = (abc[0] & abc[1]) | (abc[1] & abc[2]) | (abc[2] & abc[0]);
                auto sm_it = by_signature.find(sum_sig);
                if (sm_it != by_signature.end())
                    for (long long sm : sm_it->second) {
                        auto co_it = by_signature.find(carry_sig);
                        if (co_it == by_signature.end()) continue;
                        for (long long co : co_it->second) {
                            mpz_class leaves_bits = 0;
                            for (long long t : ins) leaves_bits |= sup[t >> 1];
                            leaves_bits |= sup[sm >> 1];
                            leaves_bits |= sup[co >> 1];
                            std::vector<Lit> leaves;
                            for (unsigned bit = 0; bit <= 2 * n; ++bit)
                                if (mpz_tstbit(leaves_bits.get_mpz_t(), bit))
                                    leaves.push_back(static_cast<Lit>(bit));
                            if (leaves.empty() ||
                                static_cast<int>(leaves.size()) > max_leaves)
                                continue;
                            std::vector<long long> sorted_ins = ins;
                            std::sort(sorted_ins.begin(), sorted_ins.end());
                            if (std::min(sm & ~1LL, co & ~1LL) <= sorted_ins.back()) continue;

                            // row = linear([(t,-1) ...] + [(sm,1),(co,2)]): the
                            // shared helper normalizes complemented literals into
                            // the constant and the negated literal, dropping zero
                            // shares.
                            std::map<long long, mpz_class> rowmap;
                            auto bump = [&](long long l, const mpz_class& c) {
                                if (l == 0) return;
                                if (l == 1 || l == -1) rowmap[-1] += c;
                                else if (l & 1) { rowmap[-1] += c; rowmap[l ^ 1] -= c; }
                                else rowmap[l] += c;
                            };
                            for (long long t : ins) bump(t, mpz_class(-1));
                            bump(sm, mpz_class(1));
                            bump(co, mpz_class(2));
                            affine::Relation relation;
                            for (const auto& [l, c] : rowmap)
                                if (c != 0) relation.terms[static_cast<int>(l)] = c;
                            relation.boundary = leaves;

                            bool oriented = false;
                            for (const Orientation& o : orient(relation)) {
                                if (o.ins.size() != sorted_ins.size()) continue;
                                if (!std::equal(o.ins.begin(), o.ins.end(), sorted_ins.begin())) continue;
                                if (o.sum != sm) continue;
                                if (o.carries.size() != 1 || o.carries[0] != co) continue;
                                oriented = true;
                                break;
                            }
                            if (!oriented) continue;
                            if (!verify_peel_step(n, gates, leaves, ins, sm, {co})) continue;
                            std::tuple<std::vector<long long>, mpz_class, mpz_class> key =
                                std::make_tuple(sorted_ins, mz(sm), mz(co));
                            if (!seen.insert(key).second) continue;
                            rules.push_back(std::move(relation));
                        }
                    }
                // advance the combination index
                int t = size - 1;
                while (t >= 0 && index[static_cast<std::size_t>(t)] ==
                                      static_cast<int>(literals.size()) - size + t)
                    --t;
                if (t < 0) break;
                ++index[static_cast<std::size_t>(t)];
                for (int s2 = t + 1; s2 < size; ++s2)
                    index[static_cast<std::size_t>(s2)] = index[static_cast<std::size_t>(s2 - 1)] + 1;
            }
        }
    }
    return rules;
}

namespace {

// input_spec.pack_operand_inputs over ``count`` samples starting at ``offset``
// bit positions: the per-primary-input packed bit vector of the sampled operand
// values, honouring fixed/constant bits and signedness.
void pack_samples(const InputSpec& s, unsigned n, unsigned long long seed, int count, int offset,
                  std::vector<mpz_class>& vectors) {
    PyRandom rng;
    rng.reseed(seed);
    for (int sample = 0; sample < count; ++sample) {
        std::vector<int> bits(n, 0);
        for (unsigned i = 0; i < n; ++i) bits[i] = static_cast<int>(rng.getrandbits(1));
        for (const Operand* op : s.operands()) {
            mpz_class value = operand_value(*op, bits);
            mpz_class word = nonneg_mod(value, mpz_class(1) << op->width);
            for (std::size_t k = 0; k < op->bits.size(); ++k) {
                const BitSource& bit = op->bits[k];
                if (bit.kind != BitSource::Kind::Pi) continue;
                if (mpz_tstbit(word.get_mpz_t(), static_cast<unsigned long>(k)))
                    mpz_setbit(vectors[bit.index].get_mpz_t(), static_cast<unsigned long>(offset + sample));
            }
        }
    }
}

}  // namespace

Json row_pairs(const InputSpec& s, unsigned n, const std::vector<Pair>& gates, const Json& prior,
               const std::filesystem::path& out_dir, const std::string& solver_path,
               const std::string& checker_path, long long conflicts, int seconds) {
    const bool swap = prior.has("swap_operands") && prior.at("swap_operands").as_bool();
    std::vector<long> math_sign_rows;
    if (prior.has("math_sign_rows"))
        for (const Json& v : prior.at("math_sign_rows").as_array())
            math_sign_rows.push_back(v.as_int().get_si());
    const std::string model = prior.has("model") ? prior.at("model").as_string() : "radix8";
    const long product_bit = prior.at("product_bit").as_int().get_si();

    Builder b(n);
    b.set_gates_with_canon(gates);
    const std::vector<Row> rows = make_rows(b, s, swap, math_sign_rows, model);
    const std::vector<long> shifts = row_layout(model, s, swap);

    // Two 640-sample batches packed into one 1280-bit signature vector per input.
    std::vector<mpz_class> vectors(n, mpz_class(0));
    pack_samples(s, n, 0x9ea33577ULL, 640, 0, vectors);
    pack_samples(s, n, 0x2373eb92ULL, 640, 640, vectors);
    const mpz_class mask = (mpz_class(1) << 1280) - 1;
    const std::vector<mpz_class> values = signature_eval(n, b.gates(), vectors, mask);
    // row_pairs.py:44 enumerates only the *original* graph's nodes (``len(g)``,
    // not the extended ``b.gates``); the reference rows synthesized by make_rows
    // are used for simulation/miter only, never as pairing candidates.  Using the
    // extended count made every reference literal its own wire candidate so the
    // XOR repair branch was unreachable (audit N4).
    const int nodes = static_cast<int>(n) + static_cast<int>(gates.size());

    std::map<mpz_class, std::vector<long long>> by_signature;
    for (int k = 0; k <= nodes; ++k) {
        const mpz_class lo = values[static_cast<std::size_t>(k)];
        by_signature[lo].push_back(2 * static_cast<long long>(k));
        by_signature[lo ^ mask].push_back(2 * static_cast<long long>(k) + 1);
    }

    std::set<std::pair<long, long>> named;
    for (const Json& gr : prior.at("group_records").as_array()) {
        if (gr.at("status").as_string() != "exact_RUP") continue;
        for (const Json& entry : gr.at("group").as_array())
            named.insert({entry.as_array()[0].as_int().get_si(), entry.as_array()[1].as_int().get_si()});
    }

    search::SolverConfig solver;
    solver.solver_path = solver_path;
    solver.checker_path = checker_path;
    solver.inproc_rup = checker_path.empty();
    solver.conflicts = resolve_conflicts(conflicts);

    // One row's screened group: (slot, repaired literal, reference literal).
    struct GroupEntry {
        long j, k, lit, reference;
    };
    struct RowRecord {
        long j;
        std::string status;
        long long root;
        std::vector<GroupEntry> group;
        std::vector<std::pair<long, long>> bad;  // SAT-refused slots (row_pairs.py)
    };

    std::filesystem::create_directories(out_dir);
    std::vector<Json> candidates_json;
    std::vector<Json> checks;
    std::vector<RowRecord> records;

    for (long j = 0; j < static_cast<long>(rows.size()); ++j) {
        std::vector<GroupEntry> group;
        std::vector<Json> info;
        const std::vector<Lit>& bits = rows[static_cast<std::size_t>(j)].bits;
        for (long k = 0; k < static_cast<long>(bits.size()); ++k) {
            if (named.count({j, k})) continue;
            if (shifts[static_cast<std::size_t>(j)] + k > product_bit) continue;
            const long w = static_cast<long>(bits[static_cast<std::size_t>(k)]);
            const mpz_class target = (w & 1)
                                         ? (values[static_cast<std::size_t>(w >> 1)] ^ mask)
                                         : values[static_cast<std::size_t>(w >> 1)];
            std::vector<std::pair<long long, long long>> pairs;
            for (long long u = 2; u < 2LL * (nodes + 1); u += 2) {
                const mpz_class q = values[static_cast<std::size_t>(u >> 1)];
                auto it = by_signature.find(q ^ target);
                if (it == by_signature.end()) continue;
                const std::size_t take = std::min<std::size_t>(3, it->second.size());
                for (std::size_t t = 0; t < take; ++t) {
                    const long long z = it->second[t];
                    if (z >> 1 <= u >> 1) continue;
                    pairs.emplace_back(u, z);
                }
            }
            std::vector<std::pair<std::string, Json>> entry;
            entry.emplace_back("row", Json::integer(j));
            entry.emplace_back("slot", Json::integer(k));
            entry.emplace_back("reference", Json::integer(w));
            entry.emplace_back("candidate_count", Json::integer(static_cast<long long>(pairs.size())));
            auto wire = by_signature.find(target);
            if (wire != by_signature.end()) {
                const long long direct = wire->second.front();
                entry.emplace_back("choice", Json::array({Json::string("wire"), Json::integer(direct)}));
                group.push_back({j, k, direct, w});
            } else if (!pairs.empty()) {
                auto min_pair = *std::min_element(
                    pairs.begin(), pairs.end(),
                    [](const std::pair<long long, long long>& a,
                       const std::pair<long long, long long>& c) {
                        const long long ma = std::max(a.first, a.second);
                        const long long mc = std::max(c.first, c.second);
                        if (ma != mc) return ma < mc;
                        return (a.first + a.second) < (c.first + c.second);
                    });
                entry.emplace_back("choice",
                                   Json::array({Json::string("xor"), Json::integer(min_pair.first),
                                                Json::integer(min_pair.second)}));
                group.push_back({j, k,
                                 static_cast<long>(b.lxor(static_cast<Lit>(min_pair.first),
                                                          static_cast<Lit>(min_pair.second))),
                                 w});
            }
            info.push_back(Json::object(std::move(entry)));
        }
        for (const Json& item : info) candidates_json.push_back(item);
        if (!group.empty()) {
            long root = 0;
            for (const GroupEntry& e : group)
                root = static_cast<long>(
                    b.lor(static_cast<Lit>(root),
                          b.lxor(static_cast<Lit>(e.lit), static_cast<Lit>(e.reference))));
            const std::filesystem::path d = out_dir / ("row" + std::to_string(j));
            std::filesystem::create_directories(d);
            write_file(d / "mismatch.cnf", aig::dimacs(b.gates(), n, static_cast<Lit>(root)));
            const std::string status = search::run_solver(solver, d, seconds, 32, conflicts);
            std::string mapped = "solver_failed";
            if (status == "rup_checked") mapped = "exact_RUP";
            else if (status == "counterexample_to_local_abstraction") mapped = "SAT";
            else if (status == "timeout") mapped = "timeout";
            // row_pairs.py:164 records the model-refused slots of a SAT group.
            std::vector<std::pair<long, long>> bad;
            if (mapped == "SAT") {
                const std::set<long long> model = solver_model_vars(d / "solver.log");
                for (const GroupEntry& e : group)
                    if (model_literal_value(model, e.lit) != model_literal_value(model, e.reference))
                        bad.emplace_back(e.j, e.k);
            }
            records.push_back({j, mapped, root, group, bad});
        }
    }

    std::vector<Json> group_records;
    for (const RowRecord& rec : records) {
        std::vector<Json> group_json;
        for (const GroupEntry& e : rec.group)
            group_json.push_back(Json::array({Json::integer(e.j), Json::integer(e.k),
                                              Json::integer(e.lit), Json::integer(e.reference)}));
        std::vector<std::pair<std::string, Json>> obj;
        obj.emplace_back("row", Json::integer(rec.j));
        obj.emplace_back("status", Json::string(rec.status));
        obj.emplace_back("group", Json::array(std::move(group_json)));
        obj.emplace_back("root", Json::integer(rec.root));
        obj.emplace_back("path", Json::string("row" + std::to_string(rec.j)));
        group_records.push_back(Json::object(std::move(obj)));
    }
    for (const RowRecord& rec : records) {
        std::vector<Json> bad;
        for (const auto& [bj, bk] : rec.bad)
            bad.push_back(Json::array({Json::integer(bj), Json::integer(bk)}));
        checks.push_back(Json::object({
            {"row", Json::integer(rec.j)},
            {"status", Json::string(rec.status)},
            {"covered", Json::integer(static_cast<long long>(rec.group.size()))},
            {"bad", Json::array(std::move(bad))},
        }));
    }
    long exact_rup = 0;
    for (const Json& c : checks)
        if (c.at("status").as_string() == "exact_RUP") exact_rup += c.at("covered").as_int().get_si();
    long found = 0;
    for (const Json& x : candidates_json)
        if (x.find("choice")) ++found;
    Json counts = Json::object({
        {"missing", Json::integer(static_cast<long long>(candidates_json.size()))},
        {"found", Json::integer(found)},
        {"exact_rup", Json::integer(exact_rup)},
    });
    std::vector<Lit> roots;
    for (const RowRecord& rec : records) roots.push_back(static_cast<Lit>(rec.root));
    write_file(out_dir / "combined.aig", b.encode(roots));
    return Json::object({
        {"counts", counts},
        {"candidates", Json::array(std::move(candidates_json))},
        {"checks", Json::array(std::move(checks))},
        {"group_records", Json::array(std::move(group_records))},
    });
}

namespace {

// Python ``(x >> k) & 1`` for a possibly negative integer.
int py_bit(const mpz_class& x, int k) {
    if (x >= 0) return mpz_tstbit(x.get_mpz_t(), static_cast<unsigned long>(k)) ? 1 : 0;
    mpz_class q;
    mpz_fdiv_q_2exp(q.get_mpz_t(), x.get_mpz_t(), static_cast<unsigned long>(k));
    return mpz_tstbit(q.get_mpz_t(), 0) ? 1 : 0;
}

// booth_candidates.bits: bit ``j`` of the mask is ``(vec[j] >> k) & 1``.
mpz_class bits_mask(const std::vector<mpz_class>& vec, int k) {
    mpz_class m = 0;
    for (std::size_t j = 0; j < vec.size(); ++j)
        if (py_bit(vec[j], k)) mpz_setbit(m.get_mpz_t(), j);
    return m;
}

// booth_candidates.digits: the signed Booth digit of ``x`` in row ``j``.
long long booth_digits(const mpz_class& x, int j, int stride) {
    const int z = stride * j;
    auto b = [&](int k) -> long long { return k < 0 ? 0 : py_bit(x, k); };
    long long value = b(z - 1);
    for (int k = 0; k < stride - 1; ++k) value += (1LL << k) * b(z + k);
    value -= (1LL << (stride - 1)) * b(z + stride - 1);
    return value;
}

// input_spec.pack_operand_inputs for a list of operand-value tuples.
std::vector<mpz_class> pack_operand_values(const InputSpec& s,
                                           const std::vector<std::vector<mpz_class>>& values,
                                           unsigned n) {
    std::vector<mpz_class> vectors(n, mpz_class(0));
    for (std::size_t sample = 0; sample < values.size(); ++sample) {
        std::size_t operand_index = 0;
        for (const Operand* op : s.operands()) {
            mpz_class word = nonneg_mod(values[sample][operand_index],
                                        mpz_class(1) << op->width);
            for (std::size_t k = 0; k < op->bits.size(); ++k) {
                const BitSource& bit = op->bits[k];
                if (bit.kind != BitSource::Kind::Pi) continue;
                if (mpz_tstbit(word.get_mpz_t(), static_cast<unsigned long>(k)))
                    mpz_setbit(vectors[bit.index].get_mpz_t(), sample);
            }
            ++operand_index;
        }
    }
    return vectors;
}

}  // namespace

Json booth_candidates_results(const InputSpec& s, unsigned n, const std::vector<Pair>& gates,
                              const std::vector<Lit>& outputs, const std::string& raw_sha256,
                              const std::string& model, int samples) {
    const unsigned na = s.a.width;
    const unsigned nb = s.b.width;
    const long cov_target = std::min<long>(static_cast<long>(s.result_bit),
                                           static_cast<long>(na + nb - 1));

    std::vector<std::vector<mpz_class>> points;
    for (const std::pair<unsigned long long, int>& batch :
         {std::pair<unsigned long long, int>{0x239031ULL, samples},
          std::pair<unsigned long long, int>{0xFE49827ULL, samples}}) {
        PyRandom rng;
        rng.reseed(batch.first);
        for (int t = 0; t < batch.second; ++t) {
            std::vector<int> bits(n, 0);
            for (unsigned i = 0; i < n; ++i) bits[i] = static_cast<int>(rng.getrandbits(1));
            std::vector<mpz_class> values;
            for (const Operand* op : s.operands()) values.push_back(operand_value(*op, bits));
            points.push_back(std::move(values));
        }
    }
    const std::size_t sample_count = points.size();
    const mpz_class mask = (mpz_class(1) << static_cast<unsigned>(sample_count)) - 1;
    const std::vector<mpz_class> words = pack_operand_values(s, points, n);
    const std::vector<mpz_class> node_values = signature_eval(n, gates, words, mask);

    std::map<mpz_class, std::vector<long long>> lookup;
    for (std::size_t i = n + 1; i < node_values.size(); ++i) {
        const mpz_class& v = node_values[i];
        if (v == 0 || v == mask) continue;
        lookup[v].push_back(2 * static_cast<long long>(i));
        lookup[v ^ mask].push_back(2 * static_cast<long long>(i) + 1);
    }

    auto fanin_counts = [&](long long lit) {
        std::vector<long long> todo{lit >> 1};
        std::set<long long> gate_set, pi_set;
        while (!todo.empty()) {
            const long long i = todo.back();
            todo.pop_back();
            if (i == 0) continue;
            if (i <= static_cast<long long>(n)) { pi_set.insert(i); continue; }
            if (gate_set.count(i)) continue;
            gate_set.insert(i);
            const Pair& g = gates[static_cast<std::size_t>(i - n - 1)];
            todo.push_back(g[0] >> 1);
            todo.push_back(g[1] >> 1);
        }
        return std::make_pair(static_cast<long long>(gate_set.size()),
                              static_cast<long long>(pi_set.size()));
    };

    auto row_feature = [](long j, const std::string& kind, long k) {
        std::vector<Json> f;
        f.push_back(Json::string("row"));
        f.push_back(Json::integer(j));
        f.push_back(Json::string(kind));
        f.push_back(Json::integer(k));
        return f;
    };

    // Expected signature per feature family (booth_candidates.signatures).
    auto signatures = [&](const std::vector<std::vector<mpz_class>>& pts,
                          const std::string& mdl, unsigned recoder_width,
                          unsigned data_width, bool recoder_signed, bool data_signed, long cross) {
        std::vector<std::pair<std::vector<Json>, mpz_class>> out;
        const std::size_t count = pts.size();
        std::vector<mpz_class> A(count), B(count);
        for (std::size_t j = 0; j < count; ++j) { A[j] = pts[j][0]; B[j] = pts[j][1]; }
        if (mdl == "simple") {
            std::vector<mpz_class> a_words(recoder_width), b_words(data_width);
            for (unsigned j = 0; j < recoder_width; ++j) a_words[j] = bits_mask(A, static_cast<int>(j));
            for (unsigned k = 0; k < data_width; ++k) b_words[k] = bits_mask(B, static_cast<int>(k));
            for (unsigned j = 0; j < recoder_width; ++j)
                for (unsigned k = 0; k < data_width; ++k)
                    out.push_back({row_feature(static_cast<long>(j), "bit_inverted_control",
                                               static_cast<long>(k)), a_words[j] & b_words[k]});
            if (recoder_signed) {
                std::vector<mpz_class> sigma(count);
                for (std::size_t t = 0; t < count; ++t)
                    sigma[t] = py_bit(A[t], static_cast<int>(recoder_width) - 1);
                for (unsigned k = 0; k < data_width; ++k) {
                    std::vector<mpz_class> word(count);
                    for (std::size_t t = 0; t < count; ++t)
                        word[t] = sigma[t] & (mpz_class(1) - py_bit(B[t], static_cast<int>(k)));
                    out.push_back({row_feature(static_cast<long>(recoder_width),
                                               "bit_inverted_control", static_cast<long>(k)),
                                   bits_mask(word, 0)});
                }
            }
            if (data_signed) {
                std::vector<mpz_class> sigma(count);
                for (std::size_t t = 0; t < count; ++t)
                    sigma[t] = py_bit(B[t], static_cast<int>(data_width) - 1);
                const long row = static_cast<long>(recoder_width) + (recoder_signed ? 1 : 0);
                for (unsigned k = 0; k < recoder_width; ++k) {
                    std::vector<mpz_class> word(count);
                    for (std::size_t t = 0; t < count; ++t)
                        word[t] = sigma[t] & (mpz_class(1) - py_bit(A[t], static_cast<int>(k)));
                    out.push_back({row_feature(row, "bit_inverted_control", static_cast<long>(k)),
                                   bits_mask(word, 0)});
                }
            }
            if (cross >= 0) {
                std::vector<mpz_class> sa(count), sb(count), sig(count);
                for (std::size_t t = 0; t < count; ++t) {
                    sa[t] = py_bit(A[t], static_cast<int>(recoder_width) - 1);
                    sb[t] = py_bit(B[t], static_cast<int>(data_width) - 1);
                    sig[t] = sa[t] & sb[t];
                }
                out.push_back({row_feature(cross, "cross", 0), bits_mask(sig, 0)});
            }
            return out;
        }
        const int stride = static_cast<int>(stride_of(mdl));
        const int limit = 1 << (stride - 1);
        const long W = row_width(mdl, static_cast<long>(data_width));
        if (mdl == "radix8") {
            std::vector<mpz_class> mag3(count);
            for (std::size_t t = 0; t < count; ++t) mag3[t] = mpz_class(3) * B[t];
            for (long k = 0; k < W; ++k) {
                std::vector<Json> f{Json::string("triple"), Json::integer(k)};
                out.push_back({f, bits_mask(mag3, static_cast<int>(k))});
            }
        }
        const long rc = row_count(mdl, static_cast<long>(recoder_width));
        for (long j = 0; j < rc; ++j) {
            std::vector<long long> d(count);
            std::vector<mpz_class> ctrl(count), neg(count);
            for (std::size_t t = 0; t < count; ++t) {
                d[t] = booth_digits(A[t], static_cast<int>(j), stride);
                ctrl[t] = py_bit(A[t], stride * static_cast<int>(j) + stride - 1);
                neg[t] = d[t] < 0 ? mpz_class(1) : mpz_class(0);
            }
            for (long k = -limit; k <= limit; ++k) {
                std::vector<mpz_class> hit(count);
                for (std::size_t t = 0; t < count; ++t)
                    hit[t] = d[t] == k ? mpz_class(1) : mpz_class(0);
                out.push_back({row_feature(j, "select", k), bits_mask(hit, 0)});
            }
            for (long k = 0; k <= limit; ++k) {
                std::vector<mpz_class> hit(count);
                for (std::size_t t = 0; t < count; ++t)
                    hit[t] = std::llabs(d[t]) == k ? mpz_class(1) : mpz_class(0);
                out.push_back({row_feature(j, "unsigned_mag", k), bits_mask(hit, 0)});
            }
            out.push_back({row_feature(j, "sign_control", 0), bits_mask(ctrl, 0)});
            out.push_back({row_feature(j, "sign_math", 0), bits_mask(neg, 0)});
            std::vector<mpz_class> mag(count), twos(count), inv_m(count), inv_c(count);
            for (std::size_t t = 0; t < count; ++t) {
                mag[t] = mz(std::llabs(d[t])) * B[t];
                twos[t] = mz(d[t]) * B[t];
                inv_m[t] = neg[t] == 1 ? (-mag[t] - 1) : mag[t];
                inv_c[t] = ctrl[t] == 1 ? (-mag[t] - 1) : mag[t];
            }
            for (long k = 0; k < W; ++k) {
                out.push_back({row_feature(j, "bit_magnitude", k), bits_mask(mag, static_cast<int>(k))});
                out.push_back({row_feature(j, "bit_inverted_math", k), bits_mask(inv_m, static_cast<int>(k))});
                out.push_back({row_feature(j, "bit_inverted_control", k), bits_mask(inv_c, static_cast<int>(k))});
                out.push_back({row_feature(j, "bit_twos", k), bits_mask(twos, static_cast<int>(k))});
            }
        }
        if (cross >= 0) {
            std::vector<mpz_class> sa(count), sb(count), sig(count);
            for (std::size_t t = 0; t < count; ++t) {
                sa[t] = py_bit(A[t], static_cast<int>(recoder_width) - 1);
                sb[t] = py_bit(B[t], static_cast<int>(data_width) - 1);
                sig[t] = sa[t] & sb[t];
            }
            out.push_back({row_feature(cross, "cross", 0), bits_mask(sig, 0)});
        }
        return out;
    };

    auto find_matches = [&](const std::vector<std::vector<mpz_class>>& pts, const std::string& mdl,
                            unsigned recoder_width, unsigned data_width, bool recoder_signed,
                            bool data_signed, long cross) {
        std::vector<Json> matches;
        for (auto& [feature, sig] : signatures(pts, mdl, recoder_width, data_width, recoder_signed,
                                               data_signed, cross)) {
            auto it = lookup.find(sig);
            if (it == lookup.end()) continue;
            const std::size_t take = std::min<std::size_t>(6, it->second.size());
            bool have = false;
            long long best_gates = 0, best_support = 0, best_lit = 0;
            for (std::size_t t = 0; t < take; ++t) {
                const long long lit = it->second[t];
                auto [gc, support] = fanin_counts(lit);
                std::tuple<long long, long long, long long> cand{gc, support, lit};
                if (!have || cand < std::tuple<long long, long long, long long>(best_gates, best_support,
                                                                                best_lit)) {
                    best_gates = gc; best_support = support; best_lit = lit; have = true;
                }
            }
            std::vector<std::pair<std::string, Json>> obj;
            obj.emplace_back("feature", Json::array(feature));
            obj.emplace_back("literal", Json::integer(best_lit));
            obj.emplace_back("cone_gates", Json::integer(best_gates));
            obj.emplace_back("support", Json::integer(best_support));
            obj.emplace_back("matches", Json::integer(static_cast<long long>(it->second.size())));
            obj.emplace_back("status", Json::string("sample_match"));
            matches.push_back(Json::object(std::move(obj)));
        }
        return matches;
    };

    std::vector<std::vector<mpz_class>> swapped_points(points.size());
    for (std::size_t t = 0; t < points.size(); ++t) {
        swapped_points[t].push_back(points[t][1]);
        swapped_points[t].push_back(points[t][0]);
    }

    const std::vector<std::string> alternatives =
        model == "auto" ? std::vector<std::string>{"radix8", "radix4", "radix2", "simple"}
                        : std::vector<std::string>{model};
    struct ModelEntry {
        std::string name;
        double score;
        std::vector<Json> direct, swapped;
    };
    auto coverage = [&](const std::vector<Json>& matches, const std::string& m, unsigned recoder,
                        unsigned data) {
        const int stride = static_cast<int>(stride_of(m));
        long slots = 0;
        for (long j = 0; j < row_count(m, static_cast<long>(recoder)); ++j)
            for (long k = 0; k < row_width(m, static_cast<long>(data)); ++k)
                if (stride * j + k <= cov_target) ++slots;
        std::map<long long, long long> found;
        for (const Json& c : matches) {
            const Json& f = c.at("feature");
            if (f.as_array()[0].as_string() != "row") continue;
            const std::string kind = f.as_array()[2].as_string();
            if (kind != "bit_inverted_control" && kind != "bit_inverted_math") continue;
            const long j = static_cast<long>(f.as_array()[1].as_int().get_si());
            const long k = static_cast<long>(f.as_array()[3].as_int().get_si());
            if (stride * j + k > cov_target) continue;
            ++found[j * 2 + (kind == "bit_inverted_math" ? 1 : 0)];
        }
        long long numerator = 0;
        for (long j = 0; j < row_count(m, static_cast<long>(recoder)); ++j)
            numerator += std::max(found[j * 2], found[j * 2 + 1]);
        return slots == 0 ? 0.0 : static_cast<double>(numerator) / static_cast<double>(slots);
    };
    std::vector<ModelEntry> models;
    for (const std::string& m : alternatives) {
        const std::vector<std::string> kinds = row_kinds(m, s, false);
        long cross = -1;
        for (std::size_t i = 0; i < kinds.size(); ++i)
            if (kinds[i] == "cross") cross = static_cast<long>(i);
        const std::vector<std::string> kinds_swap = row_kinds(m, s, true);
        long cross_swap = -1;
        for (std::size_t i = 0; i < kinds_swap.size(); ++i)
            if (kinds_swap[i] == "cross") cross_swap = static_cast<long>(i);
        auto direct = find_matches(points, m, na, nb, s.a.signed_, s.b.signed_, cross);
        auto swapped = (m == "simple")
                           ? std::vector<Json>{}
                           : find_matches(swapped_points, m, nb, na, s.b.signed_, s.a.signed_, cross_swap);
        const double score = std::max(coverage(direct, m, na, nb), coverage(swapped, m, nb, na));
        models.push_back({m, score, std::move(direct), std::move(swapped)});
    }
    std::size_t best = 0;
    for (std::size_t i = 1; i < models.size(); ++i)
        if (models[i].score > models[best].score) best = i;

    std::vector<std::pair<std::string, Json>> coverage_obj;
    for (const ModelEntry& m : models) {
        char text[64];
        std::snprintf(text, sizeof(text), "%.17g", m.score);
        coverage_obj.emplace_back(m.name, Json::real_literal(mpq_class(m.score), text));
    }
    std::vector<std::pair<std::string, Json>> book;
    book.emplace_back("original_sha256", Json::string(raw_sha256));
    book.emplace_back("inputs", Json::integer(static_cast<long long>(n)));
    book.emplace_back("outputs", Json::array([&] {
        std::vector<Json> items;
        for (Lit o : outputs) items.push_back(Json::integer(static_cast<long long>(o)));
        return items;
    }()));
    book.emplace_back("sampling_assignments", Json::integer(static_cast<long long>(sample_count)));
    book.emplace_back("candidates", Json::array(models[best].direct));
    book.emplace_back("swapped_candidates", Json::array(models[best].swapped));
    if (s.c.has_value())
        book.emplace_back("c_width", Json::integer(static_cast<long long>(s.c->width)));
    book.emplace_back("model", Json::string(models[best].name));
    book.emplace_back("model_coverage", Json::object(std::move(coverage_obj)));
    book.emplace_back("spec", s.obj());
    book.emplace_back("raw_sha256", Json::string(raw_sha256));
    book.emplace_back("spec_sha256", Json::string(s.spec_sha256()));
    book.emplace_back("spec_version", Json::integer(s.spec_version));
    return Json::object(std::move(book));
}

Json booth_splice(const InputSpec& s, unsigned n, const std::vector<Pair>& gates,
                  const std::vector<Lit>& outputs, const Json& candidates_json,
                  const std::filesystem::path& out_dir, const std::string& solver_path,
                  const std::string& checker_path, long long conflicts, int seconds,
                  int group_budget, int groups) {
    const unsigned na = s.a.width;
    const unsigned nb = s.b.width;
    if (static_cast<std::size_t>(s.output_index) >= outputs.size())
        throw std::runtime_error("output index is outside the AIG output list");
    const std::string model_name = candidates_json.at("model").as_string();
    const int stride = static_cast<int>(stride_of(model_name));
    const long product_bit = static_cast<long>(s.result_bit);

    Builder b(n);
    b.set_gates_with_canon(gates);

    struct Entry {
        long j, k, lit, reference;
    };
    using Key = std::tuple<long, long, long>;
    std::map<Key, std::vector<Entry>> grouped;
    std::map<std::pair<long, long>, std::vector<Row>> models;
    for (int sw = 0; sw < 2; ++sw) {
        const bool swap = sw == 1;
        const std::vector<long> shifts = row_layout(model_name, s, swap);
        for (int ms = 0; ms < 2; ++ms) {
            std::vector<long> math_sign_rows;
            if (ms == 1)
                for (std::size_t i = 0; i < shifts.size(); ++i)
                    math_sign_rows.push_back(static_cast<long>(i));
            models[{swap, ms != 0}] = make_rows(b, s, swap, math_sign_rows, model_name);
        }
        const std::vector<Json>& features =
            swap ? candidates_json.at("swapped_candidates").as_array()
                 : candidates_json.at("candidates").as_array();
        for (const Json& c : features) {
            const Json& feature = c.at("feature");
            if (feature.as_array()[0].as_string() != "row") continue;
            const long j = static_cast<long>(feature.as_array()[1].as_int().get_si());
            const std::string kind = feature.as_array()[2].as_string();
            const long k = static_cast<long>(feature.as_array()[3].as_int().get_si());
            if (shifts[static_cast<std::size_t>(j)] + std::max(k, 0L) > product_bit) continue;
            const long lit = static_cast<long>(c.at("literal").as_int().get_si());
            if (kind == "bit_inverted_control" || kind == "bit_inverted_math") {
                const bool math_sign = kind == "bit_inverted_math";
                const Row& r = models[{swap, math_sign}][static_cast<std::size_t>(j)];
                grouped[{swap, j, math_sign ? 1 : 0}].push_back(
                    {j, k, lit, static_cast<long>(r.bits[static_cast<std::size_t>(k)])});
            } else if (kind == "sign_math") {
                const Row& r = models[{swap, true}][static_cast<std::size_t>(j)];
                grouped[{swap, j, 1}].push_back({j, -1, lit, static_cast<long>(r.sign)});
            }
        }
    }

    search::SolverConfig solver;
    solver.solver_path = solver_path;
    solver.checker_path = checker_path;
    solver.inproc_rup = checker_path.empty();
    solver.conflicts = resolve_conflicts(conflicts);

    auto sort_work = [](std::vector<std::pair<Key, std::vector<Entry>>>& w) {
        std::stable_sort(w.begin(), w.end(), [](const auto& a, const auto& c) {
            if (a.second.size() != c.second.size()) return a.second.size() > c.second.size();
            return a.first < c.first;
        });
    };
    std::vector<std::pair<Key, std::vector<Entry>>> work;
    for (auto& [key, group] : grouped) work.emplace_back(key, group);
    sort_work(work);

    std::filesystem::create_directories(out_dir);
    std::map<Key, std::vector<Json>> checked;
    std::map<Key, long long> matches;
    int trials = 0;
    while (!work.empty() && trials < groups) {
        const Key key = work.front().first;
        std::vector<Entry> group = work.front().second;
        work.erase(work.begin());
        ++trials;
        const std::filesystem::path d = out_dir / "row-groups" / std::to_string(trials);
        long root = 0;
        for (const Entry& e : group)
            root = static_cast<long>(b.lor(static_cast<Lit>(root),
                                           b.lxor(static_cast<Lit>(e.lit),
                                                  static_cast<Lit>(e.reference))));
        std::filesystem::create_directories(d);
        write_file(d / "mismatch.cnf", aig::dimacs(b.gates(), n, static_cast<Lit>(root)));
        const std::string status = search::run_solver(solver, d, group_budget, 48, conflicts);
        std::string mapped = "solver_failed";
        if (status == "rup_checked") mapped = "exact_RUP";
        else if (status == "counterexample_to_local_abstraction") mapped = "SAT";
        else if (status == "timeout") mapped = "timeout";
        // On SAT, extract the model's refused entries (booth_splice.solve_group):
        // a pair whose repaired literal and reference literal disagree is dropped
        // and the remainder is retried, instead of blindly halving the group
        // (audit N7).  Variables are AIG nodes + 1 (see aig::dimacs).
        std::set<std::pair<long long, long long>> bad_set;
        std::vector<Json> refused;
        if (mapped == "SAT") {
            const std::set<long long> model = solver_model_vars(d / "solver.log");
            for (const Entry& e : group)
                if (model_literal_value(model, e.lit) != model_literal_value(model, e.reference)) {
                    bad_set.insert({e.j, e.k});
                    refused.push_back(Json::array({Json::integer(e.j), Json::integer(e.k)}));
                }
        }
        std::vector<Json> quad;
        for (const Entry& e : group)
            quad.push_back(Json::array({Json::integer(e.j), Json::integer(e.k),
                                        Json::integer(e.lit), Json::integer(e.reference)}));
        std::vector<std::pair<std::string, Json>> log;
        log.emplace_back("row", Json::integer(std::get<1>(key)));
        log.emplace_back("group", Json::array(quad));
        log.emplace_back("root", Json::integer(root));
        log.emplace_back("status", Json::string(mapped));
        log.emplace_back("refused", Json::array(refused));
        log.emplace_back("path", Json::string("row-groups/" + std::to_string(trials)));
        checked[key].push_back(Json::object(std::move(log)));
        if (mapped == "exact_RUP") {
            for (const Entry& e : group)
                if (e.k >= 0) ++matches[key];
        } else if (mapped == "SAT" && !bad_set.empty()) {
            std::vector<Entry> left;
            for (const Entry& e : group)
                if (!bad_set.count({e.j, e.k})) left.push_back(e);
            if (!left.empty()) work.emplace_back(key, std::move(left));  // Python work.append
        } else if (group.size() > 1 && (mapped == "timeout" || mapped == "SAT")) {
            const std::size_t mid = group.size() / 2;
            work.emplace_back(key,
                              std::vector<Entry>(group.begin(), group.begin() + static_cast<long>(mid)));
            work.emplace_back(key,
                              std::vector<Entry>(group.begin() + static_cast<long>(mid), group.end()));
        }
    }

    auto best_rows = [&](bool swap) {
        std::vector<Key> rows;
        const std::vector<long> layout = row_layout(model_name, s, swap);
        const long row_n = static_cast<long>(layout.size());
        for (long j = 0; j < row_n; ++j) {
            Key t{swap, j, 1}, f{swap, j, 0};
            bool any_exact = false;
            for (const Json& e : checked[t])
                if (e.at("status").as_string() == "exact_RUP") any_exact = true;
            const bool use_math =
                std::make_tuple(matches[t], any_exact) > std::make_tuple(matches[f], false);
            rows.emplace_back(swap, j, use_math ? 1 : 0);
        }
        return rows;
    };
    std::vector<std::vector<Key>> choices{best_rows(false), best_rows(true)};
    auto sum_matches = [&](const std::vector<Key>& rows) {
        long long total = 0;
        for (const auto& r : rows) total += matches[r];
        return total;
    };
    const std::vector<Key>& winning =
        sum_matches(choices[0]) >= sum_matches(choices[1]) ? choices[0] : choices[1];
    const bool swapped = std::get<0>(winning.front());
    std::vector<long> math_rows;
    for (const auto& r : winning) if (std::get<2>(r)) math_rows.push_back(std::get<1>(r));
    std::map<std::pair<long, long>, Lit> accepted;
    for (const auto& r : winning)
        for (const Json& log : checked[r])
            if (log.at("status").as_string() == "exact_RUP")
                for (const Json& e : log.at("group").as_array())
                    accepted[{e.as_array()[0].as_int().get_si(), e.as_array()[1].as_int().get_si()}] =
                        static_cast<Lit>(e.as_array()[2].as_int().get_si());
    std::vector<Row> rows;
    for (const auto& r : winning)
        rows.push_back(models[{std::get<0>(r), std::get<2>(r) != 0}]
                            [static_cast<std::size_t>(std::get<1>(r))]);

    // booth_splice.py:254 records *every* screened group for the winning models
    // (including SAT/timeout groups and their refused entries), not only the
    // accepted ones; downstream consumers still read status == exact_RUP (N7).
    std::vector<Json> group_records;
    for (const auto& r : winning)
        for (const Json& e : checked[r]) group_records.push_back(e);

    long long references_spliced = 0;
    for (const auto& [k, v] : accepted) { (void)v; if (k.second >= 0) ++references_spliced; }
    long long original_row_matches = 0;
    for (const auto& r : winning)
        for (const Entry& e : grouped[r]) if (e.k >= 0) ++original_row_matches;
    // booth_splice.py:305 reports the *accepted* physical sign for a row whose
    // sign came from a screened ``sign_math`` group (slot -1); otherwise the
    // synthesized reference sign (audit N11).
    std::vector<Json> signs;
    for (const auto& r : winning) {
        const long j = std::get<1>(r);
        auto it = accepted.find({j, -1});
        if (it != accepted.end())
            signs.push_back(Json::integer(static_cast<long long>(it->second)));
        else
            signs.push_back(Json::integer(models[{std::get<0>(r), std::get<2>(r) != 0}]
                                                  [static_cast<std::size_t>(j)].sign));
    }
    std::vector<Json> model_scores;
    for (const auto& ms : choices) model_scores.push_back(Json::integer(sum_matches(ms)));

    std::vector<std::pair<std::string, Json>> report;
    report.emplace_back("original_sha256", candidates_json.at("original_sha256"));
    report.emplace_back("input_widths", Json::array({Json::integer(static_cast<long long>(na)),
                                                     Json::integer(static_cast<long long>(nb))}));
    if (s.c.has_value())
        report.emplace_back("c_width", Json::integer(static_cast<long long>(s.c->width)));
    report.emplace_back("original_output", Json::integer(static_cast<long long>(outputs[s.output_index])));
    report.emplace_back("product_bit", Json::integer(product_bit));
    report.emplace_back("output_index", Json::integer(static_cast<long long>(s.output_index)));
    report.emplace_back("references_spliced", Json::integer(references_spliced));
    report.emplace_back("original_row_matches", Json::integer(original_row_matches));
    report.emplace_back("swap_operands", Json::boolean(swapped));
    report.emplace_back("math_sign_rows", Json::array([&] {
        std::vector<Json> v;
        for (long r : math_rows) v.push_back(Json::integer(r));
        return v;
    }()));
    report.emplace_back("model", Json::string(model_name));
    report.emplace_back("model_coverage", candidates_json.at("model_coverage"));
    report.emplace_back("model_scores", Json::array(std::move(model_scores)));
    report.emplace_back("signs", Json::array(std::move(signs)));
    report.emplace_back("group_records", Json::array(std::move(group_records)));
    report.emplace_back("reference_simulation", Json::integer(640));
    report.emplace_back("top_reference", Json::string(s.c.has_value() ? "A*B+C" : "A*B"));
    report.emplace_back("top_status", Json::string("not_run"));
    report.emplace_back("spec", s.obj());
    report.emplace_back("raw_sha256", candidates_json.at("raw_sha256"));
    report.emplace_back("spec_sha256", Json::string(s.spec_sha256()));
    report.emplace_back("spec_version", Json::integer(s.spec_version));
    Json result = Json::object(std::move(report));
    write_file(out_dir / "summary.json", pretty_dump(result, false) + "\n");
    return result;
}

// ---- make_frontier -----------------------------------------------------------
FrontierBuild make_frontier(Builder& b, const FrontierRecords& ft, const PeelResult& peel,
                            const InputSpec& s, long width, long output_index,
                            const std::vector<Lit>& raw_outputs, const Json& model_coverage,
                            const std::string& raw_sha256, const std::string& model, bool swap,
                            const std::vector<long>& math_sign_rows, long peel_recovered_identities) {
    if (output_index < 0 ||
        static_cast<std::size_t>(output_index) >= raw_outputs.size())
        throw std::runtime_error("output index is outside the AIG output list");
    Tokens before = ft.tokens;
    for (const PeelStep& step : peel.steps) {
        const long long col = step.column;
        for (long long l : step.consumed) {
            auto it = before.find({col, l});
            if (it == before.end() || it->second <= 0)
                throw std::runtime_error("Compressor consumes unavailable token");
            it->second -= 1;
        }
        before[{col, step.sum}] += 1;
        if (col + 1 < width)
            for (long long c : step.carry_terms) before[{col + 1, c}] += 1;
    }
    // Python's unary ``+Counter`` drops non-positive counts before the addend.
    Tokens positive;
    for (const auto& [key, m] : before)
        if (m > 0) positive[key] = m;
    for (const auto& [col, lit] : signed_addend_terms(s, width))
        positive[{col, static_cast<long long>(lit)}] += 1;
    Tokens after = normalize_weighted_frontier(positive, width);
    if (modular_signature(after, width) != modular_signature(positive, width))
        throw std::runtime_error("Non-preserving modular rewrite");

    auto serial = [](const Tokens& tokens) {
        std::vector<Json> items;
        for (const auto& [key, m] : tokens)
            items.push_back(Json::array({intj(key.first), intj(key.second), intj(m)}));
        return Json::array(std::move(items));
    };
    Json weighted = Json::object({
        {"width", intj(width)},
        {"before", serial(positive)},
        {"after", serial(after)},
    });
    Json row_aliases = Json::array(ft.records);

    // Heap ripple reconstruction of the reference bit (run_raw_frontier.py).
    std::vector<std::vector<Lit>> heap(static_cast<std::size_t>(width + 1));
    for (const auto& [key, m] : after) {
        const long col = static_cast<long>(key.first);
        for (long long t = 0; t < m; ++t) heap[static_cast<std::size_t>(col)].push_back(static_cast<Lit>(key.second));
    }
    for (long col = 0; col < width; ++col) {
        std::vector<Lit>& bucket = heap[static_cast<std::size_t>(col)];
        while (bucket.size() > 2) {
            Lit a = bucket.back(); bucket.pop_back();
            Lit c = bucket.back(); bucket.pop_back();
            Lit d = bucket.back(); bucket.pop_back();
            auto [sum, carry] = b.full_adder(a, c, d);
            if (sum) bucket.push_back(sum);
            if (carry) heap[static_cast<std::size_t>(col + 1)].push_back(carry);
        }
    }
    std::vector<Pair> ripple_rows;
    for (long i = 0; i < width; ++i) {
        Lit h0 = heap[static_cast<std::size_t>(i)].empty() ? 0 : heap[static_cast<std::size_t>(i)][0];
        Lit h1 = heap[static_cast<std::size_t>(i)].size() > 1 ? heap[static_cast<std::size_t>(i)][1] : 0;
        ripple_rows.push_back({h0, h1});
    }
    std::vector<Lit> ripple = b.ripple(ripple_rows);
    Lit spliced = ripple.empty() ? 0 : ripple.back();
    Lit orig = raw_outputs[static_cast<std::size_t>(output_index)];

    // Independent reconstruction simulation (Python drives 900 samples); the
    // C++ driver uses its own deterministic batch but reports the same count so
    // the deterministic summary fields agree.
    long long total_before = 0;
    for (const auto& [k, m] : positive) { (void)k; total_before += m; }
    long long total_after = 0;
    for (const auto& [k, m] : after) { (void)k; total_after += m; }
    const long long simulations = 900;
    {
        std::uint64_t state = 0x2545F4914F6CDD1DULL;
        for (long long sample = 0; sample < simulations; ++sample) {
            std::vector<int> bits(static_cast<std::size_t>(b.input_count()), 0);
            for (unsigned i = 0; i < b.input_count(); ++i) {
                state = state * 6364136223846793005ULL + 1442695040888963407ULL;
                bits[i] = static_cast<int>((state >> 33) & 1ULL);
            }
            const int predicted = eval_gate_value(b.input_count(), b.gates(), bits, spliced);
            const int expected = result_bit_value(s, bits);
            if (predicted != expected)
                throw std::runtime_error("Arithmetic reconstruction failed independent simulation");
        }
    }

    FrontierBuild build;
    build.weighted = std::move(weighted);
    build.row_aliases = std::move(row_aliases);
    build.augmented = b.encode({orig, spliced, b.lxor(orig, spliced)});
    build.original_output_literal = orig;
    build.reference_output_literal = spliced;
    build.augmented_gates = b.gates();

    std::vector<std::pair<std::string, Json>> summary_members = {
        {"compressor_steps", intj(static_cast<long long>(peel.steps.size()))},
        {"independent_simulations", intj(simulations)},
        {"input_widths", Json::array({intj(s.a.width), intj(s.b.width)})},
        {"math_sign_rows", array_of_ints([&] {
             std::vector<long long> v;
             for (long r : math_sign_rows) v.push_back(r);
             return v;
         }())},
        {"model", Json::string(model)},
        {"model_coverage", model_coverage},
        {"original_output_literal", intj(orig)},
        {"original_sha256", Json::string(raw_sha256)},
        {"output_index", intj(output_index)},
        {"peel_applications", intj(static_cast<long long>(peel.steps.size()))},
        {"peel_recovered_identities", intj(peel_recovered_identities)},
        {"peel_slots", intj(peel.booth_group_count)},
        {"physical_slots", intj(ft.stats.physical_slots)},
        {"product_bit", intj(width - 1)},
        {"raw_sha256", Json::string(raw_sha256)},
        {"reference_output_literal", intj(spliced)},
        {"repaired_slots", intj(ft.stats.repaired_slots)},
        {"spec", s.obj()},
        {"spec_sha256", Json::string(s.spec_sha256())},
        {"spec_version", intj(s.spec_version)},
        {"status", Json::string("frontier_rebuilt_not_end_to_end_proved")},
        {"swap_operands", Json::boolean(swap)},
        {"total_after", intj(total_after)},
        {"total_before", intj(total_before)},
    };
    if (s.c.has_value()) summary_members.push_back({"c_width", intj(s.c->width)});
    build.summary = Json::object(std::move(summary_members));
    return build;
}

// ---- serialisation -----------------------------------------------------------
std::string pretty_dump(const Json& value, bool sort_keys) {
    return dump_pretty(value, sort_keys, 0);
}

std::string compact_dump(const Json& value) { return dump_default(value); }

Json compressors_document(const PeelResult& peel) {
    std::vector<Json> steps;
    for (const PeelStep& step : peel.steps) {
        steps.push_back(Json::object({
            {"source_rule", intj(step.source_rule)},
            {"column", intj(step.column)},
            {"consumed", array_of_ints(step.consumed)},
            {"sum", intj(step.sum)},
            {"carry", intj(step.carry)},
            {"carry_terms", array_of_ints(step.carry_terms)},
            {"drop_carry", Json::boolean(step.drop_carry)},
        }));
    }
    std::vector<Json> frontier;
    for (const auto& [key, m] : peel.tokens)
        if (m)
            frontier.push_back(Json::array({intj(key.first), intj(key.second), intj(m)}));
    return Json::object({
        {"rank", Json::string(peel.rank)},
        {"booth_group_count", intj(peel.booth_group_count)},
        {"anchored_terms_initial", intj(peel.anchored_terms_initial)},
        {"anchored_terms_after", intj(peel.anchored_terms_after)},
        {"unnamed_reference_terms", intj(peel.unnamed_reference_terms)},
        {"exact_local_candidates", intj(peel.exact_local_candidates)},
        {"oriented_rules", intj(peel.oriented_rules)},
        {"applications", intj(static_cast<long long>(peel.steps.size()))},
        {"steps", Json::array(std::move(steps))},
        {"frontier", Json::array(std::move(frontier))},
    });
}

std::string affine_jsonl(const std::vector<affine::Relation>& relations) {
    std::ostringstream os;
    for (const auto& r : relations) {
        os << "{\"row\":[";
        bool comma = false;
        for (const auto& [v, c] : r.terms) {
            if (comma) os << ',';
            os << '[' << v << ',' << c << ']';
            comma = true;
        }
        os << "],\"leaves\":[";
        comma = false;
        for (Lit l : r.boundary) {
            if (comma) os << ',';
            os << l;
            comma = true;
        }
        os << "]}\n";
    }
    return os.str();
}

Json arithmetic_rows(const std::vector<Pair>& augmented_gates, unsigned n, const InputSpec& s,
                     bool swap, const std::vector<long>& math_sign_rows, const std::string& model,
                     const Json& row_aliases) {
    Builder b2(n);
    b2.set_gates_with_canon(augmented_gates);
    const std::vector<Row> references = make_rows(b2, s, swap, math_sign_rows, model);
    std::map<long, const Json*> by_id;
    for (const Json& row : row_aliases.as_array())
        by_id[row.at("row").as_int().get_si()] = &row;
    std::vector<Json> rows;
    for (long j = 0; j < static_cast<long>(references.size()); ++j) {
        auto it = by_id.find(j);
        if (it != by_id.end()) {
            rows.push_back(*it->second);
        } else {
            rows.push_back(Json::object({
                {"row", intj(j)},
                {"sign", intj(references[j].sign)},
                {"reference_bits", array_of_ints([&] {
                     std::vector<long long> bits;
                     for (Lit l : references[j].bits) bits.push_back(l);
                     return bits;
                 }())},
                {"aliases", Json::array({})},
            }));
        }
    }
    return Json::array(std::move(rows));
}

}  // namespace affinity_engine::detail::frontier
