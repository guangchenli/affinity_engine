#pragma once
// Internal: the weighted-frontier / row-geometry front end (M5 line F).
//
// Ports the deterministic parts of search/partial_product_model.py,
// booth_splice.make_rows, column_peel.frontier_tokens + the peel loop and the
// run_raw_frontier.make_frontier reconstruction.  The SAT-screened candidate,
// splice and repair record sets are *inputs* (the frozen upstream of M5 P2.1);
// everything downstream -- row geometry, the weighted frontier, the compressor
// trace, the augmented AIG, the affine rule banks and the arithmetic row list --
// is recomputed in C++ and must match the Python reference byte for byte.
#include "affinity_engine/detail/aig.hpp"
#include "affinity_engine/detail/affine.hpp"
#include "affinity_engine/detail/json.hpp"
#include "affinity_engine/detail/spec.hpp"

#include <gmpxx.h>

#include <filesystem>
#include <map>
#include <string>
#include <utility>
#include <vector>

namespace affinity_engine::detail::frontier {

using aig::Builder;
using aig::Lit;
using aig::Pair;
using spec::InputSpec;

// ---- row geometry (partial_product_model.py) --------------------------------
[[nodiscard]] long row_count(const std::string& model, long width);
[[nodiscard]] long row_width(const std::string& model, long width);
[[nodiscard]] bool cross_term_row(const InputSpec& s);
[[nodiscard]] std::vector<std::string> row_kinds(const std::string& model, const InputSpec& s,
                                                 bool swap);
[[nodiscard]] std::vector<std::pair<long, long>> row_geometry(const std::string& model,
                                                              const InputSpec& s, bool swap);
[[nodiscard]] std::vector<long> row_layout(const std::string& model, const InputSpec& s,
                                           bool swap);

// ---- make_rows (booth_splice.py) --------------------------------------------
struct Row {
    Lit sign{0};
    std::vector<Lit> bits;
};
// Builds the Booth/simple reference rows into ``b`` (which must already hold the
// raw gates and their structural canon), so the reference literals keep the ids
// the peel trace, the frontier and the emitters all use.
[[nodiscard]] std::vector<Row> make_rows(Builder& b, const InputSpec& s, bool swap,
                                         const std::vector<long>& math_sign_rows,
                                         const std::string& model);
// Certified two-literal repairs for slots without an existing node (booth_splice).
[[nodiscard]] std::map<std::pair<long, long>, Lit> apply_repairs(Builder& b, const Json& repairs);

// ---- weighted frontier (column_peel.frontier_tokens / sign_tail.py) ---------
using Tokens = std::map<std::pair<long long, long long>, long long>;  // (column,literal) -> multiplicity
struct FrontierStats {
    long named{0};
    long unnamed{0};
    long physical_slots{0};
    long repaired_slots{0};
};
struct FrontierRecords {
    Tokens tokens;
    std::vector<Json> records;  // row-alias records, mirrored key order
    FrontierStats stats;
};
[[nodiscard]] FrontierRecords frontier_tokens(Builder& b, const Json& splice, const Json* repairs,
                                              const InputSpec& s, const std::string& model,
                                              long bound);
[[nodiscard]] std::vector<std::pair<long long, Lit>> signed_addend_terms(const InputSpec& s,
                                                                         long width);
[[nodiscard]] Tokens normalize_weighted_frontier(const Tokens& counts, long width);
[[nodiscard]] std::pair<mpz_class, std::vector<std::pair<mpz_class, mpz_class>>>
modular_signature(const Tokens& counts, long width);

// ---- peel (column_peel.py) --------------------------------------------------
struct Orientation {
    std::vector<long long> ins;
    long long sum{0};
    std::vector<long long> carries;
};
[[nodiscard]] std::vector<Orientation> orient(const affine::Relation& rule);

struct PeelStep {
    long long source_rule{0};
    long long column{0};
    std::vector<long long> consumed;
    long long sum{0};
    long long carry{0};
    std::vector<long long> carry_terms;
    bool drop_carry{false};
};
struct PeelResult {
    Tokens tokens;  // post-peel counts
    std::vector<PeelStep> steps;
    long long booth_group_count{0};
    long long anchored_terms_initial{0};
    long long anchored_terms_after{0};
    long long unnamed_reference_terms{0};
    long long exact_local_candidates{0};
    long long oriented_rules{0};
    std::string rank{"column"};
};
// Reproduces column_peel.py: builds the frontier tokens, orients the rule banks
// and greedily applies the ranked compressor steps.  ``b`` must hold the raw
// gates + canon (the reference rows are built through it).
[[nodiscard]] PeelResult run_peel(Builder& b, const Json& splice, const Json* repairs,
                                  const InputSpec& s, const std::string& model, long bound,
                                  const std::vector<affine::Relation>& banks,
                                  long rule_budget = 7000, const std::string& rank = "column");

// recover_compressors.py: whether the structural peel stalled (applications below
// max(1, slots//4)), which is when the bounded functional recovery runs.
[[nodiscard]] bool peel_is_weak(const PeelResult& peel);

// recover_compressors.py: verified direct partial-product full/half-adder
// identities for the ``simple`` reference model.  Enumerates pairs and triples of
// same-column ``a_j & b_k`` products, proposes sum/carry literals by a 256-bit
// simulation signature, expands the cones to primary inputs and exhaustively
// checks the full-adder relation over at most ``max_leaves`` leaves
// (peel_miter.verify_step).  Returns the recoverable ``{"row":..,"leaves":..}``
// rules in the affine extractor's shape.
[[nodiscard]] std::vector<affine::Relation> recover_compressors(const InputSpec& s, unsigned n,
                                                                 const std::vector<Pair>& gates,
                                                                 int max_leaves = 6);

// row_pairs.py: discover exact two-literal repairs for Booth slots without an
// existing node.  Signature-pairs every unnamed row slot against a wire or a
// XOR of two literals (simulation only proposes), then screens each row's group
// with an exact external RUP check.  ``prior`` is the splice summary whose
// ``exact_RUP`` group records already name some slots.  Returns the
// ``repairs/summary.json`` document (candidates / checks / group_records /
// counts) the frontier builder's ``apply_repairs`` consumes.
[[nodiscard]] Json row_pairs(const InputSpec& s, unsigned n, const std::vector<Pair>& gates,
                             const Json& prior, const std::filesystem::path& out_dir,
                             const std::string& solver_path, const std::string& checker_path,
                             long long conflicts, int seconds);

// booth_candidates.py main (the signature-enumeration half of the raw front end):
// enumerate the partial-product feature families (triple / select / unsigned_mag
// / sign_control / sign_math / bit_magnitude / bit_inverted_math /
// bit_inverted_control / bit_twos / cross), match them against the simulated AIG
// node signatures and pick the model + swap orientation + signedness by row
// coverage.  Returns the ``candidates/results.json`` document (candidates /
// swapped_candidates / model / model_coverage / model_scores).
[[nodiscard]] Json booth_candidates_results(const InputSpec& s, unsigned n,
                                            const std::vector<Pair>& gates,
                                            const std::vector<Lit>& outputs,
                                            const std::string& raw_sha256,
                                            const std::string& model, int samples = 384);

// booth_splice.py: screen the partial-product feature groups (each a row-local
// two-literal alias set) with an exact external RUP check, pick the winning
// swap/math-sign rows and materialize the spliced reference.  Returns the
// ``splice/summary.json`` document the frontier builder consumes
// (group_records / swap_operands / math_sign_rows / model / model_coverage /
// signs / model_scores).  Note: the SAT/timeout refinement splits a group in
// half (the SAT model's per-entry refusal is not parsed).
[[nodiscard]] Json booth_splice(const InputSpec& s, unsigned n, const std::vector<Pair>& gates,
                                const std::vector<Lit>& outputs, const Json& candidates_json,
                                const std::filesystem::path& out_dir,
                                const std::string& solver_path, const std::string& checker_path,
                                long long conflicts, int seconds, int group_budget = 8,
                                int groups = 64);

// ---- make_frontier (run_raw_frontier.py) -----------------------------------
struct FrontierBuild {
    Json weighted;             // weighted-frontiers.json document
    Json row_aliases;          // row-aliases.json document
    std::string augmented;     // augmented.aig bytes
    Json summary;              // deterministic summary fields
    std::vector<Pair> augmented_gates;
    long original_output_literal{0};
    long reference_output_literal{0};
};
[[nodiscard]] FrontierBuild make_frontier(Builder& b, const FrontierRecords& ft,
                                          const PeelResult& peel, const InputSpec& s,
                                          long width, long output_index,
                                          const std::vector<Lit>& raw_outputs,
                                          const Json& model_coverage,
                                          const std::string& raw_sha256,
                                          const std::string& model, bool swap,
                                          const std::vector<long>& math_sign_rows,
                                          long peel_recovered_identities = 0);

// ---- serialisation (Python json.dumps) -------------------------------------
[[nodiscard]] std::string pretty_dump(const Json& value, bool sort_keys);  // indent=2
[[nodiscard]] std::string compact_dump(const Json& value);                 // json.dumps(value)
[[nodiscard]] std::string affine_jsonl(const std::vector<affine::Relation>& relations);
// The compressors.json document (column_peel.py's ``A`` dict, insertion order).
[[nodiscard]] Json compressors_document(const PeelResult& peel);
// prepare_lean.reconstruct_rows + json.dumps: the complete row list indexed by
// the real row id, recorded rows kept verbatim (key order and reference_sign).
[[nodiscard]] Json arithmetic_rows(const std::vector<Pair>& augmented_gates, unsigned n,
                                   const InputSpec& s, bool swap,
                                   const std::vector<long>& math_sign_rows,
                                   const std::string& model, const Json& row_aliases);

}  // namespace affinity_engine::detail::frontier
