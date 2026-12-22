#include "affinity_engine/detail/json.hpp"

#include <algorithm>
#include <cctype>
#include <cstdlib>
#include <stdexcept>

namespace affinity_engine::detail {
namespace {

[[noreturn]] void fail(const std::string& message) {
    throw std::runtime_error("json: " + message);
}

// Parse a JSON real (mantissa with an optional fraction and exponent) exactly as
// a GMP rational; the search summary carries wall-clock floats that are never
// read back through double.
mpq_class parse_real(const std::string& text) {
    std::size_t i = 0;
    bool negative = false;
    if (i < text.size() && text[i] == '-') { negative = true; ++i; }
    mpz_class int_part = 0;
    while (i < text.size() && std::isdigit(static_cast<unsigned char>(text[i])))
        int_part = int_part * 10 + (text[i++] - '0');
    mpz_class frac = 0;
    unsigned frac_len = 0;
    if (i < text.size() && text[i] == '.') {
        ++i;
        while (i < text.size() && std::isdigit(static_cast<unsigned char>(text[i]))) {
            frac = frac * 10 + (text[i++] - '0');
            ++frac_len;
        }
    }
    long exponent = 0;
    if (i < text.size() && (text[i] == 'e' || text[i] == 'E')) {
        ++i;
        bool exp_negative = false;
        if (i < text.size() && (text[i] == '+' || text[i] == '-')) {
            exp_negative = text[i] == '-';
            ++i;
        }
        while (i < text.size() && std::isdigit(static_cast<unsigned char>(text[i])))
            exponent = exponent * 10 + (text[i++] - '0');
        if (exp_negative) exponent = -exponent;
    }
    mpz_class scale;
    mpz_ui_pow_ui(scale.get_mpz_t(), 10, frac_len);
    mpz_class numerator = int_part * scale + frac;
    mpq_class value(numerator, scale);
    mpz_class exp_scale;
    mpz_ui_pow_ui(exp_scale.get_mpz_t(), 10, static_cast<unsigned long>(std::labs(exponent)));
    if (exponent >= 0) value *= exp_scale;
    else value /= exp_scale;
    value.canonicalize();
    if (negative) value = -value;
    return value;
}

void append_utf8(std::string& out, unsigned code) {
    if (code < 0x80) {
        out.push_back(static_cast<char>(code));
    } else if (code < 0x800) {
        out.push_back(static_cast<char>(0xC0 | (code >> 6)));
        out.push_back(static_cast<char>(0x80 | (code & 0x3F)));
    } else if (code < 0x10000) {
        out.push_back(static_cast<char>(0xE0 | (code >> 12)));
        out.push_back(static_cast<char>(0x80 | ((code >> 6) & 0x3F)));
        out.push_back(static_cast<char>(0x80 | (code & 0x3F)));
    } else {
        out.push_back(static_cast<char>(0xF0 | (code >> 18)));
        out.push_back(static_cast<char>(0x80 | ((code >> 12) & 0x3F)));
        out.push_back(static_cast<char>(0x80 | ((code >> 6) & 0x3F)));
        out.push_back(static_cast<char>(0x80 | (code & 0x3F)));
    }
}

class Parser {
public:
    explicit Parser(std::string_view text, bool allow_real) : text_(text), allow_real_(allow_real) {}

    Json parse() {
        skip_ws();
        Json value = parse_value();
        skip_ws();
        if (pos_ != text_.size()) fail("trailing characters");
        return value;
    }

private:
    std::string_view text_;
    std::size_t pos_{0};
    bool allow_real_{false};

    void skip_ws() {
        while (pos_ < text_.size() &&
               (text_[pos_] == ' ' || text_[pos_] == '\t' || text_[pos_] == '\n' ||
                text_[pos_] == '\r'))
            ++pos_;
    }

    char peek() const { return pos_ < text_.size() ? text_[pos_] : '\0'; }

    Json parse_value() {
        if (pos_ >= text_.size()) fail("unexpected end of input");
        switch (text_[pos_]) {
            case '{': return parse_object();
            case '[': return parse_array();
            case '"': return Json::string(parse_string());
            case 't': case 'f': return parse_bool();
            case 'n': return parse_null();
            default: return parse_number();
        }
    }

    Json parse_object() {
        ++pos_;  // '{'
        std::vector<std::pair<std::string, Json>> members;
        skip_ws();
        if (peek() == '}') { ++pos_; return Json::object(std::move(members)); }
        while (true) {
            skip_ws();
            if (peek() != '"') fail("object key must be a string");
            std::string key = parse_string();
            for (const auto& [existing, _] : members)
                if (existing == key) fail("duplicate key " + key);
            skip_ws();
            if (peek() != ':') fail("expected ':' after object key");
            ++pos_;
            skip_ws();
            members.emplace_back(std::move(key), parse_value());
            skip_ws();
            if (peek() == ',') { ++pos_; continue; }
            if (peek() == '}') { ++pos_; break; }
            fail("expected ',' or '}' in object");
        }
        return Json::object(std::move(members));
    }

