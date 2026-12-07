#pragma once
#include "aiglean/aig.hpp"
#include <gmpxx.h>
#include <map>

namespace aiglean {
using Integer = mpz_class;
using Row = std::map<int, Integer>; // constant uses -1; gates are even AIG literals.
struct Relation { Row terms; std::vector<Lit> boundary; };
struct Reduction { Row residual; std::map<unsigned, Integer> weights; };

void add_literal(Row& row, Lit literal, const Integer& coefficient);
Integer bit_weight(unsigned bit);
Row weighted_cut(const Aig& graph, const Cut& cut);
// Simulation proposes candidates; the local truth table verifies them exactly.
std::vector<Relation> compressor_relations(const Aig& graph);
std::vector<Relation> four_input_relations(const Aig& graph);
std::vector<Relation> window_relations(const Aig& graph, const Row& frontier);
Reduction reduce_affine(const Row& target, const std::vector<Relation>& relations);
}
