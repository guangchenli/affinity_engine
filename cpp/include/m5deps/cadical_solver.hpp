#pragma once
// M5 deps phase3: in-process CaDiCaL driver.
//
// Reproduces the standalone CLI
//
//   cadical [-c <conflicts>] [--lrat --no-binary] [-q] [--seed=<n>] <cnf> [<proof>]
//
// through the public CaDiCaL::Solver API, so no external `cadical` process is
// spawned.  The option/limit/trace order and the result/witness output mirror
// the CLI (verified byte-for-byte against the `cadical` 2.1.3 binary): `-c N`
// becomes `limit("conflicts", N)`; `--lrat --no-binary` becomes
// `set("lrat", 1)` + `set("binary", 0)` + `trace_proof(path)`; `-q` becomes
// `set("quiet", 1)`; `--seed=N` becomes `set("seed", N)`.  A non-quiet run
// prints `s SATISFIABLE` / `s UNSATISFIABLE` and the `v` witness lines exactly
// like the CLI, so a redirected solver.log carries the model the frontier group
// repair reads.  The run is finalized with `conclude()` + `close_proof_trace()`.
//
// It lives in a neutral namespace (no `affinity_engine`) because the
// out-of-library auditor links it while remaining symbol-independent from
// libaffinity_engine (M5 P5b, tests/test_g3_coexist.py).
#include <cadical.hpp>

#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <fcntl.h>
#include <filesystem>
#include <functional>
#include <limits>
#include <optional>
#include <stdexcept>
#include <string>
#include <unistd.h>

namespace m5deps {

// The outcome of one in-process solve.
struct CadicalOutcome {
    int status{0};             // 10 = SAT, 20 = UNSAT, 0 = unknown
    bool cancelled{false};     // the external cancel callback fired
    bool time_exceeded{false}; // the wall-clock guard fired
    bool size_exceeded{false}; // the proof-size guard fired
    bool open_failed{false};   // trace_proof could not open the proof file
    std::string error;         // read_dimacs / API error text
};

// Redirect the process's stdout+stderr into a log for the duration of a
// synchronous, single-threaded scope (the CLI wrote the solver's stdout/stderr
// to solver.log); the previous descriptors are restored on destruction.
class StdoutRedirect {
public:
    explicit StdoutRedirect(const std::filesystem::path& log) {
        fd_ = ::open(log.c_str(), O_WRONLY | O_CREAT | O_TRUNC, 0644);
        if (fd_ < 0) return;
        std::fflush(stdout);
        std::fflush(stderr);
        saved_out_ = ::dup(1);
        saved_err_ = ::dup(2);
        if (saved_out_ >= 0) ::dup2(fd_, 1);
        if (saved_err_ >= 0) ::dup2(fd_, 2);
        active_ = true;
    }
    ~StdoutRedirect() {
        if (!active_) {
            if (fd_ >= 0) ::close(fd_);
            return;
        }
        std::fflush(stdout);
        std::fflush(stderr);
        if (saved_out_ >= 0) {
            ::dup2(saved_out_, 1);
            ::close(saved_out_);
        }
        if (saved_err_ >= 0) {
            ::dup2(saved_err_, 2);
            ::close(saved_err_);
        }
        if (fd_ >= 0) ::close(fd_);
    }
    StdoutRedirect(const StdoutRedirect&) = delete;
    StdoutRedirect& operator=(const StdoutRedirect&) = delete;
    [[nodiscard]] bool ok() const { return active_; }

private:
    int fd_{-1};
    int saved_out_{-1};
    int saved_err_{-1};
    bool active_{false};
};

namespace detail {

// Polled by CaDiCaL during search.  Equivalent to the CLI's `ulimit -f` (proof
// size cap) and its wall-clock kill, plus the caller's cooperative cancel.
class GuardTerminator : public CaDiCaL::Terminator {
public:
    const std::function<bool()>* cancel{nullptr};
    std::optional<std::chrono::steady_clock::time_point> deadline;
    std::filesystem::path proof;
    long long cap_bytes{-1}; // < 0 disables the size guard
    bool cancelled{false};
    bool time_hit{false};
    bool size_hit{false};

