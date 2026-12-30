// carry_refine.py: refine abstract one-unit carries with local endpoint
// certificates.  The recursive lower/upper obligation references the previous
// interval plus its digit; candidate guard cubes are learned from regenerated
// simulations, but completeness is decided by exact proofs, never the samples.
//
// Every equality edge is proven under a learned guard ``c`` (or the direct
// endpoint root): the SAT query asserts ``root ∧ ¬c``, i.e. the endpoint root
// implies the guard, and the guard is carried into the query condition and the
// receipt.  A guard-gated equality is therefore never replayed as an
// unconditional rewrite (M5 plan P2.1).
#include "affinity_engine/detail/search.hpp"

#include "affinity_engine/detail/io.hpp"
#include "affinity_engine/detail/run.hpp"
#include "affinity_engine/detail/sha256.hpp"

#include <algorithm>
#include <deque>
#include <map>
#include <set>
#include <tuple>

namespace affinity_engine::detail::search {
namespace {

long long as_ll(const Json& value) { return value.as_int().get_si(); }

Json row_json(const Row& row) {
    std::vector<Json> out;
    for (const auto& [lit, coef] : row) out.push_back(Json::array({Json::integer(lit), Json::integer(coef)}));
    return Json::array(std::move(out));
}

Json steps_json(const std::vector<std::pair<long long, Int>>& steps) {
    std::vector<Json> out;
    for (const auto& [j, c] : steps) out.push_back(Json::array({Json::integer(j), Json::integer(c)}));
    return Json::array(std::move(out));
}

Json list_json(const std::vector<long long>& items) {
    std::vector<Json> out;
    for (long long value : items) out.push_back(Json::integer(value));
    return Json::array(std::move(out));
}

Json object_with(Json base, const std::vector<std::pair<std::string, Json>>& extra) {
    std::vector<std::pair<std::string, Json>> members;
    for (const auto& [k, v] : base.members()) members.emplace_back(k, v);
    for (const auto& [k, v] : extra) members.emplace_back(k, v);
    return Json::object(std::move(members));
}

std::string pack_key(const BitVec& bits) { return bits.pack_lsb_bytes(); }

}  // namespace

// ---- implied / substitute (carry_refine.py) ---------------------------------
namespace {

bool contains(const std::vector<long long>& row, long long value) {
    return std::find(row.begin(), row.end(), value) != row.end();
}

}  // namespace

ImpliedTrail implied(const std::vector<Pair>& gates, unsigned n, long long l) {
    std::vector<std::vector<long long>> clauses;
    std::map<long long, std::vector<std::size_t>> where;
    auto add = [&](std::vector<long long> ls) {
        std::vector<long long> row;
        for (long long z : ls) {
            if (z == 0) continue;
            if (contains(row, z)) continue;
            row.push_back(z);
        }
        if (contains(row, 1)) return;
        for (long long z : row)
            for (long long other : row)
                if (z == (other ^ 1)) return;
        const std::size_t j = clauses.size();
        clauses.push_back(row);
        for (long long z : row) where[z].push_back(j);
    };
    for (std::size_t index = 0; index < gates.size(); ++index) {
        const long long k = static_cast<long long>(n) + 1 + static_cast<long long>(index);
        const long long z = 2 * k;
        const long long x = static_cast<long long>(gates[index][0]);
        const long long y = static_cast<long long>(gates[index][1]);
        add({z ^ 1, x});
        add({z ^ 1, y});
        add({z, x ^ 1, y ^ 1});
    }
    ImpliedTrail trail;
    trail.values[0] = 0;
    std::deque<std::pair<long long, long long>> queue;
    queue.emplace_back(l, -1);
    auto value = [&](long long lit) -> std::optional<int> {
        auto it = trail.values.find(lit >> 1);
        if (it == trail.values.end()) return std::nullopt;
        return it->second ^ static_cast<int>(lit & 1);
    };
    while (!queue.empty()) {
        const auto [v, via] = queue.front();
        queue.pop_front();
        auto current = value(v);
        if (current && *current == 1) continue;
        if (current && *current == 0) {
            trail.conflict = true;
            return trail;
        }
        trail.values[v >> 1] = 1 ^ static_cast<int>(v & 1);
        trail.reasons.emplace_back(v, via);
        for (std::size_t j : where[v ^ 1]) {
            const auto& clause = clauses[j];
            bool satisfied = false;
            for (long long t : clause) {
                auto tv = value(t);
                if (tv && *tv == 1) { satisfied = true; break; }
            }
            if (satisfied) continue;
            std::vector<long long> pending;
            for (long long t : clause)
                if (!value(t).has_value()) pending.push_back(t);
            if (pending.empty()) {
                trail.conflict = true;
                return trail;
            }
            if (pending.size() == 1) queue.emplace_back(pending[0], static_cast<long long>(j));
        }
    }
    return trail;
}

SubstituteResult substitute(const Row& row, const std::map<long long, int>& known) {
    SubstituteResult result;
    Int off = lin_offset(row);
    for (const auto& [l, c] : row) {
        if (l == -1) continue;
        auto it = known.find(l >> 1);
        if (it == known.end()) {
            result.row[l] = c;
            continue;
        }
        const int value = it->second ^ static_cast<int>(l & 1);
        off += value * c;
        result.uses.emplace_back(l, value);
    }
    if (off != 0) result.row[-1] = off;
    return result;
}

// ---- guard cubes (carry_refine.cubes) ---------------------------------------
std::vector<std::vector<long long>> guard_cubes(const SampleSet& sample, unsigned n,
                                                long long limit_node, const BitVec& wanted,
                                                const BitVec& wrong,
                                                const std::vector<unsigned>& nodes, int beam) {
    if (wanted.count() == 0 || wrong.count() == 0) return {};
    std::set<unsigned> variable_set;
    for (unsigned v = 1; v <= n; ++v) variable_set.insert(v);
    for (unsigned v : nodes) variable_set.insert(v);

    std::map<std::string, long long> feat;  // masked signature -> literal (first wins)
    for (unsigned v : variable_set) {
        if (static_cast<long long>(v) > limit_node) continue;
        if (v >= sample.signatures.size()) continue;
        for (int ph = 0; ph < 2; ++ph) {
            const long long lit = 2 * static_cast<long long>(v) + ph;
            BitVec s = sample.signatures[v];
            if (ph) { s ^= sample.mask; }
            BitVec intra = s;
            intra &= wanted;
            if (intra.count() != wanted.count()) continue;  // s & wanted == wanted
            BitVec masked = s;
            masked &= wrong;
            if (masked.count() == wrong.count()) continue;  // s & wrong != wrong
            const std::string key = pack_key(masked);
            feat.emplace(key, lit);
        }
    }
    struct Candidate { BitVec mask; long long lit; };
    std::vector<Candidate> pool;
    for (const auto& [key, lit] : feat) {
        BitVec mask = BitVec::from_lsb_bytes(key, sample.size);
        pool.push_back({mask, lit});
    }
    std::sort(pool.begin(), pool.end(), [](const Candidate& a, const Candidate& b) {
        if (a.mask.count() != b.mask.count()) return a.mask.count() < b.mask.count();
        return a.lit < b.lit;
    });
    if (pool.size() > 1200) pool.resize(1200);

    struct Node { BitVec remain; std::vector<long long> seq; };
    std::vector<Node> front;
    front.push_back({wrong, {}});
    std::set<std::string> visited{pack_key(wrong)};
    std::vector<std::vector<long long>> sol;
    for (int round = 0; round < 7; ++round) {
        std::map<std::string, std::vector<long long>> nxt;
        for (const Node& node : front) {
            for (const Candidate& cand : pool) {
                BitVec y = node.remain;
                y &= cand.mask;
                if (visited.count(pack_key(y))) continue;
                std::vector<long long> hit = node.seq;
                hit.push_back(cand.lit);
                std::sort(hit.begin(), hit.end());
                if (y.count() == 0) {
                    sol.push_back(hit);
                } else {
                    auto it = nxt.find(pack_key(y));
                    if (it == nxt.end() || hit < it->second) nxt[pack_key(y)] = hit;
                }
            }
        }
        if (!sol.empty()) break;
        std::vector<Node> candidates;
        for (const auto& [key, seq] : nxt)
            candidates.push_back({BitVec::from_lsb_bytes(key, sample.size), seq});
        std::sort(candidates.begin(), candidates.end(), [](const Node& a, const Node& b) {
            if (a.remain.count() != b.remain.count()) return a.remain.count() < b.remain.count();
            return a.seq < b.seq;
        });
        front.clear();
        for (std::size_t k = 0; k < candidates.size() && static_cast<int>(k) < beam; ++k)
            front.push_back(candidates[k]);
        for (const Node& node : front) visited.insert(pack_key(node.remain));
        if (front.empty()) break;
    }
    std::sort(sol.begin(), sol.end(), [](const auto& a, const auto& b) {
        if (a.size() != b.size()) return a.size() < b.size();
        return a < b;
    });
    sol.erase(std::unique(sol.begin(), sol.end()), sol.end());
    if (sol.size() > 12) sol.resize(12);
    return sol;
}

// ---- Refiner ----------------------------------------------------------------
Refiner::Refiner(unsigned n, const std::vector<Pair>& gates, const std::vector<Pair>& gates0,
                 const std::vector<Column>& columns, const Rewriter& rewriter,
                 const SolverConfig& solver, std::optional<double> seconds, int beam,
                 const std::filesystem::path& out, long long conflicts, const Json* identity,
                 RefinerCachePtr cache)
    : n_(n), gates_(gates), gates0_(gates0), columns_(columns), rewriter_(rewriter),
      solver_(solver), seconds_(seconds), beam_(beam), out_(out), conflicts_(conflicts),
      identity_(identity), cache_(std::move(cache)) {}

bool Refiner::solve_query(Builder& b, long long root, const std::filesystem::path& folder,
                          const Json& trace) {
    if (run::poll(solver_.control) != 0) return false;
    std::filesystem::create_directories(folder);
    const aig::Lit lroot = static_cast<aig::Lit>(root);
    write_file(folder / "mismatch.cnf", aig::dimacs(b.gates(), b.input_count(), lroot));
    write_file(folder / "graph.hex", hex_encode(b.encode({lroot})));
    const auto live = aig::cone(b.gates(), b.input_count(), lroot);
    std::string nodes;
    for (unsigned v : live)
        nodes += std::to_string(static_cast<long long>(v) - n_ - 1) + " ";
    write_file(folder / "nodes", nodes);
    const std::string status = run_solver(solver_, folder, seconds_, 64, conflicts_);
    // A result that arrived at/after the absolute run stop is not allowed to
    // make this bridge screened, and no subsequent refinement query is started.
    if (run::poll(solver_.control) != 0) return false;
    std::vector<std::pair<std::string, Json>> members;
    for (const auto& [k, v] : trace.members()) members.emplace_back(k, v);
    members.emplace_back("status", Json::string(status));
    members.emplace_back("root", Json::integer(root));
    members.emplace_back("live", Json::integer(static_cast<long long>(live.size())));
    if (identity_)
        for (const auto& [k, v] : identity_->members()) members.emplace_back(k, v);
    save_json(folder / "receipt.json", Json::object(std::move(members)));
    if (run::poll(solver_.control) != 0) return false;
    return status == "rup_checked";
}

namespace {
// Deterministic key for one ``shrink`` input: the reduction is a pure function
// of (row, threshold, side, P), so identical calls (``range``'s coarse bound and
// ``equality``'s re-derivation share the same reduction) resolve once.
std::string shrink_key(const Row& row, const Int& threshold, bool lower, const Int& P) {
    std::string key;
    for (const auto& [lit, coef] : row) {
        key += std::to_string(lit);
        key += ':';
        key += coef.get_str();
        key += ';';
    }
    key += '|';
    key += threshold.get_str();
    key += '|';
    key += lower ? '1' : '0';
    key += '|';
    key += P.get_str();
    return key;
}
}  // namespace

std::pair<Row, std::vector<std::pair<long long, Int>>> Refiner::shrink(const Row& start,
                                                                       const Int& threshold,
                                                                       bool lower, const Int& P) {
    const std::string key = shrink_key(start, threshold, lower, P);
    if (cache_) {
        auto it = cache_->shrink.find(key);
        if (it != cache_->shrink.end()) return it->second;
    }
    auto [end, trace] = rewriter_.limit(start, threshold, lower, beam_, 40, 72, 2 * P);
    rewriter_.recheck(n_, gates_, start, end, trace);
    std::pair<Row, std::vector<std::pair<long long, Int>>> result{end, trace};
    if (cache_) cache_->shrink.emplace(key, result);
    return result;
}

bool Refiner::range(const Row& r, const Int& threshold, bool lower,
                    const std::filesystem::path& folder, const Int& P, Builder& builder,
                    long long condition) {
    auto [reduced, rewrites] = shrink(r, threshold, lower, P);
    ThresholdQuery query = local_threshold(n_, builder.gates(), reduced, threshold, lower, &builder);
    Json comparison = query.to_json();
    Json info = Json::object({
        {"initial", row_json(r)},
        {"reduced", row_json(reduced)},
        {"rewrite", steps_json(rewrites)},
        {"comparison", comparison},
        {"assumption", Json::integer(condition)},
    });
    const long long root = static_cast<long long>(builder.land(
        static_cast<aig::Lit>(query.root), static_cast<aig::Lit>(condition)));
    return solve_query(builder, root, folder, info);
}

bool Refiner::equality(const Row& r, const Int& k, const Int& P, Builder& builder, long long& root,
                       Json& info) {
    auto lower_form = shrink(r, k, true, P);
    auto upper_form = shrink(r, k + 1, false, P);
    bool use_lower = true;
    if (lower_form.first.size() != upper_form.first.size()) {
        use_lower = lower_form.first.size() < upper_form.first.size();
    } else {
        auto [lo1, hi1] = bounds(lower_form.first);
        auto [lo2, hi2] = bounds(upper_form.first);
        use_lower = (hi1 - lo1) <= (hi2 - lo2);
    }
    const Row& t = use_lower ? lower_form.first : upper_form.first;
    const auto& tr = use_lower ? lower_form.second : upper_form.second;
    ThresholdQuery down = local_threshold(n_, builder.gates(), t, k, true, &builder);
    ThresholdQuery up = local_threshold(n_, builder.gates(), t, k + 1, false, &builder);
    root = static_cast<long long>(builder.land(static_cast<aig::Lit>(down.root ^ 1),
                                               static_cast<aig::Lit>(up.root ^ 1)));
    info = Json::object({
        {"initial", row_json(r)},
        {"reduced", row_json(t)},
        {"rewrites", steps_json(tr)},
        {"lower", down.to_json()},
        {"upper", up.to_json()},
    });
    return true;
}

bool Refiner::correction(const std::vector<Carry>& chain, bool desired, Builder& builder,
                         long long cond, const std::filesystem::path& folder) {
    if (run::poll(solver_.control) != 0) return false;
    if (chain.size() < 2) return false;
    const Carry& base = chain[chain.size() - 2];
    const Carry& dest = chain[chain.size() - 1];
    const Int P = Int(1) << (dest.cut - base.cut);
    const Row R = delta(base, dest, columns_);
    const Int threshold = desired ? P - base.width : P;
    if (!range(R, threshold, desired, folder / "coarse", P, builder, cond)) return false;
    if (base.width == 0) return true;
    long long end = 0;
    Json info;
    equality(R, P - 1, P, builder, end, info);
    const long long next_cond =
        static_cast<long long>(builder.land(static_cast<aig::Lit>(cond), static_cast<aig::Lit>(end)));
    std::filesystem::create_directories(folder);
    save_json(folder / "endpoint.json",
              object_with(info, {{"root", Json::integer(end)},
                                 {"combined_condition", Json::integer(next_cond)}}));
    std::vector<Carry> trimmed(chain.begin(), chain.end() - 1);
    if (run::poll(solver_.control) != 0) return false;
    return correction(trimmed, desired, builder, next_cond, folder / "inner");
}

bool Refiner::check_endpoint(const std::vector<Carry>& chain, const Carry& terminal, const Row& R,
                             const Int& P, const SampleSet& sample, bool desired,
                             const std::filesystem::path& endpoint_dir) {
    if (run::poll(solver_.control) != 0) return false;
    const Int trigger = desired ? Int(-1) : P - 1;
    std::filesystem::create_directories(endpoint_dir);
    Builder b(n_);
    b.set_gates_with_canon(gates_);
    long long root = 0;
    Json receipt;
    equality(R, trigger, P, b, root, receipt);
    const BitVec H = score_mask(scores(sample, R), trigger);
    const Carry& src = chain.back();
    Row f = src.terms;
    f[-1] = src.offset;
    const std::vector<Int> fv = scores(sample, f);
    // opposite = (delta_q != desired): desired true -> samples where delta_q != 1.
    BitVec opposite(sample.size);
    auto q = sample.carries.find(src.cut);
    if (q != sample.carries.end()) {
        for (std::size_t p = 0; p < sample.size; ++p) {
            const Int delta_q = q->second[p] - fv[p];
            const Int want = desired ? Int(1) : Int(0);
            if (delta_q != want) opposite.set(p, true);
        }
    }
    BitVec refuted = H;
    refuted &= opposite;
    if (refuted.count() > 0) {
        save_json(endpoint_dir / "status.json",
                  Json::object({{"reason", Json::string("sample refutes endpoint candidate")},
                                {"counterexamples", Json::integer(static_cast<long long>(refuted.count()))}}));
        return false;
    }
    const auto nodes = aig::cone(b.gates(), b.input_count(), static_cast<aig::Lit>(root));
    const auto found = guard_cubes(sample, n_,
                                   static_cast<long long>(n_) + static_cast<long long>(gates0_.size()),
                                   H, opposite, nodes, beam_);
    if (run::poll(solver_.control) != 0) return false;
    for (std::size_t j = 0; j < found.size(); ++j) {
        if (run::poll(solver_.control) != 0) return false;
        const auto& C = found[j];
        long long c = 1;
        for (long long l : C) c = static_cast<long long>(b.land(static_cast<aig::Lit>(c), static_cast<aig::Lit>(l)));
        const std::filesystem::path p = endpoint_dir / ("branch" + std::to_string(j));
        const long long guard_neg = static_cast<long long>(b.land(
            static_cast<aig::Lit>(root), static_cast<aig::Lit>(c ^ 1)));
        Json trace = object_with(receipt, {{"guard", list_json(C)},
                                           {"condition", Json::integer(root)},
                                           {"guard_lit", Json::integer(c)},
                                           {"endpoint", Json::integer(trigger)},
                                           {"source", src.to_json()},
                                           {"dest", terminal.to_json()}});
        if (!solve_query(b, guard_neg, p / "implies_guard", trace)) {
            if (run::poll(solver_.control) != 0) return false;
            continue;
        }
        if (correction(chain, desired, b, c, p / "remainder")) {
            if (run::poll(solver_.control) != 0) return false;
            save_json(endpoint_dir / "status.json",
                      Json::object({{"guard", list_json(C)},
                                    {"path", Json::string(p.filename().string())},
                                    {"qualified", Json::string("screened")}}));
            return true;
        }
    }
    if (run::poll(solver_.control) != 0) return false;
    const std::filesystem::path direct = endpoint_dir / "direct-remainder";
    std::filesystem::create_directories(direct);
    save_json(direct / "selector.json", object_with(receipt, {{"root", Json::integer(root)}}));
    const bool ok = correction(chain, desired, b, root, direct);
    if (run::poll(solver_.control) != 0) return false;
    save_json(endpoint_dir / "status.json",
              Json::object({{"learned_cubes", Json::integer(static_cast<long long>(found.size()))},
                            {"path", Json::string("direct-remainder")},
                            {"closed", Json::boolean(ok)}}));
    return ok;
}

namespace {

// carry_refine.state: decode a carry record whose bracket width is in ``width``.
Carry state_of(const Json& record) {
    Carry carry = Carry::from_record(record);
    const Json* width = record.find("width");
    if (width && !width->is_null()) carry.width = static_cast<int>(width->as_int().get_si());
    carry.cut = static_cast<int>(record.at("cut").as_int().get_si());
    carry.offset = record.at("offset").as_int();
    carry.terms.clear();
    for (const Json& term : record.at("terms").as_array())
        carry.terms[term.as_array()[0].as_int().get_si()] = term.as_array()[1].as_int();
    return carry;
}

}  // namespace

EndpointOutcome run_endpoint_refinement(const EndpointInputs& in) {
    EndpointOutcome outcome;
    outcome.stop_code = run::poll(in.control);
    if (outcome.stop_code != 0) return outcome;
    const Json supported = parse_json(read_file(in.screened), true);
    const Json candidates = parse_json(read_file(in.roster), true);
    const std::string sha = sha256_hex(read_file(in.raw));
    if (!supported.find("original_sha256") || supported.at("original_sha256").as_string() != sha ||
        !candidates.find("input_sha256") || candidates.at("input_sha256").as_string() != sha)
        throw std::runtime_error("endpoint refinement: the roster and screened index disagree with the raw AIG");
    std::vector<std::pair<std::string, Json>> identity_members;
    static const char* kIdFields[] = {"raw_sha256", "spec_sha256", "spec_version", "original_sha256"};
    for (const char* key : kIdFields)
        if (const Json* value = supported.find(key); value && !value->is_null())
            identity_members.emplace_back(key, *value);
    Json identity = Json::object(std::move(identity_members));

    const auto raw = aig::Aig::parse(read_file(in.raw));
    const auto augmented = aig::Aig::parse(read_file(in.frontier / "augmented.aig"));
    const std::vector<Column> columns = load_weighted_frontier(in.frontier);
    const std::vector<Rule> banks = load_affine_banks(in.frontier);
    const Rewriter rewriter(banks, augmented.input_count, &augmented.ands);
    SolverConfig solver;
    solver.solver_path = in.solver.string();
    solver.checker_path = in.checker.string();
    solver.conflicts = in.conflicts;
    solver.no_cert = in.no_cert;  // L3: refinement must inherit --no-cert
    solver.inproc_rup = in.checker.empty();
    solver.control = in.control;

    std::map<std::string, Carry> parents;
    // carry_refine.py:227 builds the parent map over ``reversed(attempts)``, so
    // the *first* successful screened edge for a target wins.  Forward
    // assignment would let a later duplicate overwrite it (audit M6).
    for (const Json& record : supported.at("attempts").as_array())
        if (record.at("status").as_string() == "screened")
            parents.emplace(state_of(record.at("target")).key(), state_of(record.at("base")));
    std::set<std::string> closed;
    std::map<std::string, Carry> closed_carries;
    for (const Json& record : supported.at("verified_up_to_screen_only").as_array()) {
        Carry state = state_of(record);
        closed.insert(state.key());
        closed_carries[state.key()] = state;
    }

    std::filesystem::create_directories(in.out);
    const Json index_path = Json::string((in.out / "index.json").string());
    std::vector<Json> history;
    std::set<std::string> tried;
    if (in.extend && std::filesystem::exists(in.out / "index.json")) {
        const Json previous = parse_json(read_file(in.out / "index.json"), true);
        for (const Json& record : previous.at("attempts").as_array()) {
            history.push_back(record);
            tried.insert(state_of(record.at("src")).key() + "->" + state_of(record.at("dst")).key());
        }
    }
    const int width = static_cast<int>(
        parse_json(read_file(in.frontier / "weighted-frontiers.json"), true).at("width").as_int().get_si());

    struct Work {
        Carry dst;
        Carry src;
        std::vector<Carry> chain;
    };
    std::vector<Work> work;
    for (const Json& record : candidates.at("exact").as_array()) {
        const Carry dest = Carry::from_record(record);
        if (closed.count(dest.key())) continue;
        for (const auto& [key, state] : closed_carries) {
            if (state.width != 1) continue;
            const int span = dest.cut - state.cut;
            if (span <= 0 || span > MAX_REFINEMENT_WINDOW) continue;
            if (tried.count(state.key() + "->" + dest.key())) continue;
            std::vector<Carry> chain{state};
            while (chain.back().width != 0) {
                auto it = parents.find(chain.back().key());
                if (it == parents.end()) break;
                chain.push_back(it->second);
            }
            std::reverse(chain.begin(), chain.end());
            work.push_back({dest, state, chain});
        }
    }
    // carry_refine.py:243 sorts by (cut<threshold, span(+chain penalty),
    // chain length, dst.cut, src.terms).  The final ``src.terms`` tie-break and
    // stable ordering matter under a finite budget (audit M6).
    auto terms_less = [](const Row& a, const Row& b) {
        return std::lexicographical_compare(a.begin(), a.end(), b.begin(), b.end());
    };
    std::stable_sort(work.begin(), work.end(), [&](const Work& a, const Work& b) {
        auto key = [&](const Work& w) {
            return std::make_tuple(w.dst.cut < 7 * width / 8,
                                   w.dst.cut - w.src.cut +
                                       (in.prefer_short_chain ? 14 * static_cast<int>(w.chain.size()) : 0),
                                   static_cast<int>(w.chain.size()), w.dst.cut);
        };
        const auto ka = key(a), kb = key(b);
        if (ka != kb) return ka < kb;
        return terms_less(a.src.terms, b.src.terms);
    });

    const std::size_t limit = work.size() < static_cast<std::size_t>(in.attempts)
                                  ? work.size()
                                  : static_cast<std::size_t>(in.attempts);
    int k = static_cast<int>(history.size());
    const RefinerCachePtr cache = std::make_shared<RefinerCache>();
    for (std::size_t i = 0; i < limit; ++i) {
        outcome.stop_code = run::poll(in.control);
        if (outcome.stop_code != 0) return outcome;
        const Work& item = work[i];
        const std::filesystem::path folder = in.out / ("try" + std::to_string(k) + "-" +
                                                       std::to_string(item.src.cut) + "-" +
                                                       std::to_string(item.dst.cut));
        Refiner refiner(augmented.input_count, augmented.ands, raw.ands, columns, rewriter, solver,
                        in.seconds, in.beam, folder, in.conflicts, &identity, cache);
        const bool ok = refiner.bridge(item.chain, item.dst, in.samples);
        outcome.stop_code = run::poll(in.control);
        if (outcome.stop_code != 0) return outcome;
        std::vector<std::pair<std::string, Json>> entry;
        entry.emplace_back("src", item.src.to_json());
        entry.emplace_back("dst", item.dst.to_json());
        entry.emplace_back("status", Json::string(ok ? "screened" : "unclosed"));
        entry.emplace_back("path", Json::string(folder.filename().string()));
        history.push_back(Json::object(std::move(entry)));
        std::vector<std::pair<std::string, Json>> doc;
        doc.emplace_back("attempts", Json::array(history));
        doc.emplace_back("qualification", Json::string("external checked screening, not Lean"));
        for (const auto& [key, value] : identity.members()) doc.emplace_back(key, value);
        save_json(in.out / "index.json", Json::object(std::move(doc)));
        outcome.stop_code = run::poll(in.control);
        if (outcome.stop_code != 0) return outcome;
        ++outcome.attempted;
        if (ok) {
            ++outcome.closed;
            if (in.stop_after_success) break;
        }
        ++k;
    }
    (void)index_path;
    outcome.stop_code = run::poll(in.control);
    return outcome;
}

bool Refiner::bridge(const std::vector<Carry>& chain, const Carry& dst, int size) {
    if (run::poll(solver_.control) != 0) return false;
    const Carry& source = chain.back();
    const Int P = Int(1) << (dst.cut - source.cut);
    const Row R = delta(source, dst, columns_);
    std::filesystem::create_directories(out_);
    Builder lo_builder(n_);
    lo_builder.set_gates_with_canon(gates_);
    Builder hi_builder(n_);
    hi_builder.set_gates_with_canon(gates_);
    if (!range(R, Int(-1), true, out_ / "coarse-lower", P, lo_builder, 1)) return false;
    if (run::poll(solver_.control) != 0) return false;
    if (!range(R, P, false, out_ / "coarse-upper", P, hi_builder, 1)) return false;
    if (run::poll(solver_.control) != 0) return false;
    const SampleSet sample = sampled(n_, gates_, columns_, dst.cut, static_cast<std::size_t>(size));
    if (run::poll(solver_.control) != 0) return false;
    const bool lower_ok = check_endpoint(chain, dst, R, P, sample, true, out_ / "lower-endpoint");
    if (run::poll(solver_.control) != 0) return false;
    const bool upper_ok = check_endpoint(chain, dst, R, P, sample, false, out_ / "upper-endpoint");
    if (run::poll(solver_.control) != 0) return false;
    return lower_ok && upper_ok;
}

}  // namespace affinity_engine::detail::search
