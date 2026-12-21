#include "affinity_engine/detail/spec.hpp"

#include "affinity_engine/detail/sha256.hpp"

#include <algorithm>
#include <array>
#include <cstdint>
#include <limits>
#include <map>
#include <set>
#include <stdexcept>

namespace affinity_engine::detail::spec {
namespace {

[[noreturn]] void fail(const std::string& message) {
    throw std::runtime_error("spec: " + message);
}

std::uint64_t to_unsigned(const Json& value, const char* what) {
    if (!value.is_int()) fail(std::string(what) + " must be an integer");
    const mpz_class& integer = value.as_int();
    if (integer < 0 || integer > std::numeric_limits<std::uint64_t>::max())
        fail(std::string(what) + " out of range");
    return integer.get_ui();
}

unsigned to_u32(const Json& value, const char* what) {
    const auto raw = to_unsigned(value, what);
    if (raw > std::numeric_limits<unsigned>::max()) fail(std::string(what) + " out of range");
    return static_cast<unsigned>(raw);
}

int to_int(const Json& value, const char* what) {
    if (!value.is_int()) fail(std::string(what) + " must be an integer");
    const mpz_class& integer = value.as_int();
    if (integer < std::numeric_limits<int>::min() ||
        integer > std::numeric_limits<int>::max())
        fail(std::string(what) + " out of range");
    return static_cast<int>(integer.get_si());
}

bool to_bool(const Json& value, const char* what) {
    if (!value.is_bool()) fail(std::string(what) + " must be a boolean");
    return value.as_bool();
}

const std::string& to_string_field(const Json& value, const char* what) {
    if (!value.is_string()) fail(std::string(what) + " must be a string");
    return value.as_string();
}

void reject_unknown(const Json& obj, const std::set<std::string>& allowed,
                    const char* what) {
    if (!obj.is_object()) fail(std::string(what) + " must be a JSON object");
    for (const auto& [key, _] : obj.members())
        if (!allowed.count(key)) fail(std::string("unknown ") + what + " field: " + key);
}

const std::set<std::string> kSpecFields = {"spec_version", "semantics", "result_width",
                                           "result_bit",   "output_index", "a",
                                           "b",            "c"};
const std::set<std::string> kOperandFields = {"width", "signed", "bits"};
const std::set<std::string> kBitFields = {"kind", "index", "value"};
const std::set<std::string> kWordFields = {"word_version", "base", "po_map"};
const std::set<std::string> kEntryFields = {"output_index", "result_bit"};
const std::set<std::string> kAssumedFields = {"base", "picks", "raw_sha256",
                                              "cofactor_sha256"};

Operand operand_from_obj(const Json& obj, bool strict, const std::string& where) {
    if (strict) reject_unknown(obj, kOperandFields, ("operand " + where).c_str());
    if (!obj.is_object()) fail("operand must be an object");
    Operand operand;
    operand.width = to_u32(obj.at("width"), "operand width");
    operand.signed_ = to_bool(obj.at("signed"), "operand signed");
    const Json& bits = obj.at("bits");
    if (!bits.is_array() || bits.as_array().empty())
        fail("operand bits must be a nonempty array");
    for (const Json& bit : bits.as_array()) {
        if (strict) reject_unknown(bit, kBitFields, "operand bit");
        const std::string& kind = to_string_field(bit.at("kind"), "bit kind");
        BitSource source;
        if (kind == "pi") {
            source = BitSource::pi(to_int(bit.at("index"), "pi index"));
        } else if (kind == "const") {
            source = BitSource::constant(to_int(bit.at("value"), "const value"));
        } else {
            fail("unknown bit source kind " + kind);
        }
        operand.bits.push_back(source);
    }
    if (operand.bits.size() != operand.width)
        fail("operand width does not match its bit list");
    return operand;
}

}  // namespace

BitSource BitSource::pi(int index) {
    if (index < 0) fail("primary input index must be nonnegative");
    return BitSource{Kind::Pi, index, 0};
}

BitSource BitSource::constant(int value) {
    if (value != 0 && value != 1) fail("const bit value must be 0 or 1");
    return BitSource{Kind::Const, 0, value};
}

unsigned BitSource::literal() const {
    if (kind == Kind::Const) return static_cast<unsigned>(value);
    return 2u * static_cast<unsigned>(index + 1);
}

Json BitSource::obj() const {
    if (kind == Kind::Const)
        return Json::object({{"kind", Json::string("const")},
                             {"value", Json::integer(value)}});
    return Json::object(
        {{"kind", Json::string("pi")}, {"index", Json::integer(index)}});
}

Operand Operand::contiguous(unsigned width, bool is_signed, int offset) {
    if (width == 0) fail("operand width must be positive");
    Operand operand;
    operand.width = width;
    operand.signed_ = is_signed;
    for (unsigned k = 0; k < width; ++k)
        operand.bits.push_back(BitSource::pi(offset + static_cast<int>(k)));
    return operand;
}

Operand Operand::tied(unsigned width, bool is_signed, long long value) {
    if (width == 0) fail("operand width must be positive");
    Operand operand;
    operand.width = width;
    operand.signed_ = is_signed;
    for (unsigned k = 0; k < width; ++k)
        operand.bits.push_back(BitSource::constant(static_cast<int>((value >> k) & 1)));
    return operand;
}

unsigned Operand::pu_literal(unsigned bit) const {
    if (bit >= width) fail("bit outside operand width");
    return bits[bit].literal();
}

Json Operand::obj() const {
    std::vector<Json> encoded;
    encoded.reserve(bits.size());
    for (const auto& bit : bits) encoded.push_back(bit.obj());
    return Json::object({{"width", Json::integer(static_cast<long long>(width))},
                         {"signed", Json::boolean(signed_)},
                         {"bits", Json::array(std::move(encoded))}});
}

std::vector<const Operand*> InputSpec::operands() const {
    std::vector<const Operand*> out{&a, &b};
    if (c) out.push_back(&*c);
    return out;
}

bool InputSpec::any_signed() const {
    if (a.signed_ || b.signed_) return true;
    return c && c->signed_;
}

Json InputSpec::obj() const {
    std::vector<std::pair<std::string, Json>> members;
    members.emplace_back("spec_version", Json::integer(spec_version));
    members.emplace_back("semantics", Json::string(semantics));
    members.emplace_back("result_width", Json::integer(static_cast<long long>(result_width)));
    members.emplace_back("result_bit", Json::integer(static_cast<long long>(result_bit)));
    members.emplace_back("output_index", Json::integer(static_cast<long long>(output_index)));
    members.emplace_back("a", a.obj());
    members.emplace_back("b", b.obj());
    if (c) members.emplace_back("c", c->obj());
    return Json::object(std::move(members));
}

std::string InputSpec::canonical_json() const { return obj().canonical_dump(); }

std::string InputSpec::spec_sha256() const { return sha256_hex(canonical_json()); }

void InputSpec::validate(std::optional<unsigned> pi_count) const {
    if (spec_version != kSpecVersion)
        fail("unsupported spec_version " + std::to_string(spec_version));
    if (semantics != kSemanticsMod) fail("unsupported semantics " + semantics);
    for (const Operand* operand : operands())
        if (operand->bits.size() != operand->width)
            fail("operand width does not match its bit list");
    if (result_width == 0) fail("result_width must be positive");
    if (result_bit >= result_width) fail("result_bit is outside result_width");
    if (pi_count) {
        int last = -1;
        for (const Operand* operand : operands())
            for (const auto& bit : operand->bits)
                if (bit.kind == BitSource::Kind::Pi) last = std::max(last, bit.index);
        if (last >= 0 && static_cast<unsigned>(last) >= *pi_count)
            fail("primary input " + std::to_string(last) + " exceeds pi_count");
    }
}

Json PoEntry::obj() const {
    return Json::object({{"output_index", Json::integer(static_cast<long long>(output_index))},
                         {"result_bit", Json::integer(static_cast<long long>(result_bit))}});
}

bool WordSpec::is_full_word() const {
    validate();
    std::vector<unsigned> bits;
    for (const auto& entry : po_map) bits.push_back(entry.result_bit);
    std::sort(bits.begin(), bits.end());
    for (unsigned i = 0; i < bits.size(); ++i)
        if (bits[i] != i) return false;
    return bits.size() == base.result_width;
}

std::string WordSpec::claim() const { return is_full_word() ? "word" : "conjunction"; }

InputSpec WordSpec::per_bit(unsigned result_bit) const {
    for (const auto& entry : po_map)
        if (entry.result_bit == result_bit) {
            InputSpec single = base;
            single.result_bit = entry.result_bit;
            single.output_index = entry.output_index;
            return single;
        }
    fail("result_bit " + std::to_string(result_bit) + " is not in the po_map");
}

Json WordSpec::obj() const {
    std::vector<Json> encoded;
    encoded.reserve(po_map.size());
    for (const auto& entry : po_map) encoded.push_back(entry.obj());
    return Json::object({{"word_version", Json::integer(word_version)},
                         {"base", base.obj()},
                         {"po_map", Json::array(std::move(encoded))}});
}

std::string WordSpec::canonical_json() const { return obj().canonical_dump(); }

std::string WordSpec::word_sha256() const { return sha256_hex(canonical_json()); }

std::string WordSpec::operand_digest() const {
    const Json body = base.obj();
    std::vector<std::pair<std::string, Json>> kept;
    for (const auto& [key, value] : body.members())
        if (key != "result_bit" && key != "output_index" && key != "spec_version")
            kept.emplace_back(key, value);
    return sha256_hex(Json::object(std::move(kept)).canonical_dump());
}

void WordSpec::validate(std::optional<unsigned> pi_count, bool require_full) const {
    base.validate(pi_count);
    if (word_version != kWordVersion)
        fail("unsupported word_version " + std::to_string(word_version));
    if (po_map.empty()) fail("a word spec needs at least one PO entry");
    const unsigned width = base.result_width;
    std::set<unsigned> bits, outs;
    for (const auto& entry : po_map) {
        if (entry.result_bit >= width) fail("result_bit outside result width");
        if (!bits.insert(entry.result_bit).second) fail("duplicate result_bit in po_map");
        if (!outs.insert(entry.output_index).second) fail("duplicate output_index in po_map");
    }
    if (require_full)
        for (unsigned bit = 0; bit < width; ++bit)
            if (!bits.count(bit)) fail("full-word requires every result bit");
}

Json AssumedSpec::obj() const {
    std::vector<Json> encoded_picks;
    for (const auto& pick : picks) {
        std::vector<Json> entry{Json::string(pick.name),
                                Json::integer(static_cast<long long>(pick.bit)),
                                Json::integer(pick.value)};
        encoded_picks.push_back(Json::array(std::move(entry)));
    }
    return Json::object({{"base", base.obj()},
                         {"picks", Json::array(std::move(encoded_picks))},
                         {"raw_sha256", Json::string(raw_sha256)},
                         {"cofactor_sha256", Json::string(cofactor_sha256)}});
}

std::string AssumedSpec::canonical_json() const { return obj().canonical_dump(); }

std::string AssumedSpec::assumption_sha256() const {
    return sha256_hex(canonical_json());
}

void AssumedSpec::validate() const {
    if (picks.empty()) fail("an assumed spec needs at least one fixed primary input");
    const std::map<std::string, unsigned> widths = {
        {"a", base.a.width}, {"b", base.b.width},
        {"c", base.c ? base.c->width : 0}};
    std::map<int, int> forced;
    std::set<std::pair<std::string, unsigned>> seen;
    for (const auto& pick : picks) {
        const auto width = widths.find(pick.name);
        if (width == widths.end() || width->second == 0)
            fail("cannot fix " + pick.name + ": operand is absent");
        if (pick.value != 0 && pick.value != 1) fail("fixed value must be 0 or 1");
        if (pick.bit >= width->second) fail("fixed bit outside operand width");
        if (!seen.insert({pick.name, pick.bit}).second) fail("duplicate fixed assignment");
        const Operand& operand =
            pick.name == "a" ? base.a : (pick.name == "b" ? base.b : *base.c);
        const BitSource& source = operand.bits[pick.bit];
        if (source.kind != BitSource::Kind::Pi)
            fail("cannot assume " + pick.name + ": the bit is already fixed to a constant");
        auto [it, inserted] = forced.emplace(source.index, pick.value);
        if (!inserted && it->second != pick.value)
            fail("contradictory assumptions on primary input");
    }
}

Pick parse_fixed_assignment(const std::string& text) {
    std::string trimmed = text;
    while (!trimmed.empty() && std::isspace(static_cast<unsigned char>(trimmed.front())))
        trimmed.erase(trimmed.begin());
    while (!trimmed.empty() && std::isspace(static_cast<unsigned char>(trimmed.back())))
        trimmed.pop_back();
    if (trimmed.size() < 5 || trimmed[1] != ':')
        fail("malformed fixed assignment " + text);
    const char name = trimmed[0];
    if (name != 'a' && name != 'b' && name != 'c')
        fail("malformed fixed assignment " + text);
    const std::size_t equal = trimmed.find('=');
    if (equal == std::string::npos) fail("malformed fixed assignment " + text);
    const std::string bit_text = trimmed.substr(2, equal - 2);
    const std::string value_text = trimmed.substr(equal + 1);
    if (bit_text.empty() || value_text.empty()) fail("malformed fixed assignment " + text);
    for (char c : bit_text)
        if (!std::isdigit(static_cast<unsigned char>(c))) fail("malformed fixed assignment " + text);
    if (value_text != "0" && value_text != "1") fail("malformed fixed assignment " + text);
    return Pick{std::string(1, name), static_cast<unsigned>(std::stoul(bit_text)),
                value_text == "1" ? 1 : 0};
}

InputSpec input_spec_from_obj(const Json& obj, bool strict) {
    if (strict) reject_unknown(obj, kSpecFields, "input spec");
    if (!obj.is_object()) fail("input spec must be a JSON object");
    // An explicit null addend is noncanonical; refuse it before coercion.
    if (obj.has("c") && obj.at("c").is_null())
        fail("explicit null addend is noncanonical; omit the c field");
    InputSpec spec;
    spec.spec_version = to_int(obj.at("spec_version"), "spec_version");
    spec.semantics = to_string_field(obj.at("semantics"), "semantics");
    spec.result_width = to_u32(obj.at("result_width"), "result_width");
    spec.result_bit = to_u32(obj.at("result_bit"), "result_bit");
    spec.output_index = to_u32(obj.at("output_index"), "output_index");
    spec.a = operand_from_obj(obj.at("a"), strict, "a");
    spec.b = operand_from_obj(obj.at("b"), strict, "b");
    if (obj.has("c") && !obj.at("c").is_null())
        spec.c = operand_from_obj(obj.at("c"), strict, "c");
    return spec;
}

InputSpec load_input_spec(const std::string& text, bool strict) {
    InputSpec spec = input_spec_from_obj(parse_json(text), strict);
    spec.validate();
    return spec;
}

WordSpec load_word_spec(const std::string& text, bool strict) {
    const Json obj = parse_json(text);
    if (strict) {
        reject_unknown(obj, kWordFields, "word spec");
        const Json& entries = obj.at("po_map");
        if (!entries.is_array()) fail("word spec po_map must be an array");
        unsigned previous = 0;
        bool first = true;
        for (const Json& entry : entries.as_array()) {
            reject_unknown(entry, kEntryFields, "po_map entry");
            const unsigned bit = to_u32(entry.at("result_bit"), "result_bit");
            if (!first && bit < previous)
                fail("po_map must be ordered by result_bit (out-of-order map)");
            first = false;
            previous = bit;
        }
    }
    WordSpec spec;
    spec.word_version = to_int(obj.at("word_version"), "word_version");
    spec.base = input_spec_from_obj(obj.at("base"), strict);
    for (const Json& entry : obj.at("po_map").as_array())
        spec.po_map.push_back(PoEntry{to_u32(entry.at("output_index"), "output_index"),
                                      to_u32(entry.at("result_bit"), "result_bit")});
    std::stable_sort(spec.po_map.begin(), spec.po_map.end(),
                     [](const PoEntry& l, const PoEntry& r) {
                         return l.result_bit < r.result_bit;
                     });
    spec.base.result_bit = 0;
    spec.base.output_index = 0;
    spec.validate();
    return spec;
}

AssumedSpec load_assumed_spec(const std::string& text, bool strict) {
    const Json obj = parse_json(text);
    if (strict) {
        reject_unknown(obj, kAssumedFields, "assumed spec");
        if (!obj.is_object()) fail("assumed spec must be a JSON object");
    }
    AssumedSpec spec;
    spec.base = input_spec_from_obj(obj.at("base"), strict);
    for (const Json& pick : obj.at("picks").as_array()) {
        if (!pick.is_array() || pick.as_array().size() != 3)
            fail("malformed assumption pick");
        const auto& values = pick.as_array();
        spec.picks.push_back(Pick{to_string_field(values[0], "pick name"),
                                  to_u32(values[1], "pick bit"),
                                  to_int(values[2], "pick value")});
    }
    spec.raw_sha256 = to_string_field(obj.at("raw_sha256"), "raw_sha256");
    spec.cofactor_sha256 = to_string_field(obj.at("cofactor_sha256"), "cofactor_sha256");
    spec.validate();
    return spec;
}

InputSpec legacy_unsigned(unsigned a_width, unsigned b_width, unsigned product_bit,
                          unsigned output_index) {
    InputSpec spec;
    spec.a = Operand::contiguous(a_width, false, 0);
    spec.b = Operand::contiguous(b_width, false, static_cast<int>(a_width));
    spec.result_width = a_width + b_width;
    spec.result_bit = product_bit;
    spec.output_index = output_index;
    return spec;
}

InputSpec mac_unsigned(unsigned a_width, unsigned b_width, unsigned c_width,
                       unsigned result_bit, unsigned output_index) {
    if (c_width == 0) fail("addend width must be positive");
    InputSpec spec;
    spec.a = Operand::contiguous(a_width, false, 0);
    spec.b = Operand::contiguous(b_width, false, static_cast<int>(a_width));
    spec.c = Operand::contiguous(c_width, false, static_cast<int>(a_width + b_width));
    spec.result_width = std::max(a_width + b_width, c_width) + 1;
    spec.result_bit = result_bit;
    spec.output_index = output_index;
    return spec;
}

InputSpec signed_mult(unsigned a_width, unsigned b_width, bool signed_a, bool signed_b,
                      unsigned result_bit, unsigned output_index) {
    if (a_width == 0 || b_width == 0) fail("operand widths must be positive");
    InputSpec spec;
    spec.a = Operand::contiguous(a_width, signed_a, 0);
    spec.b = Operand::contiguous(b_width, signed_b, static_cast<int>(a_width));
    spec.result_width = a_width + b_width;
    spec.result_bit = result_bit;
    spec.output_index = output_index;
    return spec;
}

InputSpec mac_signed(unsigned a_width, unsigned b_width, unsigned c_width, bool signed_a,
                     bool signed_b, unsigned result_bit, unsigned output_index,
                     bool signed_c) {
    if (a_width == 0 || b_width == 0 || c_width == 0)
        fail("operand widths must be positive");
    InputSpec spec;
    spec.a = Operand::contiguous(a_width, signed_a, 0);
    spec.b = Operand::contiguous(b_width, signed_b, static_cast<int>(a_width));
    spec.c = Operand::contiguous(c_width, signed_c, static_cast<int>(a_width + b_width));
    spec.result_width = std::max(a_width + b_width, c_width) + 1;
    spec.result_bit = result_bit;
    spec.output_index = output_index;
    return spec;
}

InputSpec fixed_unsigned(unsigned a_width, unsigned b_width,
                         const std::vector<std::string>& fixed,
                         std::optional<unsigned> c_width,
                         std::optional<unsigned> result_bit, unsigned output_index,
                         const std::string& layout) {
    if (a_width == 0 || b_width == 0) fail("operand widths must be positive");
    if (c_width && *c_width == 0) fail("addend width must be positive");
    if (layout != "keep" && layout != "compact") fail("unknown layout " + layout);

    std::map<std::string, unsigned> widths = {{"a", a_width}, {"b", b_width}};
    if (c_width) widths["c"] = *c_width;
    std::map<std::pair<std::string, unsigned>, int> picks;
    for (const auto& text : fixed) {
        const Pick pick = parse_fixed_assignment(text);
        auto width = widths.find(pick.name);
        if (width == widths.end())
            fail("cannot fix " + pick.name + ": operand is absent");
        if (pick.bit >= width->second) fail("fixed bit outside operand width");
        if (!picks.emplace(std::make_pair(pick.name, pick.bit), pick.value).second)
            fail("duplicate fixed assignment");
    }
    const unsigned result_width =
        c_width ? std::max(a_width + b_width, *c_width) + 1 : a_width + b_width;
    const unsigned bit = result_bit ? *result_bit : result_width - 1;
    if (bit >= result_width) fail("result bit is outside result width");

    InputSpec spec;
    spec.result_width = result_width;
    spec.result_bit = bit;
    spec.output_index = output_index;
    auto apply = [&](Operand& operand, const std::string& name) {
        for (unsigned k = 0; k < operand.width; ++k) {
            auto it = picks.find({name, k});
            if (it != picks.end()) operand.bits[k] = BitSource::constant(it->second);
        }
    };
    if (layout == "keep") {
        spec.a = Operand::contiguous(a_width, false, 0);
        spec.b = Operand::contiguous(b_width, false, static_cast<int>(a_width));
        if (c_width)
            spec.c = Operand::contiguous(*c_width, false,
                                         static_cast<int>(a_width + b_width));
        apply(spec.a, "a");
        apply(spec.b, "b");
        if (spec.c) apply(*spec.c, "c");
        return spec;
    }
    unsigned counter = 0;
    auto compact = [&](unsigned width, const std::string& name) {
        Operand operand;
        operand.width = width;
        for (unsigned k = 0; k < width; ++k) {
            auto it = picks.find({name, k});
            if (it != picks.end()) operand.bits.push_back(BitSource::constant(it->second));
            else operand.bits.push_back(BitSource::pi(static_cast<int>(counter++)));
        }
        return operand;
    };
    spec.a = compact(a_width, "a");
    spec.b = compact(b_width, "b");
    if (c_width) spec.c = compact(*c_width, "c");
    return spec;
}

}  // namespace affinity_engine::detail::spec
