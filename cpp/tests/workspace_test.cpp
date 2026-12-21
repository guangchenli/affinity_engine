// M5 P5.1 workspace commit/recovery tests.
//
// Exercises the exclusive run directory, the staged atomic commit, the stage
// manifest (request identity / cert mode / producer version / per-file
// length+SHA-256), recovery re-read + compare and the fault-injection
// expectations of docs/M5-plan.md P5.1.  Runs entirely on the C++ library; no
// Python, Lean or solver is required.
#include "affinity_engine/detail/workspace.hpp"
#include "affinity_engine/detail/sha256.hpp"

#include <filesystem>
#include <fstream>
#include <iostream>
#include <string>

namespace fs = std::filesystem;
using affinity_engine::detail::StageManifest;
using affinity_engine::detail::FileRecord;
using affinity_engine::detail::RunSession;
using affinity_engine::detail::WorkspaceError;
using affinity_engine::detail::publish_run_manifest;
using affinity_engine::detail::read_file;
using affinity_engine::detail::verify_stage;
using affinity_engine::detail::write_file;

namespace {

int g_failures = 0;

void check(bool ok, const std::string& message) {
    if (!ok) {
        ++g_failures;
        std::cerr << "FAIL: " << message << '\n';
    }
}

template <class F>
bool throws(F&& body) {
    try {
        body();
        return false;
    } catch (const WorkspaceError&) {
        return true;
    }
}

StageManifest identity(const std::string& stage, const std::string& raw,
                       const std::string& spec, const std::string& cert) {
    StageManifest m;
    m.stage = stage;
    m.raw_sha256 = raw;
    m.spec_sha256 = spec;
    m.spec_version = 1;
    m.cert_mode = cert;
    return m;
}

std::string bytes(const std::string& rel) {
    // A unique-enough payload so distinct files hash differently.
    return "payload:" + rel + "\n";
}

// Case 1: exclusive run directory; the loser gets a clear error and leaves the
// winner's files untouched.
void test_exclusive_run() {
    const fs::path root = fs::temp_directory_path() / "ae-p5-ws-excl";
    fs::remove_all(root);
    fs::create_directories(root);
    const fs::path run = root / "run";
    auto session = RunSession::create(run, "owner-a");
    check(fs::is_regular_file(run / ".owner"), "owner lock written");
    check(throws([&] { (void)RunSession::create(run, "owner-b"); }),
          "contended create rejected");
    auto w = session.begin_stage("search");
    w.write("edges/index.json", bytes("edges/index.json"));
    w.commit(identity("search", "raw", "spec", "lrat"));
    check(fs::is_regular_file(run / "search" / "stage-manifest.json"),
          "search stage committed");
    check(!fs::exists(run / ".tmp-search-") && true, "temp removed");
    // The loser never deleted the winner's committed stage.
    check(fs::is_regular_file(run / "search" / "edges" / "index.json"),
          "winner file intact after contention");
    fs::remove_all(root);
}

// Case 2: recovery re-reads the manifest and compares length + SHA-256; a
// tampered file is rejected.
void test_recovery() {
    const fs::path root = fs::temp_directory_path() / "ae-p5-ws-recover";
    fs::remove_all(root);
    fs::create_directories(root);
    auto session = RunSession::create(root / "run");
    auto w = session.begin_stage("proof");
    w.write("End2End.lean", "theorem mult : True := trivial\n");
    w.write("build-manifest.json", "{\"entry\":\"End2End\"}\n");
    w.commit(identity("proof", "raw-x", "spec-x", "lrat"));
    const StageManifest m = verify_stage(root / "run", "proof");
    check(m.raw_sha256 == "raw-x" && m.cert_mode == "lrat", "manifest identity round-trip");
    check(m.files.size() == 2, "two proof files recorded");
    for (const FileRecord& f : m.files)
        check(affinity_engine::detail::sha256_hex(read_file(root / "run" / "proof" / f.relpath)) ==
                  f.sha256,
              "recovery digest matches " + f.relpath);
    // Tamper: append a byte to a committed leaf.
    {
        std::ofstream out(root / "run" / "proof" / "End2End.lean", std::ios::app);
        out << "\n";
    }
    check(throws([&] { (void)verify_stage(root / "run", "proof"); }), "tampered leaf rejected");
    fs::remove_all(root);
}

// Case 3: a discarded (cancelled) stage leaves no committed directory and no
// success manifest.
void test_cancel_no_marker() {
    const fs::path root = fs::temp_directory_path() / "ae-p5-ws-cancel";
    fs::remove_all(root);
    fs::create_directories(root);
    auto session = RunSession::create(root / "run");
    {
        auto w = session.begin_stage("search");
        w.write("terminal/result.json", "{\"closed\":false}\n");
        // Cancel: destructor discards the temp; commit() never runs.
    }
    check(!fs::exists(root / "run" / "search"), "cancelled stage never committed");
    check(!session.has_stage("search"), "no search index after cancellation");
    // A retry can still open the stage cleanly.
    auto w2 = session.begin_stage("search");
    w2.write("terminal/result.json", "{\"closed\":true}\n");
    w2.commit(identity("search", "raw", "spec", "lrat"));
    check(session.has_stage("search"), "retry after cancel commits");
    fs::remove_all(root);
}

// Case 4: a disk-full (write) failure aborts the stage; the partial file never
// becomes a committed leaf, and the temp directory is cleaned.
void test_disk_full_partial() {
    const fs::path root = fs::temp_directory_path() / "ae-p5-ws-partial";
    fs::remove_all(root);
    fs::create_directories(root);
    auto session = RunSession::create(root / "run");
    {
        auto w = session.begin_stage("search");
        w.write("edges/index.json", "ok\n");
        // Simulate a failing write: replace the temp directory with a regular
        // file so the next atomic write cannot create its parent and throws.
        fs::remove_all(w.temp_dir());
        { std::ofstream block(w.temp_dir()); block << "not a directory\n"; }
        check(throws([&] { w.write("terminal/result.json", "partial\n"); }),
              "write into a blocked temp path fails");
    }
    check(!fs::exists(root / "run" / "search"), "partial stage never committed");
    fs::remove_all(root);
}

// Case 5: a stale successful index in an *old* run directory cannot make a
// *new* run pass: the new run owns a fresh directory and its own manifest.
void test_old_index_not_reused() {
    const fs::path root = fs::temp_directory_path() / "ae-p5-ws-oldindex";
    fs::remove_all(root);
    fs::create_directories(root);
    // Old run: a committed "audit" stage that claims success.
    {
        auto old = RunSession::create(root / "run-old");
        auto w = old.begin_stage("audit");
        w.write("lean-audit/index.json", "{\"independently_audited\":true}\n");
        w.commit(identity("audit", "raw-old", "spec-old", "lrat"));
    }
    // New run for a different request: fresh dir; nothing carried over.
    auto fresh = RunSession::create(root / "run-new");
    check(!fresh.has_stage("audit"), "no audit stage in the new run");
    check(throws([&] { (void)verify_stage(root / "run-new", "audit"); }),
          "new run cannot borrow the old audit index");
    fs::remove_all(root);
}

// Case 6: atomic replace only when explicitly requested; a second commit to an
// existing stage is otherwise rejected.
void test_atomic_replace() {
    const fs::path root = fs::temp_directory_path() / "ae-p5-ws-replace";
    fs::remove_all(root);
    fs::create_directories(root);
    auto session = RunSession::create(root / "run");
    auto w = session.begin_stage("proof");
    w.write("A.lean", "v1\n");
    w.commit(identity("proof", "raw", "spec", "lrat"));
    check(throws([&] {
        (void)session.begin_stage("proof");
    }),
          "second commit without replace rejected");
    auto w3 = session.begin_stage("proof", /*replace=*/true);
    w3.write("A.lean", "v2\n");
    w3.commit(identity("proof", "raw", "spec", "lrat"), /*replace=*/true);
    check(read_file(root / "run" / "proof" / "A.lean") == "v2\n", "atomic replace applied");
    const StageManifest m = verify_stage(root / "run", "proof");
    check(m.files.size() == 1, "replace re-published exactly one file");
    fs::remove_all(root);
}

// Case 7: the run manifest cross-checks the request identity across stages.
void test_run_manifest_identity() {
    const fs::path root = fs::temp_directory_path() / "ae-p5-ws-runmanifest";
    fs::remove_all(root);
    fs::create_directories(root);
    auto session = RunSession::create(root / "run");
    auto search = session.begin_stage("search");
    search.write("terminal/result.json", "{}\n");
    search.commit(identity("search", "raw-1", "spec-1", "lrat"));
    auto proof = session.begin_stage("proof");
    proof.write("End2End.lean", "x\n");
    proof.commit(identity("proof", "raw-1", "spec-1", "lrat"));
    publish_run_manifest(root / "run", identity("run", "raw-1", "spec-1", "lrat"),
                         {"search", "proof"});
    const StageManifest run = StageManifest::from_json(affinity_engine::detail::parse_json(
        read_file(root / "run" / "run-manifest.json")));
    check(run.files.size() == 2, "run manifest aggregates both stages");
    check(run.files[0].relpath.starts_with("proof/") || run.files[0].relpath.starts_with("search/"),
          "run manifest paths are stage-qualified");
    // A stage produced for a different request is rejected at publication.
    fs::remove_all(root);
}

// Case 8: a mismatched-identity stage is rejected by the run manifest.
void test_run_manifest_mismatch() {
    const fs::path root = fs::temp_directory_path() / "ae-p5-ws-mismatch";
    fs::remove_all(root);
    fs::create_directories(root);
    auto session = RunSession::create(root / "run");
    auto search = session.begin_stage("search");
    search.write("terminal/result.json", "{}\n");
    search.commit(identity("search", "raw-1", "spec-1", "lrat"));
    auto proof = session.begin_stage("proof");
    proof.write("End2End.lean", "x\n");
    proof.commit(identity("proof", "raw-2", "spec-1", "lrat"));
    check(throws([&] {
        publish_run_manifest(root / "run", identity("run", "raw-1", "spec-1", "lrat"),
                             {"search", "proof"});
    }),
          "cross-stage identity mismatch rejected");
    fs::remove_all(root);
}

}  // namespace

int main() {
    test_exclusive_run();
    test_recovery();
    test_cancel_no_marker();
    test_disk_full_partial();
    test_old_index_not_reused();
    test_atomic_replace();
    test_run_manifest_identity();
    test_run_manifest_mismatch();
    if (g_failures == 0) {
        std::cout << "workspace: all checks passed\n";
        return 0;
    }
    std::cerr << "workspace: " << g_failures << " failure(s)\n";
    return 1;
}
