// M5 P5 Engine contract tests: cancellation, certificate mode, missing
// evidence and the no-success-marker guarantee.  No solver, frontier or Lean is
// required -- these exercise the public Engine's request/error surface.
#include "affinity_engine/engine.hpp"

#include <filesystem>
#include <fstream>
#include <iostream>
#include <string>

namespace fs = std::filesystem;
using affinity_engine::CancelToken;
using affinity_engine::CertMode;
using affinity_engine::Engine;
using affinity_engine::Error;
using affinity_engine::Request;
using affinity_engine::RunConfig;
using affinity_engine::Stage;

namespace {

int g_failures = 0;

void check(bool ok, const std::string& message) {
    if (!ok) {
        ++g_failures;
        std::cerr << "FAIL: " << message << '\n';
    }
}

bool is_error(const affinity_engine::Result<affinity_engine::SearchResult>& r) {
    return std::holds_alternative<Error>(r);
}
Stage error_stage(const affinity_engine::Result<affinity_engine::SearchResult>& r) {
    return std::get<Error>(r).stage;
}

std::string stage_of(const affinity_engine::Result<affinity_engine::UnauditedProof>& r) {
    return std::get<Error>(r).stage == Stage::Emit ? "emit" : "other";
}

}  // namespace

int main() {
    std::filesystem::path tmp = fs::temp_directory_path() / "ae-p5-engine-contract";
    fs::remove_all(tmp);
    fs::create_directories(tmp);
    const fs::path aig = tmp / "raw.aig";
    { std::ofstream(aig) << "aig\n"; }
    const std::string spec =
        "{\"a\":{\"bits\":[{\"index\":0,\"kind\":\"pi\"}],\"signed\":false,\"width\":1},"
        "\"b\":{\"bits\":[{\"index\":1,\"kind\":\"pi\"}],\"signed\":false,\"width\":1},"
        "\"output_index\":0,\"result_bit\":0,\"result_width\":2,\"semantics\":\"mod\","
        "\"spec_version\":1}";
    Request request{aig, spec};

    // 1. A pre-cancelled token yields Stage::Cancelled and never creates a run
    //    directory or a success marker.
    {
        RunConfig config;
        config.workspace = tmp / "run-cancel";
        CancelToken token;
        token.cancel();
        config.cancel = token;
        const Engine engine;
        auto result = engine.search(request, config);
        check(is_error(result), "cancelled search returns an error");
        check(error_stage(result) == Stage::Cancelled, "cancelled search reports Stage::Cancelled");
        check(!fs::exists(config.workspace), "cancelled search created no run directory");
    }

    // 2. A missing workspace is a request error, not a crash.
    {
        RunConfig config;
        const Engine engine;
        auto result = engine.search(request, config);
        check(is_error(result), "missing workspace returns an error");
        check(error_stage(result) == Stage::Request, "missing workspace is Stage::Request");
    }

    // 3. A search without a prepared frontier reports Stage::Search.
    {
        RunConfig config;
        config.workspace = tmp / "run-nofrontier";
        config.inputs = tmp / "empty-inputs";
        fs::create_directories(config.inputs);
        const Engine engine;
        auto result = engine.search(request, config);
        check(is_error(result), "missing frontier returns an error");
        check(error_stage(result) == Stage::Search, "missing frontier is Stage::Search");
    }

    // 4. no-cert carries no proof evidence (Stage::Emit), before touching files.
    {
        RunConfig config;
        config.workspace = tmp / "run-nocert";
        config.cert_mode = CertMode::None;
        const Engine engine;
        auto result = engine.emit_proof(request, tmp / "no-such-evidence", config);
        check(std::holds_alternative<Error>(result), "no-cert emit returns an error");
        check(stage_of(result) == "emit", "no-cert is Stage::Emit");
    }

    // 5. Incomplete committed evidence is rejected.
    {
        const fs::path evidence = tmp / "evidence";
        fs::create_directories(evidence);
        RunConfig config;
        config.workspace = tmp / "run-badevidence";
        const Engine engine;
        auto result = engine.emit_proof(request, evidence, config);
        check(std::holds_alternative<Error>(result), "incomplete evidence returns an error");
        check(std::get<Error>(result).stage == Stage::Emit, "incomplete evidence is Stage::Emit");
    }

    fs::remove_all(tmp);
    if (g_failures == 0) {
        std::cout << "engine contract: all checks passed\n";
        return 0;
    }
    std::cerr << "engine contract: " << g_failures << " failure(s)\n";
    return 1;
}
