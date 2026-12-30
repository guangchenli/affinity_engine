#include "affinity_engine/detail/candidates.hpp"

#include "affinity_engine/detail/aig.hpp"
#include "affinity_engine/detail/bitvec.hpp"
#include "affinity_engine/detail/io.hpp"
#include "affinity_engine/detail/json.hpp"
#include "affinity_engine/detail/pyrng.hpp"
#include "affinity_engine/detail/run.hpp"
#include "affinity_engine/detail/search.hpp"
#include "affinity_engine/detail/sha256.hpp"

// M5 P1.1 numerical layer: Eigen (dense + sparse) for the least-squares fits and
// the HiGHS continuous LP / MIP.  HiGHS is driven through its stable C interface
// from this C++ adapter so no arbitrary-precision or solver type ever reaches a
// public header (M5 P1.3).
#include <highs/interfaces/highs_c_api.h>

#include <Eigen/Dense>
#include <Eigen/Sparse>
#include <Eigen/SparseCore>

#include <algorithm>
#include <cerrno>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <iostream>
#include <limits>
#include <map>
#include <memory>
#include <optional>
#include <set>
#include <sstream>
#include <stdexcept>
#include <string>
#include <sys/wait.h>
#include <tuple>
#include <unordered_map>
#include <unistd.h>
#include <vector>

namespace affinity_engine::detail::candidates {
namespace {

using aig::Aig;
using aig::Builder;
using aig::Lit;
using aig::Pair;

constexpr double kHighsInfBound = 1e30;

// -------------------------------------------------------------------------------
// Python-compatible integer helpers (``//`` floor and half-to-even rounding).
// -------------------------------------------------------------------------------
long long floor_half(long long value) { return value >= 0 ? value / 2 : -((-value + 1) / 2); }
long long py_round(double value) { return static_cast<long long>(std::nearbyint(value)); }

// ``np.rint`` / ``round`` both use round-half-to-even.
std::vector<long long> rint_vec(const Eigen::VectorXd& v) {
    std::vector<long long> out(static_cast<std::size_t>(v.size()));
    for (Eigen::Index i = 0; i < v.size(); ++i) out[static_cast<std::size_t>(i)] = py_round(v[i]);
    return out;
}

// Stable descending order (Python ``np.argsort(-x, kind='stable')``): sort by the
// key descending, ties in ascending original index order.
template <typename Key>
std::vector<int> argsort_desc(const std::vector<Key>& keys) {
    std::vector<int> order(keys.size());
    for (std::size_t i = 0; i < keys.size(); ++i) order[i] = static_cast<int>(i);
    std::stable_sort(order.begin(), order.end(), [&](int a, int b) {
        if (keys[static_cast<std::size_t>(a)] != keys[static_cast<std::size_t>(b)])
            return keys[static_cast<std::size_t>(a)] > keys[static_cast<std::size_t>(b)];
        return a < b;
    });
    return order;
}

// -------------------------------------------------------------------------------
// Signature set: the sampled truth tables of every node, mirroring Python's
// ``u`` / ``mask`` / ``support`` arrays (M5 P2.1 "samples -> candidates").
// -------------------------------------------------------------------------------
struct SignatureSet {
    int n{0};
    int nodes{0};  // max node index (n + gates)
    int count{0};  // number of samples
    BitVec mask;
    std::vector<BitVec> u;     // indexed by node v in [0, nodes]
    std::vector<mpz_class> support;

    explicit SignatureSet(int inputs, const std::vector<Pair>& gates, int samples)
        : n(inputs), nodes(inputs + static_cast<int>(gates.size())), count(samples) {
        mask = BitVec(static_cast<std::size_t>(samples), true);
        u.resize(static_cast<std::size_t>(nodes) + 1, BitVec(static_cast<std::size_t>(samples), false));
        support.resize(static_cast<std::size_t>(nodes) + 1, mpz_class(0));
    }

    [[nodiscard]] BitVec literal(long long lit) const {
        const BitVec& base = u[static_cast<std::size_t>(lit >> 1)];
        if (lit & 1) return ~base;
        return base;
    }
    [[nodiscard]] bool is_constant(const BitVec& sig) const {
        return sig.count() == 0 || sig.count() == static_cast<std::size_t>(count);
    }
    // Sample values 0/1 as a little-order vector.
    [[nodiscard]] std::vector<long long> arr(const BitVec& sig) const {
        std::vector<long long> out(static_cast<std::size_t>(count), 0);
        for (int i = 0; i < count; ++i) out[static_cast<std::size_t>(i)] = sig.test(i) ? 1 : 0;
        return out;
    }
};

// Build from explicit sample words; ``gates`` is the *augmented* gate list whose
// prefix is the original graph (Python ``bits(n, ga, points)``).
SignatureSet build_signatures(int n, const std::vector<Pair>& gates,
                              const std::vector<mpz_class>& points) {
    SignatureSet s(n, gates, static_cast<int>(points.size()));
    for (int i = 0; i < n; ++i) {
        std::size_t node = static_cast<std::size_t>(i) + 1;
        for (int j = 0; j < s.count; ++j)
            if (mpz_tstbit(points[static_cast<std::size_t>(j)].get_mpz_t(), i)) s.u[node].set(j, true);
        s.support[node] = mpz_class(1) << i;
    }
    for (std::size_t idx = 0; idx < gates.size(); ++idx) {
        std::size_t v = static_cast<std::size_t>(n) + 1 + idx;
        const Pair& g = gates[idx];
        BitVec left = s.u[static_cast<std::size_t>(g[0] >> 1)];
        if (g[0] & 1) left = ~left;
        BitVec right = s.u[static_cast<std::size_t>(g[1] >> 1)];
        if (g[1] & 1) right = ~right;
        s.u[v] = left;
        s.u[v] &= right;
        s.support[v] = s.support[static_cast<std::size_t>(g[0] >> 1)] |
                       s.support[static_cast<std::size_t>(g[1] >> 1)];
    }
    return s;
}

mpz_class to_mpz(const BitVec& bits) {
    mpz_class value = 0;
    for (std::size_t i = 0; i < bits.size(); ++i)
        if (bits.test(i)) mpz_setbit(value.get_mpz_t(), i);
    return value;
}

bool subset_of(const mpz_class& support, const mpz_class& bound) {
    // ``not (support & ~bound)`` for non-negative masks: support | bound == bound.
    mpz_class merged;
    mpz_ior(merged.get_mpz_t(), support.get_mpz_t(), bound.get_mpz_t());
    return merged == bound;
}

// -------------------------------------------------------------------------------
// HiGHS adapter: continuous LP and MIP, bounded by iteration / node counts.
// -------------------------------------------------------------------------------
struct SolveOutcome {
    bool has_x{false};
    Eigen::VectorXd x;
    int scipy_status{4};
    int highs_status{kHighsModelStatusNotset};
    long long nodes{0};
    int stop_code{0};  // 0 ok / 1 cancelled / 2 global deadline
};

int scipy_status_of(int highs_status) {
    switch (highs_status) {
        case kHighsModelStatusOptimal: return 0;
        case kHighsModelStatusInfeasible: return 2;
        case kHighsModelStatusUnboundedOrInfeasible: return 4;
        case kHighsModelStatusUnbounded: return 3;
        case kHighsModelStatusModelError: return 2;
        case kHighsModelStatusTimeLimit: return 1;
        case kHighsModelStatusIterationLimit: return 1;
        default: return 4;
    }
}

struct HighsRequest {
    Eigen::VectorXd cost;
    Eigen::VectorXd col_lower;
    Eigen::VectorXd col_upper;
    Eigen::VectorXd row_lower;
    Eigen::VectorXd row_upper;
    Eigen::SparseMatrix<double, Eigen::RowMajor> a;
    bool mip{false};
    std::vector<int> integrality;  // HighsInt per column when mip
    long long iteration_limit{100000};
    long long node_limit{0};
    double rel_gap{0.0};
    long long seed{0};
    double time_limit{0.0};  // seconds; 0 = no wall-clock cap (fit_sparse --seconds)
};

SolveOutcome solve_highs_direct(const HighsRequest& req, const run::RunControl* control) {
    SolveOutcome out;
    if (const int stop = run::poll(control); stop != 0) {
        out.stop_code = stop;
        return out;
    }
    void* highs = Highs_create();
    // A budget that does not fit HiGHS's ``HighsInt`` must be rejected, not
    // narrowed (audit M8); ``static_cast`` alone silently truncated it.
    auto set_int = [&](const char* name, long long value) {
        if (value < static_cast<long long>(std::numeric_limits<HighsInt>::min()) ||
            value > static_cast<long long>(std::numeric_limits<HighsInt>::max())) {
            Highs_destroy(highs);
            throw std::runtime_error(std::string("solver parameter ") + name + " is out of range");
        }
        Highs_setIntOptionValue(highs, name, static_cast<HighsInt>(value));
    };
    Highs_setBoolOptionValue(highs, "output_flag", 0);
    Highs_setBoolOptionValue(highs, "log_to_console", 0);
    // HiGHS presolve drives these degenerate equality/MIP systems through an
    // HFactor zeroCol assertion (radix4-area-low, USP_DT_BK).  The reference
    // per-fit time limits keep the no-presolve path within budget, so disable
    // presolve uniformly rather than aborting the whole discovery process.
    Highs_setStringOptionValue(highs, "presolve", "off");
    if (req.time_limit > 0) Highs_setDoubleOptionValue(highs, "time_limit", req.time_limit);
    set_int("random_seed", req.seed);
    set_int("simplex_iteration_limit", req.iteration_limit);
    Highs_setIntOptionValue(highs, "simplex_dual_edge_weight_strategy", 0);  // Dantzig
    if (!req.mip)
        Highs_setIntOptionValue(highs, "simplex_strategy", 1);  // dual
    else {
        set_int("mip_max_nodes", req.node_limit);
        Highs_setDoubleOptionValue(highs, "mip_rel_gap", req.rel_gap);
    }
    const HighsInt num_col = static_cast<HighsInt>(req.cost.size());
    const HighsInt num_row = static_cast<HighsInt>(req.row_lower.size());
    const HighsInt num_nz = static_cast<HighsInt>(req.a.nonZeros());
    const bool a_ok = req.a.outerSize() == req.row_lower.size();
    HighsInt pass_status;
    if (req.mip) {
        std::vector<HighsInt> integ(req.integrality.begin(), req.integrality.end());
        pass_status = Highs_passMip(highs, num_col, num_row, num_nz, kHighsMatrixFormatRowwise,
                                    kHighsObjSenseMinimize, 0.0, req.cost.data(), req.col_lower.data(),
                                    req.col_upper.data(), req.row_lower.data(), req.row_upper.data(),
                                    req.a.outerIndexPtr(), req.a.innerIndexPtr(), req.a.valuePtr(),
                                    integ.data());
    } else {
        pass_status = Highs_passLp(highs, num_col, num_row, num_nz, kHighsMatrixFormatRowwise,
                                   kHighsObjSenseMinimize, 0.0, req.cost.data(), req.col_lower.data(),
                                   req.col_upper.data(), req.row_lower.data(), req.row_upper.data(),
                                   req.a.outerIndexPtr(), req.a.innerIndexPtr(), req.a.valuePtr());
    }
    (void)a_ok;
    if (pass_status == kHighsStatusError) {
        Highs_destroy(highs);
        out.highs_status = kHighsModelStatusModelError;
        out.scipy_status = 2;
        return out;
    }
    if (const int stop = run::poll(control); stop != 0) {
        Highs_destroy(highs);
        out.stop_code = stop;
        return out;
    }
    Highs_run(highs);
    if (const int stop = run::poll(control); stop != 0) {
        Highs_destroy(highs);
        out.stop_code = stop;
        return out;
    }
    const HighsInt model_status = Highs_getModelStatus(highs);
    out.highs_status = static_cast<int>(model_status);
    out.scipy_status = scipy_status_of(static_cast<int>(model_status));
    HighsInt primal_status = 0;
    Highs_getIntInfoValue(highs, "primal_solution_status", &primal_status);
    HighsInt node_count = 0;
    Highs_getIntInfoValue(highs, "mip_node_count", &node_count);
    out.nodes = static_cast<long long>(node_count);
    if (primal_status != kHighsSolutionStatusNone) {
        Eigen::VectorXd x(num_col);
        std::vector<double> dual(num_col, 0.0), row(num_row, 0.0), rowd(num_row, 0.0);
        const HighsInt got = Highs_getSolution(highs, x.data(), dual.data(), row.data(), rowd.data());
        if (got != kHighsStatusError) {
            out.has_x = true;
            out.x = std::move(x);
        }
    }
    Highs_destroy(highs);
    return out;
}

// Binary result channel for the controlled recovery helper.  The child gets a
// private copy of the HiGHS model; only the small, POD solution summary and its
// double vector return to the parent.  An unlinked tmpfile avoids pipe-capacity
// deadlocks and never becomes search evidence.
struct SolveWire {
    std::int32_t has_x;
    std::int32_t scipy_status;
    std::int32_t highs_status;
    std::int32_t stop_code;
    std::int64_t nodes;
    std::uint64_t x_size;
};

bool write_all(int fd, const void* data, std::size_t size) {
    const char* next = static_cast<const char*>(data);
    while (size != 0) {
        const ssize_t n = ::write(fd, next, size);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) return false;
        next += n;
        size -= static_cast<std::size_t>(n);
    }
    return true;
}

bool read_all(int fd, void* data, std::size_t size) {
    char* next = static_cast<char*>(data);
    while (size != 0) {
        const ssize_t n = ::read(fd, next, size);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) return false;
        next += n;
        size -= static_cast<std::size_t>(n);
    }
    return true;
}

