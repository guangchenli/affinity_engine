#include "affinity_engine/detail/search.hpp"

#include "affinity_engine/detail/emit.hpp"
#include "affinity_engine/detail/io.hpp"
#include "affinity_engine/detail/run.hpp"
#include "affinity_engine/detail/sha256.hpp"
#include "affinity_engine/detail/zstd_io.hpp"
#include "m5deps/cadical_solver.hpp"

#include <algorithm>
#include <chrono>
#include <cstdio>
#include <fcntl.h>
#include <fstream>
#include <signal.h>
#include <stdexcept>
#include <string>
#include <sys/wait.h>
#include <thread>
#include <unistd.h>

namespace affinity_engine::detail::search {
namespace {

struct RupScreenOutcome {
    bool accepted{false};
    int stop_code{0};
};

// Read the LRAT in bounded chunks so the in-process checker has a cooperative
// cancellation point even before CNF/LRAT parsing starts.
std::string read_rup_proof(const std::filesystem::path& proof,
                           const run::RunControl* control) {
    std::ifstream src(proof, std::ios::binary);
    if (!src) throw std::runtime_error("cannot read input file: " + proof.string());
    std::string text;
    char buffer[65536];
    while (src) {
        if (const int stop = run::poll(control); stop != 0) throw emit::RupCheckStopped{stop};
        src.read(buffer, static_cast<std::streamsize>(sizeof(buffer)));
        text.append(buffer, static_cast<std::size_t>(src.gcount()));
    }
    if (!src.eof()) throw std::runtime_error("cannot read input file: " + proof.string());
    if (const int stop = run::poll(control); stop != 0) throw emit::RupCheckStopped{stop};
    return text;
}

RupScreenOutcome screen_rup_controlled(const std::filesystem::path& cnf,
                                       const std::filesystem::path& proof,
                                       const run::RunControl* control) {
    auto check = [&]() {
        emit::RupControlScope scope(control);
        const std::string text = read_rup_proof(proof, control);
        // Keep the original two-argument entry point: it is part of the default
        // project-owned RUP path and is also the audit probe's wrapping point.
        return emit::screen_rup_check(cnf, text);
    };
    const bool isolate = control && (control->cancelled || control->remaining_seconds);
    if (!isolate) {
        try {
            return {check(), 0};
        } catch (const emit::RupCheckStopped& stop) {
            return {false, stop.stop_code};
        }
    }
    if (const int stop = run::poll(control); stop != 0) return {false, stop};

    // The parent owns the hard boundary.  This also covers time spent before
    // the real checker entry (and any third-party call that cannot itself poll):
    // a late child is killed and reaped, and its success is never observed.
    const pid_t pid = ::fork();
    if (pid < 0) throw std::runtime_error("fork failed");
    if (pid == 0) {
        try {
            ::_exit(check() ? 0 : 1);
        } catch (const emit::RupCheckStopped& stop) {
            ::_exit(stop.stop_code == 1 ? 90 : 91);
        } catch (...) {
            ::_exit(127);
        }
    }
    const run::ControlledChildWait waited = run::wait_controlled_child(pid, control);
    if (waited.stop_code != 0) return {false, waited.stop_code};
    if (waited.wait_failed) throw std::runtime_error("wait for in-process RUP checker failed");
    if (const int stop = run::poll(control); stop != 0) return {false, stop};
    if (!WIFEXITED(waited.status)) throw std::runtime_error("in-process RUP checker failed");
    const int rc = WEXITSTATUS(waited.status);
    if (rc == 90) return {false, 1};
    if (rc == 91) return {false, 2};
    if (rc == 0) return {true, 0};
    if (rc == 1) return {false, 0};
    throw std::runtime_error("in-process RUP checker failed");
}

// Run an argv vector with an optional per-query wall-clock timeout, redirecting
// stdout/stderr into ``log`` and (optionally) stdin from ``stdin_path``.  The
// caller's absolute run deadline and cancellation are polled independently, so
// a solver hang guard can never extend the total run budget.  Returns the exit
// code or -1 on either kind of timeout/cancellation.  An argument vector -- not
// a shell string -- is used so solver and checker paths containing spaces are
// passed intact (audit M7); ``bash`` is still used to set ``ulimit -f`` before
// ``exec``-ing the real program.
int run_argv_with_timeout(const std::vector<std::string>& argv, std::optional<double> seconds,
                          const std::filesystem::path& log, const std::filesystem::path& stdin_path,
                          const run::RunControl* control = nullptr) {
    const int fd = ::open(log.c_str(), O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (fd < 0) throw std::runtime_error("cannot open solver log");
    int in_fd = -1;
    if (!stdin_path.empty()) {
        in_fd = ::open(stdin_path.c_str(), O_RDONLY);
        if (in_fd < 0) { ::close(fd); throw std::runtime_error("cannot open checker input"); }
    }
    const pid_t pid = ::fork();
    if (pid < 0) {
        if (in_fd >= 0) ::close(in_fd);
        ::close(fd);
        throw std::runtime_error("fork failed");
    }
    if (pid == 0) {
        if (in_fd >= 0) { ::dup2(in_fd, 0); ::close(in_fd); }
        ::dup2(fd, 1);
        ::dup2(fd, 2);
        ::close(fd);
        std::vector<char*> cargv;
        cargv.reserve(argv.size() + 1);
        for (const std::string& arg : argv) cargv.push_back(const_cast<char*>(arg.c_str()));
        cargv.push_back(nullptr);
        ::execvp(cargv[0], cargv.data());
        ::_exit(127);
    }
    if (in_fd >= 0) ::close(in_fd);
    ::close(fd);
    std::optional<std::chrono::steady_clock::time_point> deadline;
    if (seconds) {
        deadline = std::chrono::steady_clock::now() +
                   std::chrono::duration_cast<std::chrono::steady_clock::duration>(
                       std::chrono::duration<double>(*seconds));
    }
    int status = 0;
    while (true) {
        const pid_t done = ::waitpid(pid, &status, WNOHANG);
        if (done == pid) break;
        if (done < 0) break;
        const auto now = std::chrono::steady_clock::now();
        if ((deadline && now >= *deadline) || run::poll(control) != 0) {
            ::kill(pid, SIGKILL);
            ::waitpid(pid, &status, 0);
            return -1;
        }
        std::this_thread::sleep_for(std::chrono::milliseconds(1));
    }
    if (WIFEXITED(status)) return WEXITSTATUS(status);
    if (WIFSIGNALED(status)) return -WTERMSIG(status);
    return -2;
}

// In-process equivalent of ``zstd -q --rm`` (M5 deps phase3): compress the LRAT
// proof into ``proof.lrat.zst`` with the pinned libzstd and drop the plain file.
void remove_compressed(const std::filesystem::path& proof, const run::RunControl* control) {
    if (!std::filesystem::exists(proof)) return;
    const std::filesystem::path zst = proof.string() + ".zst";
    if (!compress_to_zst(proof, zst, control)) std::filesystem::remove(proof);
}

Json pair_list(const std::vector<std::pair<long long, Int>>& items) {
    std::vector<Json> out;
    for (const auto& [l, c] : items) out.push_back(Json::array({Json::integer(l), Json::integer(c)}));
    return Json::array(std::move(out));
}
Json row_json(const Row& row) {
    std::vector<std::pair<long long, Int>> items(row.begin(), row.end());
    return pair_list(items);
}
Json rewrites_json(const std::vector<std::pair<long long, Int>>& steps) {
    std::vector<Json> out;
    for (const auto& [j, c] : steps) out.push_back(Json::array({Json::integer(j), Json::integer(c)}));
    return Json::array(std::move(out));
}
Json with_status(Json trace, const std::string& status, const Json* identity) {
    std::vector<std::pair<std::string, Json>> members;
    members.emplace_back("status", Json::string(status));
    for (const auto& [k, v] : trace.members()) members.emplace_back(k, v);
    if (identity) for (const auto& [k, v] : identity->members()) members.emplace_back(k, v);
    return Json::object(std::move(members));
}

}  // namespace

std::string run_solver(const SolverConfig& cfg, const std::filesystem::path& folder,
                       std::optional<double> seconds, int mib, long long conflicts) {
    const std::filesystem::path cnf = folder / "mismatch.cnf";
    const std::filesystem::path proof = folder / "proof.lrat";
    if (run::poll(cfg.control) != 0) {
        std::filesystem::remove(proof);
        return "timeout";
    }
    const long long nconf = conflicts > 0 ? conflicts : cfg.conflicts;
    // With conflicts enabled, ``seconds`` is a soft budget and hang_seconds is
    // the local process guard.  nullopt means *no* per-query limit, so it must
    // not silently acquire either a 16-second default or the 600-second guard.
    // The independent RunControl still enforces wall_seconds/cancellation.
    std::optional<double> wall;
    if (seconds) wall = nconf > 0 ? std::max(*seconds, cfg.hang_seconds) : *seconds;
    // M5 deps phase3: drive CaDiCaL in-process (no exec).  The option/limit/
    // trace order matches the CLI, the redirect reproduces `> solver.log`, and
    // the terminator reproduces the CLI's wall-clock kill and `ulimit -f`
    // proof-size guard (retried at retry_mib).
    const auto cancel = [&]() { return run::poll(cfg.control) != 0; };
    int limit = mib;
    while (true) {
        const long long cap_bytes = static_cast<long long>(limit) * 1024 * 1024;
        m5deps::StdoutRedirect redirect(folder / "solver.log");
        m5deps::CadicalOutcome outcome;
        try {
            outcome = m5deps::run_cadical_inproc(
                cnf, cfg.no_cert ? std::filesystem::path{} : proof, nconf,
                /*lrat=*/!cfg.no_cert, /*no_binary=*/true, /*quiet=*/false,
                /*seed=*/-1, wall.value_or(0.0), cfg.no_cert ? -1 : cap_bytes,
                cancel, /*print_result=*/true);
        } catch (const std::exception&) {
            std::filesystem::remove(proof);
            return "solver_no_verdict";
        }
        if (outcome.open_failed || !outcome.error.empty()) {
            std::filesystem::remove(proof);
            return "solver_no_verdict";
        }
        if (outcome.cancelled || outcome.time_exceeded) {
            std::filesystem::remove(proof);
            return "timeout";
        }
        if (outcome.status == 10) {
            std::filesystem::remove(proof);
            return "counterexample_to_local_abstraction";
        }
        if (outcome.status == 20) break;
        if (!cfg.no_cert && limit < cfg.retry_mib && outcome.size_exceeded) {
            std::filesystem::remove(proof);
            limit = static_cast<int>(cfg.retry_mib);
            continue;
        }
        std::filesystem::remove(proof);
        return "solver_no_verdict";
    }
    if (cfg.no_cert) return run::poll(cfg.control) == 0 ? "rup_checked" : "timeout";
    if (cfg.inproc_rup) {
        // Project-owned RUP screen: no Python or external checker executable.
        // The controlled helper includes the proof read, CNF/LRAT parse and RUP
        // replay, so the global wall is a hard upper bound for the whole screen.
        if (run::poll(cfg.control) != 0) { std::filesystem::remove(proof); return "timeout"; }
        const RupScreenOutcome screen = screen_rup_controlled(cnf, proof, cfg.control);
        if (screen.stop_code != 0 || run::poll(cfg.control) != 0) {
            std::filesystem::remove(proof);
            return "timeout";
        }
        if (!screen.accepted) return "rup_rejected";
        remove_compressed(proof, cfg.control);
        return run::poll(cfg.control) == 0 ? "rup_checked" : "timeout";
    }
    std::optional<double> check_wall;
    if (seconds) check_wall = nconf > 0 ? std::max(*seconds, cfg.hang_seconds)
                                       : std::max(30.0, *seconds);
    int rc;
    try {
        rc = run_argv_with_timeout({cfg.checker_path, cnf.string()}, check_wall,
                                   folder / "proof-check.log", proof, cfg.control);
    } catch (const std::exception&) { rc = -2; }
    if (rc == -1) { std::filesystem::remove(proof); return "checker_timeout"; }
    if (rc != 0) return "rup_rejected";
    remove_compressed(proof, cfg.control);
    return run::poll(cfg.control) == 0 ? "rup_checked" : "timeout";
}

namespace {

// certify_sparse_carry.gate_cofactors: substitute both values of an internal cut,
// sharing the unaffected fanins inside a fresh Builder.
std::pair<long long, long long> gate_cofactors(Builder& builder, long long root, unsigned cut_node) {
    const unsigned n = builder.input_count();
    const std::vector<Pair>& gates = builder.gates();
    std::map<unsigned, std::array<long long, 2>> cofactors;
    cofactors[cut_node] = {0, 1};
    auto value = [&](long long lit, int bit) -> long long {
        auto it = cofactors.find(static_cast<unsigned>(lit >> 1));
        if (it == cofactors.end()) return lit;
        return it->second[bit] ^ (lit & 1);
    };
    for (unsigned node : aig::cone(gates, n, static_cast<aig::Lit>(root))) {
        if (node == cut_node) continue;
        // Copy the fanins: ``builder.land`` below appends to ``gates`` and can
        // reallocate the vector, so a reference into it would dangle (audit H2).
        const Pair fanins = gates[node - n - 1];
        const unsigned xn = fanins[0] >> 1;
        const unsigned yn = fanins[1] >> 1;
        if (cofactors.count(xn) == 0 && cofactors.count(yn) == 0) continue;
        cofactors[node] = {
            static_cast<long long>(builder.land(static_cast<aig::Lit>(value(fanins[0], 0)),
                                               static_cast<aig::Lit>(value(fanins[1], 0)))),
            static_cast<long long>(builder.land(static_cast<aig::Lit>(value(fanins[0], 1)),
                                               static_cast<aig::Lit>(value(fanins[1], 1))))};
    }
    if (cut_node <= n || cofactors.count(static_cast<unsigned>(root >> 1)) == 0)
        throw std::runtime_error("gate_cofactors: expected an internal AND gate");
    return {value(root, 0), value(root, 1)};
}

// carry_edges.try_carry_cofactors: cut at a shared incoming carry after the
// original comparison stalls, binding the two bit cofactors with a cover query.
std::optional<Json> try_carry_cofactors(Builder& builder, long long root,
                                        const std::vector<unsigned>& live, const Carry& source,
                                        const Carry& dest, const std::filesystem::path& folder,
                                        const SolverConfig& solver, std::optional<double> seconds,
                                        const Json* identity) {
    const unsigned n = builder.input_count();
    const std::vector<Pair>& gates = builder.gates();
    std::set<unsigned> through_dest;
    for (const auto& [lit, c] : dest.terms)
        for (unsigned v : aig::cone(gates, n, static_cast<aig::Lit>(lit))) through_dest.insert(v);
    std::vector<long long> choices;
    for (const auto& [lit, c] : source.terms) {
        const unsigned node = static_cast<unsigned>(lit >> 1);
        if (through_dest.count(node) && std::find(live.begin(), live.end(), node) != live.end())
            choices.push_back(lit);
    }
    if (choices.empty()) return std::nullopt;
    long long cut = 0;
    std::size_t best = 0;
    for (long long choice : choices) {
        const std::size_t size = aig::cone(gates, n, static_cast<aig::Lit>(choice)).size();
        if (size > best || (size == best && choice > cut)) { best = size; cut = choice; }
    }
    cut &= ~1ll;
    // ``gate_cofactors`` indexes by AIG node; ``cut`` is a literal (2*node), so
    // divide by two before the call (audit H2; Python halves inside the helper).
    auto [zero, one] = gate_cofactors(builder, root, static_cast<unsigned>(cut >> 1));
    auto cone_size = [&](long long lit) {
        return builder.gates().empty() ? std::size_t{0}
                                       : aig::cone(builder.gates(), n, static_cast<aig::Lit>(lit)).size();
    };
    if (std::max(cone_size(zero), cone_size(one)) >= live.size()) return std::nullopt;
    const long long cover = static_cast<long long>(
        builder.land(static_cast<aig::Lit>(root),
                     builder.lor(static_cast<aig::Lit>(zero), static_cast<aig::Lit>(one)) ^ 1));
    const std::string graph = hex_encode(builder.encode({static_cast<aig::Lit>(root),
                                                         static_cast<aig::Lit>(zero),
                                                         static_cast<aig::Lit>(one),
                                                         static_cast<aig::Lit>(cover)}));
    const std::filesystem::path split = folder / "cofactors";
    std::filesystem::create_directories(split);
    auto screen = [&](const std::string& label, long long lit) {
        if (run::poll(solver.control) != 0) return std::string("timeout");
        const std::filesystem::path here = split / label;
        std::filesystem::create_directories(here);
        const std::vector<unsigned> nodes = aig::cone(builder.gates(), n, static_cast<aig::Lit>(lit));
        write_file(here / "mismatch.cnf", aig::dimacs(builder.gates(), n, static_cast<aig::Lit>(lit)));
        write_file(here / "graph.hex", graph);
        std::string node_text;
        for (unsigned v : nodes) node_text += std::to_string(static_cast<long long>(v) - n - 1) + " ";
        write_file(here / "nodes", node_text);
        const std::optional<double> query_seconds =
            seconds ? std::optional<double>(std::max(30.0, *seconds)) : std::nullopt;
        const std::string verdict = run_solver(solver, here, query_seconds, 64, solver.conflicts);
        std::vector<std::pair<std::string, Json>> members;
        members.emplace_back("root", Json::integer(lit));
        members.emplace_back("status", Json::string(verdict));
        members.emplace_back("live_nodes", Json::integer(static_cast<long long>(nodes.size())));
        if (identity)
            for (const auto& [k, v] : identity->members()) members.emplace_back(k, v);
        save_json(here / "receipt.json", Json::object(std::move(members)));
        return verdict;
    };
    const std::string zero_state = screen("zero", zero);
    if (run::poll(solver.control) != 0) return std::nullopt;
    const std::string one_state = screen("one", one);
    if (run::poll(solver.control) != 0) return std::nullopt;
    std::vector<std::pair<std::string, Json>> checks;
    checks.emplace_back("zero", Json::string(zero_state));
    checks.emplace_back("one", Json::string(one_state));
    if (zero_state == "rup_checked" && one_state == "rup_checked") {
        checks.emplace_back("cover", Json::string(screen("cover", cover)));
        if (run::poll(solver.control) != 0) return std::nullopt;
    }
    return Json::object({{"cut", Json::integer(cut)},
                         {"roots", Json::object({{"zero", Json::integer(zero)},
                                                 {"one", Json::integer(one)},
                                                 {"cover", Json::integer(cover)}})},
                         {"checks", Json::object(std::move(checks))}});
}

}  // namespace

EdgeOutcome run_edge(unsigned n, const std::vector<Pair>& gates, const std::vector<Column>& columns,
                     const Carry& source, const Carry& dest, const std::filesystem::path& folder,
                     const Rewriter& rewriter, const SolverConfig& solver,
                     std::optional<double> seconds, int max_width, const Json* identity) {
    std::filesystem::create_directories(folder);
    const Row t = delta(source, dest, columns);
    const Int D = Int(1) << (dest.cut - source.cut);
    const Int lim = Int(dest.width + 1) * D - source.width;
    EdgeOutcome outcome;
    auto stopped = [&]() {
        outcome.stop_code = run::poll(solver.control);
        return outcome.stop_code != 0;
    };
    if (stopped()) return outcome;

    // A recognized prefix carry group may express the edge as an integer
    // least-squares two-operand sum (carry_edges.run_edge:431-435).
    std::optional<GroupRecovery> recovered;
    for (const CarryGroup& group : carry_groups(n, gates, source, dest)) {
        if (stopped()) return outcome;
        recovered = recover_group_expression(n, gates, t, group, rewriter);
        if (stopped()) return outcome;
        if (recovered) break;
    }

    for (bool lower : {true, false}) {
        if (stopped()) return outcome;
        const Int threshold = lower ? Int(0) : lim;
        auto [lo, hi] = bounds(t);
        Row a = t;
        std::vector<std::pair<long long, Int>> tr;
        Int scale = 1;
        std::vector<unsigned> pins;
        std::vector<unsigned> required;
        bool yes = lower ? lo >= threshold : hi < threshold;
        if (!yes) {
            if (!recovered) {
                std::pair<Row, std::vector<std::pair<long long, Int>>> reduced =
                    rewriter.limit(t, threshold, lower, max_width, 35, 72, 2 * D);
                rewriter.recheck(n, gates, t, reduced.first, reduced.second);
                a = std::move(reduced.first);
                tr = std::move(reduced.second);
            } else {
                a = recovered->rewritten;
                scale = recovered->scale;
                tr = recovered->steps;
                pins = recovered->pins;
                required = recovered->required;
            }
            auto [lo2, hi2] = bounds(a);
            lo = lo2; hi = hi2;
            yes = lower ? lo >= threshold : hi < threshold;
        }
        const std::string side = lower ? "lower" : "upper";
        const std::filesystem::path here = folder / side;
        std::filesystem::create_directories(here);

        std::vector<std::pair<std::string, Json>> base;
        base.emplace_back("source", source.to_json());
        base.emplace_back("dest", dest.to_json());
        base.emplace_back("denominator", Json::integer(D));
        base.emplace_back("side", Json::string(side));
        base.emplace_back("threshold", Json::integer(threshold));
        base.emplace_back("initial", row_json(t));
        base.emplace_back("reduced", row_json(a));
        base.emplace_back("bounds", Json::array({Json::integer(lo), Json::integer(hi)}));
        base.emplace_back("rewrites", rewrites_json(tr));
        if (scale != 1) base.emplace_back("rewrite_scale", Json::integer(scale));
        Json trace = Json::object(base);

        std::string phase;
        if (yes) {
            phase = "arithmetic_screen_checked";
        } else {
            Builder b(n);
            b.set_gates_with_canon(gates);
            ThresholdQuery query = local_threshold(n, gates, a, threshold, lower, &b);
            const long long root = query.root;
            write_file(here / "graph.hex", hex_encode(b.encode({static_cast<aig::Lit>(root)})));
            const auto live_of = [&](const std::vector<unsigned>& stops,
                                     const std::vector<unsigned>& req) {
                std::vector<unsigned> live = aig::cone(b.gates(), n, static_cast<aig::Lit>(root), stops);
                for (unsigned v : req)
                    if (std::find(live.begin(), live.end(), v) == live.end()) live.push_back(v);
                std::sort(live.begin(), live.end());
                return live;
            };
            auto solve = [&](const std::vector<unsigned>& stops, const std::vector<unsigned>& req) {
                if (run::poll(solver.control) != 0)
                    return std::pair<std::string, std::vector<unsigned>>{"timeout", {}};
                write_file(here / "mismatch.cnf",
                           aig::dimacs(b.gates(), n, static_cast<aig::Lit>(root), stops, req));
                auto live = live_of(stops, req);
                std::string nodes;
                for (auto v : live) nodes += std::to_string(static_cast<long long>(v) - n - 1) + " ";
                write_file(here / "nodes", nodes);
                return std::pair<std::string, std::vector<unsigned>>{
                    run_solver(solver, here, seconds, 48, solver.conflicts), std::move(live)};
            };
            auto solved = solve(pins, required);
            if (stopped()) return outcome;
            if (!pins.empty() && solved.first != "rup_checked") {
                if (stopped()) return outcome;
                solved = solve({}, {});
                if (stopped()) return outcome;
            }
            phase = solved.first;
            std::vector<std::pair<std::string, Json>> members = base;
            members.emplace_back("query", query.to_json());
            members.emplace_back("live_nodes", Json::integer(static_cast<long long>(solved.second.size())));
            trace = Json::object(std::move(members));
            if (phase == "timeout" || phase == "solver_no_verdict") {
                if (stopped()) return outcome;
                const auto& live = solved.second;
                if (auto split = try_carry_cofactors(b, root, live, source, dest, here, solver,
                                                     seconds, identity)) {
                    std::vector<std::pair<std::string, Json>> members2;
                    for (const auto& [k, v] : trace.members()) members2.emplace_back(k, v);
                    members2.emplace_back("cofactor_split", *split);
                    const Json& checks = split->at("checks");
                    if (checks.find("cover") && checks.at("cover").as_string() == "rup_checked")
                        phase = "rup_checked";
                    trace = Json::object(std::move(members2));
                }
                if (stopped()) return outcome;
            }
        }
        outcome.states[side] = phase;
        save_json(here / "receipt.json", with_status(std::move(trace), phase, identity));
        if (stopped()) return outcome;
    }
    const std::string& lower_state = outcome.states.at("lower");
    const std::string& upper_state = outcome.states.at("upper");
    auto acceptable = [](const std::string& s) {
        return s == "rup_checked" || s == "arithmetic_screen_checked";
    };
    outcome.accepted = acceptable(lower_state) && acceptable(upper_state);
    std::vector<std::pair<std::string, Json>> members;
    members.emplace_back("status", Json::string(outcome.accepted ? "cert_screen_pass" : "unclosed"));
    std::vector<std::pair<std::string, Json>> checks;
    for (const auto& [k, v] : outcome.states) checks.emplace_back(k, Json::string(v));
    members.emplace_back("checks", Json::object(std::move(checks)));
    members.emplace_back("source", source.to_json());
    members.emplace_back("dest", dest.to_json());
    if (identity) for (const auto& [k, v] : identity->members()) members.emplace_back(k, v);
    save_json(folder / "receipt.json", Json::object(std::move(members)));
    if (stopped()) return outcome;
    return outcome;
}

}  // namespace affinity_engine::detail::search
