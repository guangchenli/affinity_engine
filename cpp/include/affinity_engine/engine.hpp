#pragma once
// AffinityEngine public entry points (M5 P1.4 interface draft).
//
// Three operations, named in the interface draft:
//   search         : run the search on a raw request
//   emit_proof     : build an unaudited proof bundle from finished search
//                    evidence (may run in a fresh process)
//   prove_unaudited: search + emit under one deadline
//
// The names freeze only after the first consumer passes.  No operation is
// called audit: the Lean auditor is out of library and owns the audited flag.
#include "affinity_engine/export.hpp"
#include "affinity_engine/types.hpp"

#include <memory>

namespace affinity_engine {

class AE_API Engine {
public:
    Engine();
    ~Engine();

    Engine(Engine&&) noexcept;
    Engine& operator=(Engine&&) noexcept;
    Engine(const Engine&) = delete;
    Engine& operator=(const Engine&) = delete;

    // Run the search.  The request is parsed strictly and its proof identity is
    // recomputed; a malformed request yields Stage::Request.
    [[nodiscard]] Result<SearchResult> search(const Request& request,
                                              const RunConfig& config) const;

    // Build an unaudited proof from already-committed search evidence.  Rejects
    // no-cert runs, missing files, partial commits and a request mismatch.
    [[nodiscard]] Result<UnauditedProof> emit_proof(
        const Request& request, const std::filesystem::path& evidence_dir,
        const RunConfig& config) const;

    // search + emit_proof under a single deadline.  On failure the committed
    // search evidence is retained for a retry.
    [[nodiscard]] Result<UnauditedProof> prove_unaudited(const Request& request,
                                                         const RunConfig& config) const;

private:
    struct Impl;
    std::unique_ptr<Impl> impl_;
};

}  // namespace affinity_engine
