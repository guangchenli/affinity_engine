#pragma once
// Internal: the M5 P5.1 workspace commit/recovery layer.
//
// Every call owns a fresh, exclusive run directory.  Search, proof and audit
// are committed as separate stages: the writer fills a private temporary
// directory (same filesystem as the final path) and only then renames it into
// place atomically, publishing a stage manifest last.  A partial or cancelled
// stage never becomes a committed one, so a failure leaves no success marker.
//
// The manifest is independent of the F2 receipt schema: it records the original
// request identity, the certificate mode, the producer version and, per file,
// the relative path, byte length and SHA-256.  Recovery re-reads the manifest
// and compares every file byte-for-byte by length and digest before trusting a
// committed stage.
//
// There is no process-level exit, no working-directory change and no mutable
// global configuration here; every path is explicit.
#include "affinity_engine/detail/io.hpp"
#include "affinity_engine/detail/json.hpp"

#include <cstdint>
#include <filesystem>
#include <optional>
#include <stdexcept>
#include <string>
#include <vector>

namespace affinity_engine::detail {

namespace fs = std::filesystem;

// A recoverable workspace failure (missing stage, digest mismatch, contended
// run directory).  Distinct from a programming error so callers can map it to a
// structured Stage.
class WorkspaceError : public std::runtime_error {
public:
    using std::runtime_error::runtime_error;
};

// One committed file within a stage.
struct FileRecord {
    std::string relpath;   // forward-slash path relative to the stage directory
    std::uint64_t length{0};
    std::string sha256;    // lowercase hex
};

// The manifest published at the end of a stage (and again at the run root once
// every stage has committed).
struct StageManifest {
    std::string stage;          // "search" | "proof" | "audit" | "run"
    std::string raw_sha256;     // original request identity
    std::string spec_sha256;
    int spec_version{1};
    std::string cert_mode;      // "none" | "lrat"
    std::string producer_version;
    std::vector<FileRecord> files;

    [[nodiscard]] Json to_json() const;
    [[nodiscard]] static StageManifest from_json(const Json& object);
    // The canonical JSON text that is both written and hashed for the proof
    // content digest.
    [[nodiscard]] std::string canonical() const;
};

// A committed run directory, reopened for recovery.
struct RecoveredStage {
    StageManifest manifest;
    fs::path dir;
};

// A private staging area for one stage.  Created inside the run directory with
// a nonce suffix so a crash leaves an obviously temporary directory that the
// destructor removes; it is never the final path until commit() renames it.
class StageWriter {
public:
    StageWriter(StageWriter&&) noexcept;
    StageWriter& operator=(StageWriter&&) noexcept;
    ~StageWriter();

    StageWriter(const StageWriter&) = delete;
    StageWriter& operator=(const StageWriter&) = delete;

    [[nodiscard]] const fs::path& temp_dir() const { return temp_; }
    [[nodiscard]] const std::string& stage() const { return stage_; }

    // Atomically create/replace ``relpath`` inside the temp directory (write to
    // a sibling ``.part`` file, then rename).  Throws WorkspaceError on I/O
    // failure (e.g. disk full); the temp directory is discarded on destruction.
    void write(const std::string& relpath, const std::string& contents);

    // Commit: recompute the digests of every staged regular file, merge them into
    // ``manifest`` (identity fields from the caller are preserved), then write
    // the stage manifest last and atomically rename the temp directory onto the
    // final stage path.  Throws if the final path already exists and ``replace``
    // is false.  After a successful commit the writer is inert.
    void commit(StageManifest manifest, bool replace = false);

    // Remove the temp directory and its contents.  Safe to call twice.
    void discard() noexcept;

private:
    friend class RunSession;
    StageWriter(fs::path run_dir, fs::path temp, fs::path final_dir, std::string stage,
                std::string nonce, bool in_place);

    fs::path run_dir_;
    fs::path temp_;
    fs::path final_dir_;
    std::string stage_;
    std::string nonce_;
    bool in_place_{false};
    bool committed_{false};
};

// A run directory owned exclusively by one call.  create() fails if the target
// already exists, so two calls that contend for the same output directory never
// both write (the loser gets a clear error and never deletes the winner's
// files).
class RunSession {
public:
    // Create a fresh exclusive run directory.  Throws WorkspaceError if
    // ``run_dir`` already exists.
    [[nodiscard]] static RunSession create(const fs::path& run_dir, const std::string& nonce = "");

    // Reopen an existing run directory for recovery.  Throws if it is missing.
    [[nodiscard]] static RunSession reopen(const fs::path& run_dir);

    RunSession(RunSession&&) noexcept = default;
    RunSession& operator=(RunSession&&) noexcept = default;
    RunSession(const RunSession&) = delete;
    RunSession& operator=(const RunSession&) = delete;

    [[nodiscard]] const fs::path& dir() const { return dir_; }
    [[nodiscard]] fs::path stage_dir(const std::string& stage) const;
    [[nodiscard]] bool has_stage(const std::string& stage) const;

    // Open a stage writer.  Throws WorkspaceError if a writer for the same stage
    // is already active in this session, or if the final stage path exists and
    // ``replace`` is false.  With ``in_place`` the writer fills the *final* stage
    // directory directly (each file still written via a sibling .part + rename)
    // and the commit only publishes the manifest last; this is required when the
    // staged files embed their own final absolute path (generated Lean
    // ``include_str``, M5 P5.1).
    [[nodiscard]] StageWriter begin_stage(const std::string& stage, bool replace = false,
                                          bool in_place = false);

private:
    explicit RunSession(fs::path dir) : dir_(std::move(dir)) {}
    fs::path dir_;
};

// Re-read a committed stage, verify every file's length and SHA-256 against its
// manifest, and return the manifest.  Throws WorkspaceError if the stage is
// absent, the manifest is missing/malformed, or any file disagrees.
[[nodiscard]] StageManifest verify_stage(const fs::path& run_dir, const std::string& stage);

// Publish the run-level manifest at ``run_dir/run-manifest.json`` after every
// requested stage has committed.  ``stages`` names the committed stages.
void publish_run_manifest(const fs::path& run_dir, const StageManifest& template_manifest,
                          const std::vector<std::string>& stages);

}  // namespace affinity_engine::detail
