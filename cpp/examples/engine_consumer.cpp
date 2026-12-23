// Minimal consumer of the public AffinityEngine API (M5 P5 deliverable).
//
// This depends only on the public headers and the installed
// `AffinityEngine::affinity_engine` target.  It adapts arguments and prints the
// structured result as JSON; it performs no search, proof or audit logic itself.
//
//   affinity-engine-consumer search|emit|prove \
//       --raw RAW.aig --spec SPEC.json --inputs DIR --workspace DIR \
//       [--solver CADICAL] [--checker CMD] [--module-prefix P] [--seconds N] \
//       [--wall-seconds N] [--no-cert]
#include "affinity_engine/engine.hpp"

#include <cstdlib>
#include <fstream>
#include <iostream>
#include <sstream>
#include <string>

namespace {

using affinity_engine::CertMode;
using affinity_engine::Engine;
using affinity_engine::Error;
using affinity_engine::Request;
using affinity_engine::RunConfig;
using affinity_engine::Stage;

std::string slurp(const std::string& path) {
    std::ifstream in(path, std::ios::binary);
    if (!in) throw std::runtime_error("cannot read " + path);
    std::ostringstream s;
    s << in.rdbuf();
    return s.str();
}

std::string json_escape(const std::string& text) {
    std::string out;
    for (char c : text) {
        if (c == '"' || c == '\\') out += '\\';
        if (c == '\n') { out += "\\n"; continue; }
        out += c;
    }
    return out;
}

int fail(const Error& error) {
    std::cout << "{\"ok\":false,\"stage\":\"" << affinity_engine::to_string(error.stage)
              << "\",\"reason\":\"" << json_escape(error.reason) << "\",\"diagnostic\":\""
              << json_escape(error.diagnostic) << "\"}\n";
    return 1;
}

}  // namespace

int main(int argc, char** argv) {
    std::string op;
    std::string raw, spec_path, evidence;
    RunConfig config;
    for (int i = 1; i < argc; ++i) {
        const std::string flag = argv[i];
        auto next = [&]() -> std::string {
            if (i + 1 >= argc) { std::cerr << "missing value for " << flag << "\n"; std::exit(2); }
            return argv[++i];
        };
        if (flag == "search" || flag == "emit" || flag == "prove") op = flag;
        else if (flag == "--raw") raw = next();
        else if (flag == "--spec") spec_path = next();
        else if (flag == "--inputs") config.inputs = next();
        else if (flag == "--workspace") config.workspace = next();
        else if (flag == "--solver") config.solver_path = next();
        else if (flag == "--checker") config.checker_path = next();
        else if (flag == "--module-prefix") config.module_prefix = next();
        else if (flag == "--seconds") config.budget.solver_seconds = std::stod(next());
        else if (flag == "--wall-seconds") config.budget.wall_seconds = std::stod(next());
        else if (flag == "--recovery-rounds") config.budget.recovery_rounds = std::stoul(next());
        else if (flag == "--evidence") evidence = next();
        else if (flag == "--no-cert") config.cert_mode = CertMode::None;
        else { std::cerr << "unknown argument " << flag << "\n"; return 2; }
    }
    if (op.empty() || raw.empty() || spec_path.empty()) {
        std::cerr << "usage: search|emit|prove --raw RAW.aig --spec SPEC.json "
                     "--inputs DIR --workspace DIR [--solver CADICAL]\n";
        return 2;
    }

    Request request;
    request.aig_path = raw;
    try {
        request.spec_json = slurp(spec_path);
    } catch (const std::exception& error) {
        std::cerr << error.what() << "\n";
        return 2;
    }

    const Engine engine;
    if (op == "search") {
        auto result = engine.search(request, config);
        if (std::holds_alternative<Error>(result)) return fail(std::get<Error>(result));
        const auto& found = std::get<affinity_engine::SearchResult>(result);
        std::cout << "{\"ok\":true,\"closed\":" << (found.closed ? "true" : "false")
                  << ",\"evidence_dir\":\"" << json_escape(found.evidence_dir.string())
                  << "\",\"raw_sha256\":\"" << found.raw_sha256 << "\",\"spec_sha256\":\""
                  << found.spec_sha256 << "\"}\n";
        return found.closed ? 0 : 1;
    }
    auto result = op == "prove" ? engine.prove_unaudited(request, config)
                                : engine.emit_proof(request, evidence, config);
    if (std::holds_alternative<Error>(result)) return fail(std::get<Error>(result));
    const auto& proof = std::get<affinity_engine::UnauditedProof>(result);
    std::cout << "{\"ok\":true,\"entry_module\":\"" << json_escape(proof.entry_module)
              << "\",\"manifest_path\":\"" << json_escape(proof.manifest_path.string())
              << "\",\"content_sha256\":\"" << proof.content_sha256 << "\"}\n";
    return 0;
}
