#include "affinity_engine/detail/search.hpp"

#include "affinity_engine/detail/io.hpp"
#include "affinity_engine/detail/pyrng.hpp"

// The relaxed span solve mirrors the reference's ``scipy.optimize.linprog``
// fallback (carry_edges.Rewriter.span) and drives the vendored HiGHS LP directly
// through its stable C interface, so no solver type reaches a public header.
#include <highs/interfaces/highs_c_api.h>

#include <algorithm>
#include <array>
#include <cstdlib>
#include <cstring>
#include <functional>
#include <iostream>
#include <limits>
#include <numeric>
#include <random>
#include <set>
#include <sstream>
#include <stdexcept>
#include <tuple>

namespace affinity_engine::detail::search {

// ``get_si`` silently truncates an integer that does not fit a machine word;
// reject the external value before it is narrowed to the target type (audit
// N8; exposed for the frontier/edge boundaries in audit R3).
long long json_as_ll(const Json& value) {
    const mpz_class& v = value.as_int();
    if (!mpz_fits_slong_p(v.get_mpz_t())) throw std::runtime_error("integer out of range");
    return v.get_si();
}
int json_as_int(const Json& value) {
    const long long v = json_as_ll(value);
    if (v < std::numeric_limits<int>::min() || v > std::numeric_limits<int>::max())
        throw std::runtime_error("integer out of range");
    return static_cast<int>(v);
}

namespace {

using detail::search::json_as_int;
using detail::search::json_as_ll;

void add(Row& row, long long key, const Int& value) {
    if (key == 0) return;
    auto& cell = row[key];
    cell += value;
    if (cell == 0) row.erase(key);
}

std::string state_key(const Row& row) {
    std::string s;
    for (const auto& [l, c] : row) s += std::to_string(l) + ":" + c.get_str() + ";";
    return s;
}

Int imax(const Int& a, const Int& b) { return a < b ? b : a; }

}  // namespace

// solver_budget.resolve_conflicts (Python): a positive cap wins, otherwise the
// environment's AFFINITY_ENGINE_CONFLICTS; a malformed or negative environment
// value is an error rather than a silent zero (audit R5).
long long resolve_conflicts(long long value) {
    long long n = value;
    if (n <= 0) {
        const char* env = std::getenv("AFFINITY_ENGINE_CONFLICTS");
        if (!env || !*env) return 0;
        std::size_t pos = 0;
        try {
            n = std::stoll(env, &pos);
        } catch (const std::exception&) {
            throw std::runtime_error("AFFINITY_ENGINE_CONFLICTS must be an integer");
        }
        if (pos != std::strlen(env))
            throw std::runtime_error("AFFINITY_ENGINE_CONFLICTS must be an integer");
        if (n < 0) throw std::runtime_error("conflict budget must be nonnegative");
    }
    // CaDiCaL reads ``-c`` as a 32-bit conflict limit (a larger value is silently
    // clamped to INT_MAX).  An out-of-range budget from either source is an
    // error rather than a silent wrap/clamp, so the explicit and environment
    // budgets agree (audit F7).
    if (n > std::numeric_limits<int>::max())
        throw std::runtime_error("conflict budget exceeds the solver's supported range");
    return n;
}

// ---- Carry ------------------------------------------------------------------
Carry Carry::from_record(const Json& record) {
    Carry carry;
    carry.cut = json_as_int(record.at("cut"));
    carry.offset = record.at("offset").as_int();
    // Round-trip fidelity (audit A): ``to_json`` writes ``width`` and never
    // ``bracket_only``, so a state decoded from its own encoding must read the
    // explicit ``width`` first.  Only roster records, which carry the bracket
    // width in ``bracket_only`` and omit ``width``, fall back to it.  Reading
    // the bracket flag first silently turned every screened unit interval into
    // an exact value and let the terminal close on an unproven carry.
    const Json* width = record.find("width");
    if (width && !width->is_null()) {
        carry.width = json_as_int(*width);
    } else {
        const Json* bracket = record.find("bracket_only");
        if (bracket && !bracket->is_null()) {
            if (bracket->is_bool()) carry.width = bracket->as_bool() ? 1 : 0;
            else carry.width = json_as_int(*bracket);
        } else {
            carry.width = 0;
        }
    }
    for (const Json& term : record.at("terms").as_array())
        carry.terms[json_as_ll(term.as_array()[0])] = term.as_array()[1].as_int();
    return carry;
}

Carry Carry::from_record_width(const Json& record, int width) {
    Carry carry = from_record(record);
    carry.width = width;
    return carry;
}

Json Carry::to_json() const {
    std::vector<Json> out_terms;
    for (const auto& [lit, coef] : terms)
        out_terms.push_back(Json::array({Json::integer(lit), Json::integer(coef)}));
    return Json::object({{"cut", Json::integer(cut)},
                         {"offset", Json::integer(offset)},
                         {"width", Json::integer(width)},
                         {"terms", Json::array(std::move(out_terms))}});
}

std::string Carry::key() const { return state_key(terms) + "|" + std::to_string(cut) + "/" +
                                        std::to_string(width) + "/" + offset.get_str(); }

// ---- linear algebra ---------------------------------------------------------
Row linear(const std::vector<std::pair<long long, Int>>& terms) {
    Row row;
    for (const auto& [l, c] : terms)
        if (l == 1 || l == -1) add(row, -1, c);
        else if (l == 0) continue;
        else if (l & 1) { add(row, -1, c); add(row, l ^ 1, -c); }
        else add(row, l, c);
    return row;
}

Row linear(const Row& terms) {
    std::vector<std::pair<long long, Int>> pairs(terms.begin(), terms.end());
    return linear(pairs);
}

Int lin_offset(const Row& terms) {
    auto it = terms.find(-1);
    return it == terms.end() ? Int(0) : it->second;
}

std::pair<Int, Int> bounds(const Row& terms) {
    Int off = lin_offset(terms);
    Int lo = off, hi = off;
    for (const auto& [l, c] : terms) {
        if (l == -1) continue;
        if (c < 0) lo += c; else hi += c;
    }
    return {lo, hi};
}

Row delta(const Carry& src, const Carry& dst, const std::vector<Column>& columns) {
    Int den = Int(1) << (dst.cut - src.cut);
    std::vector<std::pair<long long, Int>> terms;
    terms.emplace_back(-1, src.offset - dst.offset * den);
    for (const auto& [l, c] : src.terms) terms.emplace_back(l, c);
    for (const auto& col : columns)
        if (col.w >= src.cut && col.w < dst.cut)
            terms.emplace_back(col.lit, col.coef << (col.w - src.cut));
    for (const auto& [l, c] : dst.terms) terms.emplace_back(l, -c * den);
    return linear(terms);
}

// ---- truth table ------------------------------------------------------------
std::vector<BitVec> table_mask(unsigned n, const std::vector<Pair>& gates,
                               const std::vector<long long>& cut,
                               const std::vector<long long>& literals) {
    const std::size_t rows = std::size_t{1} << cut.size();
    std::map<long long, BitVec> memo;
    memo.emplace(0ll, BitVec(rows));
    for (std::size_t j = 0; j < cut.size(); ++j) {
        BitVec mask(rows);
        for (std::size_t i = 0; i < rows; ++i)
            if ((i >> j) & 1u) mask.set(i, true);
        memo.insert_or_assign(cut[j] >> 1, std::move(mask));
    }
    // Collect the gate nodes in the cone of the row literals, stopping at cut
    // variables and node 0, then evaluate them in increasing (topological) order
    // so deep multiplier chains never recurse.
    std::set<unsigned> needed;
    std::vector<unsigned> stack;
    for (long long literal : literals) stack.push_back(static_cast<unsigned>(literal >> 1));
    while (!stack.empty()) {
        const unsigned v = stack.back();
        stack.pop_back();
        if (v == 0 || memo.count(v) || v <= n) continue;
        if (!needed.insert(v).second) continue;
        for (Lit fanin : gates[v - n - 1]) stack.push_back(fanin >> 1);
    }
    // Evaluate a literal from its node's memo entry, applying the edge polarity.
    auto eval_literal = [&](Lit lit) -> std::optional<BitVec> {
        auto it = memo.find(lit >> 1);
        if (it == memo.end()) return std::nullopt;
        BitVec bits = it->second;
        if (lit & 1u) bits = ~bits;
        return bits;
    };
    for (unsigned v : needed) {
        const Pair& fanins = gates[v - n - 1];
        auto left = eval_literal(fanins[0]);
        auto right = eval_literal(fanins[1]);
        if (!left || !right) {
            if ((fanins[0] >> 1) <= n || (fanins[1] >> 1) <= n)
                throw std::runtime_error("incomplete local cut for the truth table");
            continue;  // fanins will be evaluated before v (topological order)
        }
        *left &= *right;
        memo.emplace(v, std::move(*left));
    }
    // A fanin evaluated after its parent would leave a hole: sort by index.
    for (unsigned v : needed) {
        if (memo.count(v)) continue;
        const Pair& fanins = gates[v - n - 1];
        auto left = eval_literal(fanins[0]);
        auto right = eval_literal(fanins[1]);
        if (!left || !right) throw std::runtime_error("incomplete local cut for the truth table");
        *left &= *right;
        memo.emplace(v, std::move(*left));
    }
    std::vector<BitVec> out;
    out.reserve(literals.size());
    for (long long literal : literals) {
        BitVec bits = memo.at(literal >> 1);
        if (literal & 1) bits = ~bits;
        out.push_back(std::move(bits));
    }
    return out;
}

// ---- Rewriter ---------------------------------------------------------------
namespace {
using Rank = std::tuple<Int, Int, std::size_t, Int>;

Rank rank_of(const Row& row, const Int& threshold, bool lower) {
    auto [lo, hi] = bounds(row);
    Int objective = lower ? imax(Int(0), threshold - lo) : imax(Int(0), hi - threshold + 1);
    Int max_abs = 0;
    for (const auto& [l, c] : row) {
        if (l == -1) continue;
        Int a = c < 0 ? -c : c;
        if (a > max_abs) max_abs = a;
    }
    return {objective, hi - lo, row.size(), max_abs};
}

bool row_less(const Row& a, const Row& b) {
    auto ita = a.begin(), itb = b.begin();
    while (ita != a.end() && itb != b.end()) {
        if (ita->first != itb->first) return ita->first < itb->first;
        if (ita->second != itb->second) return ita->second < itb->second;
        ++ita; ++itb;
    }
    return a.size() < b.size();
}
}  // namespace

namespace {
// True when the rule's row is a local affine identity over its own leaves
// (peel_miter.table over the rule's leaves).  A rule whose leaves do not cut the
// row's cone (an incomplete cut) is not locally verifiable and is not selectable.
bool rule_locally_valid(unsigned n, const std::vector<Pair>& gates, const Rule& rule) {
    std::vector<long long> leaves;
    for (long long p : rule.leaves)
        if (p >= 2) leaves.push_back(p & ~1ll);
    std::sort(leaves.begin(), leaves.end());
    leaves.erase(std::unique(leaves.begin(), leaves.end()), leaves.end());
    if (leaves.empty() || leaves.size() > 8) return false;
    std::vector<long long> literals;
    std::vector<Int> coeffs;
    Int constant = 0;
    for (const auto& [l, c] : rule.row) {
        if (l == -1) { constant += c; continue; }
        literals.push_back(l);
        coeffs.push_back(c);
    }
    std::vector<BitVec> values;
    try {
        values = table_mask(n, gates, leaves, literals);
    } catch (const std::exception&) {
        return false;
    }
    const std::size_t rows = std::size_t{1} << leaves.size();
    for (std::size_t j = 0; j < rows; ++j) {
        Int total = constant;
        for (std::size_t idx = 0; idx < literals.size(); ++idx)
            if (values[idx].test(j)) total += coeffs[idx];
        if (total != 0) return false;
    }
    return true;
}
}  // namespace

Rewriter::Rewriter(const std::vector<Rule>& banks, unsigned n, const std::vector<Pair>* gates)
    : source_(banks) {
    std::set<std::string> seen;
    std::size_t dropped = 0;
    for (std::size_t i = 0; i < source_.size(); ++i) {
        Row terms = linear(source_[i].row);
        if (terms.empty()) continue;
        const std::string signature = state_key(terms);
        if (!seen.insert(signature).second) continue;
        if (gates != nullptr && !rule_locally_valid(n, *gates, source_[i])) { ++dropped; continue; }
        const std::size_t j = rules_.size();
        rules_.emplace_back(i, terms);
        for (const auto& [l, c] : terms)
            if (l != -1) reverse_[l].emplace_back(j, c);
    }
    (void)dropped;
}

std::pair<Row, std::vector<std::pair<long long, Int>>> Rewriter::limit(
    const Row& t, const Int& threshold, bool lower, int width, int depth, int actions,
    const Int& max_scale) const {
    const Row src = t;
    if (std::get<0>(rank_of(src, threshold, lower)) == 0) return {src, {}};
    // A non-positive beam is an empty beam: the Python reference's
    // ``heapq.nsmallest(0, ...)`` returns no states and stops (audit M2).
    if (width <= 0) return {src, {}};

    struct Point { Row row; std::vector<std::pair<long long, Int>> trace; };
    Point best{src, {}};
    std::vector<Point> beam{best};
    std::set<std::string> visited{state_key(src)};

    for (int step = 0; step < depth; ++step) {
        std::map<std::string, Point> found;
        for (const Point& point : beam) {
            const Row& w = point.row;
            std::vector<std::pair<std::size_t, Int>> opts;
            for (const auto& [l, c] : w) {
                auto it = reverse_.find(l);
                if (it == reverse_.end()) continue;
                for (const auto& [j, coef] : it->second) {
                    if (!mpz_divisible_p(c.get_mpz_t(), coef.get_mpz_t())) continue;
                    Int q;
                    mpz_fdiv_q(q.get_mpz_t(), c.get_mpz_t(), coef.get_mpz_t());
                    if (q < 0) q = -q;
                    if (q <= max_scale) opts.emplace_back(j, -c / coef);
                }
            }
            std::vector<std::size_t> order(opts.size());
            std::iota(order.begin(), order.end(), 0u);
            // Deduplicate the (rule id, factor) candidates exactly as Python's
            // set does before selection.
            std::vector<std::pair<std::size_t, Int>> unique_opts(opts);
            std::sort(unique_opts.begin(), unique_opts.end(), [](const auto& a, const auto& b) {
                if (a.first != b.first) return a.first < b.first;
                return a.second < b.second;
            });
            unique_opts.erase(std::unique(unique_opts.begin(), unique_opts.end(),
                                          [](const auto& a, const auto& b) {
                                              return a.first == b.first && a.second == b.second;
                                          }),
                              unique_opts.end());
            opts = std::move(unique_opts);
            std::vector<Int> gains(opts.size());
            for (std::size_t k = 0; k < opts.size(); ++k) {
                const auto& [j, factor] = opts[k];
                Int gain = 0;
                for (const auto& [l, c] : rules_[j].second) {
                    if (l == -1) continue;
                    auto it = w.find(l);
                    const Int cur = it == w.end() ? Int(0) : it->second;
                    const Int after = cur + factor * c;
                    gain += (cur < 0 ? -cur : cur) - (after < 0 ? -after : after);
                }
                gains[k] = std::move(gain);
            }
            order.assign(opts.size(), 0u);
            std::iota(order.begin(), order.end(), 0u);
            std::sort(order.begin(), order.end(), [&](std::size_t ai, std::size_t bi) {
                // Match heapq.nsmallest(..., key=estimate): each action's gain
                // is evaluated once, outside the ordering comparisons.
                if (gains[ai] != gains[bi]) return gains[ai] > gains[bi];
                const auto& a = opts[ai];
                const auto& b = opts[bi];
                if (a.first != b.first) return a.first < b.first;
                return a.second > b.second ? false : (a.second < b.second);
            });
            const std::size_t take = std::min<std::size_t>(actions, order.size());
            for (std::size_t k = 0; k < take; ++k) {
                const auto& [j, factor] = opts[order[k]];
                Row u = w;
                for (const auto& [l, c] : rules_[j].second) add(u, l, factor * c);
                const std::size_t cap = std::max<std::size_t>(src.size() * 2, 16);
                if (u.size() > cap) continue;
                std::string state = state_key(u);
                if (visited.count(state) || found.count(state)) continue;
                Point child{u, point.trace};
                child.trace.emplace_back(static_cast<long long>(rules_[j].first), factor);
                found.emplace(state, std::move(child));
            }
        }
        if (found.empty()) break;
        struct RankedPoint {
            Rank rank;
            Point* point;
        };
        std::vector<RankedPoint> items;
        items.reserve(found.size());
        // Python's heapq.nsmallest(..., key=...) evaluates each state's rank
        // once.  Repeating bounds/GMP arithmetic in every comparison dominates
        // large beams without changing the ordering key.
        for (auto& entry : found)
            items.push_back({rank_of(entry.second.row, threshold, lower), &entry.second});
        std::sort(items.begin(), items.end(), [](const RankedPoint& a, const RankedPoint& b) {
            if (a.rank != b.rank) return a.rank < b.rank;
            return row_less(a.point->row, b.point->row);
        });
        const std::size_t keep = std::min<std::size_t>(static_cast<std::size_t>(width), items.size());
        beam.clear();
        for (std::size_t k = 0; k < keep; ++k) beam.push_back(*items[k].point);
        if (beam.empty()) break;
        for (const Point& point : beam) visited.insert(state_key(point.row));
        if (rank_of(beam[0].row, threshold, lower) < rank_of(best.row, threshold, lower))
            best = beam[0];
        if (std::get<0>(rank_of(best.row, threshold, lower)) == 0) break;
    }
    return {best.row, best.trace};
}

void Rewriter::recheck(unsigned n, const std::vector<Pair>& gates, const Row& start,
                       const Row& final,
                       const std::vector<std::pair<long long, Int>>& steps) const {
    Row now = start;
    for (const auto& [ix, factor] : steps) {
        const Rule& rule = source_.at(static_cast<std::size_t>(ix));
        std::vector<long long> leaves;
        for (long long p : rule.leaves)
            if (p >= 2) leaves.push_back(p & ~1ll);
        std::sort(leaves.begin(), leaves.end());
        leaves.erase(std::unique(leaves.begin(), leaves.end()), leaves.end());
        if (leaves.size() > 8) throw std::runtime_error("Local certificate too large");
        std::vector<long long> literals;
        std::vector<Int> coeffs;
        Int constant = 0;
        for (const auto& [l, c] : rule.row) {
            if (l == -1) { constant += c; continue; }
            literals.push_back(l);
            coeffs.push_back(c);
        }
        const auto values = table_mask(n, gates, leaves, literals);
        const std::size_t rows = std::size_t{1} << leaves.size();
        for (std::size_t j = 0; j < rows; ++j) {
            Int total = constant;
            for (std::size_t idx = 0; idx < literals.size(); ++idx)
                if (values[idx].test(j)) total += coeffs[idx];
            if (total != 0)
                throw std::runtime_error("Incorrect proposed local affine identity: rule " +
                                         std::to_string(ix) + " leaves " +
                                         std::to_string(leaves.size()));
        }
        for (const auto& [l, c] : linear(rule.row)) add(now, l, factor * c);
    }
    Row clean;
    for (const auto& [l, c] : now)
        if (c != 0) clean[l] = c;
    if (clean != final) throw std::runtime_error("Linear search replay mismatch");
}

// ---- span (carry_edges.Rewriter.span) ---------------------------------------
namespace {

mpz_class lcm_int(const mpz_class& a, const mpz_class& b) {
    if (a == 0 || b == 0) return 0;
    mpz_class g;
    mpz_gcd(g.get_mpz_t(), a.get_mpz_t(), b.get_mpz_t());
    return (a / g) * b;
}

mpz_class floordiv(const mpz_class& a, const mpz_class& b) {
    mpz_class q;
    mpz_fdiv_q(q.get_mpz_t(), a.get_mpz_t(), b.get_mpz_t());
    return q;
}

// ``Fraction(float(c)).limit_denominator(16)``: the reference rounds each
// continuous LP coefficient to the nearest rational whose denominator is at
// most 16 before the integer replay.  The input ``value`` is the *exact* binary
// value of the double (``mpq_class`` of a double is exact), and this is CPython's
// continued-fraction walk over it, including the final tie-break between the two
// convergent bounds.
mpq_class limit_denominator(const mpq_class& value, long max_denominator) {
    if (value.get_den() <= max_denominator) return value;
    mpz_class p0 = 0, q0 = 1, p1 = 1, q1 = 0;
    mpz_class n = value.get_num(), d = value.get_den();
    const mpz_class bound(max_denominator);
    while (true) {
        const mpz_class a = floordiv(n, d);
        const mpz_class q2 = q0 + a * q1;
        if (q2 > bound) break;
        const mpz_class p2 = p0 + a * p1;
        p0 = p1;
        q0 = q1;
        p1 = p2;
        q1 = q2;
        const mpz_class nd = n - a * d;
        n = d;
        d = nd;
    }
    const mpz_class k = floordiv(bound - q0, q1);
    const mpq_class bound1(p0 + k * p1, q0 + k * q1);
    const mpq_class bound2(p1, q1);
    mpq_class dist1 = bound1 - value;
    if (dist1 < 0) dist1 = -dist1;
    mpq_class dist2 = bound2 - value;
    if (dist2 < 0) dist2 = -dist2;
    return dist2 <= dist1 ? bound2 : bound1;
}

// RAII for the HiGHS C handle (never leaks on the early-return paths).
struct HighsHandle {
    void* raw;
    HighsHandle() : raw(Highs_create()) {}
    ~HighsHandle() { if (raw) Highs_destroy(raw); }
    HighsHandle(const HighsHandle&) = delete;
    HighsHandle& operator=(const HighsHandle&) = delete;
};

}  // namespace

// Solve ``M lambda = target`` exactly over the rationals (the LP-free port of
// Python's ``linprog`` span).  A Gaussian basis of the rule vectors, keyed by
// each vector's *smallest* literal, keeps the reduced vectors triangular: every
// elimination step strictly raises the working leading literal, so the process
// terminates and can never ping-pong between two rules (the previous greedy
// "highest node first" pivot reintroduced an eliminated literal forever and, on
// the same input, returned no solution at all; audit R2).  The basis is sparse —
// only rules touching a working literal are reduced — so it stays cheap on the
// large real banks.  When the fitted row is not an exact combination the initial
// row is kept and the unmatched literals fall through to the residual (Python's
// ±identity fallback, carry_edges.py:265-294).
std::optional<Rewriter::SpanResult> Rewriter::span(unsigned n, const std::vector<Pair>& gates,
                                                   const Row& initial, const Row& reduced) const {
    std::vector<std::pair<long long, Int>> terms;
    for (const auto& [l, c] : reduced) terms.emplace_back(l, c);
    for (const auto& [l, c] : initial) terms.emplace_back(l, -c);
    Row difference = linear(terms);
    if (difference.empty()) return SpanResult{reduced, Int(1), {}};
    if (rules_.empty()) return std::nullopt;

    using QRow = std::map<long long, mpq_class>;
    auto is_less = [](long long a, long long b) {
        return std::make_pair(a >> 1, a) < std::make_pair(b >> 1, b);
    };
    auto leading = [&](const QRow& row) -> long long {
        long long best = 0;
        bool have = false;
        for (const auto& [l, c] : row) {
            if (c == 0 || (have && !is_less(l, best))) continue;
            best = l;
            have = true;
        }
        return have ? best : 0;
    };
    auto to_q = [](const Row& row) {
        QRow q;
        for (const auto& [l, c] : row) q.emplace(l, mpq_class(c.get_str()));
        return q;
    };

    // Insert every rule into the triangular basis (redundant rules reduce to
    // nothing and are dropped); each vector remembers its rule combination.
    std::map<long long, std::pair<QRow, std::map<std::size_t, mpq_class>>> basis;
    for (std::size_t j = 0; j < rules_.size(); ++j) {
        QRow vec = to_q(rules_[j].second);
        std::map<std::size_t, mpq_class> combo;
        combo[j] = mpq_class(1);
        while (true) {
            const long long lead = leading(vec);
            if (lead == 0) break;
            auto it = basis.find(lead);
            if (it == basis.end()) {
                basis.emplace(lead, std::make_pair(std::move(vec), std::move(combo)));
                break;
            }
            const QRow& bv = it->second.first;
            const auto& bc = it->second.second;
            const mpq_class factor = vec.at(lead) / bv.at(lead);
            for (const auto& [l, c] : bv) {
                auto& cell = vec[l];
                cell -= factor * c;
                if (cell == 0) vec.erase(l);
            }
            for (const auto& [j2, f] : bc) {
                auto& cell = combo[j2];
                cell -= factor * f;
                if (cell == 0) combo.erase(j2);
            }
        }
    }

    // Express the difference in the basis.  A leading literal with no basis
    // vector means the proposed operand sum is not an exact affine combination:
    // keep the initial row for the residual fallback.
    // A rule that is linearly dependent on an earlier one (a rule inserted last
    // with the same leading literal) reduces to zero and is dropped from the
    // basis, so the triangular solve can lose the representation that expresses
    // the difference (audit F4).  ``match_single`` recovers the case where the
    // difference is exactly a rational multiple of one selectable rule.
    // ``proportional``: the exact rational factor ``c`` with ``diff == c * rule_j``
    // (both directions), or nullopt.  The caller iterates *all* rules instead of
    // stopping at the first proportional one, so a rule whose common denominator
    // exceeds 16 no longer hides a later rule that expresses ``diff`` with a
    // denominator in range (audit G4).
    auto proportional = [&](const Row& diff, std::size_t j) -> std::optional<mpq_class> {
        const Row& rule = rules_[j].second;
        long long pivot = 0;
        for (const auto& [l, c] : rule)
            if (c != 0) { pivot = l; break; }
        if (pivot == 0) return std::nullopt;
        const auto pit = diff.find(pivot);
        if (pit == diff.end() || pit->second == 0) return std::nullopt;
        const mpq_class ratio =
            mpq_class(pit->second.get_str()) / mpq_class(rule.at(pivot).get_str());
        for (const auto& [l, c] : diff) {
            const auto r = rule.find(l);
            const mpq_class rv =
                r == rule.end() ? mpq_class(0) : mpq_class(r->second.get_str());
            if (mpq_class(c.get_str()) != ratio * rv) return std::nullopt;
        }
        for (const auto& [l, c] : rule) {
            if (c == 0) continue;
            const auto dd = diff.find(l);
            const mpq_class dv =
                dd == diff.end() ? mpq_class(0) : mpq_class(dd->second.get_str());
            if (dv != ratio * mpq_class(c.get_str())) return std::nullopt;
        }
        return ratio;
    };

    // Common denominator of the rational rule factors (Python's ``scale``) and
    // the integer replay of the resulting trace.
    auto finalize = [&](std::map<std::size_t, mpq_class> lambda)
        -> std::optional<SpanResult> {
        mpz_class scale = 1;
        for (const auto& [j, factor] : lambda) {
            (void)j;
            if (factor == 0) continue;
            mpz_class den = factor.get_den();
            mpz_class g;
            mpz_gcd(g.get_mpz_t(), scale.get_mpz_t(), den.get_mpz_t());
            scale = (scale / g) * den;
        }
        if (scale > 16) return std::nullopt;
        std::vector<std::pair<long long, Int>> steps;
        for (const auto& [j, factor] : lambda) {
            if (factor == 0) continue;
            const mpq_class scaled = factor * mpq_class(scale.get_str());
            mpz_class value = scaled.get_num() / scaled.get_den();
            steps.emplace_back(static_cast<long long>(rules_[j].first), Int(value));
        }
        Row start = initial;
        for (auto& [l, c] : start) c *= scale;
        Row end = start;
        for (const auto& [bank, factor] : steps) {
            for (const auto& [l, c] : linear(source_.at(static_cast<std::size_t>(bank)).row))
                add(end, l, factor * c);
        }
        for (const auto& [l, c] : end)
            if (!mpz_divisible_p(c.get_mpz_t(), scale.get_mpz_t())) return std::nullopt;
        Row clean;
        for (const auto& [l, c] : end)
            if (c != 0) clean[l] = c;
        try {
            recheck(n, gates, start, clean, steps);
        } catch (const std::exception&) {
            return std::nullopt;
        }
        Row rewritten;
        for (const auto& [l, c] : clean) rewritten[l] = c / scale;
        return SpanResult{std::move(rewritten), Int(scale), std::move(steps)};
    };

    // Bounded combination search.  A difference that is a small integer
    // combination of correlated rules (e.g. two bridge rules summing to the
    // direct rule) is neither a single proportional match nor always reachable
    // through the triangular basis (a dependent rule that reduces to zero
    // changes the representation and can force a denominator above 16).  The
    // DFS only runs over the rules that touch the difference's support, at most
    // 16 of them and depth 3, so it stays cheap on the large real banks; every
    // candidate is validated by ``finalize``'s integer replay (audit G4).
    auto try_combinations = [&](const Row& diff) -> std::optional<SpanResult> {
        if (diff.empty()) return std::nullopt;
        std::vector<std::size_t> relevant;
        for (std::size_t j = 0; j < rules_.size(); ++j)
            for (const auto& [l, c] : rules_[j].second)
                if (c != 0 && diff.count(l)) { relevant.push_back(j); break; }
        if (relevant.empty() || relevant.size() > 16) return std::nullopt;
        std::size_t nodes = 0;
        std::function<std::optional<SpanResult>(const QRow&, std::map<std::size_t, mpq_class>, int)>
            dfs = [&](const QRow& cur, std::map<std::size_t, mpq_class> combo,
                      int depth) -> std::optional<SpanResult> {
            if (nodes > 200000) return std::nullopt;
            if (cur.empty() || leading(cur) == 0) return finalize(combo);
            if (depth == 0) return std::nullopt;
            const long long lead = leading(cur);
            for (std::size_t j : relevant) {
                const Row& rule = rules_[j].second;
                const auto pit = rule.find(lead);
                if (pit == rule.end() || pit->second == 0) continue;
                const mpq_class factor =
                    cur.at(lead) / mpq_class(pit->second.get_str());
                QRow next = cur;
                for (const auto& [l, c] : rule) {
                    auto& cell = next[l];
                    cell -= factor * mpq_class(c.get_str());
                    if (cell == 0) next.erase(l);
                }
                ++nodes;
                auto next_combo = combo;
                auto& cell = next_combo[j];
                cell += factor;
                if (cell == 0) next_combo.erase(j);
                if (auto res = dfs(next, std::move(next_combo), depth - 1)) return res;
            }
            return std::nullopt;
        };
        std::map<std::size_t, mpq_class> combo;
        return dfs(to_q(diff), std::move(combo), 3);
    };

    // LP fallback (the reference's second ``linprog``, carry_edges.py:264-275).
    // When the exact triangular/proportional/DFS solves cannot express the
    // difference -- some part of the proposed operand sum is genuinely outside
    // the rules' span -- the reference relaxes the equality with an identity
    // slack and minimizes the L1 residual over the *full* rule matrix, then
    // rounds every coefficient to a rational with denominator at most 16 and
    // replays it exactly (``finalize``).  Reproducing this continuous solve is
    // what turns the radix carry edges from an un-reduced pinned row back into
    // the reference's small reduced row; the local-identity replay in
    // ``finalize`` still guarantees the rewrite is an equivalent row.
    auto relaxed_lp = [&]() -> std::optional<SpanResult> {
        const std::size_t count = rules_.size();
        if (count == 0) return std::nullopt;
        std::set<long long> litset;
        std::map<long long, std::vector<std::pair<std::size_t, Int>>> by_lit;
        for (const auto& [l, c] : difference) litset.insert(l);
        for (std::size_t j = 0; j < count; ++j)
            for (const auto& [l, c] : rules_[j].second) {
                by_lit[l].emplace_back(j, c);
                litset.insert(l);
            }
        std::vector<long long> literals(litset.begin(), litset.end());
        const HighsInt L = static_cast<HighsInt>(literals.size());
        if (L == 0) return std::nullopt;
        const HighsInt ncol = static_cast<HighsInt>(2 * count) + 2 * L;
        // A_eq rowwise: rows are the literals; columns are
        // [lambda+ | lambda- | slack+ | slack-].
        std::vector<HighsInt> a_start(static_cast<std::size_t>(L) + 1, 0);
        std::vector<HighsInt> a_index;
        std::vector<double> a_value;
        std::vector<double> row_lower(static_cast<std::size_t>(L));
        std::vector<double> row_upper(static_cast<std::size_t>(L));
        for (HighsInt i = 0; i < L; ++i) {
            const long long lit = literals[static_cast<std::size_t>(i)];
            const auto it = difference.find(lit);
            const double rhs = it == difference.end() ? 0.0 : it->second.get_d();
            row_lower[i] = rhs;
            row_upper[i] = rhs;
            const auto entries = by_lit.find(lit);
            if (entries != by_lit.end())
                for (const auto& [j, c] : entries->second) {
                    a_index.push_back(static_cast<HighsInt>(j));
                    a_value.push_back(c.get_d());
                    a_index.push_back(static_cast<HighsInt>(count + j));
                    a_value.push_back(-c.get_d());
                }
            a_index.push_back(2 * static_cast<HighsInt>(count) + i);
            a_value.push_back(1.0);
            a_index.push_back(2 * static_cast<HighsInt>(count) + L + i);
            a_value.push_back(-1.0);
            a_start[static_cast<std::size_t>(i) + 1] = static_cast<HighsInt>(a_index.size());
        }
        std::vector<double> cost(static_cast<std::size_t>(ncol), 1.0);
        // The residual slack dominates; the rule coefficients carry a small
        // penalty so that among choices with the same L1 residual the one that
        // moves the fewest rules wins (the reference's ``linprog`` tie-break
        // toward a minimal trace).  The penalty is kept above the solver's
        // feasibility tolerance so the tie is resolved deterministically.
        for (std::size_t j = 0; j < 2 * count; ++j) cost[j] = 1e-3;
        std::vector<double> col_lower(static_cast<std::size_t>(ncol), 0.0);
        std::vector<double> col_upper(static_cast<std::size_t>(ncol), 1e30);
        HighsHandle handle;
        if (handle.raw == nullptr) return std::nullopt;
        void* h = handle.raw;
        Highs_setBoolOptionValue(h, "output_flag", 0);
        Highs_setBoolOptionValue(h, "log_to_console", 0);
        Highs_setStringOptionValue(h, "presolve", "on");
        Highs_setDoubleOptionValue(h, "time_limit", 15.0);
        const HighsInt pass = Highs_passLp(
            h, ncol, L, static_cast<HighsInt>(a_value.size()), kHighsMatrixFormatRowwise,
            kHighsObjSenseMinimize, 0.0, cost.data(), col_lower.data(), col_upper.data(),
            row_lower.data(), row_upper.data(), a_start.data(), a_index.data(), a_value.data());
        if (pass == kHighsStatusError) return std::nullopt;
        Highs_run(h);
        if (Highs_getModelStatus(h) != kHighsModelStatusOptimal) return std::nullopt;
        std::vector<double> x(static_cast<std::size_t>(ncol));
        Highs_getSolution(h, x.data(), nullptr, nullptr, nullptr);
        std::map<std::size_t, mpq_class> lam;
        for (std::size_t j = 0; j < count; ++j) {
            const double v = x[j] - x[count + j];
            if (v == 0.0) continue;
            const mpq_class w = limit_denominator(mpq_class(v), 16);
            if (w != 0) lam[j] = w;
        }
        if (lam.empty()) return std::nullopt;
        return finalize(std::move(lam));
    };

    // Express the difference in the triangular basis.  A leading literal with no
    // basis vector means the triangular representation is incomplete.
    QRow d = to_q(difference);
    std::map<std::size_t, mpq_class> lambda;
    bool expressible = true;
    while (true) {
        const long long lead = leading(d);
        if (lead == 0) break;
        auto it = basis.find(lead);
        if (it == basis.end()) { expressible = false; break; }
        const QRow& bv = it->second.first;
        const auto& bc = it->second.second;
        const mpq_class factor = d.at(lead) / bv.at(lead);
        for (const auto& [l, c] : bv) {
            auto& cell = d[l];
            cell -= factor * c;
            if (cell == 0) d.erase(l);
        }
        for (const auto& [j, f] : bc) {
            auto& cell = lambda[j];
            cell += factor * f;
            if (cell == 0) lambda.erase(j);
        }
    }

    std::optional<SpanResult> solution;
    if (expressible) solution = finalize(lambda);
    // Try every single proportional rule (not only the first): a first match
    // whose denominator exceeds 16 must not hide a later rule that expresses the
    // difference exactly (audit G4).
    if (!solution) {
        for (std::size_t j = 0; j < rules_.size() && !solution; ++j)
            if (auto ratio = proportional(difference, j)) {
                std::map<std::size_t, mpq_class> lam;
                lam[j] = *ratio;
                solution = finalize(lam);
            }
    }
    if (!solution) solution = try_combinations(difference);
    if (solution) return solution;
    if (!expressible) {
        // Never fall back to the un-reduced ``initial`` row: reproduce the
        // reference's relaxed LP so the edge carries the small reduced row.
        if (auto relaxed = relaxed_lp()) return relaxed;
        return SpanResult{initial, Int(1), {}};
    }
    return std::nullopt;
}

// ---- pack -------------------------------------------------------------------
PackResult pack(Builder& b, const std::vector<std::pair<int, long long>>& terms, int width) {
    std::vector<std::pair<int, long long>> actual = terms;
    std::vector<std::array<long long, 6>> seq;
    std::vector<std::vector<long long>> heap(static_cast<std::size_t>(width) + 1);
    for (const auto& [c, l] : terms)
        if (l) heap[static_cast<std::size_t>(c)].push_back(l);
    auto step = [&](int c, long long x, long long y, long long z) {
        auto [s, k] = b.full_adder(x, y, z);
        for (long long value : {x, y, z}) {
            if (!value) continue;
            auto it = std::find(actual.begin(), actual.end(), std::make_pair(c, value));
            if (it != actual.end()) actual.erase(it);
        }
        actual.insert(actual.begin(), {c + 1, k});
        actual.insert(actual.begin(), {c, s});
        seq.push_back({c, x, y, z, s, k});
        return std::pair<long long, long long>{s, k};
    };
    for (int c = 0; c < width; ++c) {
        auto& h = heap[static_cast<std::size_t>(c)];
        while (h.size() > 2) {
            long long x = h.back(); h.pop_back();
            long long y = h.back(); h.pop_back();
            long long z = h.back(); h.pop_back();
            auto [sm, cr] = step(c, x, y, z);
            if (sm) h.push_back(sm);
            if (cr) heap[static_cast<std::size_t>(c) + 1].push_back(cr);
        }
    }
    std::vector<long long> bits;
    long long ca = 0;
    for (int c = 0; c < width; ++c) {
        auto& h = heap[static_cast<std::size_t>(c)];
        long long x = h.empty() ? 0 : h[0];
        long long y = h.size() > 1 ? h[1] : 0;
        auto [sm, carry] = step(c, x, y, ca);
        ca = carry;
        bits.push_back(sm);
    }
    if (ca != 0 || !heap[static_cast<std::size_t>(width)].empty())
        throw std::runtime_error("pack carry did not vanish");
    PackResult out;
    out.initial = terms;
    out.final = std::move(actual);
    out.bits = std::move(bits);
    out.seq = std::move(seq);
    return out;
}

// ---- local threshold --------------------------------------------------------
ThresholdQuery local_threshold(unsigned n, const std::vector<Pair>& gates, const Row& a,
                               const Int& T, bool lower, std::optional<Builder*> b) {
    Builder local(n);
    Builder* builder;
    if (b.has_value()) builder = *b;
    else { local.set_gates_with_canon(gates); builder = &local; }
    Int off = lin_offset(a);
    std::vector<std::pair<int, long long>> tokens;
    for (const auto& [l, c] : a) {
        if (l == -1) continue;
        long long lit = l;
        Int coef = c;
        if (coef < 0) { off += coef; lit ^= 1; coef = -coef; }
        if (coef == 0) continue;
        const std::size_t bits = mpz_sizeinbase(coef.get_mpz_t(), 2);
        for (std::size_t k = 0; k < bits; ++k)
            if (mpz_tstbit(coef.get_mpz_t(), k)) tokens.emplace_back(static_cast<int>(k), lit);
    }
    std::sort(tokens.begin(), tokens.end());
    Int token_sum = 0;
    for (const auto& [k, l] : tokens) token_sum += Int(1) << k;
    const std::size_t width =
        std::max<std::size_t>(1, mpz_sizeinbase(token_sum.get_mpz_t(), 2) + 1);
    PackResult z = pack(*builder, tokens, static_cast<int>(width));
    Int at = T - off;
    long long less;
    if (at <= 0) less = 0;
    else if (at >= (Int(1) << static_cast<unsigned long>(width))) less = 1;
    else {
        long long eq = 1;
        less = 0;
        for (int k = static_cast<int>(width) - 1; k >= 0; --k) {
            const bool t = mpz_tstbit(at.get_mpz_t(), k);
            long long bit = z.bits[static_cast<std::size_t>(k)];
            if (t) less = builder->lor(less, builder->land(eq, bit ^ 1));
            eq = builder->land(eq, bit ^ (t ? 0 : 1));
        }
    }
    ThresholdQuery query;
    query.pack_result = std::move(z);
    query.root = lower ? less : less ^ 1;
    query.threshold = at;
    query.offset = off;
    query.lower = lower;
    query.claim = T;
    return query;
}

Json ThresholdQuery::to_json() const {
    std::vector<Json> initial, final, bits_json, seq_json;
    for (const auto& [c, l] : pack_result.initial) initial.push_back(Json::array({Json::integer(c), Json::integer(l)}));
    for (const auto& [c, l] : pack_result.final) final.push_back(Json::array({Json::integer(c), Json::integer(l)}));
    for (long long l : pack_result.bits) bits_json.push_back(Json::integer(l));
    for (const auto& row : pack_result.seq)
        seq_json.push_back(Json::array({Json::integer(row[0]), Json::integer(row[1]),
                                        Json::integer(row[2]), Json::integer(row[3]),
                                        Json::integer(row[4]), Json::integer(row[5])}));
    return Json::object(
        {{"pack", Json::object({{"initial", Json::array(std::move(initial))},
                                {"final", Json::array(std::move(final))},
                                {"bits", Json::array(std::move(bits_json))},
                                {"seq", Json::array(std::move(seq_json))}})},
         {"root", Json::integer(root)},
         {"threshold", Json::integer(threshold)},
         {"offset", Json::integer(offset)},
         {"side", Json::string(lower ? "lower" : "upper")},
         {"claims", Json::string(std::string("value ") + (lower ? ">= " : "< ") +
                                 claim.get_str())}});
}

// ---- edge range -------------------------------------------------------------
EdgeRange edge_range(const Carry& source, const Carry& dest, const std::vector<Column>& columns) {
    EdgeRange r;
    r.target = delta(source, dest, columns);
    r.denominator = Int(1) << (dest.cut - source.cut);
    r.limit = Int(dest.width + 1) * r.denominator - source.width;
    auto [lo, hi] = bounds(r.target);
    r.lower = lo;
    r.upper = hi;
    r.arithmetic_lower = lo >= 0;
    r.arithmetic_upper = hi < r.limit;
    return r;
}

// ---- sampling ---------------------------------------------------------------
std::vector<mpz_class> special_vectors(unsigned n) {
    std::vector<mpz_class> out;
    mpz_class all = (mpz_class(1) << n) - 1;
    out.push_back(0);
    out.push_back(all);
    for (unsigned i = 0; i < n; ++i) out.push_back(mpz_class(1) << i);
    for (unsigned i = 0; i < n; ++i) {
        mpz_class cleared = all;
        mpz_class mask = mpz_class(1) << i;
        mpz_xor(cleared.get_mpz_t(), cleared.get_mpz_t(), mask.get_mpz_t());
        out.push_back(cleared);
    }
    return out;
}

std::vector<mpz_class> make_random_points(unsigned n, int dim, unsigned long seed) {
    std::vector<mpz_class> out;
    out.reserve(static_cast<std::size_t>(std::max(dim, 0)));
    PyRandom rng(seed);
    for (int i = 0; i < dim; ++i) out.push_back(rng.getrandbits_mpz(n));
    return out;
}

std::vector<mpz_class> make_points(unsigned n, int dim, unsigned long seed) {
    std::vector<mpz_class> out;
    const std::vector<mpz_class> special = special_vectors(n);
    // CPython ``random.Random(seed).getrandbits(n)``; the sample vectors are
    // now byte-reproducible across the two languages (M5 P2.1 differential).
    PyRandom rng(seed);
    auto draw = [&]() -> mpz_class { return rng.getrandbits_mpz(n); };
    if (static_cast<int>(special.size()) >= dim) {
        for (int i = 0; i < dim; ++i) out.push_back(draw());
        return out;
    }
    out = special;
    for (int i = static_cast<int>(special.size()); i < dim; ++i) out.push_back(draw());
    return out;
}

// ---- cofactor ---------------------------------------------------------------
CoFactor build_cofactor(unsigned n, const std::vector<Pair>& gates,
                        const std::vector<Lit>& outputs,
                        const std::map<unsigned, int>& pi_values) {
    Builder builder(n);
    builder.set_gates_with_canon(gates);
    auto resolve = [&](Lit lit, const std::map<unsigned, Lit>& built) -> Lit {
        const unsigned head = lit >> 1;
        if (head == 0) return lit;
        if (head <= n) {
            auto it = pi_values.find(head - 1);
            if (it == pi_values.end()) return lit;
            return static_cast<Lit>((it->second ? 1 : 0) ^ (lit & 1));
        }
        return built.at(head) ^ (lit & 1);
    };
    std::map<unsigned, Lit> built;
    for (std::size_t index = 0; index < gates.size(); ++index) {
        const unsigned node = n + 1 + static_cast<unsigned>(index);
        built[node] = builder.land(resolve(gates[index][0], built), resolve(gates[index][1], built));
    }
    CoFactor cof;
    cof.outputs.reserve(outputs.size());
    for (Lit out : outputs) cof.outputs.push_back(resolve(out, built));
    cof.gates = builder.gates();
    return cof;
}

TransferQuery build_query(unsigned n, const std::vector<Pair>& gates, Lit orig_po, Lit cof_po,
                          const std::map<unsigned, int>& pi_values) {
    Builder b(n);
    b.set_gates_with_canon(gates);
    std::vector<Lit> good_lits;
    for (const auto& [p, value] : pi_values)
        good_lits.push_back((2u * (p + 1)) ^ (value ? 0u : 1u));
    TransferQuery query;
    query.good_lits = good_lits;
    Lit good;
    if (good_lits.size() == 1) {
        good = good_lits[0];
    } else {
        Lit acc = good_lits.back();
        for (auto it = good_lits.rbegin() + 1; it != good_lits.rend(); ++it) {
            Lit node = b.land(*it, acc);
            query.good_chain.push_back({node, *it, acc});
            acc = node;
        }
        good = acc;
        std::reverse(query.good_chain.begin(), query.good_chain.end());
    }
    query.good = good;
    query.p = b.land(orig_po, cof_po ^ 1);
    query.q = b.land(orig_po ^ 1, cof_po);
    query.xor_ = b.lor(query.p, query.q);
    query.root = b.land(good, query.xor_);
    query.orig_po = orig_po;
    query.cof_po = cof_po;
    return query;
}

// ---- terminal selection -----------------------------------------------------
TerminalSelection select_terminal(const Carry& product, const std::vector<Carry>& exact_states,
                                  int window) {
    std::vector<Carry> exact;
    for (const Carry& state : exact_states)
        if (state.cut <= product.cut && state.width == 0) exact.push_back(state);
    TerminalSelection selection;
    std::vector<Carry> candidates;
    for (const Carry& state : exact)
        if (product.cut - state.cut < window) candidates.push_back(state);
    // Python's ``sorted(..., key=lambda r: -r['cut'])[:3]`` is a *stable* sort:
    // for equal cuts the original insertion order is preserved (audit R8).
    std::stable_sort(candidates.begin(), candidates.end(),
                     [](const Carry& a, const Carry& b) { return a.cut > b.cut; });
    if (candidates.size() > 3) candidates.resize(3);
    if (exact.empty()) selection.reason = "no_certified_exact_terminal_carry";
    else if (candidates.empty()) selection.reason = "no_exact_carry_in_terminal_window";
    if (!exact.empty()) {
        int highest = exact[0].cut;
        for (const Carry& state : exact) highest = std::max(highest, state.cut);
        selection.highest_exact_cut = highest;
    }
    selection.candidates = std::move(candidates);
    return selection;
}

// ---- frontier artefacts -----------------------------------------------------
Rule parse_rule(const Json& object) {
    Rule rule;
    for (const Json& pair : object.at("row").as_array())
        rule.row.emplace_back(json_as_ll(pair.as_array()[0]), pair.as_array()[1].as_int());
    for (const Json& leaf : object.at("leaves").as_array())
        rule.leaves.push_back(json_as_ll(leaf));
    return rule;
}

std::vector<Rule> load_affine_banks(const std::filesystem::path& frontier) {
    std::vector<Rule> rules;
    for (const char* name : {"affine.jsonl", "affine-four.jsonl"}) {
        const std::filesystem::path path = frontier / name;
        if (!std::filesystem::exists(path)) continue;
        std::istringstream stream(read_file(path));
        std::string line;
        while (std::getline(stream, line)) {
            if (line.find_first_not_of(" \t\r\n") == std::string::npos) continue;
            rules.push_back(parse_rule(parse_json(line)));
        }
    }
    return rules;
}

std::vector<Column> load_weighted_frontier(const std::filesystem::path& frontier) {
    const Json doc = parse_json(read_file(frontier / "weighted-frontiers.json"));
    std::vector<Column> columns;
    // Range-check every integer at the boundary: a 2^32 offset in the column
    // index or a literal that does not fit a machine word was silently
    // truncated before (audit R3); a literal above the AIG literal type then
    // narrowed to a different wire (audit F5).
    for (const Json& item : doc.at("after").as_array()) {
        const int w = json_as_int(item.as_array()[0]);
        const long long lit = json_as_ll(item.as_array()[1]);
        if (lit < 0 || static_cast<unsigned long long>(lit) >
                           static_cast<unsigned long long>(std::numeric_limits<unsigned>::max()))
            throw std::runtime_error("weighted frontier literal outside the AIG literal range");
        columns.push_back({w, lit, item.as_array()[2].as_int()});
    }
    return columns;
}

// ---- pretty JSON ------------------------------------------------------------
namespace {
void emit(const Json& value, std::ostringstream& os, int level) {
    const std::string pad(static_cast<std::size_t>(level) * 2, ' ');
    const std::string pad_inner(static_cast<std::size_t>(level + 1) * 2, ' ');
    switch (value.kind()) {
        case Json::Kind::Null: os << "null"; break;
        case Json::Kind::Bool: os << (value.as_bool() ? "true" : "false"); break;
        case Json::Kind::Int: os << value.as_int().get_str(); break;
        case Json::Kind::Real:
            os << (value.real_literal().empty() ? value.as_real().get_str() : value.real_literal());
            break;
        case Json::Kind::String: os << Json::string(value.as_string()).canonical_dump(); break;
        case Json::Kind::Array: {
            const auto& items = value.as_array();
            if (items.empty()) { os << "[]"; break; }
            os << "[\n";
            for (std::size_t i = 0; i < items.size(); ++i) {
                os << pad_inner;
                emit(items[i], os, level + 1);
                if (i + 1 < items.size()) os << ',';
                os << '\n';
            }
            os << pad << ']';
            break;
        }
        case Json::Kind::Object: {
            std::vector<std::pair<std::string, const Json*>> members;
            for (const auto& [k, v] : value.members()) members.emplace_back(k, &v);
            std::sort(members.begin(), members.end(),
                      [](const auto& a, const auto& b) { return a.first < b.first; });
            if (members.empty()) { os << "{}"; break; }
            os << "{\n";
            for (std::size_t i = 0; i < members.size(); ++i) {
                os << pad_inner << Json::string(members[i].first).canonical_dump() << ": ";
                emit(*members[i].second, os, level + 1);
                if (i + 1 < members.size()) os << ',';
                os << '\n';
            }
            os << pad << '}';
            break;
        }
    }
}
}  // namespace

std::string pretty_json(const Json& value) {
    std::ostringstream os;
    emit(value, os, 0);
    return os.str();
}

void save_json(const std::filesystem::path& path, const Json& value) {
    write_file(path, pretty_json(value) + "\n");
}

}  // namespace affinity_engine::detail::search
