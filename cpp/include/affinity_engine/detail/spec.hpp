#pragma once
// Internal: strict, versioned specification parsing and canonical serialisation.
//
// Mirrors search/input_spec.py, search/word_spec.py and search/assumed_spec.py
// (M5 P1.2 spec rows): unknown fields, duplicate JSON keys, noncanonical
// ``"c": null``, out-of-order word maps and non-primary-input assumptions are
// rejected; the canonical bytes and SHA-256 agree with the Python reference.
#include "affinity_engine/detail/json.hpp"

#include <optional>
#include <string>
#include <vector>

namespace affinity_engine::detail::spec {

inline constexpr int kSpecVersion = 1;
inline constexpr int kWordVersion = 1;
inline constexpr const char* kSemanticsMod = "mod";

struct BitSource {
    enum class Kind { Pi, Const };
    Kind kind{Kind::Pi};
    int index{0};
    int value{0};

    [[nodiscard]] static BitSource pi(int index);
    [[nodiscard]] static BitSource constant(int value);
    [[nodiscard]] unsigned literal() const;  // PI literal or the 0/1 constant
    [[nodiscard]] Json obj() const;
};

struct Operand {
    unsigned width{0};
    bool signed_{false};
    std::vector<BitSource> bits;

    [[nodiscard]] static Operand contiguous(unsigned width, bool is_signed, int offset);
    [[nodiscard]] static Operand tied(unsigned width, bool is_signed, long long value);
    [[nodiscard]] unsigned pu_literal(unsigned bit) const;
    [[nodiscard]] Json obj() const;
};

struct InputSpec {
    Operand a;
    Operand b;
    std::optional<Operand> c;
    unsigned result_width{0};
    unsigned result_bit{0};
    unsigned output_index{0};
    std::string semantics{kSemanticsMod};
    int spec_version{kSpecVersion};

    [[nodiscard]] std::vector<const Operand*> operands() const;
    [[nodiscard]] bool any_signed() const;
    [[nodiscard]] Json obj() const;
    [[nodiscard]] std::string canonical_json() const;
    [[nodiscard]] std::string spec_sha256() const;
    // Throws std::runtime_error on any invariant violation; pi_count is optional.
    void validate(std::optional<unsigned> pi_count = std::nullopt) const;
};

struct PoEntry {
    unsigned output_index{0};
    unsigned result_bit{0};
    [[nodiscard]] Json obj() const;
};

struct WordSpec {
    InputSpec base;
    std::vector<PoEntry> po_map;
    int word_version{kWordVersion};

    [[nodiscard]] bool is_full_word() const;
    [[nodiscard]] std::string claim() const;  // "word" or "conjunction"
    // The single-bit InputSpec for a result bit (shared operands, per-entry
    // result_bit/output_index) — word_spec.WordSpec.per_bit.
    [[nodiscard]] InputSpec per_bit(unsigned result_bit) const;
    [[nodiscard]] Json obj() const;
    [[nodiscard]] std::string canonical_json() const;
    [[nodiscard]] std::string word_sha256() const;
    [[nodiscard]] std::string operand_digest() const;
    void validate(std::optional<unsigned> pi_count = std::nullopt,
                  bool require_full = false) const;
};

struct Pick {
    std::string name;  // "a" / "b" / "c"
    unsigned bit{0};
    int value{0};
};

struct AssumedSpec {
    InputSpec base;
    std::vector<Pick> picks;
    std::string raw_sha256;
    std::string cofactor_sha256;

    [[nodiscard]] Json obj() const;
    [[nodiscard]] std::string canonical_json() const;
    [[nodiscard]] std::string assumption_sha256() const;
    void validate() const;
};

// DSL/validation helpers.
[[nodiscard]] Pick parse_fixed_assignment(const std::string& text);

// Strict loaders (duplicate keys and unknown fields rejected).
[[nodiscard]] InputSpec load_input_spec(const std::string& text, bool strict = true);
[[nodiscard]] WordSpec load_word_spec(const std::string& text, bool strict = true);
[[nodiscard]] AssumedSpec load_assumed_spec(const std::string& text, bool strict = true);

// Legacy adapters (input_spec.py counterparts), used by the golden fixtures.
[[nodiscard]] InputSpec legacy_unsigned(unsigned a_width, unsigned b_width,
                                        unsigned product_bit, unsigned output_index);
[[nodiscard]] InputSpec mac_unsigned(unsigned a_width, unsigned b_width,
                                     unsigned c_width, unsigned result_bit,
                                     unsigned output_index);
[[nodiscard]] InputSpec signed_mult(unsigned a_width, unsigned b_width, bool signed_a,
                                    bool signed_b, unsigned result_bit,
                                    unsigned output_index);
[[nodiscard]] InputSpec mac_signed(unsigned a_width, unsigned b_width, unsigned c_width,
                                   bool signed_a, bool signed_b, unsigned result_bit,
                                   unsigned output_index, bool signed_c = false);
[[nodiscard]] InputSpec fixed_unsigned(unsigned a_width, unsigned b_width,
                                       const std::vector<std::string>& fixed,
                                       std::optional<unsigned> c_width,
                                       std::optional<unsigned> result_bit,
                                       unsigned output_index,
                                       const std::string& layout = "keep");

// Parse and reconstruct; used by the identity checks.
[[nodiscard]] InputSpec input_spec_from_obj(const Json& obj, bool strict = true);

}  // namespace affinity_engine::detail::spec