    Json parse_array() {
        ++pos_;  // '['
        std::vector<Json> values;
        skip_ws();
        if (peek() == ']') { ++pos_; return Json::array(std::move(values)); }
        while (true) {
            skip_ws();
            values.push_back(parse_value());
            skip_ws();
            if (peek() == ',') { ++pos_; continue; }
            if (peek() == ']') { ++pos_; break; }
            fail("expected ',' or ']' in array");
        }
        return Json::array(std::move(values));
    }

    unsigned parse_hex4() {
        if (pos_ + 4 > text_.size()) fail("truncated \\u escape");
        unsigned value = 0;
        for (int i = 0; i < 4; ++i) {
            const char c = text_[pos_++];
            value <<= 4;
            if (c >= '0' && c <= '9') value |= unsigned(c - '0');
            else if (c >= 'a' && c <= 'f') value |= unsigned(c - 'a' + 10);
            else if (c >= 'A' && c <= 'F') value |= unsigned(c - 'A' + 10);
            else fail("bad hex digit in \\u escape");
        }
        return value;
    }

    std::string parse_string() {
        ++pos_;  // opening quote
        std::string out;
        while (true) {
            if (pos_ >= text_.size()) fail("unterminated string");
            const char c = text_[pos_++];
            if (c == '"') break;
            if (c != '\\') { out.push_back(c); continue; }
            if (pos_ >= text_.size()) fail("unterminated escape");
            const char e = text_[pos_++];
            switch (e) {
                case '"': out.push_back('"'); break;
                case '\\': out.push_back('\\'); break;
                case '/': out.push_back('/'); break;
                case 'b': out.push_back('\b'); break;
                case 'f': out.push_back('\f'); break;
                case 'n': out.push_back('\n'); break;
                case 'r': out.push_back('\r'); break;
                case 't': out.push_back('\t'); break;
                case 'u': {
                    unsigned code = parse_hex4();
                    if (code >= 0xD800 && code <= 0xDBFF && pos_ + 1 < text_.size() &&
                        text_[pos_] == '\\' && text_[pos_ + 1] == 'u') {
                        pos_ += 2;
                        const unsigned low = parse_hex4();
                        code = 0x10000 + ((code - 0xD800) << 10) + (low - 0xDC00);
                    }
                    append_utf8(out, code);
                    break;
                }
                default: fail("bad escape sequence");
            }
        }
        return out;
    }

    Json parse_bool() {
        if (text_.substr(pos_, 4) == "true") { pos_ += 4; return Json::boolean(true); }
        if (text_.substr(pos_, 5) == "false") { pos_ += 5; return Json::boolean(false); }
        fail("invalid literal");
    }

    Json parse_null() {
        if (text_.substr(pos_, 4) == "null") { pos_ += 4; return Json::null(); }
        fail("invalid literal");
    }

