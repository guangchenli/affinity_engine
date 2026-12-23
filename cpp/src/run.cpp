// Internal: in-process M5 P5 driver (see detail/run.hpp).  The carry search is
// the `ae-carry` algorithm moved out of its CLI so the Engine can call it;
// the proof-source generation is the ported `ae-emit` orchestration.
#include "affinity_engine/detail/run.hpp"

#include "affinity_engine/detail/aig.hpp"
#include "affinity_engine/detail/emit.hpp"
#include "affinity_engine/detail/io.hpp"
#include "affinity_engine/detail/json.hpp"
#include "affinity_engine/detail/sha256.hpp"

#include <algorithm>
#include <cstdlib>
#include <iostream>
#include <map>
#include <optional>
#include <set>
#include <string>
#include <vector>

namespace affinity_engine::detail::run {
namespace {

namespace search = affinity_engine::detail::search;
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

// Poll the control: returns 0 to continue, 1 if cancelled, 2 on the deadline.
int poll(const RunControl& control) {
    if (control.cancelled && control.cancelled()) return 1;
    if (control.remaining_seconds) {
        const double left = control.remaining_seconds();
        if (left <= 0) return 2;
    }
    return 0;
}

}  // namespace

CarrySearchOutcome run_carry_search(const CarrySearchInputs& in, const RunControl& control) {
    CarrySearchOutcome outcome;
    const Json summary = parse_json(read_file(in.frontier / "summary.json"), true);
    const Json identity = identity_of(summary);
    const Json roster = parse_json(read_file(in.roster), true);
    const fs::path out = in.out;
    fs::create_directories(out);

    const std::string raw_bytes = read_file(in.raw_aig);
    // The roster must name the same raw AIG as the frontier and the graph
    // (carry_edges.py:513-518); the ordinary carry path previously skipped this
    // so a stale or mixed roster could be searched (audit M4).
    if (const Json* roster_sha = roster.find("input_sha256"); !roster_sha || roster_sha->is_null() ||
        roster_sha->as_string() != sha256_hex(raw_bytes))
        throw WorkspaceError("the roster does not match the raw AIG");

    const auto raw = aig::Aig::parse(raw_bytes);
    const auto augmented = aig::Aig::parse(read_file(in.frontier / "augmented.aig"));
    if (raw.input_count != augmented.input_count || augmented.ands.size() < raw.ands.size() ||
        !std::equal(raw.ands.begin(), raw.ands.end(), augmented.ands.begin())) {
        throw WorkspaceError("augmented graph does not extend the original graph");
    }
    const std::vector<Column> columns = search::load_weighted_frontier(in.frontier);
    const std::vector<search::Rule> banks = search::load_affine_banks(in.frontier);
    const Rewriter rewriter(banks, augmented.input_count, &augmented.ands);

    search::SolverConfig solver;
    solver.solver_path = in.solver_path;
    solver.checker_path = in.checker_path;
    solver.conflicts = in.conflicts;
    solver.no_cert = in.no_cert;
    solver.inproc_rup = in.checker_path.empty();

    std::vector<Carry> candidates;
    {
        // carry_edges.py:541 builds a *set* of decoded carries before sorting, so
        // a record repeated across exact/interval is searched once.  Searching a
        // duplicate twice changed the edge folder numbering (audit L2).
        std::set<std::string> seen;
        auto add = [&](const Json& record) {
            Carry carry = Carry::from_record(record);
            if (seen.insert(carry.key()).second) candidates.push_back(std::move(carry));
        };
        for (const Json& record : roster.at("exact").as_array()) add(record);
        for (const Json& record : roster.at("interval").as_array()) add(record);
    }
    std::stable_sort(candidates.begin(), candidates.end(), [](const Carry& a, const Carry& b) {
        if (a.cut != b.cut) return a.cut < b.cut;
        if (a.width != b.width) return a.width < b.width;
        if (a.offset != b.offset) return a.offset < b.offset;
        return std::lexicographical_compare(a.terms.begin(), a.terms.end(), b.terms.begin(),
                                            b.terms.end());
    });

    const Carry start;
    std::map<std::string, std::optional<std::string>> latest;
    latest.emplace(carry_key(start), std::nullopt);
    // Provenance (audit A): every certified state records the screened state it
    // was reached from, so a terminal candidate can be traced back to the zero
    // state along recorded screenings.  A state whose width was read from a
    // default rather than its record keys differently and is not reachable.
    std::map<std::string, std::string> provenance;
    provenance.emplace(carry_key(start), std::string());
    std::vector<Json> attempts;
    std::set<std::string> attempted;

    const fs::path edges = out / "edges";
    fs::create_directories(edges);
    std::map<std::string, Json> carry_records;
    carry_records.emplace(carry_key(start), start.to_json());

    std::set<std::string> relaxed_keys;
    for (const Json& record : roster.at("interval").as_array())
        if (record.find("relaxed_from_exact") && !record.at("relaxed_from_exact").is_null())
            relaxed_keys.insert(Carry::from_record(record).key());

    for (std::size_t j = 0; j < candidates.size(); ++j) {
        const int p = poll(control);
        if (p == 1) {
            outcome.cancelled = true;
            outcome.detail = "cancelled during edge search";
            return outcome;
        }
        if (p == 2) {
            outcome.timed_out = true;
            outcome.detail = "deadline during edge search";
            return outcome;
        }
        const Carry& target = candidates[j];
        if (latest.count(carry_key(target))) continue;
        if (std::find(in.exclude_cuts.begin(), in.exclude_cuts.end(), target.cut) !=
            in.exclude_cuts.end())
            continue;
        // A recognized carry group makes a window up to MAX_GROUP_WINDOW
        // eligible; a relaxed (wider) unit interval widens the plain window only
        // when ``--allow-relaxed-window`` is set (carry_edges.py:543-560,
        // audit M5: the flag previously did not gate this at all).
        const bool relaxed = in.allow_relaxed_window && relaxed_keys.count(carry_key(target)) > 0;
        const int window = relaxed ? std::max(in.max_window, search::MAX_REFINEMENT_WINDOW)
                                   : in.max_window;
        struct Opt {
            Carry state;
            std::string key;
            bool has_group{false};
        };
        std::vector<Opt> opts;
        for (const auto& [key, path] : latest) {
            const Carry state = Carry::from_record(carry_records[key]);
            const int diff = target.cut - state.cut;
            if (diff <= 0 || diff > std::max(window, search::MAX_GROUP_WINDOW)) continue;
            if (attempted.count(carry_key(state) + "->" + carry_key(target))) continue;
            const bool has_group =
                !search::carry_groups(augmented.input_count, augmented.ands, state, target).empty();
            if (!has_group && diff > window) continue;
            opts.push_back({state, key, has_group});
        }
        std::sort(opts.begin(), opts.end(), [&](const Opt& a, const Opt& b) {
            if (a.has_group != b.has_group) return a.has_group;  // group-backed first
            const int da = target.cut - a.state.cut + a.state.width * 3;
            const int db = target.cut - b.state.cut + b.state.width * 3;
            if (da != db) return da < db;
            if (a.state.width != b.state.width) return a.state.width < b.state.width;
            if (a.state.cut != b.state.cut) return a.state.cut > b.state.cut;
            return std::lexicographical_compare(a.state.terms.begin(), a.state.terms.end(),
                                                b.state.terms.begin(), b.state.terms.end());
        });
        if (opts.size() > static_cast<std::size_t>(std::max(in.jobs, 1)))
            opts.resize(static_cast<std::size_t>(std::max(in.jobs, 1)));
        // Try the single most-preferred predecessor first; only fall back to the
        // rest if it fails (carry_edges.py:562-567).
        std::vector<std::vector<Opt>> batches(2);
        if (!opts.empty()) batches[0].push_back(opts[0]);
        for (std::size_t i = 1; i < opts.size(); ++i) batches[1].push_back(opts[i]);
        int k = 0;
        for (auto& options : batches) {
            for (const Opt& lo : options) {
                if (poll(control) == 1) {
                    outcome.cancelled = true;
                    outcome.detail = "cancelled during edge search";
                    return outcome;
                }
                const std::string name = "cut" + std::to_string(target.cut) + "-" +
                                         std::to_string(j) + "-via" + std::to_string(lo.state.cut) +
                                         "-" + std::to_string(k++);
                const fs::path folder = edges / name;
                search::EdgeOutcome edge = search::run_edge(raw.input_count, augmented.ands, columns,
                                                            lo.state, target, folder, rewriter, solver,
                                                            in.seconds, in.beam, &identity);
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
                    latest.emplace(carry_key(target), name);
                    carry_records.emplace(carry_key(target), target.to_json());
                    provenance[carry_key(target)] = carry_key(lo.state);
                    break;
                }
            }
            if (latest.count(carry_key(target))) break;
        }
    }

