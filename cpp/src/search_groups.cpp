// carry_edges.carry_groups + carry_edges.recover_group_expression: follow
// complemented carry outputs across reassociated prefix-carry groups and recover
// the two-operand sum through a deterministic integer least-squares fit (Eigen).
#include "affinity_engine/detail/search.hpp"

#include "affinity_engine/detail/pyrng.hpp"

#include <Eigen/Dense>

#include <algorithm>
#include <cstdlib>
#include <iostream>
#include <array>
#include <cmath>
#include <functional>
#include <map>
#include <random>
#include <set>
#include <tuple>

namespace affinity_engine::detail::search {

namespace {

long long as_ll(const Json& value) { return value.as_int().get_si(); }

// Round half to even, matching NumPy's ``np.rint`` (carry_edges.py:140).
double round_half_even(double value) {
    const double floor = std::floor(value);
    const double diff = value - floor;
    if (diff == 0.5) {
        const long long f = static_cast<long long>(floor);
        return (f % 2 == 0) ? static_cast<double>(f) : static_cast<double>(f + 1);
    }
    if (diff == -0.5) {
        const long long f = static_cast<long long>(floor);
        return (f % 2 == 0) ? static_cast<double>(f) : static_cast<double>(f + 1);
    }
    return std::round(value);
}

}  // namespace

std::vector<long long> conjunction_leaves(unsigned n, const std::vector<Pair>& gates,
                                          long long literal, int limit) {
    std::vector<long long> pending{literal};
    std::set<long long> seen;
    std::vector<long long> leaves;
    while (!pending.empty()) {
        const long long lit = pending.back();
        pending.pop_back();
        if (!seen.insert(lit).second) continue;
        if ((lit & 1) || (lit >> 1) <= static_cast<long long>(n)) {
            leaves.push_back(lit);
            if (static_cast<int>(leaves.size()) > limit) return {};
        } else {
            const Pair& fanins = gates[static_cast<std::size_t>((lit >> 1) - n - 1)];
            pending.push_back(static_cast<long long>(fanins[0]));
            pending.push_back(static_cast<long long>(fanins[1]));
        }
    }
    return leaves;
}

std::vector<CarryGroup> carry_groups(unsigned n, const std::vector<Pair>& gates,
                                     const Carry& source, const Carry& dest) {
    std::vector<CarryGroup> out;
    const int width = dest.cut - source.cut;
    if (source.width != 0 || dest.width != 0 || width < 1 || width > MAX_GROUP_WINDOW) return out;

    std::vector<long long> incoming;
    for (const auto& [lit, coef] : source.terms)
        if (coef == Int(-1) && !(lit & 1) && (lit >> 1) > static_cast<long long>(n))
            incoming.push_back(lit);
    if (incoming.empty()) return out;
    std::sort(incoming.begin(), incoming.end(), std::greater<long long>());

    using Key = std::tuple<long long, long long, int>;
    std::map<Key, std::optional<std::vector<Pair>>> memo;
    std::function<std::optional<std::vector<Pair>>(long long, long long, int)> walk =
        [&](long long first, long long outgoing, int remaining) -> std::optional<std::vector<Pair>> {
        const Key key{first, outgoing, remaining};
        if (auto it = memo.find(key); it != memo.end()) return it->second;
        std::optional<std::vector<Pair>> result;
        if (remaining == 0) {
            if (outgoing == first) result = std::vector<Pair>{};
        } else if (outgoing <= first) {
            result = std::nullopt;
        } else {
            const auto branches = conjunction_leaves(n, gates, outgoing, 2 * MAX_REFINEMENT_WINDOW);
            for (long long branch : branches) {
                if (!(branch & 1) || (branch >> 1) <= static_cast<long long>(n)) continue;
                const auto leaves = conjunction_leaves(n, gates, branch ^ 1,
                                                       std::min(remaining, MAX_REFINEMENT_WINDOW) + 1);
                if (leaves.size() < 2) continue;
                bool all_complemented = true;
                for (long long lit : leaves)
                    if (!(lit & 1) || (lit >> 1) <= static_cast<long long>(n)) {
                        all_complemented = false;
                        break;
                    }
                if (!all_complemented) continue;
                std::vector<long long> ordered = leaves;
                std::sort(ordered.begin(), ordered.end(), std::greater<long long>());
                for (long long carry : ordered) {
                    auto prefix = walk(first, carry ^ 1, remaining - static_cast<int>(leaves.size()) + 1);
                    if (prefix) {
                        std::vector<Pair> group = *prefix;
                        for (long long lit : leaves)
                            if (lit != carry)
                                group.push_back(gates[static_cast<std::size_t>((lit >> 1) - n - 1)]);
                        result = std::move(group);
                        break;
                    }
                }
                if (result) break;
            }
        }
        memo[key] = result;
        return result;
    };

    for (long long first : incoming) {
        for (auto it = dest.terms.rbegin(); it != dest.terms.rend(); ++it) {
            const long long outgoing = it->first;
            if (it->second == Int(-1) && !(outgoing & 1)) {
                auto pairs = walk(first, outgoing, width);
                if (pairs) out.push_back(CarryGroup{first, outgoing, *pairs});
            }
        }
    }
    return out;
}

// ---- sampling ---------------------------------------------------------------
bool SampleSet::value(long long lit, std::size_t point) const {
    const bool bit = signatures[static_cast<std::size_t>(lit >> 1)].test(point);
    return bit ^ static_cast<bool>(lit & 1);
}

SampleSet sampled(unsigned n, const std::vector<Pair>& gates, const std::vector<Column>& columns,
                  int cut, std::size_t size) {
    SampleSet set;
    set.n = n;
    set.size = size;
    set.mask = BitVec(size, true);
    // ``carry_samples.sampled`` draws with CPython ``random.Random(901735)``;
    // reproduce the exact sequence so the recovered group expression and the
    // guard cues match the reference (audit L5).
    PyRandom rng;
    rng.reseed(901735ULL);
    auto draw = [&]() -> mpz_class { return rng.getrandbits_mpz(n); };
    std::vector<std::array<mpz_class, 2>> raw(size);
    for (std::size_t j = 0; j < size; ++j) {
        raw[j][0] = draw();
        raw[j][1] = draw();
    }
    set.signatures.assign(n + 1, BitVec(size));
    for (unsigned i = 0; i < n; ++i) {
        BitVec bits(size);
        for (std::size_t j = 0; j < size; ++j) {
            const mpz_class& left = raw[j][0];
            const mpz_class& right = raw[j][1];
            mpz_class point;
            switch (j % 3) {
                case 0: point = left; break;
                case 1: mpz_and(point.get_mpz_t(), left.get_mpz_t(), right.get_mpz_t()); break;
                default: mpz_ior(point.get_mpz_t(), left.get_mpz_t(), right.get_mpz_t()); break;
            }
            if (mpz_tstbit(point.get_mpz_t(), i)) bits.set(j, true);
        }
        set.signatures[i + 1] = std::move(bits);
    }
    auto signature = [&](long long lit) {
        BitVec bits = set.signatures[static_cast<std::size_t>(lit >> 1)];
        if (lit & 1) bits = ~bits;
        return bits;
    };
    for (const Pair& fanins : gates) {
        BitVec left = signature(static_cast<long long>(fanins[0]));
        left &= signature(static_cast<long long>(fanins[1]));
        set.signatures.push_back(std::move(left));
    }

    // Quotients per column boundary (carry_samples.sampled:30-38).
    std::map<int, std::vector<std::pair<long long, Int>>> by_column;
    for (const Column& col : columns) by_column[col.w].emplace_back(col.lit, col.coef);
    set.carries[0] = std::vector<Int>(size, 0);
    for (int column = 0; column < cut; ++column) {
        std::vector<Int> total = set.carries[column];
        auto it = by_column.find(column);
        if (it != by_column.end())
            for (const auto& [lit, coef] : it->second)
                for (std::size_t p = 0; p < size; ++p)
                    if (set.value(lit, p)) total[p] += coef;
        std::vector<Int> next(size);
        for (std::size_t p = 0; p < size; ++p) mpz_fdiv_q_2exp(next[p].get_mpz_t(), total[p].get_mpz_t(), 1);
        set.carries[column + 1] = std::move(next);
    }
    return set;
}

std::vector<Int> scores(const SampleSet& sample, const Row& terms) {
    std::vector<Int> out(sample.size, lin_offset(terms));
    for (const auto& [lit, coef] : terms) {
        if (lit == -1) continue;
        for (std::size_t p = 0; p < sample.size; ++p)
            if (sample.value(lit, p)) out[p] += coef;
    }
    return out;
}

BitVec score_mask(const std::vector<Int>& values, const Int& target) {
    BitVec mask(values.size());
    for (std::size_t p = 0; p < values.size(); ++p)
        if (values[p] == target) mask.set(p, true);
    return mask;
}

// ---- recover_group_expression ----------------------------------------------
std::optional<GroupRecovery> recover_group_expression(unsigned n,
                                                      const std::vector<Pair>& gates,
                                                      const Row& initial, const CarryGroup& group,
                                                      const Rewriter& rewriter) {
    const std::size_t pair_count = group.operands.size();
    const Int denominator = Int(1) << static_cast<unsigned long>(pair_count);
    const std::size_t size = 4096;
    const SampleSet sample = sampled(n, gates, {}, 0, size);
    const int64_t signed_size = static_cast<int64_t>(size);

    // design[p] = [1, u_0+v_0, ...]; values[p] = scores(initial) + c_in - D*c_out.
    const std::vector<Int> base = scores(sample, initial);
    Eigen::MatrixXd design(signed_size, static_cast<int>(1 + pair_count));
    Eigen::VectorXd values(signed_size);
    for (std::size_t p = 0; p < size; ++p) {
        design(static_cast<int>(p), 0) = 1.0;
        Int total = base[p];
        if (sample.value(group.incoming, p)) total += 1;
        if (sample.value(group.outgoing, p)) total -= denominator;
        values(static_cast<int>(p)) = total.get_d();
        for (std::size_t i = 0; i < pair_count; ++i) {
            const Pair& pair = group.operands[i];
            long long operand = 0;
            if (sample.value(static_cast<long long>(pair[0]), p)) operand += 1;
            if (sample.value(static_cast<long long>(pair[1]), p)) operand += 1;
            design(static_cast<int>(p), static_cast<int>(i + 1)) = static_cast<double>(operand);
        }
    }
    Eigen::VectorXd fitted =
        design.jacobiSvd(Eigen::ComputeThinU | Eigen::ComputeThinV).solve(values);
    std::vector<long long> coefficients(fitted.size());
    for (int i = 0; i < fitted.size(); ++i) coefficients[i] = static_cast<long long>(round_half_even(fitted[i]));

    // The operand weights must be exactly the alternating negative bit weights.
    std::vector<long long> weights(coefficients.begin() + 1, coefficients.end());
    std::vector<long long> expected;
    for (std::size_t k = 0; k < pair_count; ++k) expected.push_back(-(static_cast<long long>(1) << (pair_count - 1 - k)));
    std::vector<long long> sorted_weights = weights;
    std::sort(sorted_weights.begin(), sorted_weights.end());
    if (sorted_weights != expected) return std::nullopt;

    // Exact integer replay of the fit over every sample (carry_edges.py:143).
    for (std::size_t p = 0; p < size; ++p) {
        Int lhs(static_cast<long>(coefficients[0]));
        for (std::size_t i = 0; i < pair_count; ++i) {
            const Pair& pair = group.operands[i];
            long long operand = 0;
            if (sample.value(static_cast<long long>(pair[0]), p)) operand += 1;
            if (sample.value(static_cast<long long>(pair[1]), p)) operand += 1;
            lhs += Int(static_cast<long>(coefficients[i + 1] * operand));
        }
        Int rhs = base[p];
        if (sample.value(group.incoming, p)) rhs += 1;
        if (sample.value(group.outgoing, p)) rhs -= denominator;
        if (lhs != rhs) return std::nullopt;
    }

    std::vector<std::pair<long long, Int>> terms;
    terms.emplace_back(-1, Int(static_cast<long>(coefficients[0])));
    terms.emplace_back(group.incoming, Int(-1));
    terms.emplace_back(group.outgoing, denominator);
    for (std::size_t i = 0; i < pair_count; ++i)
        for (unsigned index = 0; index < 2; ++index)
            terms.emplace_back(static_cast<long long>(group.operands[i][index]),
                               Int(static_cast<long>(coefficients[i + 1])));
    const Row reduced = linear(terms);

    auto span = rewriter.span(n, gates, initial, reduced);
    if (!span) return std::nullopt;

    GroupRecovery recovery;
    recovery.rewritten = span->rewritten;
    recovery.scale = span->scale;
    recovery.steps = span->steps;
    std::set<unsigned> pin_nodes;
    for (const Pair& pair : group.operands)
        for (unsigned lit : pair) pin_nodes.insert(lit >> 1);
    pin_nodes.insert(group.incoming >> 1);
    recovery.pins.assign(pin_nodes.begin(), pin_nodes.end());

    // Definitions of the unmatched part of the row enter the SAT query: every
    // literal whose coefficient differs between the original and the rewrite.
    std::set<long long> residual;
    for (const auto& [lit, c] : span->rewritten)
        if (lit > 1) {
            auto it = reduced.find(lit);
            if (it == reduced.end() ? c != Int(0) : it->second != c) residual.insert(lit);
        }
    for (const auto& [lit, c] : reduced)
        if (lit > 1 && span->rewritten.count(lit) == 0 && c != Int(0)) residual.insert(lit);
    std::set<unsigned> required;
    for (long long lit : residual)
        for (unsigned node : aig::cone(gates, n, static_cast<Lit>(lit))) required.insert(node);
    recovery.required.assign(required.begin(), required.end());
    return recovery;
}

}  // namespace affinity_engine::detail::search
