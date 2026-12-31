// Internal: in-process M5 P5 driver (see detail/run.hpp).  The carry search is
// the `ae-carry` algorithm moved out of its CLI so the Engine can call it;
// the proof-source generation is the ported `ae-emit` orchestration.
#include "affinity_engine/detail/run.hpp"

#include "affinity_engine/detail/aig.hpp"
#include "affinity_engine/detail/candidates.hpp"
#include "affinity_engine/detail/emit.hpp"
#include "affinity_engine/detail/io.hpp"
#include "affinity_engine/detail/json.hpp"
#include "affinity_engine/detail/sha256.hpp"

#include <algorithm>
#include <cerrno>
#include <chrono>
#include <cstdlib>
#include <iostream>
#include <limits>
#include <map>
#include <optional>
#include <set>
#include <signal.h>
#include <string>
#include <sys/wait.h>
#include <thread>
#include <unistd.h>
#include <vector>

namespace affinity_engine::detail::run {

ControlledChildWait wait_controlled_child(pid_t pid, const RunControl* control) {
    ControlledChildWait out;
    while (true) {
        const pid_t done = ::waitpid(pid, &out.status, WNOHANG);
        if (done == pid) return out;
        if (done < 0) {
            if (errno == EINTR) continue;
            out.wait_failed = true;
            return out;
        }
        if (const int stop = poll(control); stop != 0) {
            ::kill(pid, SIGKILL);
            while (::waitpid(pid, &out.status, 0) < 0 && errno == EINTR) {}
            out.stop_code = stop;
            return out;
        }
        std::this_thread::sleep_for(std::chrono::milliseconds(1));
    }
}

namespace {

namespace search = affinity_engine::detail::search;
namespace candidates = affinity_engine::detail::candidates;
using Json = affinity_engine::detail::Json;
using search::Carry;
using search::Column;
using search::Int;
using search::Rewriter;
using search::Row;

Json identity_of(const Json& summary) {
    std::vector<std::pair<std::string, Json>> members;
    for (const char* key : {"raw_sha256", "spec_sha256", "spec_version"})
        if (const Json* value = summary.find(key); value && !value->is_null())
            members.emplace_back(key, *value);
    return Json::object(std::move(members));
}

std::string carry_key(const Carry& carry) { return carry.key(); }

// ``candidate (not) in roster['interval']`` (carry_recovery.relax_exact_candidates
// / find_bracket append): Python compares the *whole* record, so a relaxed unit
// interval that shares cut/offset/terms with a plain interval is a distinct entry
// (audit N3).  Comparing only cut/offset/terms dropped the ``relaxed_from_exact``
// qualification and the relaxed edge was never searched.
bool interval_contains(const std::vector<Json>& interval, const Json& candidate) {
    const std::string want = candidate.canonical_dump();
    for (const Json& record : interval)
        if (record.canonical_dump() == want) return true;
    return false;
}

}  // namespace

CarrySearchOutcome run_carry_search(const CarrySearchInputs& in, const RunControl& control) {
    CarrySearchOutcome outcome;
    // Validate the budgets at the shared entry before any narrowing: a conflict
    // cap above the solver's 32-bit limit or a negative per-query time would be
    // narrowed/wrapped silently (audit G7).  ``in.conflicts == 0`` stays "no cap".
    if (in.seconds && *in.seconds < 0) throw WorkspaceError("solver seconds must be nonnegative");
    if (in.conflicts < 0 || in.conflicts > std::numeric_limits<int>::max())
        throw WorkspaceError("conflict budget exceeds the solver's supported range");
    const Json summary = parse_json(read_file(in.frontier / "summary.json"), true);
    const Json identity = identity_of(summary);
    const fs::path out = in.out;
    // Python's run_search requires a fresh output directory (run_search.py:87,
    // ``exist_ok=False``); carry_recovery only extends the *current* run's
    // evidence.  A reused directory would let a previous run's bridge/terminal
    // close a different specification (audit N1).  The Engine always hands a
    // fresh stage temp dir, so this rejects a reused CLI output directory only.
    if (fs::exists(out / "edges" / "index.json") || fs::exists(out / "tail" / "index.json") ||
        fs::exists(out / "endpoint" / "index.json") || fs::exists(out / "terminal" / "result.json"))
        throw WorkspaceError(
            "the output directory already contains a search result; refusing to reuse it "
            "(run_search.py requires a fresh directory)");
    fs::create_directories(out);

    // Any evidence read back from disk (tail/endpoint indices) must belong to
    // this run's raw/spec identity, so a stale bridge from another run can never
    // be merged into the current terminal (audit N1).
    auto check_evidence_identity = [&](const fs::path& path) {
        if (!fs::exists(path)) return;
        const Json doc = parse_json(read_file(path), true);
        for (const char* key : {"raw_sha256", "spec_sha256", "spec_version"}) {
            const Json* want = identity.find(key);
            if (!want || want->is_null()) continue;
            const Json* have = doc.find(key);
            if (!have || have->is_null() || have->canonical_dump() != want->canonical_dump())
                throw WorkspaceError(std::string("stale evidence (") + key +
                                     ") does not match the current frontier");
        }
    };

    const std::string raw_bytes = read_file(in.raw_aig);
    const std::string raw_sha = sha256_hex(raw_bytes);
    // The prepared frontier must belong to the supplied raw AIG before any
    // screening: otherwise a frontier for one output/graph could be accepted
    // against a different AIG and the receipt would carry two contradictory raw
    // identities (audit F1).  This is the shared entry, so the CLI is bound too.
    for (const char* key : {"raw_sha256", "original_sha256"})
        if (const Json* sha = summary.find(key); sha && !sha->is_null() &&
                                                 sha->as_string() != raw_sha)
            throw WorkspaceError("the prepared frontier is for a different AIG (" +
                                 std::string(key) + ")");
    const auto raw = aig::Aig::parse(raw_bytes);
    const auto augmented = aig::Aig::parse(read_file(in.frontier / "augmented.aig"));
    if (raw.input_count != augmented.input_count || augmented.ands.size() < raw.ands.size() ||
        !std::equal(raw.ands.begin(), raw.ands.end(), augmented.ands.begin())) {
        throw WorkspaceError("augmented graph does not extend the original graph");
    }
    const std::vector<Column> columns = search::load_weighted_frontier(in.frontier);
    // Every frontier literal must name a node of the augmented graph (or an
    // in-range constant); a literal that fit the wire type but indexed a
    // nonexistent node was previously narrowed to a different signal (audit F5).
    for (const Column& col : columns) {
        const long long lit = col.lit;
        if (lit <= 1) continue;
        if ((lit >> 1) > static_cast<long long>(augmented.input_count + augmented.ands.size()))
            throw WorkspaceError("weighted frontier literal is outside the augmented graph");
    }
    const std::vector<search::Rule> banks = search::load_affine_banks(in.frontier);
    const Rewriter rewriter(banks, augmented.input_count, &augmented.ands);

    search::SolverConfig solver;
    solver.solver_path = in.solver_path;
    solver.checker_path = in.checker_path;
    solver.conflicts = in.conflicts;
    solver.no_cert = in.no_cert;
    solver.inproc_rup = in.checker_path.empty();
    solver.control = &control;

    // Range-check the boundary integers: a frontier whose summary.product_bit /
    // output_index was inflated by 2^32 was previously narrowed silently and
    // accepted (audit R3).
    const int product_bit = search::json_as_int(summary.at("product_bit"));
    const int output_index = search::json_as_int(summary.at("output_index"));
    if (product_bit < 0) throw WorkspaceError("product bit is negative");
    if (output_index < 0 || static_cast<std::size_t>(output_index) >= raw.outputs.size())
        throw WorkspaceError("output index is outside the AIG output list");

    const Carry start;
    const fs::path edges = out / "edges";
    fs::create_directories(edges);
    const fs::path tail_dir = out / "tail";
    const fs::path endpoint_dir = out / "endpoint";

    // Persistent edge-search state.  ``latest`` maps a certified state key to the
    // folder that screened it (nullopt for the zero state); ``provenance`` records
    // the screened parent so the terminal can trace a candidate back to zero
    // (audit A).  ``attempted`` deduplicates edges across recovery rounds.
    std::map<std::string, std::optional<std::string>> latest;
    std::map<std::string, std::string> provenance;
    std::vector<Json> attempts;
    std::set<std::string> attempted;
    std::map<std::string, Json> carry_records;
    // The carry states in insertion order.  Python keeps its ``latest`` dict in
    // insertion order and derives the terminal candidates (and the published
    // verification order) from it; iterating the std::map reorders equal cuts by
    // their string key, which picked a different terminal candidate for tied
    // cuts (audit R8).
    std::vector<std::string> state_order;
    auto add_state = [&](const std::string& key, std::optional<std::string> path, const Json& record) {
        carry_records.emplace(key, record);
        if (!latest.count(key)) {
            latest.emplace(key, std::move(path));
            state_order.push_back(key);
        }
    };
    add_state(carry_key(start), std::nullopt, start.to_json());
    provenance.emplace(carry_key(start), std::string());

    // The roster must name the same raw AIG as the frontier and the graph
    // (carry_edges.py:513-518; audit M4).
    auto parse_roster = [&](const fs::path& path) -> Json {
        Json roster = parse_json(read_file(path), true);
        const Json* roster_sha = roster.find("input_sha256");
        if (!roster_sha || roster_sha->is_null() || roster_sha->as_string() != raw_sha)
            throw WorkspaceError("the roster does not match the raw AIG");
        return roster;
    };

    auto build_candidates = [&](const Json& roster) -> std::vector<Carry> {
        std::vector<Carry> list;
        // carry_edges.py:541 builds a *set* of decoded carries before sorting, so
        // a record repeated across exact/interval is searched once (audit L2).
        std::set<std::string> seen;
        auto add = [&](const Json& record) {
            Carry carry = Carry::from_record(record);
            if (seen.insert(carry.key()).second) list.push_back(std::move(carry));
        };
        for (const Json& record : roster.at("exact").as_array()) add(record);
        for (const Json& record : roster.at("interval").as_array()) add(record);
        std::stable_sort(list.begin(), list.end(), [](const Carry& a, const Carry& b) {
            if (a.cut != b.cut) return a.cut < b.cut;
            if (a.width != b.width) return a.width < b.width;
            if (a.offset != b.offset) return a.offset < b.offset;
            return std::lexicographical_compare(a.terms.begin(), a.terms.end(), b.terms.begin(),
                                                b.terms.end());
        });
        return list;
    };

    // A relaxed unit interval is only eligible when its ``relaxed_from_exact``
    // marker is *true*: the Python reference tests the value's truthiness
    // (carry_edges.py:543), so a record explicitly marked ``false`` must not
    // widen the window (audit R7).  An invalid marker type is rejected rather
    // than silently treated as relaxed.
    auto relaxed_keys = [&](const Json& roster) {
        std::set<std::string> keys;
        for (const Json& record : roster.at("interval").as_array()) {
            const Json* marker = record.find("relaxed_from_exact");
            if (!marker || marker->is_null()) continue;
            bool relaxed = false;
            if (marker->is_bool()) {
                relaxed = marker->as_bool();
            } else if (marker->is_int()) {
                relaxed = marker->as_int() != 0;
            } else {
                throw WorkspaceError(
                    "relaxed_from_exact must be a boolean or integer literal");
            }
            if (relaxed) keys.insert(Carry::from_record(record).key());
        }
        return keys;
    };

    // Publish the edge index.  Written even when the roster is empty (the Python
    // reference always writes it) so the terminal route and the proof emitters
    // can always read the checked state.
    auto publish_edges = [&]() {
        std::vector<std::pair<std::string, Json>> idx;
        idx.emplace_back("original_sha256", Json::string(raw_sha));
        for (const auto& [key2, value] : identity.members()) idx.emplace_back(key2, value);
        std::vector<Json> verified;
        for (const std::string& key2 : state_order) {
            std::vector<std::pair<std::string, Json>> with_path;
            const Json& record = carry_records.at(key2);
            for (const auto& [k3, v] : record.members()) with_path.emplace_back(k3, v);
            const auto& path = latest.at(key2);
            with_path.emplace_back("path", path ? Json::string(*path) : Json::null());
            verified.push_back(Json::object(std::move(with_path)));
        }
        idx.emplace_back("verified_up_to_screen_only", Json::array(std::move(verified)));
        idx.emplace_back("attempts", Json::array(attempts));
        idx.emplace_back("qualification",
                         Json::string("carry arithmetic/RUP screening only; not Lean"));
        search::save_json(edges / "index.json", Json::object(std::move(idx)));
    };

    // Seed the persistent state from a previously published edge index
    // (carry_edges.py --extend: latest <- previous states, seen <- previous
    // attempts, so a target already screened or a base->target pair already tried
    // is not retried).
    auto seed_maps = [&]() {
        // Within this in-process driver the ``attempts`` vector already holds the
        // edges published so far (the Python ``--extend`` reloads them from a
        // fresh process, but here re-appending the file copy would duplicate
        // them).  Rebuild the attempted set, and pick up any verified states the
        // merge writeback added (endpoint destinations) that are not yet in
        // ``latest``.
        const Json prev = parse_json(read_file(edges / "index.json"), true);
        attempted.clear();
        for (const Json& record : attempts) {
            Carry base = Carry::from_record(record.at("base"));
            Carry target = Carry::from_record(record.at("target"));
            attempted.insert(base.key() + "->" + target.key());
        }
        for (const Json& record : prev.at("verified_up_to_screen_only").as_array()) {
            Carry carry = Carry::from_record(record);
            const std::string key = carry.key();
            const Json& path = record.at("path");
            add_state(key, path.is_null() ? std::optional<std::string>{}
                                          : std::optional<std::string>(path.as_string()),
                      carry.to_json());
        }
    };

    // One carry-edge pass over the roster.  ``extend`` continues a published edge
    // index; the folder prefix ``extend-{batch}-`` avoids colliding with the
    // original names (carry_edges.py --extend).  Returns 0 ok / 1 cancelled /
    // 2 deadline.
    auto run_edges = [&](const Json& roster, bool extend, bool allow_relaxed,
                         const std::vector<int>& exclude) -> int {
        const std::vector<Carry> candidates = build_candidates(roster);
        const std::set<std::string> relaxed = relaxed_keys(roster);
        if (extend) seed_maps();
        const int batch = static_cast<int>(attempts.size());
        for (std::size_t j = 0; j < candidates.size(); ++j) {
            const int p0 = poll(control);
            if (p0 == 1) return 1;
            if (p0 == 2) return 2;
            const Carry& target = candidates[j];
            if (latest.count(carry_key(target))) continue;
            if (std::find(exclude.begin(), exclude.end(), target.cut) != exclude.end())
                continue;
            // A bracket-only unit interval whose column already carries a
            // *certified exact* state is a redundant target: the exact state
            // certifies that cut and dominates the interval as a predecessor,
            // while the interval's own edge can be a hard pinned query that
            // spends its whole budget without a verdict (M5 radix:
            // radix4-area_speed-high's `interval-mid` cut 33 stalls the pass).
            // Skip it so a stray interval candidate cannot block the chain.  The
            // guard only fires once the exact is already in ``latest``; if the
            // exact never screens, the interval stays eligible.
            if (target.width > 0) {
                bool exact_certified = false;
                for (const std::string& key : state_order) {
                    const Carry state = Carry::from_record(carry_records.at(key));
                    if (state.cut == target.cut && state.width == 0) { exact_certified = true; break; }
                }
                if (exact_certified) continue;
            }
            // A recognized carry group makes a window up to MAX_GROUP_WINDOW
            // eligible; a relaxed (wider) unit interval widens the plain window
            // only when ``allow_relaxed`` is set (carry_edges.py:543-560, M5).
            const bool is_relaxed = allow_relaxed && relaxed.count(carry_key(target)) > 0;
            const int window = is_relaxed ? std::max(in.max_window, search::MAX_REFINEMENT_WINDOW)
                                          : in.max_window;
            struct Opt {
                Carry state;
                std::string key;
                bool has_group{false};
            };
            std::vector<Opt> opts;
            // Iterate the states in *insertion* order.  The string-keyed map
            // sorts "...,-1" before "...,-2", which picked a different tied
            // predecessor than Python (which keeps its ``latest`` dict in
            // insertion order; audit F8).
            for (const std::string& key : state_order) {
                const auto& path = latest.at(key);
                (void)path;
                const Carry state = Carry::from_record(carry_records.at(key));
                const int diff = target.cut - state.cut;
                if (diff <= 0 || diff > std::max(window, search::MAX_GROUP_WINDOW)) continue;
                if (attempted.count(carry_key(state) + "->" + carry_key(target))) continue;
                const bool has_group =
                    !search::carry_groups(augmented.input_count, augmented.ands, state, target).empty();
                if (!has_group && diff > window) continue;
                opts.push_back({state, key, has_group});
            }
            // Python's ``sorted`` is stable and its insertion order (the roster's
            // (cut,width,offset,terms) order) breaks ties; make the sort stable
            // and compare the offset as well so a tied predecessor is deterministic
            // (audit F8).
            // Python's predecessor key is exactly
            // ``(group is None, target.cut - x.cut + x.width*3, x.width, -x.cut,
            //   x.terms)`` (carry_edges.py:559-561).  It never compares ``x.offset``;
            // inserting an offset tiebreak ahead of ``terms`` (D13) reordered tied
            // predecessors and could miss a zero-round closure (audit G5).
            // Prefer an adjacent exact predecessor (a width-zero state one cut
            // below the target) ahead of Python's carry-group ordering: a wide
            // group-backed edge can spend its whole per-query budget while the
            // neighbouring one-bit edge closes at once (M5 c42-HC perf; the
            // ``20 -> 27`` edge ate 5000000 conflicts while ``26 -> 27`` closed
            // in milliseconds).  The rest keep Python's order, so a failed probe
            // still falls back to the historical (group-backed) predecessor.
            std::stable_sort(opts.begin(), opts.end(), [&](const Opt& a, const Opt& b) {
                const int da = target.cut - a.state.cut;
                const int db = target.cut - b.state.cut;
                if ((a.state.width == 0 && da == 1) != (b.state.width == 0 && db == 1))
                    return a.state.width == 0 && da == 1;  // adjacent exact first
                if (a.has_group != b.has_group) return a.has_group;  // group-backed next
                const int wa = da + a.state.width * 3;
                const int wb = db + b.state.width * 3;
                if (wa != wb) return wa < wb;
                if (a.state.width != b.state.width) return a.state.width < b.state.width;
                if (a.state.cut != b.state.cut) return a.state.cut > b.state.cut;
                return std::lexicographical_compare(a.state.terms.begin(), a.state.terms.end(),
                                                    b.state.terms.begin(), b.state.terms.end());
            });
            // The predecessor cap is independent of the search's parallelism
            // (``jobs``): a single-core run probes several predecessors instead
            // of only the first, so a failed first predecessor no longer gives
            // up on the whole target (M5 c42-HC perf).
            const std::size_t cap = static_cast<std::size_t>(std::max(in.pred_candidates, 1));
            if (opts.size() > cap) opts.resize(cap);
            // Tiered budget (carry_edges.py:562-567 generalised): screen every
            // candidate with a small conflict budget first, then retry the
            // survivors -- or the whole list when the screen closed nothing --
            // with the full budget.  One hard wide edge can thus no longer
            // starve the later, cheaper candidates.
            std::vector<long long> budgets;
            const long long probe =
                in.conflicts > 0 ? std::min(in.conflicts, in.probe_conflicts) : 0;
            if (probe > 0 && probe < in.conflicts) budgets.push_back(probe);
            budgets.push_back(in.conflicts);
            search::SolverConfig tier_solver = solver;
            int k = 0;
            for (const long long budget : budgets) {
                if (latest.count(carry_key(target))) break;
                tier_solver.conflicts = budget;
                for (const Opt& lo : opts) {
                    // A late deadline (code 2) before an edge must abort here
                    // too; only checking cancel (1) consumed the timeout marker
                    // and let the round finish as a plain unclosed run (R4).
                    const int stop = poll(control);
                    if (stop == 1) return 1;
                    if (stop == 2) return 2;
                    const std::string name =
                        (extend ? "extend-" + std::to_string(batch) + "-" : "") +
                        "cut" + std::to_string(target.cut) + "-" + std::to_string(j) + "-via" +
                        std::to_string(lo.state.cut) + "-" + std::to_string(k++);
                    const fs::path folder = edges / name;
                    search::EdgeOutcome edge = search::run_edge(raw.input_count, augmented.ands,
                                                                columns, lo.state, target, folder,
                                                                rewriter, tier_solver, in.seconds,
                                                                in.beam, &identity);
                    if (edge.stop_code != 0) return edge.stop_code;
                    attempted.insert(carry_key(lo.state) + "->" + carry_key(target));
                    std::vector<std::pair<std::string, Json>> row;
                    row.emplace_back("base", lo.state.to_json());
                    row.emplace_back("target", target.to_json());
                    row.emplace_back("path", Json::string(name));
                    std::vector<std::pair<std::string, Json>> checks;
                    for (const auto& [side, phase] : edge.states)
                        checks.emplace_back(side, Json::string(phase));
                    row.emplace_back("checks", Json::object(std::move(checks)));
                    row.emplace_back("status", Json::string(edge.accepted ? "screened" : "unclosed"));
                    attempts.push_back(Json::object(std::move(row)));
                    if (edge.accepted && !latest.count(carry_key(target))) {
                        add_state(carry_key(target), name, target.to_json());
                        provenance[carry_key(target)] = carry_key(lo.state);
                        break;
                    }
                }
            }
        }
        publish_edges();
        return 0;
    };

    // Endpoint refinement (carry_refine.py): bridge the width-one interval states
    // that reach an exact candidate.  ``extend``/``stop_after`` mirror the
    // recovery-period call (carry_recovery.py:90-96).
    auto run_refine = [&](const fs::path& roster_path, const fs::path& screened, bool extend,
                          bool stop_after) -> int {
        search::EndpointInputs ref;
        ref.raw = in.raw_aig;
        ref.frontier = in.frontier;
        ref.roster = roster_path;
        ref.screened = screened;
        ref.out = endpoint_dir;
        ref.solver = in.solver_path;
        ref.checker = in.checker_path;
        ref.seconds = in.seconds;
        ref.control = &control;
        ref.beam = 28;
        ref.attempts = in.refine_attempts;
        ref.samples = in.refine_samples;
        ref.conflicts = in.conflicts;
        ref.no_cert = in.no_cert;
        // The Python reference always drives carry_refine with
        // ``--prefer-short-chain`` (run_search.py:188, carry_recovery.py:94);
        // short chains are preferred so the endpoint work reaches the terminal
        // sooner.  The caller's explicit flag can only reinforce this.
        ref.prefer_short_chain = true;
        ref.extend = extend;
        ref.stop_after_success = stop_after;
        return search::run_endpoint_refinement(ref).stop_code;
    };

    auto collect_states = [&]() -> std::vector<Carry> {
        std::vector<Carry> states;
        auto reachable = [&](const std::string& key) {
            std::set<std::string> seen;
            std::string cur = key;
            while (true) {
                if (!seen.insert(cur).second) return false;  // cycle: not traceable
                auto it = provenance.find(cur);
                if (it == provenance.end()) return false;     // no recorded parent
                if (it->second.empty()) return true;          // reached the zero state
                cur = it->second;
            }
        };
        for (const std::string& key2 : state_order) {
            const Carry state = Carry::from_record(carry_records.at(key2));
            if (!reachable(state.key())) continue;
            states.push_back(state);
        }
        return states;
    };

    // Terminal check (check_terminal.py) over ``states``.  On success the state
    // list also feeds the endpoint target states collected from refinement.
    // ``ctl`` is the control to poll: the early terminal uses a budget-capped
    // control (audit G6/G1) while the later terminals use the run control.
    int abort_code = 0;
    auto run_terminal_on = [&](const std::vector<Carry>& states, bool rename_existing,
                               const std::string& label, const RunControl& ctl) -> bool {
        if (rename_existing && fs::is_directory(out / "terminal")) {
            fs::create_directories(out / "terminal-attempts");
            fs::rename(out / "terminal", out / "terminal-attempts" / label);
        }
        const auto selection = search::select_terminal(Carry{product_bit, 0, 0, {}}, states, 13);
        const fs::path terminal = out / "terminal";
        fs::create_directories(terminal);
        if (selection.candidates.empty()) {
            std::vector<std::pair<std::string, Json>> result;
            result.emplace_back("status", Json::string(selection.reason));
            result.emplace_back("cut", Json::integer(product_bit));
            result.emplace_back("closed_by_external_screen", Json::boolean(false));
            result.emplace_back("attempts", Json::array({}));
            for (const auto& [key2, value] : identity.members()) result.emplace_back(key2, value);
            if (selection.highest_exact_cut)
                result.emplace_back("highest_exact_cut", Json::integer(*selection.highest_exact_cut));
            else
                result.emplace_back("highest_exact_cut", Json::null());
            search::save_json(terminal / "result.json", Json::object(std::move(result)));
            // The write itself can outlive the deadline (a slow filesystem); a
            // stop observed after the last write must still prevent the commit
            // (audit G6).
            if (const int after = poll(ctl); after != 0) abort_code = after;
            return false;
        }

        std::vector<Json> records;
        bool closed = false;
        for (std::size_t j = 0; j < selection.candidates.size() && !closed; ++j) {
            const int p = poll(ctl);
            if (p == 1) { abort_code = 1; return false; }
            if (p == 2) { abort_code = 2; return false; }
            const Carry& candidate = selection.candidates[j];
            const int dist = product_bit - candidate.cut;
            const int width = dist + 1;
            const Int modulus = Int(1) << width;
            Int constant = candidate.offset;
            Row weights;
            for (const auto& [l, c] : candidate.terms) weights[l] += c;
            for (const Column& col : columns)
                if (col.w >= candidate.cut && col.w <= product_bit)
                    weights[col.lit] += col.coef << (col.w - candidate.cut);
            std::vector<std::vector<long long>> heap(static_cast<std::size_t>(width) + 1);
            std::vector<std::pair<int, long long>> tokens;
            for (auto& [l, x] : weights) {
                long long lit = l;
                Int cx = x;
                mpz_fdiv_r(cx.get_mpz_t(), cx.get_mpz_t(), modulus.get_mpz_t());
                if (cx * 2 > modulus) cx -= modulus;
                if (cx < 0) {
                    constant += cx;
                    lit ^= 1;
                    cx = -cx;
                }
                for (int w = 0; w < width; ++w)
                    if (mpz_tstbit(cx.get_mpz_t(), w) && lit) {
                        heap[static_cast<std::size_t>(w)].push_back(lit);
                        tokens.emplace_back(w, lit);
                    }
            }
            Int cwrap = constant;
            mpz_fdiv_r(cwrap.get_mpz_t(), cwrap.get_mpz_t(), modulus.get_mpz_t());
            for (int w = 0; w < width; ++w)
                if (mpz_tstbit(cwrap.get_mpz_t(), w)) {
                    heap[static_cast<std::size_t>(w)].push_back(1);
                    tokens.emplace_back(w, 1);
                }
            aig::Builder b(augmented.input_count);
            b.set_gates_with_canon(augmented.ands);
            long long carry = 0;
            std::vector<std::array<long long, 6>> steps;
            std::vector<long long> sum_bits;
            for (int w = 0; w < width; ++w) {
                auto& h = heap[static_cast<std::size_t>(w)];
                while (h.size() > 2) {
                    long long x = h.back(); h.pop_back();
                    long long y = h.back(); h.pop_back();
                    long long z = h.back(); h.pop_back();
                    auto [s, k0] = b.full_adder(x, y, z);
                    if (s) h.push_back(s);
                    if (k0) heap[static_cast<std::size_t>(w) + 1].push_back(k0);
                    steps.push_back({static_cast<long long>(w), x, y, z, s, k0});
                }
                auto& q = heap[static_cast<std::size_t>(w)];
                long long x = q.empty() ? 0 : q[0];
                long long y = q.size() > 1 ? q[1] : 0;
                auto [s, k0] = b.full_adder(x, y, carry);
                steps.push_back({static_cast<long long>(w), x, y, carry, s, k0});
                sum_bits.push_back(s);
                carry = k0;
            }
            const long long level = sum_bits.back();
            const aig::Lit base = raw.outputs[static_cast<std::size_t>(output_index)];
            const aig::Lit root = b.lxor(static_cast<aig::Lit>(level), base);
            const fs::path cand = terminal / ("candidate-" + std::to_string(j));
            fs::create_directories(cand);
            write_file(cand / "mismatch.cnf", aig::dimacs(b.gates(), augmented.input_count, root));
            write_file(cand / "graph.hex", hex_encode(b.encode({root})));
            const std::vector<unsigned> live = aig::cone(b.gates(), augmented.input_count, root);
            std::string nodes;
            for (auto v : live)
                nodes += std::to_string(static_cast<long long>(v) - augmented.input_count - 1) + " ";
            write_file(cand / "nodes", nodes);
            // The external query must obey the remaining total budget; and once
            // it returns, the deadline/cancel is rechecked *before* this receipt
            // can mark the run closed (a query that outlived the budget must not
            // commit; audit F6).  The remaining time is passed through *without*
            // truncating to whole seconds (``max(1, int(left))`` rounded a
            // positive remainder down to one second and could overrun or stall a
            // query that still had budget; audit G6).
            std::optional<double> query_seconds = in.seconds;
            search::SolverConfig query_solver = solver;
            query_solver.control = &ctl;
            if (ctl.remaining_seconds) {
                const double left = ctl.remaining_seconds();
                if (left <= 0) { abort_code = 2; return false; }
                query_seconds = query_seconds ? std::min(*query_seconds, left) : left;
                // The in-process solver terminator is bounded by the caller's
                // remaining budget through ``cfg.control`` (polled by the
                // adapter), so the per-query wall stays the reference's soft
                // guard (``max(seconds, 600)``); overriding it with
                // ``query_seconds`` capped the early terminal at the 16-second
                // solver-seconds value and made it miss a ~15-second query that
                // the Python reference closes within its 300-second stage
                // budget (M5 DT_RP perf).
                query_solver.hang_seconds = std::max(query_solver.hang_seconds, *query_seconds);
            }
            const std::string status =
                search::run_solver(query_solver, cand, query_seconds, 32, in.conflicts);
            if (const int after = poll(ctl); after != 0) {
                abort_code = after;
                return false;
            }
            std::vector<std::pair<std::string, Json>> rec;
            rec.emplace_back("status", Json::string(status));
            rec.emplace_back("source", Json::string(raw_sha));
            rec.emplace_back("output_index", Json::integer(output_index));
            rec.emplace_back("orig", Json::integer(base));
            rec.emplace_back("window_width", Json::integer(width));
            rec.emplace_back("candidate", candidate.to_json());
            rec.emplace_back("expected", Json::integer(level));
            rec.emplace_back("normalized_const", Json::integer(cwrap));
            std::vector<Json> token_json;
            for (const auto& [c, l] : tokens)
                token_json.push_back(Json::array({Json::integer(c), Json::integer(l)}));
            rec.emplace_back("normalized_terms", Json::array(std::move(token_json)));
            std::vector<Json> trace_json;
            for (const auto& s : steps)
                trace_json.push_back(Json::array({Json::integer(s[0]), Json::integer(s[1]),
                                                  Json::integer(s[2]), Json::integer(s[3]),
                                                  Json::integer(s[4]), Json::integer(s[5])}));
            rec.emplace_back("pack_trace", Json::array(std::move(trace_json)));
            std::vector<Json> word_json;
            for (long long s : sum_bits) word_json.push_back(Json::integer(s));
            rec.emplace_back("word", Json::array(std::move(word_json)));
            rec.emplace_back("root", Json::integer(root));
            rec.emplace_back("path", Json::string(cand.filename().string()));
            rec.emplace_back("qualification", Json::string("external RUP checked, not Lean"));
            for (const auto& [key2, value] : identity.members()) rec.emplace_back(key2, value);
            const Json receipt = Json::object(std::move(rec));
            search::save_json(cand / "receipt.json", receipt);
            records.push_back(receipt);
            if (status == "rup_checked") closed = true;
        }
        std::vector<std::pair<std::string, Json>> result;
        result.emplace_back("attempts", Json::array(records));
        result.emplace_back("closed_by_external_screen", Json::boolean(closed));
        for (const auto& [key2, value] : identity.members()) result.emplace_back(key2, value);
        search::save_json(terminal / "result.json", Json::object(std::move(result)));
        // Re-check the deadline/cancel after the final receipt write and before
        // the caller can commit: a successful receipt whose write outlived the
        // budget must be discarded, not committed (audit G6).
        if (const int after = poll(ctl); after != 0) abort_code = after;
        return closed;
    };

    // ---- pass 1: candidate edge search (deferring the final bit) --------------
    // Python's run_search.py:145-185 screens every cut *except* the product bit
    // first, tries a nearby early terminal, and only then spends the budget on
    // the deferred final edge (second pass).  Deferring it lets a nearby terminal
    // close without the expensive last edge (fullmac2 closes early from cut 3).
    Json initial_roster = parse_roster(in.roster);
    std::vector<int> pass1_exclude = in.exclude_cuts;
    if (std::find(pass1_exclude.begin(), pass1_exclude.end(), product_bit) == pass1_exclude.end())
        pass1_exclude.push_back(product_bit);
    switch (run_edges(initial_roster, false, in.allow_relaxed_window, pass1_exclude)) {
        case 1: outcome.cancelled = true; outcome.detail = "cancelled during edge search"; return outcome;
        case 2: outcome.timed_out = true; outcome.detail = "deadline during edge search"; return outcome;
        default: break;
    }

    // ---- tail / final-edge chase (run_search.final_edges) ---------------------
    std::vector<Json> refinements;
    std::vector<Json> endpoint_verified;
    std::vector<Carry> endpoint_carries;
    std::set<std::string> endpoint_seen;
    // Pick up the screened endpoint refinements written by a run_refine call.
    auto collect_refinements = [&]() {
        if (!fs::exists(endpoint_dir / "index.json")) return;
        const Json ep = parse_json(read_file(endpoint_dir / "index.json"), true);
        for (const Json& record : ep.at("attempts").as_array()) {
            if (record.at("status").as_string() != "screened") continue;
            refinements.push_back(record);
            const Json& dst = record.at("dst");
            Carry carry = Carry::from_record(dst);
            if (const Json* width = dst.find("width"); width && !width->is_null())
                carry.width = static_cast<int>(width->as_int().get_si());
            if (!latest.count(carry.key()) && endpoint_seen.insert(carry.key()).second) {
                std::vector<std::pair<std::string, Json>> with_path;
                for (const auto& [k3, v] : dst.members()) with_path.emplace_back(k3, v);
                with_path.emplace_back(
                    "path", Json::string("endpoint/" + record.at("path").as_string()));
                endpoint_verified.push_back(Json::object(std::move(with_path)));
                endpoint_carries.push_back(carry);
                if (record.find("src") && !record.at("src").is_null())
                    provenance.emplace(carry.key(),
                                       Carry::from_record(record.at("src")).key());
            }
        }
    };
    // Build the tail index.  With ``connect_edges`` it also chases the deferred
    // final exact carries (run_search.py final_edges:41-56): from the nearest
    // nine columns, at most two exact predecessors, beam 24.  The tail must not
    // merely summarize states and bridges.
    auto build_tail = [&](bool connect_edges) {
        std::vector<std::pair<std::string, Json>> tail;
        tail.emplace_back("original_sha256", Json::string(raw_sha));
        for (const auto& [key2, value] : identity.members()) tail.emplace_back(key2, value);
        const std::vector<std::string> keys = state_order;  // snapshot: chase may add states
        std::vector<Json> verified;
        for (const std::string& key2 : keys) {
            const Json& record = carry_records.at(key2);
            std::vector<std::pair<std::string, Json>> with_path;
            for (const auto& [k3, v] : record.members()) with_path.emplace_back(k3, v);
            const auto& path = latest.at(key2);
            with_path.emplace_back("path", path ? Json::string(*path) : Json::null());
            verified.push_back(Json::object(std::move(with_path)));
        }
        for (const Json& record : endpoint_verified) verified.push_back(record);
        std::vector<Json> connect = refinements;
        if (connect_edges) {
            std::set<std::string> endpoint_keys;
            for (const Carry& state : endpoint_carries) endpoint_keys.insert(state.key());
            for (const Json& item : initial_roster.at("exact").as_array()) {
                if (abort_code != 0) break;
                const Carry candidate = Carry::from_record(item);
                if (latest.count(candidate.key()) || endpoint_keys.count(candidate.key())) continue;
                std::vector<Carry> opts;
                // A tail edge screened for an earlier candidate is immediately
                // eligible as a predecessor of later candidates, just like the
                // Python dict updated after each successful final_edges call.
                for (const std::string& key2 : state_order) {
                    const Carry state = Carry::from_record(carry_records.at(key2));
                    const int span = candidate.cut - state.cut;
                    if (state.width == 0 && span > 0 && span <= 9) opts.push_back(state);
                }
                // Python's final_edges builds ``states`` from the screened edge
                // states *and* the endpoint-refined destinations; include both so
                // a refinement-only predecessor is eligible too.
                for (const Carry& state : endpoint_carries) {
                    const int span = candidate.cut - state.cut;
                    if (state.width == 0 && span > 0 && span <= 9) opts.push_back(state);
                }
                std::stable_sort(opts.begin(), opts.end(), [&](const Carry& a, const Carry& b) {
                    const int da = candidate.cut - a.cut, db = candidate.cut - b.cut;
                    if (da != db) return da < db;
                    return std::lexicographical_compare(a.terms.begin(), a.terms.end(),
                                                        b.terms.begin(), b.terms.end());
                });
                const std::size_t cap = std::min<std::size_t>(opts.size(), 2);
                for (std::size_t k = 0; k < cap; ++k) {
                    const int stop = poll(control);
                    if (stop == 1) { abort_code = 1; break; }
                    if (stop == 2) { abort_code = 2; break; }
                    const Carry& pre = opts[k];
                    const std::string name = "cut" + std::to_string(candidate.cut) + "-via" +
                                             std::to_string(pre.cut) + "-" + std::to_string(k);
                    const fs::path folder = tail_dir / name;
                    search::EdgeOutcome edge =
                        search::run_edge(raw.input_count, augmented.ands, columns, pre, candidate,
                                         folder, rewriter, solver, in.seconds, 24, &identity);
                    if (edge.stop_code != 0) { abort_code = edge.stop_code; break; }
                    attempted.insert(carry_key(pre) + "->" + carry_key(candidate));
                    std::vector<std::pair<std::string, Json>> row;
                    row.emplace_back("path", Json::string("tail/" + name));
                    row.emplace_back("source", pre.to_json());
                    row.emplace_back("dest", candidate.to_json());
                    std::vector<std::pair<std::string, Json>> checks;
                    for (const auto& [side, phase] : edge.states)
                        checks.emplace_back(side, Json::string(phase));
                    row.emplace_back("checks", Json::object(std::move(checks)));
                    row.emplace_back("status", Json::string(edge.accepted ? "screened" : "unclosed"));
                    connect.push_back(Json::object(std::move(row)));
                    if (edge.accepted && !latest.count(candidate.key())) {
                        const Json candidate_record = candidate.to_json();
                        add_state(candidate.key(), "tail/" + name, candidate_record);
                        provenance[candidate.key()] = pre.key();
                        std::vector<std::pair<std::string, Json>> with_path;
                        for (const auto& [k3, v] : candidate_record.members())
                            with_path.emplace_back(k3, v);
                        with_path.emplace_back("path", Json::string("tail/" + name));
                        verified.push_back(Json::object(std::move(with_path)));
                        break;
                    }
                }
            }
        }
        tail.emplace_back("refinements_and_tail_edges", Json::array(std::move(connect)));
        tail.emplace_back("verified_up_to_screen_only", Json::array(std::move(verified)));
        fs::create_directories(tail_dir);
        search::save_json(tail_dir / "index.json", Json::object(std::move(tail)));
    };

    // ---- early terminal (independent budget) ----------------------------------
    // A nearby already-screened cut can close the proof without paying for the
    // deferred final edge; the early terminal has its own budget (Python
    // --early-terminal-seconds, default 300) so an expensive query does not
    // consume the run budget.  On success still materialize the tail index.
    {
        std::vector<Carry> states = collect_states();
        RunControl early = control;
        const int early_budget = in.early_terminal_seconds;
        if (early_budget > 0) {
            const auto early_start = std::chrono::steady_clock::now();
            const auto parent = control.remaining_seconds;
            early.remaining_seconds = [parent, early_budget, early_start]() -> double {
                const double used = std::chrono::duration<double>(
                                        std::chrono::steady_clock::now() - early_start).count();
                double left = static_cast<double>(early_budget) - used;
                if (parent) left = std::min(left, parent());
                return left;
            };
        }
        const bool closed = run_terminal_on(states, false, "terminal-early", early);
        if (abort_code == 1) {
            outcome.cancelled = true; outcome.detail = "cancelled during early terminal"; return outcome;
        }
        if (abort_code == 2) {
            // The *early* budget may be exhausted while the run still has budget;
            // only a global stop aborts, otherwise chase the deferred final edge.
            const int global = poll(control);
            if (global == 1) { outcome.cancelled = true; outcome.detail = "cancelled during early terminal"; return outcome; }
            if (global == 2) { outcome.timed_out = true; outcome.detail = "deadline during early terminal"; return outcome; }
            abort_code = 0;
        } else if (closed) {
            build_tail(false);
            outcome.closed = true;
            outcome.detail = "screened";
            return outcome;
        }
    }

    // Is the final bit already an exact screened state?  (run_search.py:177-191)
    auto final_verified = [&]() {
        for (const std::string& key2 : state_order) {
            const Carry state = Carry::from_record(carry_records.at(key2));
            if (state.width == 0 && state.cut == product_bit) return true;
        }
        return false;
    };

    // ---- deferred terminal-candidate guarantee --------------------------------
    // Only reached when the early terminal did not close (an early success
    // returned above): a nearby already-screened state might still close the
    // proof without the deferred final edge, so the guarantee must not pre-empt
    // it (M5 signed BP-AR-BL po63 closes from cut 60; the old discovery-side
    // retry spent ~20 min on the hard cut-63 MILP before the first carry edge).
    // When the roster still lacks a *verified* terminal-cut record, re-fit it
    // once with the adaptive node budget and a wall-clock cap; the deferred
    // final-edge pass below then screens it.  A missing terminal cut is the only
    // candidate the edges/tail stage cannot substitute, so this preserves the
    // radix remediation (radix8_mux-area-high po1 needs cut 29).
    auto roster_has_terminal_exact = [&]() -> bool {
        for (const Json& record : initial_roster.at("exact").as_array()) {
            if (search::json_as_int(record.at("cut")) != product_bit) continue;
            const Json* evidence = record.find("evidence");
            if (evidence && evidence->is_string() && evidence->as_string() == "alias")
                continue;  // an alias is unverified and the reference re-probes it
            return true;
        }
        return false;
    };
    if (!final_verified() && !roster_has_terminal_exact()) {
        const int p = poll(control);
        if (p == 1) { outcome.cancelled = true; outcome.detail = "cancelled before terminal retry"; return outcome; }
        if (p == 2) { outcome.timed_out = true; outcome.detail = "deadline before terminal retry"; return outcome; }
        candidates::TerminalRetryConfig tc;
        tc.product_bit = product_bit;
        double cap = static_cast<double>(in.terminal_retry_seconds);
        if (control.remaining_seconds) cap = std::min(cap, control.remaining_seconds());
        tc.seconds = cap > 0 ? cap : 0;  // a spent budget disables the wall clock
        std::optional<candidates::FitRecord> recovered;
        try {
            recovered = candidates::recover_terminal_candidate(
                in.raw_aig, in.frontier / "augmented.aig", in.frontier, tc);
        } catch (const std::exception& error) {
            std::cerr << "terminal retry: " << error.what() << '\n';
        }
        // Re-check the cancel/deadline after the (possibly long) synchronous fit
        // before the recovered candidate can influence the search (audit G6).
        if (const int after = poll(control); after != 0) {
            abort_code = after;
            if (after == 1) { outcome.cancelled = true; outcome.detail = "cancelled after terminal retry"; }
            else { outcome.timed_out = true; outcome.detail = "deadline after terminal retry"; }
            return outcome;
        }
        if (recovered) {
            std::vector<Json> exact = initial_roster.at("exact").as_array();
            exact.push_back(recovered->to_json());
            std::vector<std::pair<std::string, Json>> members;
            for (const auto& [key2, value] : initial_roster.members())
                if (key2 != "exact") members.emplace_back(key2, value);
            members.emplace_back("exact", Json::array(std::move(exact)));
            initial_roster = Json::object(std::move(members));
            search::save_json(in.roster, initial_roster);
        }
    }

    // ---- second pass: un-defer the final bit, then refine ---------------------
    if (!final_verified()) {
        switch (run_edges(initial_roster, true, in.allow_relaxed_window, in.exclude_cuts)) {
            case 1: outcome.cancelled = true; outcome.detail = "cancelled during final edge search"; return outcome;
            case 2: outcome.timed_out = true; outcome.detail = "deadline during final edge search"; return outcome;
            default: break;
        }
    }
    if (!final_verified() && in.refine_attempts > 0) {
        const int p = poll(control);
        if (p == 1) { outcome.cancelled = true; outcome.detail = "cancelled before refinement"; return outcome; }
        if (p == 2) { outcome.timed_out = true; outcome.detail = "deadline before refinement"; return outcome; }
        switch (run_refine(in.roster, edges / "index.json", false, false)) {
            case 1: outcome.cancelled = true; outcome.detail = "cancelled during refinement"; return outcome;
            case 2: outcome.timed_out = true; outcome.detail = "deadline during refinement"; return outcome;
            default: break;
        }
        collect_refinements();
    }

    build_tail(true);
    if (abort_code == 1) { outcome.cancelled = true; outcome.detail = "cancelled during tail search"; return outcome; }
    if (abort_code == 2) { outcome.timed_out = true; outcome.detail = "deadline during tail search"; return outcome; }

    // ---- terminal check -------------------------------------------------------
    {
        // check_terminal.py consumes the tail index directly.  Preserve its
        // direct-edge -> endpoint -> new-tail insertion order for tied cuts and
        // for the stable three-candidate selection window.
        std::vector<Carry> states;
        const Json tail_index = parse_json(read_file(tail_dir / "index.json"), true);
        for (const Json& record : tail_index.at("verified_up_to_screen_only").as_array())
            states.push_back(Carry::from_record(record));
        bool closed = run_terminal_on(states, true, "terminal", control);
        if (abort_code == 1) { outcome.cancelled = true; outcome.detail = "cancelled during terminal check"; return outcome; }
        if (abort_code == 2) { outcome.timed_out = true; outcome.detail = "deadline during terminal check"; return outcome; }
        if (closed) {
            outcome.closed = true;
            outcome.detail = "screened";
            return outcome;
        }
    }

    // ---- recovery rounds (carry_recovery.py + run_search.py:145-210) ----------
    if (in.recovery_rounds > 0) {
        Json roster = initial_roster;
        const fs::path expanded = in.roster.parent_path() / "recovery-roster.json";
        search::save_json(expanded, roster);

        std::set<std::string> terminal_inputs;
        std::set<int> probed;
        auto keys_of = [](const std::vector<Carry>& states) {
            std::set<std::string> keys;
            for (const Carry& s : states) keys.insert(s.key());
            return keys;
        };
        auto exact_window = [&](const std::vector<Carry>& states) {
            std::set<std::string> keys;
            for (const Carry& s : states)
                if (s.width == 0 && product_bit - s.cut >= 0 &&
                    product_bit - s.cut < search::MAX_EDGE_WINDOW)
                    keys.insert(s.key());
            return keys;
        };
        auto refinement_count = [&]() -> long long {
            if (!fs::exists(endpoint_dir / "index.json")) return 0;
            return static_cast<long long>(
                parse_json(read_file(endpoint_dir / "index.json"), true).at("attempts").as_array().size());
        };

        // Merge the on-disk evidence, first checking that it belongs to this
        // run's raw/spec identity (audit N1).
        auto merge_states = [&]() {
            check_evidence_identity(tail_dir / "index.json");
            check_evidence_identity(endpoint_dir / "index.json");
            return search::merge_receipts(edges, tail_dir, endpoint_dir);
        };
        // Propagate a run_edges/refine/poll abort code so a cancellation or a
        // deadline during recovery is not reported as a plain unclosed run
        // (audit N6).
        auto note = [&](int rc) { if (rc != 0) abort_code = rc; return rc != 0; };
        auto poll_abort = [&]() { const int p = poll(control); if (p != 0) abort_code = p; return p != 0; };

        std::vector<Carry> states = merge_states();
        terminal_inputs = exact_window(states);

        auto abort_now = [&]() -> bool {
            if (abort_code == 1) { outcome.cancelled = true; outcome.detail = "cancelled during recovery"; }
            else if (abort_code == 2) { outcome.timed_out = true; outcome.detail = "deadline during recovery"; }
            return abort_code != 0;
        };

        for (int round = 1; round <= in.recovery_rounds && abort_code == 0; ++round) {
            const std::string label = "recovery-" + std::to_string(round);
            const std::set<std::string> before = keys_of(states);
            const long long previous_attempts = refinement_count();

            // extend + refine
            if (note(run_edges(roster, true, true, in.exclude_cuts))) break;
            states = merge_states();
            if (in.refine_attempts > 0) {
                if (poll_abort()) break;
                if (note(run_refine(expanded, edges / "index.json", true, true))) break;
                if (poll_abort()) break;
            }
            states = merge_states();

            if (keys_of(states) != before) {
                // new states: propagate
                if (note(run_edges(roster, true, true, in.exclude_cuts))) break;
                states = merge_states();
            } else {
                // no progress: relax the deepest exact candidate into a unit interval
                std::vector<Json> relaxed =
                    search::relax_exact_candidates(raw.input_count, raw.ands,
                                                   roster.at("exact").as_array(), states);
                std::vector<Json> fresh;
                for (const Json& candidate : relaxed)
                    if (!interval_contains(roster.at("interval").as_array(), candidate))
                        fresh.push_back(candidate);
                if (!fresh.empty()) {
                    std::vector<Json> interval = roster.at("interval").as_array();
                    for (const Json& candidate : fresh) interval.push_back(candidate);
                    std::vector<std::pair<std::string, Json>> members;
                    for (const auto& [k, v] : roster.members())
                        if (k != "interval") members.emplace_back(k, v);
                    members.emplace_back("interval", Json::array(std::move(interval)));
                    roster = Json::object(std::move(members));
                    search::save_json(expanded, roster);
                    if (note(run_edges(roster, true, true, in.exclude_cuts))) break;
                    states = merge_states();
                    if (in.refine_attempts > 0) {
                        if (note(run_refine(expanded, edges / "index.json", true, true))) break;
                    }
                    states = merge_states();
                }
            }

            if (keys_of(states) == before) {
                if (poll_abort()) break;
                std::vector<int> cuts = search::probe_cuts(states, product_bit, probed);
                if (cuts.empty()) {
                    // An interval at the output can exhaust the column probes
                    // while several exact endpoint pairs still await screening.
                    if (refinement_count() > previous_attempts) continue;
                    break;
                }
                for (int cut : cuts) probed.insert(cut);
                candidates::BracketConfig bc;
                bc.cuts = cuts;
                bc.pool = 380;
                bc.budget = candidates::Budget{};
                bc.control = &control;
                int bracket_stop = 0;
                std::vector<candidates::BracketRecord> records;
                try {
                    // find_bracket wants the frontier *directory* and appends
                    // ``weighted-frontiers.json`` itself; passing the file made
                    // every recovery fit read a bogus path and be dropped (N2).
                    records = candidates::find_bracket(in.raw_aig,
                                                       in.frontier / "augmented.aig",
                                                       in.frontier, bc, &bracket_stop);
                } catch (const std::exception& error) {
                    // Report a fit failure explicitly; an empty ``records`` from a
                    // successful call means "no bracket", not "fit failed" (N2).
                    std::cerr << "recovery find_bracket failed: " << error.what() << '\n';
                    records.clear();
                }
                // A stopped fit returns no usable records and bypasses all
                // subsequent roster writes, edge searches and terminal commits.
                if (note(bracket_stop)) break;
                if (poll_abort()) break;
                std::vector<Json> interval = roster.at("interval").as_array();
                for (const candidates::BracketRecord& record : records) {
                    if (!record.fit || record.fit->training_bad != 0 || record.fit->stress_bad != 0)
                        continue;
                    std::vector<Json> terms;
                    for (const candidates::Term& term : record.fit->terms)
                        terms.push_back(Json::array({Json::integer(term.first), Json::integer(term.second)}));
                    std::vector<std::pair<std::string, Json>> obj;
                    obj.emplace_back("cut", Json::integer(record.cut));
                    obj.emplace_back("offset", Json::integer(record.fit->offset - 1));
                    obj.emplace_back("terms", Json::array(std::move(terms)));
                    obj.emplace_back("bracket_only", Json::boolean(true));
                    Json candidate = Json::object(std::move(obj));
                    if (!interval_contains(interval, candidate)) interval.push_back(candidate);
                }
                if (interval.size() != roster.at("interval").as_array().size()) {
                    std::vector<std::pair<std::string, Json>> members;
                    for (const auto& [k, v] : roster.members())
                        if (k != "interval") members.emplace_back(k, v);
                    members.emplace_back("interval", Json::array(std::move(interval)));
                    roster = Json::object(std::move(members));
                    search::save_json(expanded, roster);
                }
                if (note(run_edges(roster, true, true, in.exclude_cuts))) break;
                states = merge_states();
                if (in.refine_attempts > 0) {
                    if (note(run_refine(expanded, edges / "index.json", true, true))) break;
                }
                states = merge_states();
                if (note(run_edges(roster, true, true, in.exclude_cuts))) break;
                states = merge_states();
            }

            std::set<std::string> new_inputs = exact_window(states);
            bool gained = false;
            for (const std::string& key : new_inputs)
                if (!terminal_inputs.count(key)) gained = true;
            if (gained) {
                for (const std::string& key : new_inputs) terminal_inputs.insert(key);
                const bool closed = run_terminal_on(states, true, label + "-terminal", control);
                if (abort_now()) return outcome;
                if (closed) {
                    outcome.closed = true;
                    outcome.detail = "screened";
                    return outcome;
                }
            }
        }
        // Check the deadline/cancel once more after the final round's work, so
        // a stop requested during the last unit of work is not dropped (R4).
        if (abort_code == 0) {
            const int p = poll(control);
            if (p != 0) abort_code = p;
        }
        if (abort_now()) return outcome;
    }

    // A deadline or cancellation observed during the final unit of work (or in
    // the zero-recovery-round path, which skips the recovery poll above) must
    // still prevent the unclosed commit and be reported as a stop (audit F6).
    if (abort_code == 0) {
        const int p = poll(control);
        if (p != 0) abort_code = p;
    }
    if (abort_code == 1) {
        outcome.cancelled = true;
        outcome.detail = "cancelled before commit";
        return outcome;
    }
    if (abort_code == 2) {
        outcome.timed_out = true;
        outcome.detail = "deadline before commit";
        return outcome;
    }
    outcome.closed = false;
    outcome.detail = "unclosed";
    return outcome;
}

ProofSourceResult generate_proof_source(const ProofSourceInputs& in, const RunControl& control) {
    namespace emit = affinity_engine::detail::emit;
    ProofSourceResult result;
    const fs::path evidence = in.evidence;
    const fs::path out = in.out;
    fs::create_directories(out);

    const Json summary = parse_json(read_file(evidence / "frontier" / "summary.json"), true);
    const std::string raw_bytes = read_file(in.raw_aig);
    if (const Json* sha = summary.find("original_sha256");
        sha && !sha->is_null() && sha->as_string() != sha256_hex(raw_bytes)) {
        throw WorkspaceError("the supplied raw AIG is not the one in the witness");
    }

    // original-source.hex: the exact raw AIG bytes, embedded by the emitters.
    write_file(out / "original-source.hex", hex_encode(raw_bytes));

    const emit::Route route = emit::read_route(evidence);
    const std::string leaf_path = route.terminal.at("path").as_string();
    const fs::path leaf_folder = evidence / "terminal" / leaf_path;
    const std::string leaf_module = emit::leaf_name(leaf_folder);

    auto leaf_src = emit::emit_screened_lrat_artifact(leaf_folder, out, out / "original-source.hex",
                                                      in.prefix);
    if (!leaf_src) throw WorkspaceError("terminal receipt is not rup_checked");
    result.modules.push_back(leaf_src->filename().string());

    emit::emit_frontier_bound(in.raw_aig, evidence / "frontier",
                              emit::dest(out, "FreshRawInput", in.prefix), in.prefix);
    result.modules.push_back("FreshRawInput.lean");

    emit::emit_terminal_bound(leaf_folder, evidence / "frontier" / "weighted-frontiers.json",
                              leaf_module, emit::dest(out, "RawTerminal", in.prefix), in.prefix);
    result.modules.push_back("RawTerminal.lean");

    emit::emit_weighted_chain(evidence, emit::dest(out, "WeightedChain", in.prefix), "FreshRawInput",
                              "GuardBridge", "RawTerminal", in.prefix);
    result.modules.push_back("WeightedChain.lean");

    result.entry_module = emit::module_name("WeightedChain", in.prefix);
    result.audit_theorem = emit::namespace_name("WeightedChain", in.prefix) + ".retained";

    // build-manifest.json, written last and never marked audited.
    std::vector<std::pair<std::string, Json>> manifest;
    manifest.emplace_back("source_sha256", Json::string(sha256_hex(raw_bytes)));
    manifest.emplace_back("raw_sha256", Json::string(sha256_hex(raw_bytes)));
    for (const char* key : {"spec_sha256", "spec_version"})
        if (const Json* v = summary.find(key); v && !v->is_null())
            manifest.emplace_back(key, *v);
    if (const Json* w = summary.find("input_widths"); w && !w->is_null())
        manifest.emplace_back("input_widths", *w);
    for (const char* key : {"product_bit", "output_index"})
        if (const Json* v = summary.find(key); v && !v->is_null()) manifest.emplace_back(key, *v);
    manifest.emplace_back("entry", Json::string(emit::dest(out, "WeightedChain", in.prefix).string()));
    manifest.emplace_back("roots", Json::array({Json::string(out.string())}));
    manifest.emplace_back("audit_theorem", Json::string(result.audit_theorem));
    manifest.emplace_back("root_lrat_wrappers", Json::integer(1));
    manifest.emplace_back("status", Json::string("sources_generated_not_audited"));
    const Json doc = Json::object(std::move(manifest));
    result.manifest_path = out / "build-manifest.json";
    write_file(result.manifest_path, doc.canonical_dump() + "\n");
    (void)control;
    return result;
}

}  // namespace affinity_engine::detail::run