void write_solve_outcome(int fd, const SolveOutcome& out) {
    const SolveWire wire{out.has_x ? 1 : 0, out.scipy_status, out.highs_status,
                         out.stop_code, out.nodes,
                         out.has_x ? static_cast<std::uint64_t>(out.x.size()) : 0};
    if (!write_all(fd, &wire, sizeof(wire)) ||
        (out.has_x && !write_all(fd, out.x.data(),
                                static_cast<std::size_t>(out.x.size()) * sizeof(double))))
        throw std::runtime_error("cannot return HiGHS result");
}

SolveOutcome read_solve_outcome(int fd) {
    if (::lseek(fd, 0, SEEK_SET) < 0) throw std::runtime_error("cannot read HiGHS result");
    SolveWire wire{};
    if (!read_all(fd, &wire, sizeof(wire))) throw std::runtime_error("short HiGHS result");
    if (wire.x_size > static_cast<std::uint64_t>(
                          std::numeric_limits<std::size_t>::max() / sizeof(double)) ||
        (!wire.has_x && wire.x_size != 0))
        throw std::runtime_error("malformed HiGHS result");
    SolveOutcome out;
    out.has_x = wire.has_x != 0;
    out.scipy_status = wire.scipy_status;
    out.highs_status = wire.highs_status;
    out.stop_code = wire.stop_code;
    out.nodes = wire.nodes;
    if (out.has_x) {
        out.x.resize(static_cast<Eigen::Index>(wire.x_size));
        if (!read_all(fd, out.x.data(), out.x.size() * sizeof(double)))
            throw std::runtime_error("short HiGHS solution");
    }
    char extra;
    ssize_t n;
    do { n = ::read(fd, &extra, 1); } while (n < 0 && errno == EINTR);
    if (n != 0) throw std::runtime_error("malformed HiGHS result");
    return out;
}

SolveOutcome solve_highs(const HighsRequest& req, const run::RunControl* control = nullptr) {
    const bool isolate = control && (control->cancelled || control->remaining_seconds);
    if (!isolate) return solve_highs_direct(req, control);
    auto stopped = [](int code) {
        SolveOutcome out;
        out.stop_code = code;
        return out;
    };
    if (const int stop = run::poll(control); stop != 0) return stopped(stop);

    struct FileCloser {
        void operator()(std::FILE* file) const { if (file) std::fclose(file); }
    };
    using FilePtr = std::unique_ptr<std::FILE, FileCloser>;
    FilePtr channel(std::tmpfile());
    if (!channel) throw std::runtime_error("cannot create HiGHS result channel");
    const int fd = ::fileno(channel.get());
    const pid_t pid = ::fork();
    if (pid < 0) throw std::runtime_error("fork failed");
    if (pid == 0) {
        try {
            const SolveOutcome out = solve_highs_direct(req, control);
            write_solve_outcome(fd, out);
            ::_exit(0);
        } catch (...) {
            ::_exit(127);
        }
    }

    const run::ControlledChildWait waited = run::wait_controlled_child(pid, control);
    if (waited.stop_code != 0) return stopped(waited.stop_code);
    if (waited.wait_failed) throw std::runtime_error("wait for HiGHS failed");
    if (const int stop = run::poll(control); stop != 0) return stopped(stop);
    if (!WIFEXITED(waited.status) || WEXITSTATUS(waited.status) != 0)
        throw std::runtime_error("HiGHS helper failed");
    SolveOutcome out = read_solve_outcome(fd);
    if (out.stop_code != 0) return stopped(out.stop_code);
    // A solution that crossed the global deadline is discarded before the fit
    // loop can inspect it, even if the child exited just before being killed.
    if (const int stop = run::poll(control); stop != 0) return stopped(stop);
    return out;
}

// -------------------------------------------------------------------------------
// SVD least squares (NumPy ``linalg.lstsq(rcond=None)``).
//
// The reference DGELSD call truncates the effective rank at
// ``rcond * sigma_max`` with ``rcond = max(m, n) * eps``, i.e. singular values
// below ``sigma_max * max(m, n) * eps`` are treated as zero and the
// minimum-norm least-squares solution is returned.  Eigen's ``setThreshold``
// takes that *ratio* (``rank()`` multiplies it by ``s[0]`` internally), so the
// absolute cut-off reproduced here is exactly ``sigma_max * max(m, n) * eps``.
// -------------------------------------------------------------------------------
Eigen::VectorXd svd_least_squares(const Eigen::MatrixXd& A, const Eigen::VectorXd& b) {
    const Eigen::Index m = A.rows();
    const Eigen::Index n = A.cols();
    Eigen::JacobiSVD<Eigen::MatrixXd> svd(A, Eigen::ComputeThinU | Eigen::ComputeThinV);
    svd.setThreshold(static_cast<double>(std::max(m, n)) * std::numeric_limits<double>::epsilon());
    return svd.solve(b);
}

// -------------------------------------------------------------------------------
// Frontier / original graph helpers.
// -------------------------------------------------------------------------------
struct OriginalGraph {
    int n{};
    std::vector<Pair> gates;
    std::vector<Lit> outputs;
};

OriginalGraph parse_aig(const std::filesystem::path& path) {
    Aig aig = Aig::parse(read_file(path));
    return OriginalGraph{static_cast<int>(aig.input_count), aig.ands, aig.outputs};
}

std::vector<int> lowest_output(int n, const std::vector<Pair>& gates,
                               const std::vector<Lit>& outputs) {
    std::vector<int> first(static_cast<std::size_t>(n) + gates.size() + 1,
                           static_cast<int>(outputs.size()) + 5);
    for (std::size_t i = 0; i < outputs.size(); ++i) {
        std::size_t node = static_cast<std::size_t>(outputs[i] >> 1);
        first[node] = std::min(first[node], static_cast<int>(i));
    }
    for (int v = n + static_cast<int>(gates.size()); v > n; --v) {
        for (const Lit fan : gates[static_cast<std::size_t>(v - n - 1)]) {
            std::size_t node = static_cast<std::size_t>(fan >> 1);
            first[node] = std::min(first[node], first[static_cast<std::size_t>(v)]);
        }
    }
    return first;
}

}  // namespace

// -------------------------------------------------------------------------------
// front-end loaders
// -------------------------------------------------------------------------------
namespace {

// GMP's ``get_si`` silently truncates an integer that does not fit a machine
// word; reject the external value instead so an over-large coefficient or
// dimension can never be read as a small one (audit M3).
long long checked_si(const Json& value) {
    const mpz_class& v = value.as_int();
    if (!mpz_fits_slong_p(v.get_mpz_t()))
        throw std::runtime_error("integer out of range");
    return v.get_si();
}

int checked_int(const Json& value) {
    const long long v = checked_si(value);
    if (v < std::numeric_limits<int>::min() || v > std::numeric_limits<int>::max())
        throw std::runtime_error("integer out of range");
    return static_cast<int>(v);
}

}  // namespace

std::vector<FrontierTerm> load_frontier_terms(const std::filesystem::path& frontier) {
    const Json doc = parse_json(read_file(frontier / "weighted-frontiers.json"));
    std::vector<FrontierTerm> terms;
    for (const Json& item : doc.at("after").as_array()) {
        const std::vector<Json>& row = item.as_array();
        FrontierTerm t;
        t.weight = checked_int(row[0]);
        t.literal = checked_si(row[1]);
        t.coefficient = checked_si(row[2]);
        terms.push_back(t);
    }
    return terms;
}

bool prefix_carry_is_zero(const std::vector<FrontierTerm>& terms, int cut) {
    mpz_class weight = 0;
    for (const FrontierTerm& t : terms)
        if (t.weight < cut)
            weight += mpz_class(static_cast<long>(t.coefficient)) * (mpz_class(1) << t.weight);
    return weight < (mpz_class(1) << cut);
}

