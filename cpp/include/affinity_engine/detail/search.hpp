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
#include <memory>
#include <optional>
#include <set>
#include <string>
#include <utility>
#include <vector>

namespace affinity_engine::detail::run {
struct RunControl;
}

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

struct SolverConfig;  // defined with the solver driver below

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
    // An integer trace from ``initial`` to ``reduced`` over the selectable rules
    // (carry_edges.Rewriter.span).  The exact branch is a rational solve; when it
    // is inconsistent or the coefficients need a common denominator above 16 the
    // candidate is dropped rather than approximated.
    struct SpanResult {
        Row rewritten;
        Int scale{1};
        std::vector<std::pair<long long, Int>> steps;
    };
    [[nodiscard]] std::optional<SpanResult> span(unsigned n, const std::vector<Pair>& gates,
                                                 const Row& initial, const Row& reduced) const;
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
    Int claim{0};  // the original threshold argument (carry_edges.local_threshold.claims)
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

// Range-checked JSON integer readers (audit N8/R3): a value that does not fit
// the target type throws instead of being silently truncated.
[[nodiscard]] long long json_as_ll(const Json& value);
[[nodiscard]] int json_as_int(const Json& value);

// ---- sampling (carry_sampling.py / carry_samples.py) -----------------------
// The edge-case input words (all-zero, all-one, each single bit set/cleared).
[[nodiscard]] std::vector<mpz_class> special_vectors(unsigned n);
// ``dim`` sample words; narrow inputs lead with the special vectors, a wide
// batch is entirely random (the two languages use different generators, so the
// random tail is not reproducible across implementations -- see M5 P1.1).
[[nodiscard]] std::vector<mpz_class> make_points(unsigned n, int dim, unsigned long seed);
// ``dim`` independent random words with no special-vector prefix.  The local LP
// sample set uses two independent random blocks and appends the special vectors
// exactly once (audit M1); the global fitter keeps ``make_points``.
[[nodiscard]] std::vector<mpz_class> make_random_points(unsigned n, int dim, unsigned long seed);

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

// ---- carry groups and the two-operand recovery (carry_edges.py) ------------
// MAX_GROUP_WINDOW = 3 * MAX_REFINEMENT_WINDOW = 48 (carry_edges.py).
constexpr int MAX_EDGE_WINDOW = 13;
constexpr int MAX_REFINEMENT_WINDOW = 16;
constexpr int MAX_GROUP_WINDOW = 3 * MAX_REFINEMENT_WINDOW;

// ``conjunction_leaves``: expand the AND cone of ``literal``, stopping at
// complemented edges and primary inputs; returns ``()`` past ``limit`` leaves.
[[nodiscard]] std::vector<long long> conjunction_leaves(unsigned n,
                                                        const std::vector<Pair>& gates,
                                                        long long literal, int limit);

// One prefix carry group: the entry carry ``incoming`` and exit carry
// ``outgoing`` (both complemented literals), and the propagate operand pairs
// recovered from the reassociated AND cone.
struct CarryGroup {
    long long incoming{0};
    long long outgoing{0};
    std::vector<Pair> operands;
};

// Follow complemented carry outputs across groups of propagate operands
// (carry_edges.carry_groups).
[[nodiscard]] std::vector<CarryGroup> carry_groups(unsigned n,
                                                   const std::vector<Pair>& gates,
                                                   const Carry& source, const Carry& dest);

// A recovered two-operand sum: the integer rewrite toward it and the rule trace
// that justifies it.  ``pins`` are the operand/shared-carry nodes abstracted in
// the SAT query; ``required`` keeps the definitions of the unmatched residual.
struct GroupRecovery {
    Row rewritten;
    Int scale{1};
    std::vector<std::pair<long long, Int>> steps;
    std::vector<unsigned> pins;
    std::vector<unsigned> required;
};

// Propose a two-operand sum from the group, then verify its integer affine
// trace (carry_edges.recover_group_expression).  The integer least-squares
// coefficient extraction uses Eigen; the trace search is a rational solve over
// the local identity bank (span).  Returns nullopt when the fit is not exactly
// the alternating negative bit weights, the trace has denominator > 16, or the
// local replay fails.
[[nodiscard]] std::optional<GroupRecovery> recover_group_expression(
    unsigned n, const std::vector<Pair>& gates, const Row& initial,
    const CarryGroup& group, const Rewriter& rewriter);

