#include "affinity_engine/detail/affine.hpp"

#include <algorithm>
#include <functional>
#include <iterator>
#include <numeric>
#include <optional>
#include <random>
#include <stdexcept>
#include <unordered_map>
#include <unordered_set>

namespace affinity_engine::detail::affine {
namespace {
template <class M, class K, class V>
void add(M& map, K key, const V& value) {
    auto& cell = map[key];
    cell += value;
    if (cell == 0) map.erase(key);
}
}  // namespace

void add_literal(Row& r, Lit l, const Integer& c) {
    if (l & 1) add(r, -1, c);
    if (l > 1) add(r, int(node(l)), (l & 1) ? -c : c);
}

Integer bit_weight(unsigned bit) {
    Integer v = 1;
    mpz_mul_2exp(v.get_mpz_t(), v.get_mpz_t(), bit);
    return v;
}

Row weighted_cut(const Aig& g, const Cut& cut) {
    Row r;
    add_literal(r, cut.carry, bit_weight(cut.start));
    for (unsigned b = 0; b < cut.start; ++b) add_literal(r, g.outputs[b], bit_weight(b));
    for (unsigned b = 0; b < cut.rows.size(); ++b)
        for (Lit l : cut.rows[b]) add_literal(r, l, bit_weight(cut.start + b));
    return r;
}

namespace {
using Boundary = std::vector<Lit>;

Boundary cone_frontier(const Aig& g, const Row& r, const Boundary& stops,
                       std::size_t limit = 7) {
    std::unordered_set<Lit> visited{0};
    std::set<Lit> leaves;
    std::vector<Lit> todo;
    for (auto& [l, c] : r)
        if (l > 0) todo.push_back(l);
    while (!todo.empty()) {
        Lit l = node(todo.back());
        todo.pop_back();
        if (!visited.insert(l).second) continue;
        if (!g.is_gate(l) || std::binary_search(stops.begin(), stops.end(), l)) {
            leaves.insert(l);
            if (leaves.size() > limit) break;
        } else {
            for (auto child : g.gate(l)) todo.push_back(child);
        }
    }
    return {leaves.begin(), leaves.end()};
}

// Exact bit-parallel tables for up to six leaves; the caller uses two batches at seven.
class Truth {
    const Aig& g;
    std::unordered_map<Lit, uint64_t> memo{{0, 0}};
    uint64_t mask_ = 0;

public:
    Truth(const Aig& a, const Boundary& b, unsigned start = 0) : g(a) {
        unsigned count = std::min(64u, (1u << b.size()) - start);
        mask_ = count == 64 ? ~uint64_t{0} : (uint64_t{1} << count) - 1;
        for (unsigned j = 0; j < b.size(); ++j) {
            uint64_t bits = 0;
            for (unsigned i = 0; i < count; ++i)
                bits |= uint64_t(((i + start) >> j) & 1u) << i;
            memo.emplace(b[j], bits);
        }
    }
    uint64_t mask() const { return mask_; }
    uint64_t value(Lit l) {
        const Lit k = node(l);
        auto it = memo.find(k);
        uint64_t val;
        if (it != memo.end())
            val = it->second;
        else {
            const auto [x, y] = g.gate(k);
            val = value(x) & value(y);
            memo.emplace(k, val);
        }
        return val ^ ((l & 1) ? mask_ : uint64_t{0});
    }
};

bool valid(const Aig& g, const Row& r, const Boundary& cut) {
    for (unsigned start = 0; start < (1u << cut.size()); start += 64) {
        Truth table(g, cut, start);
        std::array<long, 64> values{};
        for (const auto& [l, c] : r) {
            const uint64_t s = l < 0 ? table.mask() : table.value(l);
            for (unsigned i = 0; i < 64; ++i)
                if ((s >> i) & 1) values[i] += c.get_si();
        }
        if (std::any_of(values.begin(), values.end(), [](long x) { return x != 0; }))
            return false;
    }
    return true;
}
}  // namespace

static std::vector<Relation> compressor(const Aig& g, const unsigned width) {
    std::vector<std::vector<Boundary>> cuts(g.max_var() + 1);
    cuts[0].push_back({});
    for (Lit v = 1; v <= g.max_var(); ++v) {
        std::set<Boundary> pool{{2 * v}};
        if (g.is_gate(2 * v)) {
            auto [x, y] = g.gate(2 * v);
            for (const auto& a : cuts[x / 2])
                for (const auto& b : cuts[y / 2]) {
                    Boundary merged;
                    std::set_union(a.begin(), a.end(), b.begin(), b.end(),
                                   std::back_inserter(merged));
                    if (merged.size() <= width) pool.insert(std::move(merged));
                }
        }
        cuts[v].assign(pool.begin(), pool.end());
        std::stable_sort(cuts[v].begin(), cuts[v].end(),
                         [width, v](const auto& a, const auto& b) {
                             if (width == 4 && (a == Boundary{2 * v} || b == Boundary{2 * v}))
                                 return (a == Boundary{2 * v}) && a != b;
                             if (a.size() != b.size()) return a.size() < b.size();
                             if (width == 4)
                                 return std::accumulate(a.begin(), a.end(), uint64_t{0}) >
                                        std::accumulate(b.begin(), b.end(), uint64_t{0});
                             return false;
                         });
        if (width == 4 && cuts[v].size() > 49) cuts[v].resize(49);
    }
    std::mt19937_64 rng(1234);
    std::vector<uint64_t> signatures(2 * (g.max_var() + 1));
    std::unordered_map<uint64_t, std::vector<Lit>> by_signature;
    signatures[1] = ~uint64_t{0};
    for (Lit l = 2; l < signatures.size(); l += 2) {
        const auto [x, y] = g.is_gate(l) ? g.gate(l) : Pair{0, 0};
        signatures[l] = g.is_gate(l) ? signatures[x] & signatures[y] : rng();
        signatures[l + 1] = ~signatures[l];
    }
    for (Lit l = 0; l < signatures.size(); ++l) by_signature[signatures[l]].push_back(l);
    std::set<Row> seen;
    std::vector<Relation> out;
    for (Lit v = g.input_count + 1; v <= g.max_var(); ++v)
        for (const auto& leaf : cuts[v]) {
            if (leaf.size() < 2 || (width == 4 && leaf.size() != 4)) continue;
            Truth table(g, leaf);
            uint64_t parity = 0;
            for (auto l : leaf) parity ^= table.value(l);
            const auto output = table.value(2 * v);
            if (output != parity && output != (parity ^ table.mask())) continue;
            for (unsigned phase = 0; phase < (1u << leaf.size()); ++phase) {
                std::vector<Lit> args;
                for (unsigned j = 0; j < leaf.size(); ++j)
                    args.push_back(leaf[j] ^ ((phase >> j) & 1));
                uint64_t sum = 0;
                for (auto l : args) sum ^= signatures[l];
                const Lit s = 2 * v + (sum == signatures[2 * v + 1]);
                if (sum != signatures[s]) continue;
                auto record = [&](Lit c, std::optional<Lit> other) {
                    if (node(c) == 2 * v ||
                        std::binary_search(leaf.begin(), leaf.end(), node(c)))
                        return;
                    Row row;
                    add_literal(row, s, 1);
                    add_literal(row, c, 2);
                    if (other) add_literal(row, *other, 2);
                    for (auto l : args) add_literal(row, l, -1);
                    if (row.empty()) return;
                    if (row.rbegin()->second < 0)
                        for (auto& [k, w] : row) w = -w;
                    if (seen.contains(row)) return;
                    auto free = cone_frontier(g, row, leaf, width + 4);
                    if (free.size() > width + 4 || !valid(g, row, free)) return;
                    seen.insert(row);
                    out.push_back({std::move(row), std::move(free)});
                };
                if (width == 4) {
                    std::array<uint64_t, 4> t{};
                    for (unsigned i = 0; i < 4; ++i) t[i] = signatures[args[i]];
                    const auto four = t[0] & t[1] & t[2] & t[3];
                    const auto at_least_three = (t[0] & t[1] & t[2]) | (t[0] & t[1] & t[3]) |
                                                (t[0] & t[2] & t[3]) | (t[1] & t[2] & t[3]);
                    const auto zero_or_one = ~(t[0] | t[1] | t[2] | t[3]) |
                                             (sum & ~at_least_three);
                    uint64_t odd_pairs = 0;
                    for (unsigned i = 0; i < 4; ++i)
                        for (unsigned j = 0; j < i; ++j) odd_pairs ^= t[i] & t[j];
                    const auto lo = std::max(g.input_count + 1, v > 256 ? v - 256 : 0u);
                    const auto hi = std::min(g.max_var(), v + 256);
                    for (Lit u = 2 * lo; u < 2 * (hi + 1); ++u) {
                        if (node(u) == 2 * v ||
                            std::binary_search(leaf.begin(), leaf.end(), node(u)))
                            continue;
                        const auto val = signatures[u];
                        if ((val & zero_or_one) || (four & ~val)) continue;
                        const auto it = by_signature.find(val ^ odd_pairs);
                        if (it == by_signature.end()) continue;
                        for (Lit w : it->second)
                            if (w > 1 && node(w) != node(u) && node(w) != 2 * v &&
                                !std::binary_search(leaf.begin(), leaf.end(), node(w)))
                                record(u, w);
                    }
                    continue;
                }
                auto x = signatures[args[0]], y = signatures[args[1]];
                auto carry = x & y;
                if (args.size() == 3) carry |= (x | y) & signatures[args[2]];
                auto it = by_signature.find(carry);
                if (it == by_signature.end()) continue;
                for (auto c : it->second) record(c, std::nullopt);
            }
        }
    return out;
}

std::vector<Relation> compressor_relations(const Aig& g) { return compressor(g, 3); }
std::vector<Relation> four_input_relations(const Aig& g) { return compressor(g, 4); }

Reduction reduce_affine(const Row& target, const std::vector<Relation>& rs) {
    using QRow = std::map<int, mpq_class>;
    struct Pivot {
        QRow row;
        std::map<unsigned, mpq_class> prev;
        unsigned relation;
        mpq_class scale;
    };
    std::vector<Pivot> pivots;
    std::map<int, unsigned> indices;
    auto reduce = [&](QRow& row) {
        std::map<unsigned, mpq_class> used;
        // An eliminated variable depends only on smaller literals.
        for (auto it = row.rbegin(); it != row.rend();) {
            auto [v, x] = *it++;
            auto key = indices.find(v);
            if (key == indices.end()) continue;
            const auto id = key->second;
            for (const auto& [u, w] : pivots[id].row) add(row, u, -x * w);
            used.emplace(id, x);
            it = std::make_reverse_iterator(row.lower_bound(v));
        }
        return used;
    };
    for (unsigned n = 0; n < rs.size(); ++n) {
        QRow q(rs[n].terms.begin(), rs[n].terms.end());
        auto used = reduce(q);
        if (q.empty()) continue;
        const int v = q.rbegin()->first;
        const mpq_class scale = q.rbegin()->second;
        for (auto& [l, w] : q) w /= scale;
        indices.emplace(v, pivots.size());
        pivots.push_back({std::move(q), std::move(used), n, scale});
    }
    QRow q(target.begin(), target.end());
    auto used = reduce(q);
    std::map<unsigned, mpq_class> coeff;
    while (!used.empty()) {
        auto [id, x] = *used.rbegin();
        used.erase(id);
        const auto& p = pivots[id];
        x /= p.scale;
        add(coeff, p.relation, x);
        for (const auto& [prev, w] : p.prev) add(used, prev, -x * w);
    }
    Reduction out;
    auto integral = [](const mpq_class& x) {
        if (x.get_den() != 1)
            throw std::runtime_error("fractional trace is not supported by native PAC lane");
        return x.get_num();
    };
    for (const auto& [l, w] : q) out.residual.emplace(l, integral(w));
    for (const auto& [i, w] : coeff) out.weights.emplace(i, integral(w));
    return out;
}

}  // namespace affinity_engine::detail::affine