    // Publish the edge index once after the search.  It is written even when the
    // roster is empty (the Python reference always writes it), so the terminal
    // route and the proof emitters can always read the checked state.
    {
        std::vector<std::pair<std::string, Json>> idx;
        idx.emplace_back("original_sha256", Json::string(sha256_hex(read_file(in.raw_aig))));
        for (const auto& [key2, value] : identity.members()) idx.emplace_back(key2, value);
        std::vector<Json> verified;
        for (const auto& [key2, path] : latest) {
            auto record = carry_records.at(key2);
            std::vector<std::pair<std::string, Json>> with_path;
            for (const auto& [k3, v] : record.members()) with_path.emplace_back(k3, v);
            with_path.emplace_back("path", path ? Json::string(*path) : Json::null());
            verified.push_back(Json::object(std::move(with_path)));
        }
        idx.emplace_back("verified_up_to_screen_only", Json::array(std::move(verified)));
        idx.emplace_back("attempts", Json::array(attempts));
        idx.emplace_back("qualification",
                         Json::string("carry arithmetic/RUP screening only; not Lean"));
        search::save_json(edges / "index.json", Json::object(std::move(idx)));
    }

    // Endpoint refinement (carry_refine.py): bridge the width-one interval
    // states that reach an exact candidate.  Its screened attempts join the tail
    // index and its target states extend the terminal window.
    std::vector<Json> refinements;
    std::vector<Json> endpoint_verified;
    std::vector<Carry> endpoint_carries;
    if (in.refine) {
        search::EndpointInputs ref;
        ref.raw = in.raw_aig;
        ref.frontier = in.frontier;
        ref.roster = in.roster;
        ref.screened = edges / "index.json";
        ref.out = out / "endpoint";
        ref.solver = in.solver_path;
        ref.checker = in.checker_path;
        ref.seconds = std::max(60, in.seconds);
        ref.beam = in.beam;
        ref.attempts = in.refine_attempts;
        ref.samples = in.refine_samples;
        ref.conflicts = in.conflicts;
        ref.no_cert = in.no_cert;
        ref.prefer_short_chain = in.prefer_short_chain;
        search::run_endpoint_refinement(ref);
        if (fs::exists(out / "endpoint" / "index.json")) {
            const Json ep = parse_json(read_file(out / "endpoint" / "index.json"), true);
            for (const Json& record : ep.at("attempts").as_array()) {
                if (record.at("status").as_string() != "screened") continue;
                refinements.push_back(record);
                const Json& dst = record.at("dst");
                Carry carry = search::Carry::from_record(dst);
                if (const Json* width = dst.find("width"); width && !width->is_null())
                    carry.width = static_cast<int>(width->as_int().get_si());
                if (!latest.count(carry.key())) {
                    std::vector<std::pair<std::string, Json>> with_path;
                    for (const auto& [k3, v] : dst.members()) with_path.emplace_back(k3, v);
                    with_path.emplace_back(
                        "path", Json::string("endpoint/" + record.at("path").as_string()));
                    endpoint_verified.push_back(Json::object(std::move(with_path)));
                    endpoint_carries.push_back(carry);
                    // The bridge (src interval -> dst exact) joins the provenance
                    // chain so a refined terminal state remains traceable to zero.
                    if (record.find("src") && !record.at("src").is_null())
                        provenance.emplace(carry.key(),
                                           search::Carry::from_record(record.at("src")).key());
                }
            }
        }
    }

