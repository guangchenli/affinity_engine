// M5 G3 clean-consumer robustness checks.
//
// Complements the P5.1 workspace test with the G3 consumer fault matrix:
// concurrent sessions, repeated in-process calls, a pre-cancelled request, a
// truncated committed file (recovery must reject it) and a rebuilt-after-
// truncation recovery.  Runs on the C++ library only; no Python, Lean or solver.
#include "affinity_engine/engine.hpp"
#include "affinity_engine/detail/sha256.hpp"
#include "affinity_engine/detail/workspace.hpp"

#include <atomic>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <string>
#include <thread>
#include <vector>

namespace fs = std::filesystem;
using affinity_engine::CancelToken;
using affinity_engine::Engine;
using affinity_engine::Error;
using affinity_engine::Request;
using affinity_engine::RunConfig;
using affinity_engine::Stage;
using affinity_engine::detail::RunSession;
using affinity_engine::detail::StageManifest;
using affinity_engine::detail::WorkspaceError;
using affinity_engine::detail::verify_stage;

namespace {

int g_failures = 0;

void check(bool ok, const std::string& message) {
    if (!ok) {
        ++g_failures;
        std::cerr << "FAIL: " << message << '\n';
    }
}

StageManifest identity(const std::string& stage) {
    StageManifest m;
    m.stage = stage;
    m.raw_sha256 = "raw";
    m.spec_sha256 = "spec";
    m.spec_version = 1;
    m.cert_mode = "lrat";
    return m;
}

// A workspace with a committed "proof" stage holding one recoverable file.
fs::path committed_run(const std::string& tag) {
    const fs::path root = fs::temp_directory_path() / ("ae-g3-" + tag);
    fs::remove_all(root);
    fs::create_directories(root);
    auto session = RunSession::create(root / "run");
    auto w = session.begin_stage("proof");
    w.write("End2End.lean", "theorem mult : True := trivial\n");
    w.commit(identity("proof"));
    return root / "run";
}

// Case 1: two threads contending for the same run directory -- exactly one wins,
// and the winner's committed files are never touched by the loser.
void test_concurrent_sessions() {
    const fs::path root = fs::temp_directory_path() / "ae-g3-concurrent";
    fs::remove_all(root);
    fs::create_directories(root);
    const fs::path run = root / "run";
    std::atomic<int> winners{0};
    std::atomic<int> losers{0};
    std::vector<std::thread> threads;
    for (int i = 0; i < 4; ++i) {
        threads.emplace_back([&, i] {
            try {
                auto session = RunSession::create(run, "caller-" + std::to_string(i));
                auto w = session.begin_stage("search");
                w.write("terminal/result.json", "{\"closed\":true}\n");
                w.commit(identity("search"));
                ++winners;
            } catch (const WorkspaceError&) {
                ++losers;
            }
        });
    }
    for (auto& t : threads) t.join();
    check(winners == 1, "exactly one concurrent session wins");
    check(losers == 3, "the other sessions are rejected cleanly");
    check(fs::is_regular_file(run / "search" / "terminal" / "result.json"),
          "winner files intact after contention");
    fs::remove_all(root);
}

// Case 2: repeated in-process calls over one committed run are stable and never
// mutate the recovery digest.
void test_repeated_calls() {
    const fs::path run = committed_run("repeat");
    std::string first;
    for (int i = 0; i < 5; ++i) {
        const StageManifest m = verify_stage(run, "proof");
        const std::string digest =
            affinity_engine::detail::sha256_hex(
                affinity_engine::detail::read_file(run / "proof" / "End2End.lean"));
        if (i == 0) first = digest;
        check(digest == first, "repeated recovery digest is stable");
        check(m.files.size() == 1, "repeated recovery sees one file");
    }
    fs::remove_all(run.parent_path());
}

// Case 3: a pre-cancelled Engine request returns Stage::Cancelled and creates no
// run directory (no success marker).
void test_cancel_no_marker() {
    const fs::path root = fs::temp_directory_path() / "ae-g3-cancel";
    fs::remove_all(root);
    fs::create_directories(root);
    const fs::path aig = root / "raw.aig";
    { std::ofstream(aig) << "aig\n"; }
    RunConfig config;
    config.workspace = root / "run";
    CancelToken token;
    token.cancel();
    config.cancel = token;
    const Engine engine;
    const Request request{aig, "{\"spec_version\":1}"};
    auto result = engine.search(request, config);
    check(std::holds_alternative<Error>(result), "cancelled search is an error");
    check(std::get<Error>(result).stage == Stage::Cancelled, "cancelled search reports Cancelled");
    check(!fs::exists(config.workspace), "cancelled search created no run directory");
    fs::remove_all(root);
}

// Case 4: a truncated committed file is detected by recovery; after the file is
// restored the stage verifies again.
void test_truncated_file_rejected() {
    const fs::path run = committed_run("truncate");
    const fs::path leaf = run / "proof" / "End2End.lean";
    const std::string full = affinity_engine::detail::read_file(leaf);
    { std::ofstream(leaf, std::ios::binary | std::ios::trunc) << full.substr(0, full.size() / 2); }
    bool rejected = false;
    try {
        (void)verify_stage(run, "proof");
    } catch (const WorkspaceError&) {
        rejected = true;
    }
    check(rejected, "truncated committed file is rejected by recovery");
    // Restore the exact bytes: recovery succeeds again.
    { std::ofstream(leaf, std::ios::binary | std::ios::trunc) << full; }
    check(verify_stage(run, "proof").files.size() == 1, "recovery accepts the restored file");
    fs::remove_all(run.parent_path());
}

}  // namespace

int main() {
    test_concurrent_sessions();
    test_repeated_calls();
    test_cancel_no_marker();
    test_truncated_file_rejected();
    if (g_failures == 0) {
        std::cout << "g3 consumer: all checks passed\n";
        return 0;
    }
    std::cerr << "g3 consumer: " << g_failures << " failure(s)\n";
    return 1;
}