// The deterministic AIG sample signatures (carry_samples.sampled).  Signature
// ``s[v]`` is the little-order packed vector of node ``v`` over ``size`` points;
// ``mask`` has all ``size`` low bits set; ``value(lit, s)`` reads one point.
struct SampleSet {
    unsigned n{};
    std::size_t size{};
    BitVec mask;
    std::vector<BitVec> signatures;  // index by node v
    std::map<int, std::vector<Int>> carries;  // quotient per column boundary 0..cut
    [[nodiscard]] bool value(long long lit, std::size_t point) const;
};
[[nodiscard]] SampleSet sampled(unsigned n, const std::vector<Pair>& gates,
                                const std::vector<Column>& columns, int cut,
                                std::size_t size);
// ``scores``: the affine row evaluated at every sample (carry_samples.scores).
[[nodiscard]] std::vector<Int> scores(const SampleSet& sample, const Row& terms);
[[nodiscard]] BitVec score_mask(const std::vector<Int>& values, const Int& target);

// ---- endpoint refinement (carry_refine.py) ---------------------------------
// ``implied``: the unit consequences of asserting ``l`` over the AIG gates; the
// trail is replayable (each step carries the clause that forced it).
struct ImpliedTrail {
    std::map<long long, int> values;  // node -> value
    std::vector<std::pair<long long, long long>> reasons;  // (lit, forcing clause id)
    bool conflict{false};
};
[[nodiscard]] ImpliedTrail implied(const std::vector<Pair>& gates, unsigned n, long long l);

// Fold a row's literals whose node value is known (carry_refine.substitute).
struct SubstituteResult {
    Row row;
    std::vector<std::pair<long long, int>> uses;  // (literal, value)
};
[[nodiscard]] SubstituteResult substitute(const Row& row, const std::map<long long, int>& known);

// Learn candidate guard cubes from the sample set (carry_refine.cubes).
// ``limit_node`` is ``n + len(groot)`` (the highest node the builder's cone may
// reference); candidates above it are skipped, and signatures past the sampled
// graph are ignored.
[[nodiscard]] std::vector<std::vector<long long>> guard_cubes(
    const SampleSet& sample, unsigned n, long long limit_node, const BitVec& wanted,
    const BitVec& wrong, const std::vector<unsigned>& nodes, int beam);

// The recursive endpoint refiner.  It proves a coarse lower/upper edge, then per
// side learns a guard, proves the implication and recurses down the chain.  Every
// method writes the same receipt layout as carry_refine.py so the Python
// prepare_lean/emit_guard_bridge/receipt_route consumers read it unchanged.  The
// guard of an equality edge is always carried into the query condition and the
// receipt -- an equality that only holds under a guard is never replayed as an
// unconditional rewrite.
// Per-``run_endpoint_refinement`` cache.  Endpoint refinement re-derives the
// same affine reductions (``Rewriter::limit``) as it walks the two endpoint
// branches and the recursive correction chain -- ``range``'s coarse bound and
// ``equality``'s re-derivation shrink the identical row/threshold/side -- so
// caching that pure reduction keeps the emitted certificate identical while
// computing each one once (M5 radix §3.3 "merge reusable work").
struct RefinerCache {
    std::map<std::string, std::pair<Row, std::vector<std::pair<long long, Int>>>> shrink;
};
using RefinerCachePtr = std::shared_ptr<RefinerCache>;

class Refiner {
public:
    Refiner(unsigned n, const std::vector<Pair>& gates, const std::vector<Pair>& gates0,
            const std::vector<Column>& columns, const Rewriter& rewriter, const SolverConfig& solver,
            std::optional<double> seconds, int beam, const std::filesystem::path& out,
            long long conflicts, const Json* identity, RefinerCachePtr cache = nullptr);
    // Bridge ``src -> dst`` (bridge(chain, dst, size)) into ``out_``; on success
    // writes the ``status.json`` the endpoint index advertises.
    bool bridge(const std::vector<Carry>& chain, const Carry& dst, int size);
    [[nodiscard]] const std::vector<Json>& attempts() const { return attempts_; }

private:
    unsigned n_;
    const std::vector<Pair>& gates_;
    const std::vector<Pair>& gates0_;
    const std::vector<Column>& columns_;
    const Rewriter& rewriter_;
    const SolverConfig& solver_;
    std::optional<double> seconds_;
    int beam_;
    std::filesystem::path out_;
    long long conflicts_;
    const Json* identity_;
    RefinerCachePtr cache_;
    std::vector<Json> attempts_;

