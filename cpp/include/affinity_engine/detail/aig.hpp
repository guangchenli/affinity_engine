#pragma once
// Internal: binary combinational AIGER I/O, a structurally hashed gate builder
// and DIMACS encoding.  Mirrors search/aigio.py and certify_sparse_carry.dimacs
// (M5 P1.2 AIG/CNF row).
#include <array>
#include <cstdint>
#include <map>
#include <string>
#include <string_view>
#include <vector>

namespace affinity_engine::detail::aig {

using Lit = unsigned;
using Pair = std::array<Lit, 2>;

constexpr Lit node(Lit l) { return l & ~1u; }

struct Aig {
    unsigned input_count{};
    std::vector<Lit> outputs;
    std::vector<Pair> ands;

    [[nodiscard]] unsigned max_var() const { return input_count + ands.size(); }
    [[nodiscard]] bool is_gate(Lit l) const {
        return (l >> 1) > input_count && (l >> 1) <= max_var();
    }
    [[nodiscard]] Lit output_symbol(unsigned bit) const {
        return 2 * (max_var() + 1) + bit;
    }
    [[nodiscard]] const Pair& gate(Lit l) const {
        return ands.at((l >> 1) - input_count - 1);
    }

    // Parse a binary AIGER string (search/aigio.py:read).  Throws
    // std::runtime_error on any malformed header, output literal or gate fanin.
    [[nodiscard]] static Aig parse(std::string_view bytes);
    // Canonical binary AIGER encoding of ands/outputs (aigio.py:Builder.encode).
    [[nodiscard]] std::string binary() const;
};

// Structurally hashed AND builder (aigio.py:Builder).
class Builder {
public:
    explicit Builder(unsigned n) : n_(n) {}

    Lit land(Lit x, Lit y);
    Lit lor(Lit x, Lit y);
    Lit lxor(Lit x, Lit y);
    [[nodiscard]] std::pair<Lit, Lit> full_adder(Lit a, Lit b, Lit carry);
    [[nodiscard]] std::vector<Lit> ripple(const std::vector<Pair>& rows);
    [[nodiscard]] std::string encode(const std::vector<Lit>& outputs) const;

    [[nodiscard]] unsigned input_count() const { return n_; }
    [[nodiscard]] const std::vector<Pair>& gates() const { return gates_; }
    void set_gates(std::vector<Pair> gates) { gates_ = std::move(gates); }
    // Populate the gate list *and* the structural-hash map so newly built gates
    // reuse this graph's numbering while fresh nodes append after it.  Mirrors
    // the Python `b.gates = gates[:]; b.canon = {gate: 2*(n+i+1) ...}` setup.
    void set_gates_with_canon(std::vector<Pair> gates);

private:
    unsigned n_;
    std::vector<Pair> gates_;
    std::map<Pair, Lit> canon_;
};

// Tseitin CNF for the cone of ``root`` (certify_sparse_carry.dimacs).  ``stops``
// and ``required`` are node indices (v, not literals).
[[nodiscard]] std::string dimacs(const std::vector<Pair>& gates, unsigned n, Lit root,
                                 const std::vector<unsigned>& stops = {},
                                 const std::vector<unsigned>& required = {});

// The set of live gate nodes (v) in the cone of ``root`` (certify_sparse_carry.cone).
[[nodiscard]] std::vector<unsigned> cone(const std::vector<Pair>& gates, unsigned n,
                                         Lit root, const std::vector<unsigned>& stops = {});

}  // namespace affinity_engine::detail::aig
