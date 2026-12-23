#include "affinity_engine/detail/frontier.hpp"

#include "affinity_engine/detail/util.hpp"

#include <algorithm>
#include <cstdint>
#include <set>
#include <sstream>
#include <stdexcept>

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