Json FitRecord::to_json() const {
    Json obj = Json::object({});
    std::vector<std::pair<std::string, Json>> members;
    members.emplace_back("cut", Json::integer(cut));
    members.emplace_back("pool", Json::integer(pool));
    if (!no_candidates) {
        members.emplace_back("status", status == -1 ? Json::integer(0) : Json::integer(status));
    } else {
        members.emplace_back("status", Json::string("no_candidates"));
    }
    if (original_pool) members.emplace_back("original_pool", Json::integer(*original_pool));
    if (has_errors_field()) members.emplace_back("errors", Json::integer(errors));
    members.emplace_back("offset", Json::integer(offset));
    members.emplace_back("samples", Json::integer(samples));
    Json term_array = Json::array({});
    std::vector<Json> term_items;
    for (const Term& t : terms)
        term_items.push_back(Json::array({Json::integer(t.first), Json::integer(t.second)}));
    term_array = Json::array(std::move(term_items));
    members.emplace_back("terms", term_array);
    if (!method.empty()) members.emplace_back("method", Json::string(method));
    if (!evidence.empty()) members.emplace_back("evidence", Json::string(evidence));
    if (direct) members.emplace_back("direct", Json::boolean(true));
    if (max_quantile) members.emplace_back("max_quantile", Json::integer(*max_quantile));
    return Json::object(std::move(members));
}

namespace {
using EigenMatLL = Eigen::Matrix<long long, Eigen::Dynamic, Eigen::Dynamic>;
using SpRow = Eigen::SparseMatrix<double, Eigen::RowMajor>;

std::vector<int> all_cols(int m) {
    std::vector<int> cols(static_cast<std::size_t>(m));
    for (int j = 0; j < m; ++j) cols[static_cast<std::size_t>(j)] = j;
    return cols;
}

long long count_errors(const EigenMatLL& X, const std::vector<int>& cols,
                       const std::vector<long long>& coef, long long offset,
                       const std::vector<long long>& y) {
    long long bad = 0;
    for (Eigen::Index r = 0; r < X.rows(); ++r) {
        long long s = offset;
        for (std::size_t j = 0; j < cols.size(); ++j) s += coef[j] * X(r, cols[j]);
        if (s != y[static_cast<std::size_t>(r)]) ++bad;
    }
    return bad;
}

// Split-form exactness: coef = [offset, +pos..., -neg...] over the full matrix.
long long count_errors_split(const EigenMatLL& X, const std::vector<long long>& coef,
                             const std::vector<long long>& y) {
    const int m = static_cast<int>(X.cols());
    long long bad = 0;
    for (Eigen::Index r = 0; r < X.rows(); ++r) {
        long long s = coef[0];
        for (int j = 0; j < m; ++j) s += (coef[1 + j] - coef[1 + m + j]) * X(r, j);
        if (s != y[static_cast<std::size_t>(r)]) ++bad;
    }
    return bad;
}

std::vector<int> bad_rows_split(const EigenMatLL& X, const std::vector<long long>& coef,
                                const std::vector<long long>& y) {
    const int m = static_cast<int>(X.cols());
    std::vector<int> bad;
    for (Eigen::Index r = 0; r < X.rows(); ++r) {
        long long s = coef[0];
        for (int j = 0; j < m; ++j) s += (coef[1 + j] - coef[1 + m + j]) * X(r, j);
        if (s != y[static_cast<std::size_t>(r)]) bad.push_back(static_cast<int>(r));
    }
    return bad;
}

// True when offset + sum over probe columns (via split coefficients) matches y.
bool exact_split_subset(const EigenMatLL& X, const std::vector<int>& probe,
                        const std::vector<long long>& coef, const std::vector<long long>& y) {
    const int pm = static_cast<int>(probe.size());
    for (Eigen::Index r = 0; r < X.rows(); ++r) {
        long long s = coef[0];
        for (int p = 0; p < pm; ++p) s += (coef[1 + p] - coef[1 + pm + p]) * X(r, probe[static_cast<std::size_t>(p)]);
        if (s != y[static_cast<std::size_t>(r)]) return false;
    }
    return true;
}

SpRow submatrix_cols(const SpRow& in, const std::vector<int>& cols) {
    std::vector<Eigen::Triplet<double>> trips;
    for (int r = 0; r < in.rows(); ++r) {
        for (SpRow::InnerIterator it(in, r); it; ++it) {
            for (std::size_t c = 0; c < cols.size(); ++c)
                if (it.col() == cols[c]) trips.emplace_back(r, static_cast<int>(c), it.value());
        }
    }
    SpRow out(in.rows(), static_cast<int>(cols.size()));
    out.setFromTriplets(trips.begin(), trips.end());
    out.makeCompressed();
    return out;
}

std::vector<std::pair<long long, long long>> collapse_terms(
    const std::vector<int>& ids, const std::vector<long long>& coef) {
    std::vector<std::pair<long long, long long>> terms;
    for (std::size_t j = 0; j < ids.size(); ++j)
        if (coef[j]) terms.emplace_back(2 * ids[j], coef[j]);
    return terms;
}

// Model index/executable status.  A failed pass keeps its diagnostics in the
// returned FitRecord (status), matching the Python ``no_candidates`` row.
}  // namespace

// ---- fit_sparse_carry_ranked.py --------------------------------------------
namespace {
constexpr int kAugmentedCost = 8;
constexpr int kAugmentedWindow = 6;

// ``dat`` payload for find_bracket.py.
struct DatSet {
    std::vector<mpz_class> u;
    mpz_class mask;
    std::map<int, std::vector<long long>> y;  // cut -> sample q values
    int count{0};
};

std::vector<long long> unpack_mpz(const mpz_class& v, int count) {
    std::vector<long long> out(static_cast<std::size_t>(count), 0);
    for (int i = 0; i < count; ++i) out[static_cast<std::size_t>(i)] = mpz_tstbit(v.get_mpz_t(), i) ? 1 : 0;
    return out;
}
}  // namespace