    bool terminate() override {
        if (cancel && *cancel && (*cancel)()) {
            cancelled = true;
            return true;
        }
        if (deadline && std::chrono::steady_clock::now() >= *deadline) {
            time_hit = true;
            return true;
        }
        if (cap_bytes >= 0 && !proof.empty()) {
            std::error_code ec;
            const auto size = std::filesystem::file_size(proof, ec);
            if (!ec && static_cast<long long>(size) > cap_bytes) {
                size_hit = true;
                return true;
            }
        }
        return false;
    }
};

// App::print_witness equivalent: the competition-format `v ... 0` lines the
// CLI writes to stdout on SAT.
inline void print_witness(CaDiCaL::Solver& solver, int max_var) {
    int c = 0, i = 0, tmp;
    do {
        if (!c) std::fputc('v', stdout), c = 1;
        if (i++ == max_var)
            tmp = 0;
        else
            tmp = solver.val(i) < 0 ? -i : i;
        char str[32];
        std::snprintf(str, sizeof str, " %d", tmp);
        const int l = static_cast<int>(std::strlen(str));
        if (c + l > 78) std::fputs("\nv", stdout), c = 1;
        std::fputs(str, stdout);
        c += l;
    } while (tmp);
    if (c) std::fputc('\n', stdout);
}

} // namespace detail

// Solve `cnf` in-process.  An empty `proof` means no trace (the `--no-cert`
// path).  `conflicts <= 0` means no conflict cap.  `seconds > 0` installs a
// wall-clock guard; `proof_cap_bytes >= 0` installs a proof-size guard (the
// in-process equivalent of `ulimit -f`).  `cancel` (may be empty) is polled
// through the solver's terminator.  When `print_result` is set and `quiet` is
// not, the CLI's `s ...` line and (on SAT) the `v` witness are written to
// stdout (the caller redirects it into solver.log).
inline CadicalOutcome run_cadical_inproc(
    const std::filesystem::path& cnf,
    const std::filesystem::path& proof,
    long long conflicts,
    bool lrat,
    bool no_binary,
    bool quiet,
    int seed,
    double seconds,
    long long proof_cap_bytes,
    const std::function<bool()>& cancel,
    bool print_result = false) {
    CadicalOutcome out;
    CaDiCaL::Solver solver;
    solver.set("lrat", lrat ? 1 : 0);
    solver.set("binary", no_binary ? 0 : 1);
    if (quiet) solver.set("quiet", 1);
    if (seed >= 0) solver.set("seed", seed);
    if (conflicts > 0) {
        if (conflicts > static_cast<long long>(std::numeric_limits<int>::max()))
            throw std::runtime_error("conflict limit out of range");
        solver.limit("conflicts", static_cast<int>(conflicts));
    }
    if (!proof.empty()) {
        if (!solver.trace_proof(proof.c_str())) {
            out.open_failed = true;
            return out;
        }
    }
    int vars = 0;
    if (const char* err = solver.read_dimacs(cnf.c_str(), vars, 1)) {
        out.error = err;
        if (!proof.empty()) solver.close_proof_trace(false);
        return out;
    }

    detail::GuardTerminator guard;
    guard.cancel = &cancel;
    guard.proof = proof;
    guard.cap_bytes = proof_cap_bytes;
    if (seconds > 0)
        guard.deadline = std::chrono::steady_clock::now() +
                         std::chrono::duration_cast<std::chrono::steady_clock::duration>(
                             std::chrono::duration<double>(seconds));
    solver.connect_terminator(&guard);
    out.status = solver.solve();
    solver.disconnect_terminator();

    if (print_result && !quiet && !out.cancelled && !out.time_exceeded) {
        std::fflush(stdout);
        if (out.status == 10) {
            std::fputs("s SATISFIABLE\n", stdout);
            detail::print_witness(solver, vars);
        } else if (out.status == 20) {
            std::fputs("s UNSATISFIABLE\n", stdout);
        }
        std::fflush(stdout);
    }

    if (!proof.empty()) {
        solver.conclude();
        solver.close_proof_trace(false);
    }
    out.cancelled = guard.cancelled;
    out.time_exceeded = guard.time_hit;
    out.size_exceeded = guard.size_hit;
    return out;
}

} // namespace m5deps
