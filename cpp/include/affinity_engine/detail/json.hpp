#pragma once
// Internal: a tiny strict JSON reader/writer for the specification artifacts.
//
// It preserves integer exactness (GMP mpz) and, on the write side, reproduces
// Python's ``json.dumps(obj, sort_keys=True, separators=(',', ':'))`` byte for
// byte, so canonical specification hashes agree across the two languages
// (M5 P1.1: JSON row).  Numbers are integer-only; a fractional value is
// rejected rather than read through double.
#include <gmpxx.h>

#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace affinity_engine::detail {

class Json {
public:
    enum class Kind { Null, Bool, Int, Real, String, Array, Object };

    Json() = default;
    static Json null();
    static Json boolean(bool value);
    static Json integer(mpz_class value);
    static Json integer(long long value);
    static Json real(mpq_class value);
    // A real that remembers its original decimal literal, so a re-serialised
    // document reproduces Python's ``json.dumps`` float text byte for byte
    // (M5 F: the frontier summary embeds the candidates' ``model_coverage``).
    static Json real_literal(mpq_class value, std::string text);
    static Json string(std::string value);
    static Json array(std::vector<Json> values);
    // Insertion order is preserved; canonical_dump sorts keys.
    static Json object(std::vector<std::pair<std::string, Json>> members);

    [[nodiscard]] Kind kind() const { return kind_; }
    [[nodiscard]] bool is_null() const { return kind_ == Kind::Null; }
    [[nodiscard]] bool is_bool() const { return kind_ == Kind::Bool; }
    [[nodiscard]] bool is_int() const { return kind_ == Kind::Int; }
    [[nodiscard]] bool is_real() const { return kind_ == Kind::Real; }
    [[nodiscard]] bool is_string() const { return kind_ == Kind::String; }
    [[nodiscard]] bool is_array() const { return kind_ == Kind::Array; }
    [[nodiscard]] bool is_object() const { return kind_ == Kind::Object; }

    [[nodiscard]] bool as_bool() const;
    [[nodiscard]] const mpz_class& as_int() const;
    [[nodiscard]] const mpq_class& as_real() const;
    // The original decimal text of a parsed Real, or "" when it was built from
    // an mpq without one (``as_real().get_str()`` is then the fallback).
    [[nodiscard]] const std::string& real_literal() const { return real_literal_; }
    [[nodiscard]] const std::string& as_string() const;
    [[nodiscard]] const std::vector<Json>& as_array() const;
    [[nodiscard]] const std::vector<std::pair<std::string, Json>>& members() const;

    [[nodiscard]] bool has(std::string_view key) const;
    [[nodiscard]] const Json* find(std::string_view key) const;
    [[nodiscard]] const Json& at(std::string_view key) const;

    // Python-compatible canonical serialisation.
    [[nodiscard]] std::string canonical_dump() const;

private:
    Kind kind_{Kind::Null};
    bool bool_{false};
    mpz_class int_{};
    mpq_class real_{};
    std::string real_literal_{};
    std::string string_{};
    std::vector<Json> array_{};
    std::vector<std::pair<std::string, Json>> object_{};
};

// Strict parse: rejects syntax errors, duplicate object keys and non-integer
// numbers.  With ``allow_real`` (search/summary artefacts) a fractional or
// exponent number is accepted as a Real node, never through double.
[[nodiscard]] Json parse_json(std::string_view text, bool allow_real = false);

}  // namespace affinity_engine::detail