FitRun fit_sparse_carry_ranked(const std::filesystem::path& original,
                               const std::filesystem::path& augmented,
                               const std::filesystem::path& frontier,
                               const FitConfig& config) {
    OriginalGraph og = parse_aig(original);
    Aig aug = Aig::parse(read_file(augmented));
    if (static_cast<int>(aug.input_count) != og.n) throw std::runtime_error("original/augmented input count differ");
    if (aug.ands.size() < og.gates.size()) throw std::runtime_error("augmented graph misses the original prefix");
    for (std::size_t i = 0; i < og.gates.size(); ++i)
        if (aug.ands[i] != og.gates[i]) throw std::runtime_error("augmented graph prefix differs");
    const int n = og.n;
    const std::vector<Pair>& ga = aug.ands;
    const int n_orig = n + static_cast<int>(og.gates.size());
    const std::vector<FrontierTerm> terms = load_frontier_terms(frontier);
    const Json wf = parse_json(read_file(frontier / "weighted-frontiers.json"));
    const int width = checked_int(wf.at("width"));
    for (const FrontierTerm& t : terms)
        if (t.weight < config.last)
            if (t.weight < 0 || t.weight >= width || t.literal < 0 ||
                t.literal >= 2LL * (n + static_cast<int>(ga.size()) + 1) || t.coefficient <= 0)
                throw std::runtime_error("frontier term out of range");

    std::vector<mpz_class> pts = search::make_points(n, 512, 190917);
    {
        std::vector<mpz_class> tail = search::make_points(n, 512, 923106);
        pts.insert(pts.end(), tail.begin(), tail.end());
    }
    SignatureSet S = build_signatures(n, ga, pts);
    const int N = static_cast<int>(pts.size());
    const int train = 512;

    std::map<int, std::vector<std::pair<long long, long long>>> bycolumn;
    for (const FrontierTerm& t : terms) bycolumn[t.weight].emplace_back(t.literal, t.coefficient);

    // Global targets: carries at every cut over the full sample set.
    std::map<int, std::vector<long long>> targets;
    std::map<int, mpz_class> scopes;
    std::vector<long long> target(static_cast<std::size_t>(N), 0);
    mpz_class scope = 0;
    for (int j = 0; j < config.last; ++j) {
        std::vector<long long> C(static_cast<std::size_t>(N), 0);
        auto it = bycolumn.find(j);
        if (it != bycolumn.end()) {
            for (const auto& [l, c] : it->second) {
                std::vector<long long> a = S.arr(S.literal(l));
                for (int i = 0; i < N; ++i) C[static_cast<std::size_t>(i)] += a[static_cast<std::size_t>(i)] * c;
                scope |= S.support[static_cast<std::size_t>(l >> 1)];
            }
        }
        for (int i = 0; i < N; ++i) target[static_cast<std::size_t>(i)] = floor_half(target[static_cast<std::size_t>(i)] + C[static_cast<std::size_t>(i)]);
        targets[j + 1] = target;
        scopes[j + 1] = scope;
    }

    // Local fit sample set: two independent *random* blocks plus the special
    // vectors appended once (Python ``make_local_fit``: ``getrandbits`` per seed
    // then ``special_vectors``).  Using ``make_points`` here duplicated the
    // special-vector prefix and starved the LP's first ``min(m,320)`` rows of
    // random samples (audit M1).
    std::vector<mpz_class> lpts = search::make_random_points(n, 512, 190917);
    {
        std::vector<mpz_class> tail = search::make_random_points(n, 512, 923106);
        lpts.insert(lpts.end(), tail.begin(), tail.end());
    }
    {
        std::vector<mpz_class> sp = search::special_vectors(n);
        lpts.insert(lpts.end(), sp.begin(), sp.end());
    }
    SignatureSet LS = build_signatures(n, ga, lpts);
    const int LN = static_cast<int>(lpts.size());
    std::vector<std::vector<long long>> ltargets(1, std::vector<long long>(static_cast<std::size_t>(LN), 0));
    for (int j = 0; j < config.last; ++j) {
        std::vector<long long> total = ltargets.back();
        auto it = bycolumn.find(j);
        if (it != bycolumn.end()) {
            for (const auto& [l, c] : it->second) {
                std::vector<long long> a = LS.arr(LS.literal(l));
                for (int i = 0; i < LN; ++i) total[static_cast<std::size_t>(i)] += a[static_cast<std::size_t>(i)] * c;
            }
        }
        std::vector<long long> next(static_cast<std::size_t>(LN));
        for (int i = 0; i < LN; ++i) next[static_cast<std::size_t>(i)] = floor_half(total[static_cast<std::size_t>(i)]);
        ltargets.push_back(std::move(next));
    }

    const std::vector<int> first = lowest_output(n, og.gates, og.outputs);

    auto frontier_augmented = [&](int k, int lo) {
        std::vector<int> out;
        std::set<int> seen;
        for (int j = std::max(0, lo); j < std::max(0, k); ++j) {
            auto it = bycolumn.find(j);
            if (it == bycolumn.end()) continue;
            for (const auto& [l, c] : it->second)
                if ((l >> 1) > n_orig && seen.insert(static_cast<int>(l >> 1)).second)
                    out.push_back(static_cast<int>(l >> 1));
        }
        return out;
    };

    auto local_fit = [&](int k, const mpz_class& bound,
                         const std::vector<int>& extra) -> std::optional<FitRecord> {
        const std::vector<long long>& y = ltargets[static_cast<std::size_t>(k)];
        for (const auto& ab : {std::pair<int, int>{0, 1}, {1, 2}, {2, 4}}) {
            const int a = ab.first, b = ab.second;
            std::vector<int> ids;
            for (int v = 1; v <= n_orig; ++v) {
                if (!subset_of(LS.support[static_cast<std::size_t>(v)], bound)) continue;
                if (LS.is_constant(LS.u[static_cast<std::size_t>(v)])) continue;
                const int fv = first[static_cast<std::size_t>(v)];
                if (k - a <= fv && fv <= k + b)
                    ids.push_back(v);
                else if (v <= n && fv >= k - 16)
                    ids.push_back(v);
            }
            for (int v : extra) {
                if (!subset_of(LS.support[static_cast<std::size_t>(v)], bound)) continue;
                if (LS.is_constant(LS.u[static_cast<std::size_t>(v)])) continue;
                ids.push_back(v);
            }
            if (ids.empty()) continue;
            const int m = static_cast<int>(ids.size());
            EigenMatLL X(LN, m);
            for (int j = 0; j < m; ++j) {
                std::vector<long long> col = LS.arr(LS.u[static_cast<std::size_t>(ids[static_cast<std::size_t>(j)])]);
                for (int r = 0; r < LN; ++r) X(r, j) = col[static_cast<std::size_t>(r)];
            }
            const int L = std::min(m, 320);
            std::vector<Eigen::Triplet<double>> trips;
            for (int r = 0; r < L; ++r) {
                trips.emplace_back(r, 0, 1.0);
                for (int j = 0; j < m; ++j)
                    if (X(r, j)) {
                        trips.emplace_back(r, 1 + j, 1.0);
                        trips.emplace_back(r, m + 1 + j, -1.0);
                    }
            }
            SpRow W(L, 2 * m + 1);
            W.setFromTriplets(trips.begin(), trips.end());
            W.makeCompressed();
            Eigen::VectorXd cost(2 * m + 1);
            cost[0] = 0.0;
            for (int j = 0; j < m; ++j) {
                const double c = ids[static_cast<std::size_t>(j)] <= n_orig
                                     ? (first[static_cast<std::size_t>(ids[static_cast<std::size_t>(j)])] >= k ? 1.0 : 4.0)
                                     : static_cast<double>(kAugmentedCost);
                cost[1 + j] = c;
                cost[m + 1 + j] = c;
            }
            Eigen::VectorXd lo(2 * m + 1), up(2 * m + 1);
            lo[0] = -kHighsInfBound;
            up[0] = kHighsInfBound;
            for (int j = 0; j < 2 * m; ++j) {
                lo[1 + j] = 0.0;
                up[1 + j] = 4.0;
            }
            Eigen::VectorXd beq(L);
            for (int r = 0; r < L; ++r) beq[r] = static_cast<double>(y[static_cast<std::size_t>(r)]);
            HighsRequest req;
            req.cost = cost;
            req.col_lower = lo;
            req.col_upper = up;
            req.row_lower = beq;
            req.row_upper = beq;
            req.a = W;
            req.iteration_limit = config.budget.lp_iterations;
            SolveOutcome res = solve_highs(req);
            if (!res.has_x) continue;
            std::vector<long long> coef(static_cast<std::size_t>(m), 0);
            for (int j = 0; j < m; ++j) coef[static_cast<std::size_t>(j)] = py_round(res.x[1 + j] - res.x[m + 1 + j]);
            const long long offset = py_round(res.x[0]);
            if (count_errors(X, all_cols(m), coef, offset, y) == 0) {
                FitRecord rec;
                rec.cut = k;
                rec.pool = m;
                rec.status = res.scipy_status;
                rec.samples = LN;
                rec.errors = 0;
                rec.offset = offset;
                rec.terms = collapse_terms(ids, coef);
                rec.method = "local-lp";
                rec.evidence = "affine";
                return rec;
            }
        }
        return std::nullopt;
    };

    std::vector<FitRecord> records;
    std::vector<int> ks = config.only.empty() ? std::vector<int>{} : config.only;
    if (ks.empty())
        for (int k = config.first; k <= config.last; ++k) ks.push_back(k);

    for (int k : ks) {
        if (k <= 0 || k >= config.last + 1) continue;
        if (!targets.count(k)) continue;
        const std::vector<long long>& y = targets[k];
        const mpz_class& bound = scopes[k];
        if (prefix_carry_is_zero(terms, k)) {
            FitRecord rec;
            rec.cut = k; rec.pool = 0; rec.status = 0; rec.samples = N; rec.errors = 0;
            rec.offset = 0; rec.method = "prefix-bound"; rec.evidence = "prefix-bound";
            records.push_back(std::move(rec));
            continue;
        }
        long long ymax = y[0], ymin = y[0];
        for (long long v : y) { ymax = std::max(ymax, v); ymin = std::min(ymin, v); }
        if (ymax == ymin) {
            FitRecord rec;
            rec.cut = k; rec.pool = 0; rec.status = 0; rec.samples = N; rec.errors = 0;
            rec.offset = ymax; rec.method = "constant"; rec.evidence = "constant";
            records.push_back(std::move(rec));
        }
        if (ymax <= 1 && ymin >= 0) {
            BitVec wanted(static_cast<std::size_t>(N), false);
            for (int i = 0; i < N; ++i) if (y[static_cast<std::size_t>(i)]) wanted.set(i, true);
            std::vector<int> candidates;
            std::set<int> seen;
            for (int v = 1; v <= n_orig; ++v) if (seen.insert(v).second) candidates.push_back(v);
            for (int v : frontier_augmented(k, 0)) if (seen.insert(v).second) candidates.push_back(v);
            std::vector<long long> aliases;
            for (int v : candidates) {
                if (!subset_of(S.support[static_cast<std::size_t>(v)], bound)) continue;
                for (int o0 = 0; o0 < 2; ++o0) {
                    BitVec sig = S.u[static_cast<std::size_t>(v)];
                    if (o0) sig ^= S.mask;
                    BitVec diff = sig;
                    diff ^= wanted;
                    if (diff.count() == 0) aliases.push_back(2LL * v + o0);
                }
            }
            if (!aliases.empty()) {
                long long best_alias = aliases[0];
                for (long long l : aliases) {
                    const mpz_class& sl = S.support[static_cast<std::size_t>(l >> 1)];
                    const mpz_class& sb = S.support[static_cast<std::size_t>(best_alias >> 1)];
                    const std::pair<std::size_t, long long> ka{mpz_popcount(sl.get_mpz_t()), l};
                    const std::pair<std::size_t, long long> kb{mpz_popcount(sb.get_mpz_t()), best_alias};
                    if (ka < kb) best_alias = l;
                }
                FitRecord rec;
                rec.cut = k; rec.pool = static_cast<int>(aliases.size()); rec.status = 0; rec.samples = N;
                rec.errors = 0; rec.offset = best_alias % 2;
                rec.terms.emplace_back(best_alias & ~1LL, (best_alias & 1) ? -1 : 1);
                rec.direct = true; rec.evidence = "alias";
                records.push_back(std::move(rec));
                continue;
            }
        }
        if (auto r = local_fit(k, bound, {})) { records.push_back(*r); continue; }
        {
            std::vector<int> near = frontier_augmented(k, k - 1);
            if (!near.empty()) if (auto r = local_fit(k, bound, near)) { records.push_back(*r); continue; }
        }
        {
            std::vector<int> wide = frontier_augmented(k, k - kAugmentedWindow);
            if (!wide.empty()) if (auto r = local_fit(k, bound, wide)) { records.push_back(*r); continue; }
        }

        // Large candidate pool: signature normalization and dedup.
        std::map<mpz_class, int> by;
        std::set<int> vseen;
        std::vector<int> cand;
        for (int v = 1; v <= n_orig; ++v) if (vseen.insert(v).second) cand.push_back(v);
        for (int v : frontier_augmented(k, 0)) if (vseen.insert(v).second) cand.push_back(v);
        for (int v : cand) {
            if (!subset_of(S.support[static_cast<std::size_t>(v)], bound)) continue;
            if (S.is_constant(S.u[static_cast<std::size_t>(v)])) continue;
            mpz_class sig = to_mpz(S.u[static_cast<std::size_t>(v)]);
            mpz_class comp = to_mpz(~S.u[static_cast<std::size_t>(v)]);
            mpz_class key = sig < comp ? sig : comp;
            auto it = by.find(key);
            if (it == by.end()) {
                by[key] = v;
            } else {
                const auto cur = std::make_pair(mpz_popcount(S.support[static_cast<std::size_t>(v)].get_mpz_t()), static_cast<long long>(v));
                const auto old = std::make_pair(mpz_popcount(S.support[static_cast<std::size_t>(it->second)].get_mpz_t()), static_cast<long long>(it->second));
                if (cur < old) it->second = v;
            }
        }
        std::vector<int> ids;
        ids.reserve(by.size());
        // Python ``sorted(by.values())``: ordered by node id, not signature key.
        for (const auto& [key, v] : by) ids.push_back(v);
        std::sort(ids.begin(), ids.end());
        if (ids.empty()) {
            FitRecord rec; rec.cut = k; rec.pool = 0; rec.no_candidates = true;
            records.push_back(std::move(rec));
            continue;
        }
        const int original_pool = static_cast<int>(ids.size());
        EigenMatLL X(N, original_pool);
        for (int j = 0; j < original_pool; ++j) {
            std::vector<long long> col = S.arr(S.u[static_cast<std::size_t>(ids[static_cast<std::size_t>(j)])]);
            for (int r = 0; r < N; ++r) X(r, j) = col[static_cast<std::size_t>(r)];
        }
        std::vector<int> pick;  // only meaningful after the pool truncation
        std::map<int, std::pair<int, int>> best;  // OMP ranks, used by the rescue

        if (static_cast<int>(ids.size()) > config.pool) {
            // OMP basis selection (Python greedy with an integer rescue).
            Eigen::MatrixXd T = X.topRows(train).cast<double>();
            Eigen::RowVectorXd tmean = T.colwise().mean();
            T.rowwise() -= tmean;
            Eigen::VectorXd den = T.colwise().norm();
            for (Eigen::Index i = 0; i < den.size(); ++i) den[i] = std::max(den[i], 1e-12);
            Eigen::VectorXd obs(train);
            for (int i = 0; i < train; ++i) obs[i] = static_cast<double>(y[static_cast<std::size_t>(i)]);
            const double obs_mean = obs.mean();
            obs = obs.array() - obs_mean;
            Eigen::VectorXd base = (T.transpose() * obs).cwiseAbs();
            for (Eigen::Index i = 0; i < base.size(); ++i) base[i] /= den[i];
            std::vector<double> basev(base.data(), base.data() + base.size());
            std::vector<int> order = argsort_desc(basev);
            Eigen::VectorXd rem = obs;
            std::vector<int> choose;
            std::optional<FitRecord> result;
            for (int step = 0; step < config.budget.omp_steps; ++step) {
                Eigen::VectorXd sc = (T.transpose() * rem);
                for (Eigen::Index i = 0; i < sc.size(); ++i) sc[i] = std::abs(sc[i]) / den[i];
                std::vector<double> scv(sc.data(), sc.data() + sc.size());
                std::vector<int> sel = argsort_desc(scv);
                for (int rank = 0; rank < std::min(static_cast<int>(sel.size()), 30); ++rank) {
                    const int j = sel[static_cast<std::size_t>(rank)];
                    const std::pair<int, int> val{rank, step};
                    auto it = best.find(j);
                    if (it == best.end()) best[j] = val;
                    else it->second = std::min(it->second, val);
                }
                int j = -1;
                for (int c : sel)
                    if (std::find(choose.begin(), choose.end(), c) == choose.end()) { j = c; break; }
                choose.push_back(j);
                Eigen::MatrixXd U(T.rows(), static_cast<Eigen::Index>(choose.size()));
                for (std::size_t c = 0; c < choose.size(); ++c) U.col(static_cast<Eigen::Index>(c)) = T.col(choose[c]);
                Eigen::VectorXd beta = svd_least_squares(U, obs);
                rem = obs - U * beta;
                std::vector<long long> coeff = rint_vec(beta);
                Eigen::VectorXd xmean(static_cast<Eigen::Index>(choose.size()));
                for (std::size_t c = 0; c < choose.size(); ++c)
                    xmean[static_cast<Eigen::Index>(c)] = X.col(choose[c]).head(train).cast<double>().mean();
                double offd = obs_mean;
                for (std::size_t c = 0; c < choose.size(); ++c) offd -= xmean[static_cast<Eigen::Index>(c)] * static_cast<double>(coeff[c]);
                const long long offset = py_round(offd);
                long long l1 = 0;
                bool capped = true;
                for (long long c : coeff) { l1 += std::llabs(c); if (std::llabs(c) > config.max_coeff) capped = false; }
                if (l1 <= config.max_l1 && capped && count_errors(X, choose, coeff, offset, y) == 0) {
                    FitRecord rec;
                    rec.cut = k; rec.pool = static_cast<int>(choose.size()); rec.status = 0; rec.samples = N; rec.errors = 0;
                    rec.offset = offset; rec.terms = collapse_terms(
                        [&] { std::vector<int> tmp; for (int c : choose) tmp.push_back(ids[static_cast<std::size_t>(c)]); return tmp; }(), coeff);
                    rec.method = "greedy-integer"; rec.evidence = "affine";
                    result = rec;
                    break;
                }
                if (rem.norm() < 1e-9) break;
            }
            if (result) { records.push_back(*result); continue; }
            std::vector<int> picklist;
            auto add = [&](int x) { if (std::find(picklist.begin(), picklist.end(), x) == picklist.end()) picklist.push_back(x); };
            for (int c : choose) add(c);
            for (int t = 0; t < config.pool / 3 && t < static_cast<int>(order.size()); ++t) add(order[static_cast<std::size_t>(t)]);
            std::vector<std::pair<std::pair<int, int>, int>> bv;
            for (const auto& [j, v] : best) bv.emplace_back(v, j);
            std::stable_sort(bv.begin(), bv.end(), [](const auto& a, const auto& b) { return a.first < b.first; });
            for (const auto& p : bv) add(p.second);
            for (int c : order) add(c);
            if (static_cast<int>(picklist.size()) > config.pool) picklist.resize(config.pool);
            std::sort(picklist.begin(), picklist.end());
            EigenMatLL X2(N, static_cast<int>(picklist.size()));
            std::vector<int> ids2(picklist.size());
            for (std::size_t i = 0; i < picklist.size(); ++i) {
                X2.col(static_cast<int>(i)) = X.col(picklist[i]);
                ids2[i] = ids[static_cast<std::size_t>(picklist[i])];
            }
            X = X2;
            ids = ids2;
            pick = picklist;
        }

        // MILP fit (HiGHS MIP), budgeted by nodes rather than wall clock.
        const int m = static_cast<int>(ids.size());
        std::vector<Eigen::Triplet<double>> wt;
        for (int r = 0; r < N; ++r) {
            wt.emplace_back(r, 0, 1.0);
            for (int j = 0; j < m; ++j)
                if (X(r, j)) {
                    wt.emplace_back(r, 1 + j, 1.0);
                    wt.emplace_back(r, m + 1 + j, -1.0);
                }
        }
        SpRow W(N, 2 * m + 1);
        W.setFromTriplets(wt.begin(), wt.end());
        W.makeCompressed();
        Eigen::VectorXd weights(2 * m + 1);
        weights[0] = 0.0;
        for (int j = 0; j < 2 * m; ++j) weights[1 + j] = 1.0;
        const long long cap0 = config.max_l1 + ymax;
        Eigen::VectorXd lo(2 * m + 1), up(2 * m + 1);
        lo[0] = -static_cast<double>(cap0);
        up[0] = static_cast<double>(cap0);
        for (int j = 0; j < 2 * m; ++j) { lo[1 + j] = 0.0; up[1 + j] = static_cast<double>(config.max_coeff); }
        std::vector<int> selected;
        for (int i = 0; i < train; ++i) selected.push_back(i);
        SolveOutcome res;
        SpRow cZ;
        Eigen::VectorXd c_lb, c_ub;
        for (int turn = 0; turn < 3; ++turn) {
            const int nr = static_cast<int>(selected.size()) + 1;
            std::vector<Eigen::Triplet<double>> zt;
            for (int i = 0; i < static_cast<int>(selected.size()); ++i)
                for (SpRow::InnerIterator it(W, selected[static_cast<std::size_t>(i)]); it; ++it)
                    zt.emplace_back(i, it.col(), it.value());
            for (int j = 0; j < 2 * m; ++j) zt.emplace_back(nr - 1, 1 + j, 1.0);
            SpRow Z(nr, 2 * m + 1);
            Z.setFromTriplets(zt.begin(), zt.end());
            Z.makeCompressed();
            Eigen::VectorXd lb(nr), ub(nr);
            for (int i = 0; i < static_cast<int>(selected.size()); ++i) {
                lb[i] = static_cast<double>(y[static_cast<std::size_t>(selected[static_cast<std::size_t>(i)])]);
                ub[i] = lb[i];
            }
            lb[nr - 1] = -kHighsInfBound;
            ub[nr - 1] = static_cast<double>(config.max_l1);
            HighsRequest req;
            req.cost = weights;
            req.col_lower = lo;
            req.col_upper = up;
            req.row_lower = lb;
            req.row_upper = ub;
            req.a = Z;
            req.mip = true;
            req.integrality.assign(static_cast<std::size_t>(2 * m + 1), 1);
            req.iteration_limit = config.budget.lp_iterations;
            req.node_limit = config.budget.exact_nodes;
            req.time_limit = config.seconds;
            req.rel_gap = 0.0;
            req.seed = 0;
            res = solve_highs(req);
            cZ = Z; c_lb = lb; c_ub = ub;
            if (!res.has_x) break;
            std::vector<long long> coef = rint_vec(res.x);
            std::vector<int> bad = bad_rows_split(X, coef, y);
            if (bad.empty()) break;
            for (int i = 0; i < static_cast<int>(bad.size()) && i < 128; ++i) selected.push_back(bad[static_cast<std::size_t>(i)]);
        }
        FitRecord row;
        row.cut = k;
        row.pool = m;
        row.original_pool = original_pool;
        row.max_quantile = ymax;
        row.status = res.scipy_status;
        row.samples = N;
        row.evidence = "affine";
        if (res.has_x) {
            std::vector<long long> coef = rint_vec(res.x);
            std::vector<long long> d(static_cast<std::size_t>(m));
            for (int j = 0; j < m; ++j) d[static_cast<std::size_t>(j)] = coef[1 + j] - coef[1 + m + j];
            row.errors = count_errors_split(X, coef, y);
            row.offset = coef[0];
            row.terms = collapse_terms(ids, d);
        }
        if (row.errors != 0 && original_pool > config.pool) {
            std::vector<int> probe;
            for (int i = 0; i < static_cast<int>(pick.size()); ++i) {
                auto it = best.find(pick[static_cast<std::size_t>(i)]);
                if (it != best.end() && it->second.first < 10) probe.push_back(i);
            }
            const int pm = static_cast<int>(probe.size());
            if (pm > 0 && pm <= 128) {
                std::vector<int> cols;
                cols.push_back(0);
                for (int p : probe) cols.push_back(1 + p);
                for (int p : probe) cols.push_back(1 + m + p);
                SpRow Zc = submatrix_cols(cZ, cols);
                Eigen::VectorXd ccost(static_cast<int>(cols.size()));
                Eigen::VectorXd clo(static_cast<int>(cols.size()));
                Eigen::VectorXd cup(static_cast<int>(cols.size()));
                for (std::size_t c = 0; c < cols.size(); ++c) {
                    ccost[static_cast<Eigen::Index>(c)] = weights[cols[c]];
                    clo[static_cast<Eigen::Index>(c)] = lo[cols[c]];
                    cup[static_cast<Eigen::Index>(c)] = up[cols[c]];
                }
                HighsRequest req;
                req.cost = ccost;
                req.col_lower = clo;
                req.col_upper = cup;
                req.row_lower = c_lb;
                req.row_upper = c_ub;
                req.a = Zc;
                req.mip = true;
                req.integrality.assign(cols.size(), 1);
                req.iteration_limit = config.budget.lp_iterations;
                req.node_limit = 1;
                req.rel_gap = 0.0;
                req.seed = 0;
                SolveOutcome root = solve_highs(req);
                if (root.has_x && root.scipy_status == 0) {
                    std::vector<long long> coef = rint_vec(root.x);
                    if (exact_split_subset(X, probe, coef, y)) {
                        std::vector<long long> d(static_cast<std::size_t>(pm));
                        for (int p = 0; p < pm; ++p) d[static_cast<std::size_t>(p)] = coef[1 + p] - coef[1 + pm + p];
                        std::vector<int> node_ids(static_cast<std::size_t>(pm));
                        for (int p = 0; p < pm; ++p) node_ids[static_cast<std::size_t>(p)] = ids[static_cast<std::size_t>(probe[static_cast<std::size_t>(p)])];
                        row.pool = pm;
                        row.status = root.scipy_status;
                        row.method = "omp-root";
                        row.errors = 0;
                        row.offset = coef[0];
                        row.terms = collapse_terms(node_ids, d);
                        row.evidence = "affine";
                    }
                }
            }
        }
        records.push_back(std::move(row));
    }

    FitRun run;
    run.input_sha = sha256_hex(read_file(original));
    run.records = std::move(records);
    return run;
}