    // Tail index (final_edges): the checked edge states plus the endpoint target
    // states, and the screened refinements the route reads.
    std::vector<std::pair<std::string, Json>> tail;
    tail.emplace_back("original_sha256", Json::string(sha256_hex(read_file(in.raw_aig))));
    for (const auto& [key2, value] : identity.members()) tail.emplace_back(key2, value);
    std::vector<Json> verified;
    for (const auto& [key2, path] : latest) {
        auto record = carry_records.at(key2);
        std::vector<std::pair<std::string, Json>> with_path;
        for (const auto& [k3, v] : record.members()) with_path.emplace_back(k3, v);
        with_path.emplace_back("path", path ? Json::string(*path) : Json::null());
        verified.push_back(Json::object(std::move(with_path)));
    }
    for (const Json& record : endpoint_verified) verified.push_back(record);
    tail.emplace_back("refinements_and_tail_edges", Json::array(refinements));
    tail.emplace_back("verified_up_to_screen_only", Json::array(std::move(verified)));
    const fs::path tail_dir = out / "tail";
    fs::create_directories(tail_dir);
    search::save_json(tail_dir / "index.json", Json::object(std::move(tail)));

    // Terminal check.
    const int product_bit = static_cast<int>(summary.at("product_bit").as_int().get_si());
    const int output_index = static_cast<int>(summary.at("output_index").as_int().get_si());
    if (output_index < 0 || static_cast<std::size_t>(output_index) >= raw.outputs.size())
        throw WorkspaceError("output index is outside the AIG output list");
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
    for (const auto& [key2, path] : latest) {
        const Carry state = Carry::from_record(carry_records[key2]);
        if (!reachable(state.key())) continue;
        states.push_back(state);
    }
    for (const Carry& carry : endpoint_carries)
        if (reachable(carry.key())) states.push_back(carry);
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
        outcome.closed = false;
        outcome.detail = selection.reason;
        return outcome;
    }

    std::vector<Json> records;
    bool closed = false;
    for (std::size_t j = 0; j < selection.candidates.size() && !closed; ++j) {
        const int p = poll(control);
        if (p == 1) {
            outcome.cancelled = true;
            outcome.detail = "cancelled during terminal check";
            return outcome;
        }
        if (p == 2) {
            outcome.timed_out = true;
            outcome.detail = "deadline during terminal check";
            return outcome;
        }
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
        const std::string status = search::run_solver(solver, cand, in.seconds, 32, in.conflicts);

        std::vector<std::pair<std::string, Json>> rec;
        rec.emplace_back("status", Json::string(status));
        rec.emplace_back("source", Json::string(sha256_hex(read_file(in.raw_aig))));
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
    outcome.closed = closed;
    outcome.detail = closed ? "screened" : "unclosed";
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
