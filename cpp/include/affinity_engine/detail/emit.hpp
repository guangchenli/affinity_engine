#pragma once
// Internal: the M5 P4 proof-source generators, ported from the search/emit_*.py
// reference.  Each entry point consumes a frozen search/receipt evidence bundle
// and writes the same Lean module the Python emitter writes (M5-plan P4).
//
// The generators are pure functions of the evidence directory plus the raw AIG;
// they never call Python.  The output is audited independently by
// lean_build_graph.py (target type + axiom policy), so the port is checked by
// compiling the modules it writes rather than by byte equality.
#include "affinity_engine/detail/aig.hpp"
#include "affinity_engine/detail/json.hpp"
#include "affinity_engine/detail/spec.hpp"

#include <filesystem>
#include <map>
#include <optional>
#include <string>
#include <utility>
#include <vector>

namespace affinity_engine::detail::run {
struct RunControl;
}

namespace affinity_engine::detail::emit {

using Lit = long long;
namespace fs = std::filesystem;

// ---- module_prefix.py -------------------------------------------------------
[[nodiscard]] std::string module_name(const std::string& name, const std::string& prefix = "");
[[nodiscard]] std::string namespace_name(const std::string& name, const std::string& prefix = "");
[[nodiscard]] fs::path prefixed_dir(const fs::path& root, const std::string& prefix = "");
[[nodiscard]] fs::path dest(const fs::path& root, const std::string& name,
                            const std::string& prefix = "");
// Throws std::runtime_error on a malformed prefix; normalises "" to "".
[[nodiscard]] std::string validated_prefix(const std::string& prefix);

// ---- emit_screened_lrat.py / receipt_route.py -------------------------------
// ``re.sub('[^a-zA-Z0-9_]','_',part)`` over the /tmp-relative path parts.
[[nodiscard]] std::string leaf_name(const fs::path& folder);

struct RouteStep {
    Json source;
    Json target;  // ``dest``
    fs::path folder;
    bool bridge{false};
};
struct Route {
    Json terminal;
    std::vector<RouteStep> steps;
};
// Reverse-walk the checked carry route (receipt_route.read_route).  Throws on a
// broken chain (a state with no checked predecessor, or a non-decreasing cut).
[[nodiscard]] Route read_route(const fs::path& evidence);

// Emit the Lean leaf that binds a checked LRAT artifact (graph/CNF/root/hints).
// Returns the written source path, or nullopt when the receipt is not
// ``rup_checked``.  Decompresses ``proof.lrat.zst`` via zstd when needed.
[[nodiscard]] std::optional<fs::path> emit_screened_lrat_artifact(
    const fs::path& folder, const fs::path& out, const fs::path& raw,
    const std::string& prefix = "");

// ---- screen_rup.py ----------------------------------------------------------
// A synchronous RUP call installs this scope so parsing and unit propagation
// can observe the caller's control.  The two-argument checker entry point is
// deliberately unchanged for CLI/fuzzer callers and for link-level probes.
struct RupCheckStopped {
    int stop_code;  // 1 cancelled / 2 global deadline
};
class RupControlScope {
public:
    explicit RupControlScope(const run::RunControl* control);
    ~RupControlScope();

private:
    const run::RunControl* previous_;
};
// Streaming positive-hint RUP subset check of a textual LRAT proof in ``proof``
// against the DIMACS ``cnf`` file.  Throws std::runtime_error only on I/O; with
// an active RupControlScope it throws RupCheckStopped on cancellation/deadline.
[[nodiscard]] bool screen_rup_check(const fs::path& cnf, std::string_view proof);

// ---- emit_pack_replay.py ----------------------------------------------------
// steps: each is [column, a, b, c, sum, carry] (Python pack_trace entries).
[[nodiscard]] std::string emit_pack_replay(unsigned n, const std::vector<aig::Pair>& gates,
                                           const std::vector<std::array<Lit, 6>>& steps,
                                           const std::string& start, const std::string& finish,
                                           const std::string& graph, const std::string& lemma);

// ---- emit_terminal_bound.py -------------------------------------------------
void emit_terminal_bound(const fs::path& result, const fs::path& frontier,
                         const std::string& cnf_module, const fs::path& out,
                         const std::string& prefix = "");

// ---- emit_weighted_chain.py -------------------------------------------------
void emit_weighted_chain(const fs::path& evidence, const fs::path& out,
                         const std::string& frontier_module = "FreshRawInput",
                         const std::string& bridge_module = "GuardBridge",
                         const std::string& terminal_module = "RawTerminal",
                         const std::string& prefix = "");

// ---- emit_frontier_bound.py -------------------------------------------------
void emit_frontier_bound(const fs::path& original, const fs::path& frontier_dir,
                         const fs::path& out, const std::string& prefix = "");

// ---- emit_edge_composition.py -----------------------------------------------
void emit_edge_composition(const fs::path& folder, const fs::path& frontier,
                           const std::string& lo_module, const std::string& hi_module,
                           const fs::path& out, const std::string& frontier_module = "FreshRawInput",
                           const std::string& prefix = "");

// ---- emit_edge_bound.py / emit_pack_replay helpers --------------------------
// The affine ``Expr``/denotation text of the cone at ``lit`` over ``pins``
// (emit_booth_math.ast).  ``budget`` is the mutable expansion budget.
struct AstText {
    std::string expr;
    std::string denot;
};
[[nodiscard]] AstText ast_text(unsigned n, const std::vector<aig::Pair>& gates,
                               const std::vector<Lit>& pins, Lit lit,
                               std::optional<long> budget = std::nullopt);
[[nodiscard]] std::string array_text(const std::vector<Lit>& xs);
[[nodiscard]] std::string list_text(const std::vector<Lit>& xs);

// ---- emit_edge_bound.py -----------------------------------------------------
// Emit a typed affine and comparator replay for a direct carry-edge bound
// (emit_edge_bound.generate).  ``rule_files`` are the affine rule banks
// (affine.jsonl / affine-four.jsonl).  ``base_aig`` is required only for the
// arithmetic-screen-only ("reflected") receipts.
void emit_edge_bound(const fs::path& folder, const std::vector<fs::path>& rule_files,
                     const std::string& cnfmod, const fs::path& out, bool bind_only = false,
                     const std::optional<fs::path>& base_aig = std::nullopt,
                     const std::string& prefix = "");

// ---- emit_direct_chain.py ---------------------------------------------------
// For every direct screened edge in ``direct_paths`` (a JSON list of edge
// folders), emit the lower/upper ``CheckedBound`` leaves and the composed
// ``CheckedEdge`` module.  Returns the written module paths; edges with no typed
// arithmetic-only emitter are reported on stderr and skipped.
void emit_direct_chain(const fs::path& direct_paths, const fs::path& frontier,
                       const fs::path& out, const std::vector<fs::path>& rule_files,
                       const std::string& prefix = "");

// ---- emit_guard_selectors.py ------------------------------------------------
// Emit the comparison leaves and their conjunctions for the discovered guard
// selectors of a checked endpoint refinement (emit_guard_selectors.main).
void emit_guard_selectors(const fs::path& refinement, const fs::path& out,
                          const std::vector<fs::path>& rule_files, const std::string& prefix = "");

// ---- emit_guard_bridge.py ---------------------------------------------------
// Compose a reflected nested endpoint chain into an exact quotient interface
// (emit_guard_bridge.main).  ``endpoint_path`` selects the checked refinement by
// its directory name.
void emit_guard_bridge(const fs::path& evidence, const fs::path& out,
                       const std::string& endpoint_path = "",
                       const std::string& frontier_module = "FreshRawInput",
                       const std::string& prefix = "");

// ---- emit_row_aliases.py ----------------------------------------------------
// Fresh exact LRAT checks for the raw-discovered Booth row aliases.  Builds the
// XOR/OR mismatch circuit of every row's aliases over ``prefix_aig``, solves it
// with ``solver`` (CaDiCaL, writes ``proof.lrat``) and emits ``FreshAlias{i}``
// for each row of ``manifest`` (the search's ``arithmetic-rows.json``).
// ``reference_base`` (optional) is the *resolved audited module directory* the
// generated Lean must name in its ``include_str`` evidence references; when empty
// the evidence is both written and referenced under ``out``/``module_prefix``.
// When set, the evidence files are still written under ``out`` and are checked
// byte-for-byte against the referenced audited copies.
void emit_row_aliases(const fs::path& manifest, const fs::path& prefix_aig,
                      const fs::path& out, const std::string& solver,
                      const std::string& base_module = "CarryCut9Final",
                      const std::string& base_field = "frontier",
                      const std::string& module_prefix = "",
                      const fs::path& reference_base = {});

// ---- emit_booth_math.py -----------------------------------------------------
// The partial-product model's geometry helpers shared by the emitters.
[[nodiscard]] int model_stride(const std::string& model);
[[nodiscard]] long model_row_count(const std::string& model, long width);
[[nodiscard]] long model_row_width(const std::string& model, long width);
[[nodiscard]] bool cross_term_row(const spec::InputSpec& sp);
[[nodiscard]] std::vector<std::string> row_kinds(const std::string& model,
                                                 const spec::InputSpec& sp, bool swap);
[[nodiscard]] std::pair<const spec::Operand*, const spec::Operand*> operand_roles(
    const spec::InputSpec& sp, bool swap);
[[nodiscard]] bool operand_is_contiguous(const spec::Operand& op);
[[nodiscard]] std::vector<Lit> operand_literals(const spec::Operand& op);
[[nodiscard]] std::string lean_input_word(long offset, long width);
[[nodiscard]] std::string lean_operand_word(const spec::Operand& op);
[[nodiscard]] std::vector<Lit> control_pins(const spec::Operand& op, long row, int stride);

// Emit ``FreshWord`` and every ``FreshRow{j}`` (including the signed correction
// and cross rows) for the requested partial-product layout.  ``augmented`` is the
// run's augmented AIG (the gate geometry), ``rows`` the search's
// ``arithmetic-rows.json``; ``out`` is the rows module directory (the module
// prefix is applied to every generated name).
void emit_booth_math(const fs::path& augmented, const fs::path& rows, const fs::path& out,
                     const spec::InputSpec& sp, const std::string& base_module,
                     const std::string& base_field, const std::string& model,
                     const std::vector<long>& math_sign_rows, bool swap_operands,
                     const std::string& prefix = "");

// ---- emit_math_join.py ------------------------------------------------------
// Join the certified partial-product rows with the checked original-frontier
// theorem (``emit_math_join``), producing the ``InputSpec`` module whose
// ``normalized`` theorem states the requested result bit.
void emit_math_join(const spec::InputSpec& sp, const fs::path& out,
                    const std::string& fresh_input_module, long product_bit,
                    const std::string& model, bool swap_operands,
                    const std::string& prefix = "");

// Preserve the original row/edge source files and declarations, but compile
// their namespaces through shared modules on the audited import graph.
void combine_row_modules(const fs::path& rowdir, const fs::path& input_spec,
                         std::size_t count, const std::string& prefix = "");
void combine_edge_modules(const fs::path& out, const fs::path& datadir,
                          const std::string& prefix = "");

// ---- emit_cofactor_transfer.py ----------------------------------------------
// The scenario-B transfer ``good -> origPO = cofPO`` (emit_transfer), importing
// the checked LRAT core ``core_name``.
void emit_cofactor_transfer(const fs::path& out, const Json& receipt,
                            const std::string& core_name, const std::string& core_ns,
                            const std::string& ns, const std::string& prefix = "");

// The conditional top theorem ``multAssuming``/``macAssuming`` (emit_top); the
// RHS is the original semantic value ``S_a*S_b (+ S_c)`` at ``bit``.
void emit_cofactor_top(const fs::path& out, long order, long bit, long orig_po, long cof_po,
                       const std::string& ns, const std::string& transfer_ns,
                       const spec::InputSpec& base, const spec::InputSpec& cof,
                       const std::string& model, bool swap, const std::string& prefix = "");

// ---- emit_word_aggregate.py -------------------------------------------------
// Assemble a whole-word theorem from independently audited per-bit proofs.  For
// every result bit of the ``WordSpec`` this verifies the per-bit certificate
// (status/manifest/index/olean and the regenerated spec-dependent sources),
// recompiles the imported proof from those verified sources (the independent
// auditor ``lean_build_graph.py`` is invoked exactly as the Python reference
// does) and emits ``AffinityEngine.<prefix>.End2End`` stating ``word``/``wordMac``
// (a complete bijection) or ``conjunction`` only (a partial map).  A missing
// auditor (``--lean``) refuses the aggregate rather than trusting stored oleans.
struct WordAggregateOptions {
    fs::path aig;
    fs::path word_spec;
    fs::path runs;                   // run_word output directory (per-bit Bit{k}/)
    fs::path out;                    // aggregate Lean root
    std::string module_prefix{"Word"};
    fs::path report;                 // default <out>/word-aggregate-manifest.json
    fs::path lean;                   // Lean executable (required for a sound aggregate)
    std::vector<fs::path> lean_paths;
    fs::path lean_build_graph;       // path to search/lean_build_graph.py (the auditor)
    std::string python{"python3"};
    int cpus{0};
    int lean_seconds{220};
};
struct WordAggregateResult {
    fs::path manifest;
    std::string aggregate_theorem;
    std::string claim;
    std::string theorem;
};
WordAggregateResult emit_word_aggregate(const WordAggregateOptions& opts);

// The per-bit module resolver (lean_build_graph.find_source): the unique source
// of ``name`` under the ordered ``roots``, or an empty path when absent.  Throws
// std::runtime_error when the module resolves to more than one source (the B1
// source-root shadowing refusal).
[[nodiscard]] fs::path find_source(const std::string& name, const std::vector<fs::path>& roots);

// ---- prepare_lean.py --------------------------------------------------------
// The proof-source driver: reconstruct the complete Booth row list from the
// frozen search evidence (booth_splice.make_rows / booth_candidates.selectors),
// regenerate every ported module and write the build manifest.  ``support_dir``
// holds the fixed support modules (BoothMathSign.lean / PartialProductModels.lean
// / SignedArithmetic.lean) copied into the rows root when needed.
struct PrepareResult {
    fs::path manifest;
    std::string entry_module;
    std::string audit_theorem;
    std::vector<std::string> modules;
};
PrepareResult prepare_lean(const fs::path& raw, const fs::path& evidence, const fs::path& out,
                           const std::string& solver, const fs::path& support_dir,
                           const std::string& prefix = "");

// ---- prepare_lean_assumed.py ------------------------------------------------
// The scenario-B driver: assemble the unconditional cofactor certificate
// (prepare_lean), then the transfer (emit_cofactor_transfer) and the conditional
// top (emit_cofactor_transfer/emit_top) whose right-hand side is the *original*
// signed value.  ``transfer_dir`` holds the Python-produced transfer receipt.
struct AssumedResult {
    fs::path manifest;
    std::string audit_theorem;
};
AssumedResult prepare_lean_assumed(const fs::path& raw, const fs::path& cofactor,
                                   const fs::path& evidence, const fs::path& transfer_dir,
                                   const fs::path& out, const spec::AssumedSpec& assumed,
                                   const std::string& solver, const fs::path& support_dir,
                                   const std::string& prefix = "");

// Reconstruct the Booth reference row geometry on ``builder`` (which must already
// hold the augmented gates + structural canon).  Returns ``(sign, bits)`` per row.
[[nodiscard]] std::vector<std::pair<Lit, std::vector<Lit>>> make_rows(
    aig::Builder& builder, const spec::InputSpec& sp, bool swap_operands,
    const std::vector<long>& math_sign_rows, const std::string& model);

}  // namespace affinity_engine::detail::emit