// ---- find_bracket.py --------------------------------------------------------
std::vector<BracketRecord> find_bracket(const std::filesystem::path& original,
                                        const std::filesystem::path& augmented,
                                        const std::filesystem::path& frontier,
                                        const BracketConfig& config, int* stop_code) {
    if (stop_code) *stop_code = 0;
    auto note_stop = [&](int code) {
        if (stop_code) *stop_code = code;
    };
    auto stopped = [&]() {
        const int code = run::poll(config.control);
        if (code != 0) note_stop(code);
        return code != 0;
    };
    if (stopped()) return {};
    OriginalGraph og = parse_aig(original);
    Aig aug = Aig::parse(read_file(augmented));
    if (stopped()) return {};
    if (static_cast<int>(aug.input_count) != og.n) throw std::runtime_error("original/augmented input count differ");
    if (aug.ands.size() < og.gates.size()) throw std::runtime_error("augmented graph misses the original prefix");
    for (std::size_t i = 0; i < og.gates.size(); ++i)
        if (aug.ands[i] != og.gates[i]) throw std::runtime_error("augmented graph prefix differs");
    const int n = og.n;
    const std::vector<Pair>& ga = aug.ands;
    const int nodes = n + static_cast<int>(ga.size());
    const std::vector<FrontierTerm> terms = load_frontier_terms(frontier);
    std::map<int, std::vector<std::pair<long long, long long>>> terms_by_cut;
    for (const FrontierTerm& t : terms) terms_by_cut[t.weight].emplace_back(t.literal, t.coefficient);
    const int max_cut = *std::max_element(config.cuts.begin(), config.cuts.end());
    std::set<int> cutset(config.cuts.begin(), config.cuts.end());

    auto dat = [&](int count, unsigned long long seed) {
        DatSet d;
        d.count = count;
        PyRandom rng;
        rng.reseed(seed);
        d.mask = (mpz_class(1) << count) - 1;
        std::vector<mpz_class> pts(static_cast<std::size_t>(count));
        for (int i = 0; i < count; ++i) {
            if ((i & 63) == 0 && stopped()) return d;
            pts[static_cast<std::size_t>(i)] = rng.getrandbits_mpz(n);
        }
        d.u.assign(static_cast<std::size_t>(nodes) + 1, mpz_class(0));
        for (int j = 0; j < n; ++j) {
            if (stopped()) return d;
            mpz_class sig = 0;
            for (int k = 0; k < count; ++k) {
                if ((k & 255) == 0 && stopped()) return d;
                if (mpz_tstbit(pts[static_cast<std::size_t>(k)].get_mpz_t(), j)) mpz_setbit(sig.get_mpz_t(), k);
            }
            d.u[static_cast<std::size_t>(j) + 1] = sig;
        }
        for (std::size_t idx = 0; idx < ga.size(); ++idx) {
            if ((idx & 63) == 0 && stopped()) return d;
            const Pair& g = ga[idx];
            mpz_class left = d.u[static_cast<std::size_t>(g[0] >> 1)];
            if (g[0] & 1) left ^= d.mask;
            mpz_class right = d.u[static_cast<std::size_t>(g[1] >> 1)];
            if (g[1] & 1) right ^= d.mask;
            d.u[static_cast<std::size_t>(n) + 1 + idx] = left & right;
        }
        std::vector<long long> q(static_cast<std::size_t>(count), 0);
        for (int k = 0; k < max_cut; ++k) {
            if (stopped()) return d;
            std::vector<long long> add(static_cast<std::size_t>(count), 0);
            auto it = terms_by_cut.find(k);
            if (it != terms_by_cut.end()) {
                std::size_t work = 0;
                for (const auto& [l, c] : it->second) {
                    if ((work++ & 15) == 0 && stopped()) return d;
                    mpz_class sig = d.u[static_cast<std::size_t>(l >> 1)];
                    if (l & 1) sig ^= d.mask;
                    std::vector<long long> a = unpack_mpz(sig, count);
                    for (int i = 0; i < count; ++i) add[static_cast<std::size_t>(i)] += a[static_cast<std::size_t>(i)] * c;
                }
            }
            for (int i = 0; i < count; ++i) q[static_cast<std::size_t>(i)] = floor_half(q[static_cast<std::size_t>(i)] + add[static_cast<std::size_t>(i)]);
            if (cutset.count(k + 1)) d.y[k + 1] = q;
        }
        return d;
    };

    DatSet U = dat(640, 171912);
    if (stopped()) return {};
    DatSet V = dat(8192, 819417);
    if (stopped()) return {};
    (void)U.mask;

    std::vector<int> ids;
    {
        std::set<mpz_class> seen;
        const int n_orig = n + static_cast<int>(og.gates.size());
        for (int v = 1; v <= n_orig; ++v) {
            const mpz_class& sig = U.u[static_cast<std::size_t>(v)];
            if (sig == 0 || sig == U.mask) continue;
            mpz_class other = sig ^ U.mask;
            mpz_class key = sig < other ? sig : other;
            if (seen.insert(key).second) ids.push_back(v);
        }
    }
    if (ids.empty()) return {};
    const int cand = static_cast<int>(ids.size());
    Eigen::MatrixXd X(640, cand);
    for (int j = 0; j < cand; ++j) {
        std::vector<long long> col = unpack_mpz(U.u[static_cast<std::size_t>(ids[static_cast<std::size_t>(j)])], 640);
        for (int r = 0; r < 640; ++r) X(r, j) = static_cast<double>(col[static_cast<std::size_t>(r)]);
    }
    Eigen::MatrixXd S = X;
    S.rowwise() -= X.colwise().mean();
    Eigen::VectorXd norm = S.colwise().norm();
    for (Eigen::Index i = 0; i < norm.size(); ++i) norm[i] = std::max(norm[i], 1e-10);

    std::vector<BracketRecord> output;
    for (int k : config.cuts) {
        if (stopped()) return {};
        if (!U.y.count(k)) continue;
        const std::vector<long long>& yv = U.y[k];
        Eigen::VectorXd y(640);
        for (int i = 0; i < 640; ++i) y[i] = static_cast<double>(yv[static_cast<std::size_t>(i)]);
        const double ymean = y.mean();
        Eigen::VectorXd yy = y.array() - ymean;
        Eigen::VectorXd e = yy;
        std::set<int> chosen;
        for (int i = 0; i < 18; ++i) {
            if (stopped()) return {};
            Eigen::VectorXd score = (S.transpose() * e).cwiseAbs();
            for (Eigen::Index c = 0; c < score.size(); ++c) score[c] /= norm[c];
            std::vector<double> scv(score.data(), score.data() + score.size());
            std::vector<int> order = argsort_desc(scv);
            for (int t = 0; t < std::min(5, static_cast<int>(order.size())); ++t) chosen.insert(order[static_cast<std::size_t>(t)]);
            const int j = order[0];
            Eigen::VectorXd a = S.col(j);
            e -= (a.dot(e) / (norm[j] * norm[j])) * a;
        }
        Eigen::VectorXd score2 = (S.transpose() * yy).cwiseAbs();
        for (Eigen::Index c = 0; c < score2.size(); ++c) score2[c] /= norm[c];
        std::vector<double> scv2(score2.data(), score2.data() + score2.size());
        std::vector<int> order2 = argsort_desc(scv2);
        std::vector<int> pool;
        for (int c : chosen) pool.push_back(c);  // sorted(chosen): set iterates ascending
        for (int t = 0; t < config.pool && t < static_cast<int>(order2.size()); ++t) pool.push_back(order2[static_cast<std::size_t>(t)]);
        {
            std::set<int> seen;
            std::vector<int> dedup;
            for (int c : pool) if (seen.insert(c).second) dedup.push_back(c);
            if (static_cast<int>(dedup.size()) > config.pool) dedup.resize(config.pool);
            pool = std::move(dedup);
        }
        const int m = static_cast<int>(pool.size());
        Eigen::MatrixXd Vv(640, m);
        for (int j = 0; j < m; ++j) Vv.col(j) = X.col(pool[static_cast<std::size_t>(j)]);
        // H columns: 0 -> 1; 1+j -> V; m+1+j -> -V.
        std::vector<int> keep;
        for (int i = 0; i < 192; ++i) keep.push_back(i);
        std::vector<int> stress_keep;
        std::vector<std::vector<double>> stress_rows;
        std::optional<BracketFit> fit;
        const std::vector<long long>& vY = V.y[k];
        const int val_n = V.count;
        for (int iteration = 0; iteration < 4; ++iteration) {
            if (stopped()) return {};
            std::vector<std::vector<double>> K;
            Eigen::VectorXd row_lo, row_hi;
            std::size_t work = 0;
            for (int r : keep) {
                if ((work++ & 15) == 0 && stopped()) return {};
                std::vector<double> row(static_cast<std::size_t>(2 * m + 1), 0.0);
                row[0] = 1.0;
                for (int j = 0; j < m; ++j) {
                    row[static_cast<std::size_t>(1 + j)] = Vv(r, j);
                    row[static_cast<std::size_t>(m + 1 + j)] = -Vv(r, j);
                }
                K.push_back(std::move(row));
            }
            Eigen::VectorXd lo(static_cast<Eigen::Index>(keep.size()));
            Eigen::VectorXd hi(static_cast<Eigen::Index>(keep.size()));
            for (std::size_t i = 0; i < keep.size(); ++i) {
                lo[static_cast<Eigen::Index>(i)] = y[keep[i]];
                hi[static_cast<Eigen::Index>(i)] = y[keep[i]] + 1;
            }
            if (!stress_keep.empty()) {
                for (std::size_t i = 0; i < stress_keep.size(); ++i) {
                    K.push_back(stress_rows[i]);
                    lo.conservativeResize(lo.size() + 1);
                    hi.conservativeResize(hi.size() + 1);
                    lo[lo.size() - 1] = static_cast<double>(vY[static_cast<std::size_t>(stress_keep[i])]);
                    hi[hi.size() - 1] = static_cast<double>(vY[static_cast<std::size_t>(stress_keep[i])]) + 1;
                }
            }
            {
                std::vector<double> obj(static_cast<std::size_t>(2 * m + 1), 0.0);
                obj[0] = 0.0;
                for (int j = 0; j < 2 * m; ++j) obj[static_cast<std::size_t>(1 + j)] = 1.0;
                K.push_back(obj);
                lo.conservativeResize(lo.size() + 1);
                hi.conservativeResize(hi.size() + 1);
                lo[lo.size() - 1] = 0.0;
                hi[hi.size() - 1] = 16.0;
            }
            // Assemble rowwise sparse K.
            std::vector<Eigen::Triplet<double>> kt;
            for (std::size_t r = 0; r < K.size(); ++r) {
                if ((r & 15) == 0 && stopped()) return {};
                for (std::size_t c = 0; c < K[r].size(); ++c)
                    if (K[r][c] != 0.0) kt.emplace_back(static_cast<int>(r), static_cast<int>(c), K[r][c]);
            }
            SpRow Kmat(static_cast<int>(K.size()), 2 * m + 1);
            Kmat.setFromTriplets(kt.begin(), kt.end());
            Kmat.makeCompressed();
            Eigen::VectorXd obj(2 * m + 1);
            obj[0] = 0.0;
            for (int j = 0; j < 2 * m; ++j) obj[1 + j] = 1.0;
            Eigen::VectorXd vlo(2 * m + 1), vup(2 * m + 1);
            vlo[0] = -16.0; vup[0] = 24.0;
            for (int j = 0; j < 2 * m; ++j) { vlo[1 + j] = 0.0; vup[1 + j] = 2.0; }
            HighsRequest req;
            req.cost = obj;
            req.col_lower = vlo;
            req.col_upper = vup;
            req.row_lower = lo;
            req.row_upper = hi;
            req.a = Kmat;
            req.mip = true;
            req.integrality.assign(static_cast<std::size_t>(2 * m + 1), 1);
            req.iteration_limit = config.budget.lp_iterations;
            req.node_limit = config.budget.bracket_nodes;
            req.time_limit = config.seconds;
            req.rel_gap = 0.0;
            req.seed = 0;
            if (stopped()) return {};
            SolveOutcome sol = solve_highs(req, config.control);
            if (sol.stop_code != 0) {
                note_stop(sol.stop_code);
                return {};
            }
            if (stopped()) return {};
            if (!sol.has_x) break;
            std::vector<long long> c = rint_vec(sol.x);
            std::vector<int> bad;
            for (int r = 0; r < 640; ++r) {
                if ((r & 31) == 0 && stopped()) return {};
                long long f = c[0];
                for (int j = 0; j < m; ++j) f += (c[1 + j] - c[m + 1 + j]) * static_cast<long long>(Vv(r, j));
                if (f < static_cast<long long>(y[r]) || f > static_cast<long long>(y[r]) + 1) bad.push_back(r);
            }
            BracketFit f;
            f.iteration = iteration;
            f.training_bad = static_cast<long long>(bad.size());
            // stress error over the validation set.
            std::vector<long long> error(static_cast<std::size_t>(val_n), c[0]);
            for (int j = 0; j < m; ++j) {
                if ((j & 3) == 0 && stopped()) return {};
                const long long b = c[1 + j] - c[m + 1 + j];
                if (!b) continue;
                std::vector<long long> vb = unpack_mpz(V.u[static_cast<std::size_t>(ids[static_cast<std::size_t>(pool[static_cast<std::size_t>(j)])])], val_n);
                for (int s = 0; s < val_n; ++s) error[static_cast<std::size_t>(s)] += b * vb[static_cast<std::size_t>(s)];
            }
            for (int s = 0; s < val_n; ++s) error[static_cast<std::size_t>(s)] -= vY[static_cast<std::size_t>(s)];
            std::vector<int> vbad;
            long long rmin = std::numeric_limits<long long>::max(), rmax = std::numeric_limits<long long>::lowest();
            for (int s = 0; s < val_n; ++s) {
                if ((s & 255) == 0 && stopped()) return {};
                rmin = std::min(rmin, error[static_cast<std::size_t>(s)]);
                rmax = std::max(rmax, error[static_cast<std::size_t>(s)]);
                if (error[static_cast<std::size_t>(s)] < 0 || error[static_cast<std::size_t>(s)] > 1) vbad.push_back(s);
            }
            f.stress_bad = static_cast<long long>(vbad.size());
            f.residual_min = rmin;
            f.residual_max = rmax;
            f.offset = c[0];
            for (int j = 0; j < m; ++j) {
                const long long b = c[1 + j] - c[m + 1 + j];
                if (b) f.terms.emplace_back(2 * ids[static_cast<std::size_t>(pool[static_cast<std::size_t>(j)])], b);
            }
            if (stopped()) return {};
            fit = f;
            std::set<int> sk(stress_keep.begin(), stress_keep.end());
            std::vector<int> fresh;
            for (int s : vbad) if (!sk.count(s)) fresh.push_back(s);
            if (static_cast<int>(fresh.size()) > 80) fresh.resize(80);
            for (int s : fresh) {
                if (stopped()) return {};
                std::vector<double> row(static_cast<std::size_t>(2 * m + 1), 0.0);
                row[0] = 1.0;
                for (int j = 0; j < m; ++j) {
                    if ((j & 3) == 0 && stopped()) return {};
                    std::vector<long long> vb = unpack_mpz(V.u[static_cast<std::size_t>(ids[static_cast<std::size_t>(pool[static_cast<std::size_t>(j)])])], val_n);
                    row[static_cast<std::size_t>(1 + j)] = static_cast<double>(vb[static_cast<std::size_t>(s)]);
                    row[static_cast<std::size_t>(m + 1 + j)] = -static_cast<double>(vb[static_cast<std::size_t>(s)]);
                }
                stress_rows.push_back(std::move(row));
                stress_keep.push_back(s);
            }
            if (bad.empty() && fresh.empty()) break;
            std::set<int> have(keep.begin(), keep.end());
            int added = 0;
            for (int r : bad) {
                if (have.insert(r).second) { keep.push_back(r); if (++added >= 80) break; }
            }
        }
        if (!U.y.count(k)) continue;
        if (stopped()) return {};
        BracketRecord rec;
        rec.cut = k;
        rec.pool = m;
        rec.fit = fit;
        output.push_back(std::move(rec));
    }
    if (stopped()) return {};
    return output;
}

