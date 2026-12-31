#pragma once
// Internal: the M5 G candidate-discovery / fitting port.
//
// Ports ``search/run_carry_discovery.py``, ``search/fit_sparse_carry_ranked.py``
// and ``search/find_bracket.py`` onto the P1.1 numerical layer: Eigen for the
// dense/sparse views and the OMP least-squares step (its SVD solve) and HiGHS
// for the continuous LP and the MIP fits.  The Python front end may be replaced
// by these routines behind the frozen ``candidate-roster.json``.
//
// The Python reference budgets the fits with wall-clock ``time_limit``.  A
// candidate set that depends on host cores or the clock is exactly the P3 root
// cause, so every solver call here is bounded by *node* / *iteration* counts and
// a fixed seed instead (M5-plan P2/P2.2); the roster is then independent of
// timing and machine load.
#include "affinity_engine/detail/aig.hpp"
#include "affinity_engine/detail/json.hpp"

#include <gmpxx.h>

#include <filesystem>
#include <map>
#include <optional>
#include <string>
#include <utility>
#include <vector>

namespace affinity_engine::detail::run {
struct RunControl;
}

namespace affinity_engine::detail::candidates {

using Int = mpz_class;
using Term = std::pair<long long, long long>;  // (literal, coefficient)

// One weighted-frontier term (``weighted-frontiers.json`` ``after`` row).
struct FrontierTerm {
    int weight{};
    long long literal{};
    long long coefficient{};
};

// ---- deterministic solver budgets (replace wall-clock limits) ---------------
struct Budget {
    long long lp_iterations{100000};   // HiGHS simplex_iteration_limit
    long long exact_nodes{4000};       // MIP node cap, first fit pass
    long long retry_nodes{8000};       // adaptive / gap retries
    long long bracket_nodes{4000};     // find_bracket MIP node cap
    int omp_steps{18};
    long long seed{190917};
};

// ---- fit_sparse_carry_ranked.py --------------------------------------------
struct FitRecord {
    int cut{-1};
    int pool{-1};
    int status{-1};
    long long samples{0};
    long long errors{-1};  // -1 when the Python row carries no ``errors`` field
    long long offset{0};
    std::vector<Term> terms;
    std::string method;    // local-lp / prefix-bound / constant / alias /
                           // greedy-integer / omp-root / ""
    std::string evidence;  // affine / prefix-bound / constant / alias
    bool direct{false};
    bool no_candidates{false};
    // Optional fields the Python row carries only on some paths.
    std::optional<int> original_pool;
    std::optional<long long> max_quantile;

    [[nodiscard]] Json to_json() const;
    [[nodiscard]] bool has_errors_field() const { return errors >= 0; }
    // True when the Python reference would let this record settle a cut.
    [[nodiscard]] bool is_exact() const { return errors == 0 && !no_candidates; }
};

struct FitRun {
    std::string input_sha;
    std::vector<FitRecord> records;
};

struct FitConfig {
    int first{4};
    int last{20};
    std::vector<int> only;  // when non-empty, fit only these cuts
    int pool{384};
    int max_coeff{2};
    int max_l1{16};
    Budget budget;
    double seconds{7};  // fit_sparse_carry_ranked.py --seconds (MILP time_limit)
};

// Port of fit_sparse_carry_ranked.py over an original.aig / augmented.aig /
// weighted-frontiers.json triple.
[[nodiscard]] FitRun fit_sparse_carry_ranked(const std::filesystem::path& original,
                                             const std::filesystem::path& augmented,
                                             const std::filesystem::path& frontier,
                                             const FitConfig& config);

// ---- find_bracket.py --------------------------------------------------------
struct BracketFit {
    int iteration{-1};
    long long training_bad{-1};
    long long stress_bad{-1};
    long long residual_min{0};
    long long residual_max{0};
    long long offset{0};
    std::vector<Term> terms;
};

struct BracketRecord {
    int cut{-1};
    int pool{-1};
    std::optional<BracketFit> fit;
};

struct BracketConfig {
    std::vector<int> cuts;
    int pool{160};
    Budget budget;
    double seconds{6};  // find_bracket.py --time (MILP time_limit)
    // Non-owning and valid for this synchronous call.  Candidate discovery uses
    // the default null control and therefore keeps its deterministic in-process
    // HiGHS path unchanged.
    const run::RunControl* control{nullptr};
};

// ``stop_code`` (when supplied) receives 0/1/2 with RunControl semantics.  No
// partial fit may be consumed after a nonzero code.
[[nodiscard]] std::vector<BracketRecord> find_bracket(const std::filesystem::path& original,
                                                       const std::filesystem::path& augmented,
                                                       const std::filesystem::path& frontier,
                                                       const BracketConfig& config,
                                                       int* stop_code = nullptr);


// ---- structural zero-carry bound (carry_bound.py) --------------------------
[[nodiscard]] bool prefix_carry_is_zero(const std::vector<FrontierTerm>& terms, int cut);

// ---- run_carry_discovery.py -------------------------------------------------
struct DiscoveryConfig {
    int jobs{1};
    Budget budget;  // exact/interval solver budgets
};

// Produce the candidate-roster.json object.  ``status_by_job`` records the
// in-process job outcome (0 ok, 1 failed); the caller decides the tool exit.
[[nodiscard]] Json run_carry_discovery(const std::filesystem::path& raw,
                                       const std::filesystem::path& frontier_dir,
                                       const std::filesystem::path& out_dir,
                                       const DiscoveryConfig& config,
                                       std::map<std::string, int>& status_by_job);

// ---- terminal-candidate recovery (deferred guarantee) -----------------------
// A missing terminal cut (``cut == product_bit == width - 1``) is the only
// candidate the downstream edges/tail cannot substitute with a cheaper interval:
// without it every terminal query degrades to a multi-hundred-second SAT
// attempt.  The adaptive/exact fits sometimes drop it under load, so it is worth
// one bounded retry -- but only *after* a nearby already-screened state has had
// its chance to close the proof without the final edge (M5 signed BP-AR-BL
// po63, where the terminal is closed from cut 60 and the retry would otherwise
// spend >20 min before the first carry edge).  The retry keeps the adaptive fit's
// deterministic node/seed budget *and* a wall-clock cap; on timeout it recovers
// nothing and the carry search falls back to the highest already-screened state,
// exactly like the Python reference.  Returns the exact terminal record, or
// nullopt when the retry fails or its budget expires.
struct TerminalRetryConfig {
    int product_bit{-1};  // terminal cut to fit (== width - 1)
    Budget budget;        // ``retry_nodes`` supplies the MIP node cap
    double seconds{60};   // wall-clock cap (fit_sparse_carry --seconds); 0 = unbounded
    int pool{760};
    int max_l1{20};
    int max_coeff{3};
};
[[nodiscard]] std::optional<FitRecord> recover_terminal_candidate(
    const std::filesystem::path& original,
    const std::filesystem::path& augmented,
    const std::filesystem::path& frontier,
    const TerminalRetryConfig& config);

// Read a weighted-frontiers.json ``after`` list: (weight, literal, coefficient).
[[nodiscard]] std::vector<FrontierTerm> load_frontier_terms(
    const std::filesystem::path& frontier);

}  // namespace affinity_engine::detail::candidates
