#pragma once
// Internal: the M5 P2 carry-search core, ported from search/carry_edges.py,
// check_terminal.py, carry_refine.py, carry_sampling.py and cofactor.py.
//
// The deterministic parts (linear algebra over the frontier, the integer
// replay of the carry-edge range claim, the terminal window build and the
// structural cofactor) are reproduced exactly, including the carry-edge
// criterion `0 <= T < (width_b + 1)*D - width_a` (M5-plan P2.1).  Candidate
// *fitting* (LP/MILP/OMP) stays in Python behind the frozen roster; this
// module consumes that roster and turns it into screened carry edges.
#include "affinity_engine/detail/aig.hpp"
#include "affinity_engine/detail/bitvec.hpp"
#include "affinity_engine/detail/json.hpp"

#include <gmpxx.h>

#include <filesystem>
#include <map>
#include <optional>
#include <string>
#include <utility>
#include <vector>

namespace affinity_engine::detail::search {

using aig::Builder;
using aig::Lit;
using aig::Pair;

using Int = mpz_class;
using Row = std::map<long long, Int>;  // literal -> coefficient; -1 is the constant.

// A carry state: an affine interval [offset, offset+width] for the quotient q
// at column boundary `cut` (width_b of the plan's notation; width_a is the
// predecessor's width).  ``from_json`` mirrors Python ``Carry.from_record``,
// which reads the bracket width from ``bracket_only`` and defaults to 0.
struct Carry {
    int cut{0};
    Int offset{0};
    int width{0};
    Row terms;  // sorted by literal; mirrors Python's sorted tuple of pairs