// ---- run_carry_discovery.py -------------------------------------------------
namespace {
std::string model_of(const Json& summary, const std::string& key, const std::string& fallback) {
    const Json* v = summary.find(key);
    if (v && v->is_string()) return v->as_string();
    return fallback;
}
int stride_of(const std::string& model) {
    if (model == "radix8") return 3;
    if (model == "radix4") return 2;
    return 1;
}
}  // namespace

Json run_carry_discovery(const std::filesystem::path& raw,
                         const std::filesystem::path& frontier_dir,
                         const std::filesystem::path& out_dir,
                         const DiscoveryConfig& config,
                         std::map<std::string, int>& status_by_job) {
    const Json summary = parse_json(read_file(frontier_dir / "summary.json"), true);
    const Json wf = parse_json(read_file(frontier_dir / "weighted-frontiers.json"));
    const int width = checked_int(wf.at("width"));
    const std::string sha = sha256_hex(read_file(raw));
    const Json* orig_sha = summary.find("original_sha256");
    const Json* pbit = summary.find("product_bit");
    if (!orig_sha || orig_sha->as_string() != sha) throw std::runtime_error("frontier and source disagree");
    if (pbit && checked_int(*pbit) + 1 != width)
        throw std::runtime_error("frontier and source disagree (product_bit)");

    std::vector<std::pair<std::string, Json>> identity;
    for (const char* key : {"raw_sha256", "spec_sha256", "spec_version"}) {
        const Json* v = summary.find(key);
        if (v) identity.emplace_back(key, *v);
    }

    if (!std::filesystem::create_directory(out_dir)) throw std::runtime_error("output directory already exists");
    const std::filesystem::path context = out_dir / "candidate-input";
    std::filesystem::create_directory(context);
    for (const auto& [name, path] : std::vector<std::pair<std::string, std::filesystem::path>>{
             {"original.aig", raw}, {"reference-augmented.aig", frontier_dir / "augmented.aig"},
             {"frontier.json", frontier_dir / "weighted-frontiers.json"}}) {
        if (!std::filesystem::exists(path)) continue;
        // Link to an absolute target: a relative raw/frontier argument would
        // otherwise create a link that dangles relative to ``candidate-input``
        // (audit M9; run_carry_discovery.py:31-46 resolves first).
        std::error_code ec;
        const std::filesystem::path target = std::filesystem::absolute(path, ec);
        std::filesystem::create_symlink(ec ? path : target, context / name);
    }

    std::vector<FitRecord> exact;
    std::vector<Json> interval;
    auto rebuild = [&]() {
        std::vector<Json> exact_json;
        for (const FitRecord& r : exact) exact_json.push_back(r.to_json());
        std::stable_sort(exact_json.begin(), exact_json.end(),
                         [](const Json& a, const Json& b) { return a.at("cut").as_int() < b.at("cut").as_int(); });
        std::vector<std::pair<std::string, Json>> jobs_list;
        for (const auto& [name, code] : status_by_job) jobs_list.emplace_back(name, Json::integer(code));
        std::vector<Json> interval_sorted = interval;
        std::stable_sort(interval_sorted.begin(), interval_sorted.end(),
                         [](const Json& a, const Json& b) { return a.at("cut").as_int() < b.at("cut").as_int(); });
        std::vector<std::pair<std::string, Json>> members;
        members.emplace_back("input_sha256", Json::string(sha));
        for (auto& id : identity) members.push_back(id);
        members.emplace_back("status_by_job", Json::object(jobs_list));
        members.emplace_back("exact", Json::array(std::move(exact_json)));
        members.emplace_back("interval", Json::array(std::move(interval_sorted)));
        members.emplace_back("qualification", Json::string("sample candidates only; not evidence of equivalence"));
        return Json::object(std::move(members));
    };

    auto run_fit_job = [&](const std::string& name, const FitConfig& cfg) {
        try {
            FitRun run = fit_sparse_carry_ranked(raw, frontier_dir / "augmented.aig",
                                                 frontier_dir, cfg);
            for (const FitRecord& r : run.records) if (r.is_exact()) exact.push_back(r);
            status_by_job[name] = 0;
        } catch (const std::exception& e) {
            std::cerr << name << ": " << e.what() << '\n';
            status_by_job[name] = 1;
        }
    };

    // Exact passes over the width split.
    std::vector<int> split{1, std::max(1, 2 * width / 5), std::max(1, 7 * width / 10), width};
    std::sort(split.begin(), split.end());
    split.erase(std::unique(split.begin(), split.end()), split.end());
    const std::vector<int> pools{470, 640, 660};
    for (std::size_t ix = 0; ix + 1 < split.size(); ++ix) {
        FitConfig cfg;
        cfg.first = split[ix];
        cfg.last = split[ix + 1] - 1;
        cfg.pool = pools[std::min(ix, pools.size() - 1)];
        cfg.max_l1 = 20;
        cfg.max_coeff = 3;
        cfg.budget = config.budget;
        run_fit_job("exact-" + std::to_string(ix), cfg);
        search::save_json(out_dir / "candidate-roster.json", rebuild());
    }

    std::vector<int> mid;
    for (int k = std::max(1, width / 2); k < std::min(width, std::max(2, width * 7 / 8)); ++k) mid.push_back(k);
    if (!mid.empty()) {
        {
            BracketConfig bc;
            bc.cuts = mid;
            bc.pool = 240;
            bc.budget = config.budget;
            try {
                auto recs = find_bracket(raw, frontier_dir / "augmented.aig", frontier_dir, bc);
                for (const auto& r : recs) if (r.fit && r.fit->training_bad == 0 && r.fit->stress_bad == 0) {
                    std::vector<Json> terms;
                    for (const Term& t : r.fit->terms) terms.push_back(Json::array({Json::integer(t.first), Json::integer(t.second)}));
                    std::vector<std::pair<std::string, Json>> obj;
                    obj.emplace_back("cut", Json::integer(r.cut));
                    obj.emplace_back("offset", Json::integer(r.fit->offset - 1));
                    obj.emplace_back("terms", Json::array(std::move(terms)));
                    obj.emplace_back("bracket_only", Json::boolean(true));
                    obj.emplace_back("source", Json::string("interval-mid"));
                    interval.push_back(Json::object(std::move(obj)));
                }
                status_by_job["interval-mid"] = 0;
            } catch (const std::exception& e) { std::cerr << "interval-mid: " << e.what() << '\n'; status_by_job["interval-mid"] = 1; }
        }
        {
            BracketConfig bc;
            for (std::size_t i = 0; i < mid.size(); i += 2) bc.cuts.push_back(mid[i]);
            bc.pool = 190;
            bc.budget = config.budget;
            try {
                auto recs = find_bracket(raw, frontier_dir / "augmented.aig", frontier_dir, bc);
                for (const auto& r : recs) if (r.fit && r.fit->training_bad == 0 && r.fit->stress_bad == 0) {
                    std::vector<Json> terms;
                    for (const Term& t : r.fit->terms) terms.push_back(Json::array({Json::integer(t.first), Json::integer(t.second)}));
                    std::vector<std::pair<std::string, Json>> obj;
                    obj.emplace_back("cut", Json::integer(r.cut));
                    obj.emplace_back("offset", Json::integer(r.fit->offset - 1));
                    obj.emplace_back("terms", Json::array(std::move(terms)));
                    obj.emplace_back("bracket_only", Json::boolean(true));
                    obj.emplace_back("source", Json::string("interval-grid"));
                    interval.push_back(Json::object(std::move(obj)));
                }
                status_by_job["interval-grid"] = 0;
            } catch (const std::exception& e) { std::cerr << "interval-grid: " << e.what() << '\n'; status_by_job["interval-grid"] = 1; }
        }
        search::save_json(out_dir / "candidate-roster.json", rebuild());
    }

    // Retry toward the requested observation / long exact-edge gaps.
    std::set<int> known;
    std::set<int> unverified;
    // Python's retries guard with ``x not in exact``; track a canonical
    // signature so a re-proposed record is not appended twice (audit L1).
    std::set<std::string> exact_sigs;
    for (const FitRecord& r : exact) {
        known.insert(r.cut);
        if (r.evidence == "alias") unverified.insert(r.cut);
        exact_sigs.insert(r.to_json().canonical_dump());
    }
    std::set<int> brackets;
    for (const Json& r : interval) brackets.insert(checked_int(r.at("cut")));
    const int top = std::max(1, width - std::max(5, width / 8));
    const int stride = stride_of(model_of(summary, "model", "radix8"));
    std::vector<int> priority;
    {
        std::vector<int> below;
        for (int c : known) if (c < width - 1) below.push_back(c);
        if (!below.empty()) {
            const int highest = *std::max_element(below.begin(), below.end());
            for (int k = highest + stride; k < width - 1; k += stride)
                if (!known.count(k) || unverified.count(k)) priority.push_back(k);
        }
        for (int k = top; k < width; ++k)
            if (!known.count(k) || unverified.count(k)) priority.push_back(k);
        for (int k : unverified)
            if (!known.count(k) && std::find(priority.begin(), priority.end(), k) == priority.end())
                priority.push_back(k);
        for (int k : brackets) {
            if (k <= width * 3 / 4 && !std::any_of(known.begin(), known.end(),
                    [&](int j) { return j >= std::max(1, k - 4) && j <= k; })) {
                for (int j = std::max(1, k - 6); j < k; ++j)
                    if (!known.count(j)) priority.push_back(j);
            }
        }
        std::set<int> seen;
        std::vector<int> dedup;
        for (int c : priority) if (seen.insert(c).second) dedup.push_back(c);
        if (static_cast<int>(dedup.size()) > 16) dedup.resize(16);
        priority = std::move(dedup);
    }
    if (!priority.empty()) {
        const int chunk = std::max(1, static_cast<int>(priority.size()) / 3);
        for (int i = 0; i < static_cast<int>(priority.size()); i += chunk) {
            FitConfig cfg;
            cfg.first = 4;
            cfg.last = width - 1;
            for (int k = i; k < std::min(i + chunk, static_cast<int>(priority.size())); ++k) cfg.only.push_back(priority[static_cast<std::size_t>(k)]);
            cfg.pool = 760;
            cfg.budget = config.budget;
            cfg.budget.omp_steps = 27;
            cfg.max_l1 = 20;
            cfg.max_coeff = 3;
            cfg.budget.exact_nodes = config.budget.retry_nodes;
            cfg.seconds = 18;  // run_carry_discovery --retry-seconds
            const std::string name = "adaptive-" + std::to_string(i);
            try {
                FitRun run = fit_sparse_carry_ranked(raw, frontier_dir / "augmented.aig",
                                                     frontier_dir, cfg);
                for (const FitRecord& r : run.records) {
                    if (!r.is_exact()) continue;
                    if (known.count(r.cut) && r.evidence == "alias") continue;
                    if (!exact_sigs.insert(r.to_json().canonical_dump()).second) continue;
                    exact.push_back(r);
                    known.insert(r.cut);
                }
                status_by_job[name] = 0;
            } catch (const std::exception& e) { std::cerr << name << ": " << e.what() << '\n'; status_by_job[name] = 1; }
            search::save_json(out_dir / "candidate-roster.json", rebuild());
        }
    }
    {
        std::vector<int> ks;
        for (int c : known) if (c > 0 && c < width) ks.push_back(c);
        if (ks.empty()) ks.push_back(0);
        std::vector<std::pair<int, int>> spans;
        for (std::size_t i = 0; i + 1 < ks.size(); ++i) spans.emplace_back(ks[i], ks[i + 1]);
        if (ks.back() < width - 1) spans.insert(spans.begin(), {ks.back(), width - 1});
        std::vector<int> gaps;
        std::set<int> seen;
        for (const auto& [lo, hi] : spans) {
            const int span = hi - lo;
            if (span < 4) continue;
            for (int c = lo + span / 3; c <= hi - span / 3; ++c)
                if (!known.count(c) && seen.insert(c).second) gaps.push_back(c);
        }
        if (static_cast<int>(gaps.size()) > 8) gaps.resize(8);
        if (!gaps.empty()) {
            const int chunk = std::max(1, static_cast<int>(gaps.size()) / 3);
            for (int i = 0; i < static_cast<int>(gaps.size()); i += chunk) {
                FitConfig cfg;
                cfg.first = 4;
                cfg.last = width - 1;
                for (int k = i; k < std::min(i + chunk, static_cast<int>(gaps.size())); ++k) cfg.only.push_back(gaps[static_cast<std::size_t>(k)]);
                cfg.pool = 1500;
                cfg.budget = config.budget;
                cfg.budget.omp_steps = 40;
                cfg.max_l1 = 60;
                cfg.max_coeff = 4;
                cfg.budget.exact_nodes = std::max(config.budget.retry_nodes, config.budget.exact_nodes);
                cfg.seconds = 60;  // gap jobs: max(--retry-seconds, 60)
                const std::string name = "gap-" + std::to_string(i);
                try {
                    FitRun run = fit_sparse_carry_ranked(raw, frontier_dir / "augmented.aig",
                                                         frontier_dir, cfg);
                    for (const FitRecord& r : run.records) {
                        if (!r.is_exact()) continue;
                        // Skip only a *known alias*; the previous ``evidence !=
                        // "alias"`` was the opposite test (audit L1).
                        if (known.count(r.cut) && r.evidence == "alias") continue;
                        if (!exact_sigs.insert(r.to_json().canonical_dump()).second) continue;
                        exact.push_back(r);
                        known.insert(r.cut);
                    }
                    status_by_job[name] = 0;
                } catch (const std::exception& e) { std::cerr << name << ": " << e.what() << '\n'; status_by_job[name] = 1; }
                search::save_json(out_dir / "candidate-roster.json", rebuild());
            }
        }
    }

    // Terminal-cut guarantee (M5 radix §3.1).  ``product_bit == width - 1`` is
    // the only cut the downstream edges/tail stage cannot substitute with a
    // cheaper interval: when it is absent, every terminal query degrades to a
    // ~300 s SAT attempt.  The reference SciPy MIP (presolve on, wall-clock
    // limit) recovers it, but the cpp HiGHS MIP keeps presolve off for other
    // cases and its wall-clock budget can drop this single cut under host
    // contention, so the roster stops being load-independent exactly where it
    // matters most.  Retry the terminal cut once with a *node-bounded, no
    // wall-clock* solve: the node/seed budget is fixed, so the recovered cut is
    // deterministic on a loaded or idle machine alike.
    if (width - 1 >= 1 && (!known.count(width - 1) || unverified.count(width - 1))) {
        FitConfig cfg;
        cfg.first = 4;
        cfg.last = width - 1;
        cfg.only = {width - 1};
        cfg.pool = 760;
        cfg.budget = config.budget;
        cfg.budget.omp_steps = 27;
        cfg.max_l1 = 20;
        cfg.max_coeff = 3;
        cfg.budget.exact_nodes = config.budget.retry_nodes;
        cfg.seconds = 0;  // node limit makes this solve independent of the clock
        try {
            FitRun run = fit_sparse_carry_ranked(raw, frontier_dir / "augmented.aig",
                                                 frontier_dir, cfg);
            for (const FitRecord& r : run.records) {
                if (r.cut != width - 1 || !r.is_exact()) continue;
                if (known.count(r.cut) && r.evidence == "alias") continue;
                if (!exact_sigs.insert(r.to_json().canonical_dump()).second) continue;
                exact.push_back(r);
                known.insert(r.cut);
            }
            status_by_job["terminal"] = 0;
        } catch (const std::exception& e) {
            std::cerr << "terminal: " << e.what() << '\n';
            status_by_job["terminal"] = 1;
        }
        search::save_json(out_dir / "candidate-roster.json", rebuild());
    }

    Json roster = rebuild();
    search::save_json(out_dir / "candidate-roster.json", roster);
    return roster;
}

}  // namespace affinity_engine::detail::candidates