    bool solve_query(Builder& b, long long root, const std::filesystem::path& folder,
                     const Json& trace);
    bool range(const Row& r, const Int& threshold, bool lower,
               const std::filesystem::path& folder, const Int& P, Builder& builder,
               long long condition);
    bool equality(const Row& r, const Int& k, const Int& P, Builder& builder, long long& root,
                  Json& info);
    bool correction(const std::vector<Carry>& chain, bool desired, Builder& builder, long long cond,
                    const std::filesystem::path& folder);
    bool check_endpoint(const std::vector<Carry>& chain, const Carry& terminal, const Row& R,
                        const Int& P, const SampleSet& sample, bool desired,
                        const std::filesystem::path& endpoint_dir);
    [[nodiscard]] std::pair<Row, std::vector<std::pair<long long, Int>>> shrink(
        const Row& start, const Int& threshold, bool lower, const Int& P);
};

// The carry_refine.py driver: bridge the width-one interval states that reach an
// exact candidate, writing ``endpoint/index.json`` and the nested receipt layout
// the Python prepare_lean / emit_guard_bridge / receipt_route consumers read.
struct EndpointInputs {
    std::filesystem::path raw;
    std::filesystem::path frontier;
    std::filesystem::path roster;
    std::filesystem::path screened;  // the edges/index.json to refine from
    std::filesystem::path out;       // the endpoint directory
    std::filesystem::path solver;
    std::filesystem::path checker;   // empty => project-owned C++ RUP screen
    std::optional<double> seconds{55};
    const run::RunControl* control{nullptr};  // non-owning; valid for this synchronous call
    int beam{28};
    int attempts{5};
    int samples{65536};
    long long conflicts{5000000};
    bool no_cert{false};  // inherit --no-cert so refinement emits no LRAT (L3)
    bool extend{false};
    bool stop_after_success{false};
    bool prefer_short_chain{false};
};
struct EndpointOutcome {
    int attempted{0};
    int closed{0};
    int stop_code{0};  // 0 ok / 1 cancelled / 2 global deadline
};
[[nodiscard]] EndpointOutcome run_endpoint_refinement(const EndpointInputs& in);

// ---- recovery helpers (carry_recovery.py) ----------------------------------
// Merge a state's checked edge/refinement records from the edges, tail and
// endpoint indices; returns the union of verified states.
[[nodiscard]] std::vector<Carry> merge_receipts(const std::filesystem::path& edges,
                                                const std::filesystem::path& tail,
                                                const std::filesystem::path& endpoint);
// The next column cuts to bracket (carry_recovery.probe_cuts).
[[nodiscard]] std::vector<int> probe_cuts(const std::vector<Carry>& states, int target,
                                          const std::set<int>& probed);
// Replace the largest unit-coefficient term of a deep exact candidate with an
// unknown bit, widening it to a unit interval (carry_recovery.relax_exact_candidates).
[[nodiscard]] std::vector<Json> relax_exact_candidates(
    unsigned n, const std::vector<Pair>& gates, const std::vector<Json>& exact,
    const std::vector<Carry>& states);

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
    double hang_seconds{600};
    long long retry_mib{512};
    bool no_cert{false};
    // When true the LRAT screen uses the project-owned C++ RUP checker
    // (detail::emit::screen_rup_check), isolated in a controlled helper process
    // when RunControl is active; no Python or external checker executable is
    // invoked.  checker_path is then ignored (M5 P1.2/P5).
    bool inproc_rup{false};
    // The same caller control is polled while external tools run.  This is a
    // non-owning pointer: SolverConfig never outlives its synchronous search.
    const run::RunControl* control{nullptr};
};
[[nodiscard]] std::string run_solver(const SolverConfig& cfg, const std::filesystem::path& folder,
                                     std::optional<double> seconds, int mib,
                                     long long conflicts = 0);

// solver_budget.resolve_conflicts: a nonnegative conflict cap.  A positive
// ``value`` wins; otherwise AFFINITY_ENGINE_CONFLICTS is consulted (``0`` means
// "no conflict cap").  Throws on a malformed or negative environment value.
[[nodiscard]] long long resolve_conflicts(long long value);

struct EdgeOutcome {
    bool accepted{false};
    int stop_code{0};  // 0 ok / 1 cancelled / 2 global deadline
    std::map<std::string, std::string> states;
};
[[nodiscard]] EdgeOutcome run_edge(unsigned n, const std::vector<Pair>& gates,
                                   const std::vector<Column>& columns, const Carry& source,
                                   const Carry& dest, const std::filesystem::path& folder,
                                   const Rewriter& rewriter, const SolverConfig& solver,
                                   std::optional<double> seconds, int max_width,
                                   const Json* identity = nullptr);

// Pretty JSON in the Python style (indent=2, sorted keys), for receipts.
[[nodiscard]] std::string pretty_json(const Json& value);
void save_json(const std::filesystem::path& path, const Json& value);

}  // namespace affinity_engine::detail::search
