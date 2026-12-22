#include "affinity_engine/detail/aig.hpp"

#include <algorithm>
#include <cstdlib>
#include <limits>
#include <sstream>
#include <stdexcept>

namespace affinity_engine::detail::aig {
namespace {

[[noreturn]] void fail(const std::string& message) {
    throw std::runtime_error("aiger: " + message);
}

Pair canonical_pair(Lit x, Lit y) {
    return x >= y ? Pair{x, y} : Pair{y, x};
}

}  // namespace

Aig Aig::parse(std::string_view bytes) {
    std::size_t pos = 0;
    const auto next_line = [&]() -> std::string {
        const std::size_t start = pos;
        while (pos < bytes.size() && bytes[pos] != '\n') ++pos;
        std::string line(bytes.substr(start, pos - start));
        if (pos < bytes.size()) ++pos;  // consume '\n'
        return line;
    };

    std::istringstream header(next_line());
    std::string magic;
    long long M = 0, n = 0, l = 0, o = 0, a = 0;
    header >> magic >> M >> n >> l >> o >> a;
    if (!header || magic != "aig") fail("expected ordinary combinational binary AIGER");
    long long extra = 0;
    while (header >> extra)
        if (extra != 0) fail("AIGER extended properties are unsupported");
    if (n < 0 || o < 0 || a < 0) fail("negative AIGER header field");

    // Reserve space for the polarity bit and the first output symbol.
    if (M < n || M >= (std::numeric_limits<Lit>::max() >> 1))
        fail("AIGER variable count out of range");
    if (l != 0 || M - n != a) fail("expected ordinary combinational binary AIGER");

    Aig graph;
    graph.input_count = static_cast<unsigned>(n);
    for (long long i = 0; i < o; ++i) {
        const std::string line = next_line();
        std::size_t used = 0;
        const unsigned long root = std::stoul(line, &used);
        if (used != line.size() || root >= 2u * (static_cast<unsigned>(M) + 1u))
            fail("malformed output literal");
        graph.outputs.push_back(static_cast<Lit>(root));
    }

    const auto delta = [&]() -> unsigned {
        unsigned value = 0;
        for (unsigned shift = 0; shift < 32; shift += 7) {
            if (pos >= bytes.size()) fail("truncated delta");
            const unsigned char c = static_cast<unsigned char>(bytes[pos++]);
            if (shift == 28 && (c & 127) > 15) fail("delta overflow");
            value |= (static_cast<unsigned>(c) & 127u) << shift;
            if (c < 128) return value;
        }
        fail("delta overflow");
    };

    for (long long i = n + 1; i <= M; ++i) {
        const unsigned d0 = delta();
        if (d0 == 0 || d0 > 2u * static_cast<unsigned>(i)) fail("bad first fanin");
        const Lit x = 2u * static_cast<unsigned>(i) - d0;
        const unsigned d1 = delta();
        if (d1 > x) fail("bad second fanin");
        graph.ands.push_back(Pair{x, x - d1});
    }
    return graph;
}

std::string Aig::binary() const {
    std::string data = "aig " + std::to_string(input_count + ands.size()) + " " +
                       std::to_string(input_count) + " 0 " +
                       std::to_string(outputs.size()) + " " +
                       std::to_string(ands.size()) + "\n";
    for (Lit root : outputs) data += std::to_string(root) + "\n";
    const auto delta = [&data](unsigned value) {
        while (value >= 128) {
            data.push_back(static_cast<char>((value & 127) | 128));
            value >>= 7;
        }
        data.push_back(static_cast<char>(value));
    };
    for (std::size_t index = 0; index < ands.size(); ++index) {
        const unsigned k = input_count + 1 + static_cast<unsigned>(index);
        const auto [x, y] = ands[index];
        delta(2u * k - x);
        delta(x - y);
    }
    return data;
}

Lit Builder::land(Lit x, Lit y) {
    if (x == 0 || y == 0 || x == (y ^ 1u)) return 0;
    if (x == 1 || x == y) return y;
    if (y == 1) return x;
    const Pair key = canonical_pair(x, y);
    const auto found = canon_.find(key);
    if (found != canon_.end()) return found->second;
    gates_.push_back(key);
    const Lit literal = 2u * (n_ + static_cast<unsigned>(gates_.size()));
    canon_.emplace(key, literal);
    return literal;
}

Lit Builder::lor(Lit x, Lit y) { return land(x ^ 1u, y ^ 1u) ^ 1u; }

Lit Builder::lxor(Lit x, Lit y) {
    // Python evaluates ``lor(land(x, y^1), land(x^1, y))`` left to right, so the
    // first AND gate must be ``land(x, y^1)``; sibling argument evaluation order
    // is unspecified in C++, so sequence the two gates explicitly.
    const Lit a = land(x, y ^ 1u);
    const Lit b = land(x ^ 1u, y);
    return land(a ^ 1u, b ^ 1u) ^ 1u;
}

std::pair<Lit, Lit> Builder::full_adder(Lit a, Lit b, Lit carry) {
    const Lit tmp = lxor(a, b);
    const Lit sum = lxor(tmp, carry);
    const Lit c1 = land(a, b);
    const Lit c2 = land(tmp, carry);
    return {sum, land(c1 ^ 1u, c2 ^ 1u) ^ 1u};
}

std::vector<Lit> Builder::ripple(const std::vector<Pair>& rows) {
    Lit carry = 0;
    std::vector<Lit> out;
    out.reserve(rows.size());
    for (const auto& [a, b] : rows) {
        const auto [bit, next] = full_adder(a, b, carry);
        out.push_back(bit);
        carry = next;
    }
    return out;
}

void Builder::set_gates_with_canon(std::vector<Pair> gates) {
    gates_ = std::move(gates);
    canon_.clear();
    // Python's ``b.canon = {g: 2*(n+i+1) for i, g in enumerate(gates)}`` maps a
    // structurally repeated gate to its *last* index, so a later reference
    // resolves to that literal; ``emplace`` would keep the first.  Match it.
    for (std::size_t index = 0; index < gates_.size(); ++index)
        canon_[gates_[index]] = 2u * (n_ + static_cast<unsigned>(index) + 1);
}

std::string Builder::encode(const std::vector<Lit>& outputs) const {
    std::string data = "aig " + std::to_string(n_ + gates_.size()) + " " +
                       std::to_string(n_) + " 0 " + std::to_string(outputs.size()) +
                       " " + std::to_string(gates_.size()) + "\n";
    for (Lit root : outputs) data += std::to_string(root) + "\n";
    const auto delta = [&data](unsigned value) {
        while (value >= 128) {
            data.push_back(static_cast<char>((value & 127) | 128));
            value >>= 7;
        }
        data.push_back(static_cast<char>(value));
    };
    for (std::size_t index = 0; index < gates_.size(); ++index) {
        const unsigned k = n_ + 1 + static_cast<unsigned>(index);
        const auto [x, y] = gates_[index];
        delta(2u * k - x);
        delta(x - y);
    }
    return data;
}

std::vector<unsigned> cone(const std::vector<Pair>& gates, unsigned n, Lit root,
                           const std::vector<unsigned>& stops) {
    std::vector<unsigned> live;
    std::vector<unsigned> todo{root >> 1};
    const auto is_stop = [&](unsigned v) {
        return std::find(stops.begin(), stops.end(), v) != stops.end();
    };
    const auto seen = [&](unsigned v) {
        return std::find(live.begin(), live.end(), v) != live.end();
    };
    while (!todo.empty()) {
        const unsigned v = todo.back();
        todo.pop_back();
        if (v <= n || seen(v) || is_stop(v)) continue;
        live.push_back(v);
        for (Lit l : gates[v - n - 1]) todo.push_back(l >> 1);
    }
    std::sort(live.begin(), live.end());
    return live;
}

std::string dimacs(const std::vector<Pair>& gates, unsigned n, Lit root,
                   const std::vector<unsigned>& stops,
                   const std::vector<unsigned>& required) {
    std::vector<unsigned> live = cone(gates, n, root, stops);
    if (!required.empty()) {
        for (unsigned v : required)
            if (std::find(live.begin(), live.end(), v) == live.end()) live.push_back(v);
        std::sort(live.begin(), live.end());
    }
    const auto enc = [](Lit l) -> long long {
        return (static_cast<long long>(l >> 1) + 1) * ((l & 1u) ? -1 : 1);
    };
    std::vector<std::vector<long long>> clauses;
    clauses.push_back({-1});
    for (unsigned v : live) {
        const auto [x, y] = gates[v - n - 1];
        const long long z = static_cast<long long>(v) + 1;
        clauses.push_back({-z, enc(x)});
        clauses.push_back({-z, enc(y)});
        clauses.push_back({z, -enc(x), -enc(y)});
    }
    clauses.push_back({enc(root)});
    std::string out = "p cnf " + std::to_string(n + gates.size() + 1) + " " +
                      std::to_string(clauses.size()) + "\n";
    for (const auto& clause : clauses) {
        for (long long value : clause) out += std::to_string(value) + " ";
        out += "0\n";
    }
    return out;
}

}  // namespace affinity_engine::detail::aig
