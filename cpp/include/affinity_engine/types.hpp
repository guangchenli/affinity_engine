#pragma once
// AffinityEngine public value types.
//
// This header is part of the installed SDK.  It exposes only value types and
// standard-library containers: no third-party type (GMP, Eigen, HiGHS, CaDiCaL,
// zstd, OpenSSL) leaks through it (M5 P1.3/P1.4).  Everything lives in the
// project root namespace affinity_engine.
#include "affinity_engine/export.hpp"

#include <atomic>
#include <chrono>
#include <cstdint>
#include <filesystem>
#include <memory>
#include <optional>
#include <string>
#include <variant>
#include <vector>

namespace affinity_engine {

// The partial-product model selected for the search.  Auto lets the library
// choose from the network structure.
enum class Model { Auto, Simple, Radix2, Radix4, Radix8 };

// Certificate mode.  None keeps the search but records no LRAT/Lean evidence.
// A result produced under None is never a proof (M5 plan section 2).
enum class CertMode { None, Lrat };

// The pipeline stage that produced an Error.  Callers switch on this instead of
// matching log text (M5 P1.4).
enum class Stage { Request, Search, Emit, Tool, Timeout, Cancelled };

[[nodiscard]] AE_API const char* to_string(Stage stage) noexcept;
[[nodiscard]] AE_API const char* to_string(Model model) noexcept;
[[nodiscard]] AE_API const char* to_string(CertMode mode) noexcept;

// Structured error: stage, human reason, related files and free-form diagnostic.
struct Error {
    Stage stage{Stage::Tool};
    std::string reason;
    std::vector<std::filesystem::path> files;
    std::string diagnostic;
};

// Result<T> is a variant: T on success, Error otherwise (C++20, per P1.4).
template <class T>
using Result = std::variant<T, Error>;

// The original request: a raw AIG and a canonical specification document.  The
// specification is independent of any search configuration (M0 InputSpec).
struct Request {
    std::filesystem::path aig_path;
    // Canonical InputSpec / WordSpec / AssumedSpec JSON text.  The Engine
    // re-derives the proof identity from these bytes; it never trusts a
    // caller-supplied hash.
    std::string spec_json;
};

// One caller-driven cancellation token.  Copies share the same state so a
// std::stop_source-like handoff needs no extra wiring.
class CancelToken {
public:
    CancelToken() : flag_(std::make_shared<std::atomic<bool>>(false)) {}
    void cancel() const noexcept { flag_->store(true, std::memory_order_relaxed); }
    [[nodiscard]] bool cancelled() const noexcept {
        return flag_->load(std::memory_order_relaxed);
    }

private:
    std::shared_ptr<std::atomic<bool>> flag_;
};

// Monotonic budgets.  A nullopt solver deadline means "no per-query limit";
// conflicts==0 means "no conflict cap" (the Python reference uses the same
// sentinel).  recovery_rounds is the number of extra carry-recovery passes.
struct Budget {
    std::optional<double> solver_seconds;
    std::uint64_t conflicts{5000000};
    std::optional<double> wall_seconds;
    unsigned jobs{1};
    unsigned cpus{1};
    unsigned recovery_rounds{4};
};

// Run configuration shared by every call on one Engine.  Mutable solver state,
// caches and temporaries are created per run, never stored on the Engine.
//
// Budget, concurrency, workspace, recovery and certificate mode are all passed
// explicitly (M5 P5a): there is no process-level configuration, no working-
// directory change and no process exit in the library.
struct RunConfig {
    Model model{Model::Auto};
    CertMode cert_mode{CertMode::Lrat};
    Budget budget{};
    // The per-run output directory the call owns exclusively.  The Engine
    // creates it; a second call contending for the same path fails.
    std::filesystem::path workspace;
    // A prepared search-input directory (frontier bundle + candidate roster).
    // When empty the Engine looks inside ``workspace``.  This is the only input
    // that still comes from the Python front end today (M5 P2/P4 recorded gap);
    // the proof-generation end needs no Python.
    std::filesystem::path inputs;
    // Reopen a committed run and regenerate into it instead of failing when a
    // stage already exists.
    bool recover{false};
    // Explicit third-party programs.  The CaDiCaL solver is passed verbatim; the
    // LRAT screen runs in-process (project-owned C++), so checker_path is only
    // used by the hybrid CLI for Python parity and is ignored by the Engine.
    std::filesystem::path solver_path;
    std::filesystem::path checker_path;
    // Lean module prefix applied to the generated proof source ("" default).
    std::string module_prefix;
    CancelToken cancel{};
};

// Result of a search.  closed is true only for a completed external search; it
// never asserts a proof (the Lean auditor is a separate, out-of-library step).
struct SearchResult {
    std::string raw_sha256;
    std::string spec_sha256;
    int spec_version{1};
    std::filesystem::path evidence_dir;
    bool closed{false};
};

// An unaudited proof bundle: the generated Lean entry module, the manifest path
// and a content digest.  By construction it is never marked audited.
struct UnauditedProof {
    std::string entry_module;
    std::filesystem::path manifest_path;
    std::string content_sha256;
};

}  // namespace affinity_engine
