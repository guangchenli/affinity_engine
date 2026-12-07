#pragma once
#include <array>
#include <filesystem>
#include <set>
#include <string>
#include <vector>

namespace aiglean {
using Lit = unsigned;
using Pair = std::array<Lit, 2>;
constexpr Lit node(Lit l) { return l & ~1u; }
struct Aig {
    unsigned input_count{};
    std::vector<Lit> outputs;
    std::vector<Pair> ands;
    [[nodiscard]] unsigned max_var() const { return input_count + ands.size(); }
    [[nodiscard]] bool is_gate(Lit l) const { return (l >> 1) > input_count && (l >> 1) <= max_var(); }
    [[nodiscard]] Lit output_symbol(unsigned bit) const { return 2 * (max_var() + 1) + bit; }
    [[nodiscard]] const Pair& gate(Lit l) const { return ands.at((l >> 1) - input_count - 1); }
    [[nodiscard]] std::string binary() const;
    static Aig parse(const std::string& bytes);
};

struct Cut {
    unsigned start{};
    Lit carry{};
    std::vector<Pair> rows;
    std::set<Lit> reopened;
    static Cut read(const std::filesystem::path& file, const std::string& original);
    void validate(const Aig& g) const;
};
struct Rewrite { Aig graph; std::vector<Lit> carry; };
Rewrite ripple(const Aig& original, const Cut& cut);
std::vector<unsigned> retained_gates(const Aig& original, const Rewrite& rewritten, const Cut& cut);
std::string transfer_cnf(const Aig& original, const Aig& rewritten, const std::vector<unsigned>& keep);
std::string read_file(const std::filesystem::path& file);
void write_file(const std::filesystem::path& file, const std::string& contents);
std::string hex(const std::string& bytes);
std::string sha256(const std::string& bytes);
}
