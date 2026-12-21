#pragma once
// Internal: exact local-affine reasoning over an AIG (migrated from the former
// aiglean:: namespace, M5 P1.3).  Coefficients are arbitrary precision.
#include "affinity_engine/detail/aig.hpp"

#include <gmpxx.h>

#include <array>
#include <map>
#include <set>
#include <vector>

namespace affinity_engine::detail::affine {

using aig::Aig;
using aig::Lit;
using aig::node;
using aig::Pair;

using Integer = mpz_class;
using Row = std::map<int, Integer>;  // constant uses -1; gates are even AIG literals.

struct Relation {
    Row terms;
    std::vector<Lit> boundary;
};

struct Reduction {
    Row residual;
    std::map<unsigned, Integer> weights;
};

// A carry cut: the frontier row plus the preceding result bits and reopened set.
struct Cut {
    unsigned start{};
    Lit carry{};
    std::vector<Pair> rows;
    std::set<Lit> reopened;
};

void add_literal(Row& row, Lit literal, const Integer& coefficient);
Integer bit_weight(unsigned bit);
Row weighted_cut(const Aig& graph, const Cut& cut);

// Simulation proposes candidates; the local truth table verifies them exactly.
std::vector<Relation> compressor_relations(const Aig& graph);
std::vector<Relation> four_input_relations(const Aig& graph);
Reduction reduce_affine(const Row& target, const std::vector<Relation>& relations);

}  // namespace affinity_engine::detail::affine
