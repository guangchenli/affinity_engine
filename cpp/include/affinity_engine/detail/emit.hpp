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
// Streaming positive-hint RUP subset check of a textual LRAT proof in ``proof``
// against the DIMACS ``cnf`` file.  Throws std::runtime_error only on I/O.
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

}  // namespace affinity_engine::detail::emit