    Json parse_number() {
        const std::size_t start = pos_;
        if (peek() == '-') ++pos_;
        if (pos_ >= text_.size() || !std::isdigit(static_cast<unsigned char>(text_[pos_])))
            fail("invalid number");
        while (pos_ < text_.size() && std::isdigit(static_cast<unsigned char>(text_[pos_])))
            ++pos_;
        if (peek() == '.' || peek() == 'e' || peek() == 'E') {
            if (!allow_real_) fail("integer-only JSON; fractional/exponent numbers are rejected");
            if (peek() == '.') {
                ++pos_;
                while (pos_ < text_.size() && std::isdigit(static_cast<unsigned char>(text_[pos_])))
                    ++pos_;
            }
            if (peek() == 'e' || peek() == 'E') {
                ++pos_;
                if (peek() == '+' || peek() == '-') ++pos_;
                while (pos_ < text_.size() && std::isdigit(static_cast<unsigned char>(text_[pos_])))
                    ++pos_;
            }
            return Json::real_literal(parse_real(std::string(text_.substr(start, pos_ - start))),
                                      std::string(text_.substr(start, pos_ - start)));
        }
        mpz_class value;
        if (value.set_str(std::string(text_.substr(start, pos_ - start)), 10) != 0)
            fail("invalid integer literal");
        return Json::integer(std::move(value));
    }
};

void dump_string(std::string& out, const std::string& value, bool canonical) {
    static constexpr char digits[] = "0123456789abcdef";
    (void)canonical;
    // Python's json.dumps(ensure_ascii=True) escapes every non-ASCII code point
    // as \uXXXX.  Specification documents are ASCII by contract, so a byte-wise
    // escape of the UTF-8 encoding is exact for every in-contract input and is
    // the only case the canonical-hash agreement depends on.
    out.push_back('"');
    for (unsigned char c : value) {
        switch (c) {
            case '"': out += "\\\""; break;
            case '\\': out += "\\\\"; break;
            case '\b': out += "\\b"; break;
            case '\f': out += "\\f"; break;
            case '\n': out += "\\n"; break;
            case '\r': out += "\\r"; break;
            case '\t': out += "\\t"; break;
            default:
                if (c < 0x20 || c >= 0x7F) {
                    out += "\\u00";
                    out.push_back(digits[(c >> 4) & 0xf]);
                    out.push_back(digits[c & 0xf]);
                } else {
                    out.push_back(static_cast<char>(c));
                }
        }
    }
    out.push_back('"');
}

}  // namespace

Json Json::null() { return Json(); }

Json Json::boolean(bool value) {
    Json json;
    json.kind_ = Kind::Bool;
    json.bool_ = value;
    return json;
}

Json Json::integer(mpz_class value) {
    Json json;
    json.kind_ = Kind::Int;
    json.int_ = std::move(value);
    return json;
}

Json Json::integer(long long value) { return integer(mpz_class(std::to_string(value))); }

Json Json::real(mpq_class value) {
    Json json;
    json.kind_ = Kind::Real;
    json.real_ = std::move(value);
    return json;
}

Json Json::real_literal(mpq_class value, std::string text) {
    Json json;
    json.kind_ = Kind::Real;
    json.real_ = std::move(value);
    json.real_literal_ = std::move(text);
    return json;
}

Json Json::string(std::string value) {
    Json json;
    json.kind_ = Kind::String;
    json.string_ = std::move(value);
    return json;
}

Json Json::array(std::vector<Json> values) {
    Json json;
    json.kind_ = Kind::Array;
    json.array_ = std::move(values);
    return json;
}

Json Json::object(std::vector<std::pair<std::string, Json>> members) {
    Json json;
    json.kind_ = Kind::Object;
    json.object_ = std::move(members);
    return json;
}

bool Json::as_bool() const {
    if (kind_ != Kind::Bool) fail("expected a boolean");
    return bool_;
}

const mpz_class& Json::as_int() const {
    if (kind_ != Kind::Int) fail("expected an integer");
    return int_;
}

const mpq_class& Json::as_real() const {
    if (kind_ != Kind::Real) fail("expected a real number");
    return real_;
}

const std::string& Json::as_string() const {
    if (kind_ != Kind::String) fail("expected a string");
    return string_;
}

const std::vector<Json>& Json::as_array() const {
    if (kind_ != Kind::Array) fail("expected an array");
    return array_;
}

const std::vector<std::pair<std::string, Json>>& Json::members() const {
    if (kind_ != Kind::Object) fail("expected an object");
    return object_;
}

bool Json::has(std::string_view key) const { return find(key) != nullptr; }

const Json* Json::find(std::string_view key) const {
    if (kind_ != Kind::Object) return nullptr;
    for (const auto& [name, value] : object_)
        if (name == key) return &value;
    return nullptr;
}

const Json& Json::at(std::string_view key) const {
    const Json* value = find(key);
    if (!value) fail("missing field " + std::string(key));
    return *value;
}

std::string Json::canonical_dump() const {
    std::string out;
    switch (kind_) {
        case Kind::Null: out = "null"; break;
        case Kind::Bool: out = bool_ ? "true" : "false"; break;
        case Kind::Int: out = int_.get_str(); break;
        case Kind::Real: out = real_.get_str(); break;
        case Kind::String: dump_string(out, string_, true); break;
        case Kind::Array:
            out.push_back('[');
            for (std::size_t i = 0; i < array_.size(); ++i) {
                if (i) out.push_back(',');
                out += array_[i].canonical_dump();
            }
            out.push_back(']');
            break;
        case Kind::Object: {
            std::vector<const std::pair<std::string, Json>*> sorted;
            sorted.reserve(object_.size());
            for (const auto& member : object_) sorted.push_back(&member);
            std::sort(sorted.begin(), sorted.end(),
                      [](const auto* a, const auto* b) { return a->first < b->first; });
            out.push_back('{');
            for (std::size_t i = 0; i < sorted.size(); ++i) {
                if (i) out.push_back(',');
                dump_string(out, sorted[i]->first, true);
                out.push_back(':');
                out += sorted[i]->second.canonical_dump();
            }
            out.push_back('}');
            break;
        }
    }
    return out;
}

Json parse_json(std::string_view text, bool allow_real) {
    return Parser(text, allow_real).parse();
}

}  // namespace affinity_engine::detail
