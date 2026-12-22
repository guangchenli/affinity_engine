#pragma once
// Self-contained support for the out-of-library auditor: a tiny JSON reader and
// a SHA-256.  Deliberately independent of the AffinityEngine SDK (the auditor
// must not link the generation library, M5 P5c), so it shares no code with it.
#include <cstdint>
#include <string>
#include <utility>
#include <vector>

namespace aeaudit {

// ---- SHA-256 (lowercase hex) ------------------------------------------------
[[nodiscard]] std::string sha256_hex(const std::string& bytes);

// Read a whole file as bytes; throws std::runtime_error on failure.
[[nodiscard]] std::string read_text(const std::string& path);

// ---- minimal JSON -----------------------------------------------------------
struct Jv {
    Jv();
    enum Kind { Null, Bool, Int, Str, Arr, Obj };
    Kind kind{Null};
    bool boolean{false};
    long long integer{0};
    std::string text;
    std::vector<Jv> array;
    std::vector<std::pair<std::string, Jv>> object;

    [[nodiscard]] bool is_null() const { return kind == Null; }
    [[nodiscard]] bool is_bool() const { return kind == Bool; }
    [[nodiscard]] bool is_int() const { return kind == Int; }
    [[nodiscard]] bool is_str() const { return kind == Str; }
    [[nodiscard]] bool is_arr() const { return kind == Arr; }
    [[nodiscard]] bool is_obj() const { return kind == Obj; }

    // nullptr if the key is absent (only valid for objects).
    [[nodiscard]] const Jv* find(const std::string& key) const;
    // Throws std::runtime_error if the key is absent.
    [[nodiscard]] const Jv& at(const std::string& key) const;
};

// Instantiate the recursive object storage only after Jv is complete.
inline Jv::Jv() = default;

// Strict parse: rejects syntax errors and duplicate object keys.
[[nodiscard]] Jv json_parse(const std::string& text);

}  // namespace aeaudit
