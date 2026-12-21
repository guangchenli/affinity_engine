// M5 P1.4 minimal consumer.
//
// This file depends on the installed public header only.  It must compile and
// link against AffinityEngine::affinity_engine without any internal header and
// without exposing a third-party type.  It exercises the frozen call shape:
// Request + RunConfig, a cancellation token, and the Result<T> error surface.
#include <affinity_engine/engine.hpp>

#include <filesystem>
#include <fstream>
#include <iostream>
#include <string>
#include <variant>

namespace {

// A 1x1 unsigned multiplier: PI 0, PI 1, one AND gate (variable 3), output 6.
const char kTinyAig[] = "aig 3 2 0 1 1\n6\n\x02\x02";

// The canonical InputSpec for product bit 0 of that multiplier.
const char kTinySpec[] =
    "{\"a\":{\"bits\":[{\"index\":0,\"kind\":\"pi\"}],\"signed\":false,\"width\":1},"
    "\"b\":{\"bits\":[{\"index\":1,\"kind\":\"pi\"}],\"signed\":false,\"width\":1},"
    "\"output_index\":0,\"result_bit\":0,\"result_width\":2,"
    "\"semantics\":\"mod\",\"spec_version\":1}";

}  // namespace

int main() {
    const std::filesystem::path aig =
        std::filesystem::temp_directory_path() / "affinity-engine-sample.aig";
    {
        std::ofstream out(aig, std::ios::binary | std::ios::trunc);
        out.write(kTinyAig, sizeof(kTinyAig) - 1);
    }

    affinity_engine::Request request;
    request.aig_path = aig;
    request.spec_json = kTinySpec;

    affinity_engine::RunConfig config;
    config.model = affinity_engine::Model::Simple;
    config.cert_mode = affinity_engine::CertMode::Lrat;
    config.workspace = std::filesystem::temp_directory_path() / "affinity-engine-sample-out";

    affinity_engine::Engine engine;
    auto result = engine.prove_unaudited(request, config);
    if (std::holds_alternative<affinity_engine::Error>(result)) {
        const auto& error = std::get<affinity_engine::Error>(result);
        std::cout << "prove_unaudited: stage=" << affinity_engine::to_string(error.stage)
                  << " reason=" << error.reason << '\n';
        if (!error.diagnostic.empty())
            std::cout << "  diagnostic: " << error.diagnostic << '\n';
        return 0;
    }
    const auto& proof = std::get<affinity_engine::UnauditedProof>(result);
    std::cout << "entry_module=" << proof.entry_module
              << " manifest=" << proof.manifest_path << '\n';
    return 0;
}
