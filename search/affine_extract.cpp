// Driver for the existing exact local compressor matcher, without a cut manifest.
// The AIG and affine implementations now live in the AffinityEngine static
// library (M5 P1.3); this CLI only adapts arguments and prints JSONL.
#include "affinity_engine/detail/affine.hpp"
#include "affinity_engine/detail/aig.hpp"
#include "affinity_engine/detail/io.hpp"

#include <iostream>
#include <sstream>
#include <stdexcept>

namespace ae = affinity_engine::detail::aig;
namespace aff = affinity_engine::detail::affine;

static ae::Aig parse_sparse(const std::string& bytes) {
    std::istringstream in(bytes);
    std::string header, magic;
    std::getline(in, header);
    std::istringstream H(header);
    unsigned M, n, l, o, g;
    H >> magic >> M >> n >> l >> o >> g;
    if (!H || magic != "aig" || l != 0 || M != n + g)
        throw std::runtime_error("bad AIGER header");
    unsigned flag;
    while (H >> flag)
        if (flag) throw std::runtime_error("unsupported AIGER property");
    ae::Aig a;
    a.input_count = n;
    for (unsigned j = 0; j < o; ++j) {
        std::string line;
        std::getline(in, line);
        std::size_t used;
        unsigned root = std::stoul(line, &used);
        if (used != line.size() || root >= 2u * (M + 1))
            throw std::runtime_error("invalid output literal");
        a.outputs.push_back(root);
    }
    auto delta = [&]() {
        unsigned v = 0;
        for (unsigned sh = 0; sh < 32; sh += 7) {
            auto c = in.get();
            if (c < 0) throw std::runtime_error("truncated delta");
            if (sh == 28 && (c & 127) > 15) throw std::runtime_error("delta overflow");
            v |= (unsigned(c) & 127u) << sh;
            if (c < 128) return v;
        }
        throw std::runtime_error("delta overflow");
    };
    for (unsigned i = n + 1; i <= M; ++i) {
        unsigned d0 = delta();
        if (!d0 || d0 > 2 * i) throw std::runtime_error("bad first fanin");
        auto x = 2 * i - d0;
        unsigned d1 = delta();
        if (d1 > x) throw std::runtime_error("bad second fanin");
        a.ands.push_back({x, x - d1});
    }
    return a;
}

int main(int argc, char** argv) {
    if (argc != 2 && (argc != 3 || std::string(argv[2]) != "--four")) {
        std::cerr << "usage: driver original.aig\n";
        return 2;
    }
    const auto bytes = affinity_engine::detail::read_file(argv[1]);
    const auto a = parse_sparse(bytes);
    for (const auto& r : (argc == 3 ? aff::four_input_relations(a)
                                    : aff::compressor_relations(a))) {
        std::cout << "{\"row\":[";
        bool comma = false;
        for (const auto& [v, c] : r.terms) {
            if (comma) std::cout << ',';
            std::cout << '[' << v << ',' << c << ']';
            comma = true;
        }
        std::cout << "],\"leaves\":[";
        comma = false;
        for (auto l : r.boundary) {
            if (comma) std::cout << ',';
            std::cout << l;
            comma = true;
        }
        std::cout << "]}\n";
    }
}
