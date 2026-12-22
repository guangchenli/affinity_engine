// Shared check body; included AFTER the two headers in each order.
#include <filesystem>
#include <fstream>
#include <iostream>

namespace coexist {

inline int run_checks(const char* tag) {
    int failures = 0;
    auto check = [&](bool ok, const char* msg) {
        if (!ok) { ++failures; std::cerr << "FAIL[" << tag << "]: " << msg << "\n"; }
    };
    // The second (global-scope) library must keep its own semantics.
    ::Engine other_engine;
    check(other_engine.tag() == 7, "global Engine::tag");
    check(::search(41) == 42, "global search");
    check(::read_file("x") == "other", "global read_file");
    // The AffinityEngine library must keep its own semantics under the same names.
    namespace fs = std::filesystem;
    const fs::path root = fs::temp_directory_path() / (std::string("ae-coexist-") + tag);
    fs::remove_all(root);
    fs::create_directories(root);
    const fs::path aig = root / "raw.aig";
    { std::ofstream(aig) << "aig\n"; }
    affinity_engine::RunConfig config;
    config.workspace = root / "run";
    affinity_engine::CancelToken token;
    token.cancel();
    config.cancel = token;
    const affinity_engine::Engine engine;
    const affinity_engine::Request request{aig, "{\"spec_version\":1}"};
    auto result = engine.search(request, config);
    check(std::holds_alternative<affinity_engine::Error>(result), "AE cancelled search is error");
    if (std::holds_alternative<affinity_engine::Error>(result)) {
        check(std::get<affinity_engine::Error>(result).stage == affinity_engine::Stage::Cancelled,
              "AE cancelled stage");
    }
    check(!fs::exists(config.workspace), "AE cancelled search created no run dir");
    fs::remove_all(root);
    return failures;
}

}  // namespace coexist