    [[nodiscard]] static Carry from_record(const Json& record);
    [[nodiscard]] static Carry from_record_width(const Json& record, int width);
    [[nodiscard]] Json to_json() const;  // {cut,offset,width,terms}
    [[nodiscard]] std::string key() const;
};

struct Column {
    int w{};
    long long lit{};
    Int coef{1};
};

struct Rule {
    std::vector<std::pair<long long, Int>> row;  // positional [lit, coef] list
    std::vector<long long> leaves;
};

// ---- linear algebra over the frontier (carry_edges.py) ---------------------
[[nodiscard]] Row linear(const std::vector<std::pair<long long, Int>>& terms);
[[nodiscard]] Row linear(const Row& terms);
[[nodiscard]] Int lin_offset(const Row& terms);
[[nodiscard]] std::pair<Int, Int> bounds(const Row& terms);
[[nodiscard]] Row delta(const Carry& src, const Carry& dst,
                        const std::vector<Column>& columns);

// ---- truth table over a local cut (peel_miter.table) -----------------------
[[nodiscard]] std::vector<BitVec> table_mask(unsigned n, const std::vector<Pair>& gates,
                                             const std::vector<long long>& cut,
                                             const std::vector<long long>& literals);

// ---- the beam rewriter (carry_edges.Rewriter) ------------------------------
class Rewriter {
public:
    // With a graph, every rule whose local identity is not verifiable over its
    // own leaves (an incomplete cut, or a non-zero truth table) is dropped from
    // the selectable set; bank positions are unchanged, so a recorded trace's
    // rule ids still resolve against the same banks in the Lean emitter.
    explicit Rewriter(const std::vector<Rule>& banks, unsigned n = 0,
                      const std::vector<Pair>* gates = nullptr);
    [[nodiscard]] std::pair<Row, std::vector<std::pair<long long, Int>>> limit(
        const Row& t, const Int& threshold, bool lower, int width = 24, int depth = 35,
        int actions = 72, const Int& max_scale = 1000) const;
    void recheck(unsigned n, const std::vector<Pair>& gates, const Row& start,
                 const Row& final,
                 const std::vector<std::pair<long long, Int>>& steps) const;
    [[nodiscard]] const std::vector<Rule>& banks() const { return source_; }

private:
    std::vector<Rule> source_;
    std::vector<std::pair<std::size_t, Row>> rules_;
    std::map<long long, std::vector<std::pair<std::size_t, Int>>> reverse_;
};

// ---- packing and the local threshold comparator (certify_sparse_carry.pack) -
struct PackResult {
    std::vector<std::pair<int, long long>> initial;
    std::vector<std::pair<int, long long>> final;
    std::vector<long long> bits;  // per-column sum literal
    std::vector<std::array<long long, 6>> seq;
};
[[nodiscard]] PackResult pack(Builder& b, const std::vector<std::pair<int, long long>>& terms,
                              int width);

struct ThresholdQuery {
    PackResult pack_result;
    long long root{0};
    Int threshold{0};
    Int offset{0};
    bool lower{true};
    [[nodiscard]] Json to_json() const;
};
[[nodiscard]] ThresholdQuery local_threshold(unsigned n, const std::vector<Pair>& gates,
                                             const Row& a, const Int& T, bool lower,
                                             std::optional<Builder*> b = std::nullopt);

// ---- carry-edge range decision (M5 P2.1) -----------------------------------
// The plan's claim: with D = 2^(b-a), W the a..b-1 weighted frontier sum and
// T = L_a + W - D*L_b, the direct edge proves 0 <= T < (width_b+1)*D - width_a.
struct EdgeRange {
    Row target;      // T as an affine row
    Int denominator; // D
    Int limit;       // (width_b + 1) * D - width_a
    Int lower{0};    // bounds(target) low
    Int upper{0};    // bounds(target) high
    bool arithmetic_lower{false};  // lower >= 0
    bool arithmetic_upper{false};  // upper < limit
};
[[nodiscard]] EdgeRange edge_range(const Carry& source, const Carry& dest,
                                   const std::vector<Column>& columns);

// ---- frontier artefacts -----------------------------------------------------
// The canonical affine rule banks, in read order (run_raw_frontier.AFFINE_BANKS):
// ``affine.jsonl`` then ``affine-four.jsonl``.  The search and the Lean emitters
// must resolve a receipt's positional rule ids against these exact two
// aggregates, so the component files are never read separately.
[[nodiscard]] std::vector<Rule> load_affine_banks(const std::filesystem::path& frontier);
// The ``after`` weighted frontier columns from weighted-frontiers.json.
[[nodiscard]] std::vector<Column> load_weighted_frontier(const std::filesystem::path& frontier);
// A rule bank line ``{"row": [[lit, coef], ...], "leaves": [lit, ...]}``.
[[nodiscard]] Rule parse_rule(const Json& object);

// ---- sampling (carry_sampling.py / carry_samples.py) -----------------------
// The edge-case input words (all-zero, all-one, each single bit set/cleared).
[[nodiscard]] std::vector<mpz_class> special_vectors(unsigned n);
// ``dim`` sample words; narrow inputs lead with the special vectors, a wide
// batch is entirely random (the two languages use different generators, so the
// random tail is not reproducible across implementations -- see M5 P1.1).
[[nodiscard]] std::vector<mpz_class> make_points(unsigned n, int dim, unsigned long seed);

// ---- structural cofactor and scenario-B transfer (cofactor.py) -------------
struct CoFactor {
    std::vector<Pair> gates;
    std::vector<Lit> outputs;
};
// Tie selected primary inputs to constants, preserving the original gate prefix.
[[nodiscard]] CoFactor build_cofactor(unsigned n, const std::vector<Pair>& gates,
                                      const std::vector<Lit>& outputs,
                                      const std::map<unsigned, int>& pi_values);
// The transfer query ``good ∧ (origPO ⊕ cofPO)`` decomposition (transfer_check.py).
struct TransferQuery {
    Lit root{0};
    Lit good{0};
    Lit xor_{0};
    Lit p{0};
    Lit q{0};
    Lit orig_po{0};
    Lit cof_po{0};
    std::vector<Lit> good_lits;
    std::vector<std::array<Lit, 3>> good_chain;
};
[[nodiscard]] TransferQuery build_query(unsigned n, const std::vector<Pair>& gates, Lit orig_po,
                                        Lit cof_po, const std::map<unsigned, int>& pi_values);

// ---- terminal selection (check_terminal.py) --------------------------------
struct TerminalSelection {
    std::vector<Carry> candidates;  // exact carries within the window, cut desc, <=3
    std::string reason;             // set when candidates is empty
    std::optional<int> highest_exact_cut;
};
[[nodiscard]] TerminalSelection select_terminal(const Carry& product,
                                                const std::vector<Carry>& exact_states,
                                                int window = 13);

// ---- solver driver and one carry edge (carry_edges.run_edge) ---------------
struct SolverConfig {
    std::string solver_path;
    std::string checker_path;
    long long conflicts{5000000};
    int hang_seconds{600};
    long long retry_mib{512};
    bool no_cert{false};
    // When true the LRAT screen runs in-process with the project-owned C++ RUP
    // checker (detail::emit::screen_rup_check); no Python or external helper is
    // invoked.  checker_path is then ignored (M5 P1.2/P5).
    bool inproc_rup{false};
};
[[nodiscard]] std::string run_solver(const SolverConfig& cfg, const std::filesystem::path& folder,
                                     int seconds, int mib, long long conflicts = 0);

struct EdgeOutcome {
    bool accepted{false};
    std::map<std::string, std::string> states;
};
[[nodiscard]] EdgeOutcome run_edge(unsigned n, const std::vector<Pair>& gates,
                                   const std::vector<Column>& columns, const Carry& source,
                                   const Carry& dest, const std::filesystem::path& folder,
                                   const Rewriter& rewriter, const SolverConfig& solver,
                                   int seconds, int max_width, const Json* identity = nullptr);

// Pretty JSON in the Python style (indent=2, sorted keys), for receipts.
[[nodiscard]] std::string pretty_json(const Json& value);
void save_json(const std::filesystem::path& path, const Json& value);

}  // namespace affinity_engine::detail::search
