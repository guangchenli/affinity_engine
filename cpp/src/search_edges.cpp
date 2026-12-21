#include "affinity_engine/detail/search.hpp"

#include "affinity_engine/detail/emit.hpp"
#include "affinity_engine/detail/io.hpp"
#include "affinity_engine/detail/sha256.hpp"

#include <algorithm>
#include <chrono>
#include <cstdio>
#include <fcntl.h>
#include <signal.h>
#include <string>
#include <sys/wait.h>
#include <thread>
#include <unistd.h>

namespace affinity_engine::detail::search {
namespace {

bool proof_limit_exceeded(int returncode) {
    return returncode == -SIGXFSZ || returncode == 128 + SIGXFSZ;
}

// Run a shell command with a wall-clock timeout, redirecting stdout/stderr into
// ``log``.  Returns the exit code or -1 on timeout.  fork/exec lets the child be
// killed at expiry on the single-core host.
int run_with_timeout(const std::string& command, int seconds, const std::filesystem::path& log) {
    const int fd = ::open(log.c_str(), O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (fd < 0) throw std::runtime_error("cannot open solver log");
    const pid_t pid = ::fork();
    if (pid < 0) { ::close(fd); throw std::runtime_error("fork failed"); }
    if (pid == 0) {
        ::dup2(fd, 1);
        ::dup2(fd, 2);
        ::close(fd);
        ::execl("/bin/sh", "sh", "-c", command.c_str(), static_cast<char*>(nullptr));
        ::_exit(127);
    }
    ::close(fd);
    const auto deadline = std::chrono::steady_clock::now() + std::chrono::seconds(seconds);
    int status = 0;
    while (true) {
        const pid_t done = ::waitpid(pid, &status, WNOHANG);
        if (done == pid) break;
        if (done < 0) break;
        if (std::chrono::steady_clock::now() >= deadline) {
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

std::string run_solver(const SolverConfig& cfg, const std::filesystem::path& folder, int seconds,
                       int mib, long long conflicts) {
    const std::filesystem::path cnf = folder / "mismatch.cnf";
    const std::filesystem::path proof = folder / "proof.lrat";
    const long long nconf = conflicts > 0 ? conflicts : cfg.conflicts;
    const int wall = nconf > 0 ? std::max(seconds, cfg.hang_seconds) : seconds;
    int limit = mib;
    while (true) {
        const std::string budget = nconf > 0 ? ("-c " + std::to_string(nconf) + " ") : "";
        const std::string tail = cfg.no_cert
                                     ? (budget + cnf.string())
                                     : ("--lrat --no-binary " + budget + cnf.string() + " " +
                                        proof.string());
        const std::string command =
            "ulimit -f " + std::to_string(limit * 1024) + "; exec " + cfg.solver_path + " " + tail;
        int rc;
        try { rc = run_with_timeout(command, wall, folder / "solver.log"); }
        catch (const std::exception&) { rc = -2; }
        if (rc == -1) { std::filesystem::remove(proof); return "timeout"; }
        if (rc == 10) { std::filesystem::remove(proof); return "counterexample_to_local_abstraction"; }
        if (rc == 20) break;
        if (!cfg.no_cert && limit < cfg.retry_mib && rc != -1 && proof_limit_exceeded(rc)) {
            std::filesystem::remove(proof);
            limit = static_cast<int>(cfg.retry_mib);
            continue;
        }
        std::filesystem::remove(proof);
        return "solver_no_verdict";
    }
    if (cfg.no_cert) return "rup_checked";
    if (cfg.inproc_rup) {
        // Project-owned in-process RUP screen: no Python, no external checker.
        const bool ok = emit::screen_rup_check(cnf, read_file(proof));
        if (!ok) return "rup_rejected";
        std::system(("zstd -q --rm " + proof.string()).c_str());
        return "rup_checked";
    }
    const int check_wall = std::max(30, seconds);
    const std::string command = cfg.checker_path + " " + cnf.string() + " < " + proof.string() +
                                " > " + (folder / "proof-check.log").string() + " 2>&1";
    int rc;
    try { rc = run_with_timeout(command, check_wall, folder / "proof-check.log"); }
    catch (const std::exception&) { rc = -2; }
    if (rc == -1) { std::filesystem::remove(proof); return "checker_timeout"; }
    if (rc != 0) return "rup_rejected";
    std::system(("zstd -q --rm " + proof.string()).c_str());
    return "rup_checked";
}

EdgeOutcome run_edge(unsigned n, const std::vector<Pair>& gates, const std::vector<Column>& columns,
                     const Carry& source, const Carry& dest, const std::filesystem::path& folder,
                     const Rewriter& rewriter, const SolverConfig& solver, int seconds,
                     int max_width, const Json* identity) {
    std::filesystem::create_directories(folder);
    const Row t = delta(source, dest, columns);
    const Int D = Int(1) << (dest.cut - source.cut);
    const Int lim = Int(dest.width + 1) * D - source.width;
    EdgeOutcome outcome;

    for (bool lower : {true, false}) {
        const Int threshold = lower ? Int(0) : lim;
        auto [lo, hi] = bounds(t);
        Row a = t;
        std::vector<std::pair<long long, Int>> tr;
        bool yes = lower ? lo >= threshold : hi < threshold;
        if (!yes) {
            std::pair<Row, std::vector<std::pair<long long, Int>>> reduced =
                rewriter.limit(t, threshold, lower, max_width, 35, 72, 2 * D);
            rewriter.recheck(n, gates, t, reduced.first, reduced.second);
            a = std::move(reduced.first);
            tr = std::move(reduced.second);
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
        Json trace = Json::object(base);

        std::string phase;
        if (yes) {
            phase = "arithmetic_screen_checked";
        } else {
            Builder b(n);
            b.set_gates_with_canon(gates);
            ThresholdQuery query = local_threshold(n, gates, a, threshold, lower, &b);
            write_file(here / "graph.hex", hex_encode(b.encode({static_cast<aig::Lit>(query.root)})));
            const std::vector<unsigned> live = aig::cone(b.gates(), n, query.root);
            write_file(here / "mismatch.cnf", aig::dimacs(b.gates(), n, query.root));
            std::string nodes;
            for (auto v : live) nodes += std::to_string(static_cast<long long>(v) - n - 1) + " ";
            write_file(here / "nodes", nodes);
            phase = run_solver(solver, here, seconds, 48, solver.conflicts);
            std::vector<std::pair<std::string, Json>> members = base;
            members.emplace_back("query", query.to_json());
            members.emplace_back("live_nodes", Json::integer(static_cast<long long>(live.size())));
            trace = Json::object(std::move(members));
        }
        outcome.states[side] = phase;
        save_json(here / "receipt.json", with_status(std::move(trace), phase, identity));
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
    return outcome;
}

}  // namespace affinity_engine::detail::search
