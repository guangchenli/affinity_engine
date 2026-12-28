// Internal: M5 P4 proof-source generators (see detail/emit.hpp).
#include "affinity_engine/detail/emit.hpp"

#include "affinity_engine/detail/io.hpp"
#include "affinity_engine/detail/run.hpp"
#include "affinity_engine/detail/zstd_io.hpp"

#include <algorithm>
#include <array>
#include <cctype>
#include <cstdlib>
#include <fstream>
#include <functional>
#include <iostream>
#include <limits>
#include <map>
#include <set>
#include <sstream>
#include <stdexcept>
#include <unordered_map>

namespace affinity_engine::detail::emit {

namespace {

constexpr long kAstCharCap = 250000;

[[nodiscard]] std::string join(const std::vector<std::string>& parts, const std::string& sep) {
    std::string out;
    for (std::size_t i = 0; i < parts.size(); ++i) {
        if (i) out += sep;
        out += parts[i];
    }
    return out;
}

// ``2^e`` as a decimal string (exact for e beyond the 64-bit shift range).
[[nodiscard]] std::string p2str(long e) {
    mpz_class v = mpz_class(1) << e;
    return v.get_str();
}

[[nodiscard]] std::vector<Lit> node_pins(const std::vector<Lit>& lits) {
    std::set<Lit> pins;
    for (Lit l : lits)
        if (l > 1) pins.insert(l & ~Lit{1});
    return {pins.begin(), pins.end()};
}

[[nodiscard]] long index_of(const std::vector<Lit>& pins, Lit lit) {
    for (std::size_t i = 0; i < pins.size(); ++i)
        if (pins[i] == lit) return static_cast<long>(i);
    return -1;
}

// Python ``str([(a, b), ...])`` for a list of integer pairs.
[[nodiscard]] std::string fmt_pairs(const std::vector<std::pair<Lit, Lit>>& xs) {
    std::vector<std::string> parts;
    parts.reserve(xs.size());
    for (const auto& [a, b] : xs)
        parts.push_back("(" + std::to_string(a) + ", " + std::to_string(b) + ")");
    return "[" + join(parts, ", ") + "]";
}

// Python ``re.sub('[^a-zA-Z0-9_]','_',s)`` joined with ``_`` over /tmp-relative parts.
[[nodiscard]] std::string sanitize_code(const fs::path& path) {
    fs::path resolved = fs::weakly_canonical(path);
    std::string s = resolved.string();
    const std::string tmp = "/tmp";
    if (s.rfind(tmp + "/", 0) != 0) throw std::runtime_error("path not under /tmp: " + s);
    std::vector<std::string> parts;
    std::stringstream ss(s.substr(tmp.size() + 1));
    std::string part;
    while (std::getline(ss, part, '/')) {
        std::string clean;
        for (char c : part)
            clean += (std::isalnum(static_cast<unsigned char>(c)) || c == '_') ? c : '_';
        parts.push_back(clean);
    }
    std::string out;
    for (std::size_t i = 0; i < parts.size(); ++i) {
        if (i) out += "_";
        out += parts[i];
    }
    return out;
}

[[nodiscard]] std::map<Lit, mpz_class> linear_map(
    const std::vector<std::pair<Lit, mpz_class>>& terms) {
    std::map<Lit, mpz_class> t;
    for (const auto& [l, c] : terms) {
        if (l == 1 || l == -1)
            t[-1] += c;
        else if (l & 1) {
            t[-1] += c;
            t[l ^ 1] -= c;
        } else if (l) {
            t[l] += c;
        }
    }
    for (auto it = t.begin(); it != t.end();)
        it = (it->second == 0) ? t.erase(it) : std::next(it);
    return t;
}

// ---- emit_booth_math.ast ----------------------------------------------------
struct AstPair {
    std::string expr;
    std::string denot;
};

long ast_len(unsigned n, const std::vector<aig::Pair>& gates, const std::vector<Lit>& pins, Lit l,
             std::unordered_map<Lit, long>& memo, bool denot) {
    if (auto it = memo.find(l); it != memo.end()) return it->second;
    long v;
    if (l == 0) {
        v = denot ? 5 : 3;
    } else if (l == 1) {
        v = denot ? 4 : 10;
    } else if (long j = index_of(pins, l); j >= 0) {
        v = static_cast<long>(denot ? ("(F.denote i " + std::to_string(l) + ")").size()
                                    : ("(.arg " + std::to_string(j) + ")").size());
    } else if (long j = index_of(pins, l ^ 1); j >= 0) {
        v = static_cast<long>(denot ? ("(!F.denote i " + std::to_string(l ^ 1) + ")").size()
                                    : ("(.invArg " + std::to_string(j) + ")").size());
    } else if (l & 1) {
        v = (denot ? 2 : 6) + ast_len(n, gates, pins, l ^ 1, memo, denot) + 1;
    } else {
        if ((l >> 1) <= n) throw std::runtime_error("Incomplete local cut");
        const aig::Pair& g = gates.at((l >> 1) - n - 1);
        long kid = ast_len(n, gates, pins, g[0], memo, denot) + ast_len(n, gates, pins, g[1], memo, denot);
        v = kid + (denot ? 6 : 8);
    }
    memo[l] = v;
    return v;
}

std::string shared_ast(unsigned n, const std::vector<aig::Pair>& gates, const std::vector<Lit>& pins,
                       Lit l, bool denot) {
    std::vector<std::array<std::string, 3>> bindings;
    std::unordered_map<Lit, std::string> memo;
    const std::string ty = denot ? "Bool" : "Expr";
    std::function<std::string(Lit)> ref = [&](Lit x) -> std::string {
        if (auto it = memo.find(x); it != memo.end()) return it->second;
        std::string r;
        if (x == 0) {
            r = denot ? "false" : ".ff";
        } else if (x == 1) {
            r = denot ? "true" : "(.neg .ff)";
        } else if (long j = index_of(pins, x); j >= 0) {
            r = denot ? "(F.denote i " + std::to_string(x) + ")" : "(.arg " + std::to_string(j) + ")";
        } else if (long j = index_of(pins, x ^ 1); j >= 0) {
            r = denot ? "(!F.denote i " + std::to_string(x ^ 1) + ")"
                      : "(.invArg " + std::to_string(j) + ")";
        } else if (x & 1) {
            r = denot ? "(!" + ref(x ^ 1) + ")" : "(.neg " + ref(x ^ 1) + ")";
        } else {
            if ((x >> 1) <= n) throw std::runtime_error("Incomplete local cut");
            const aig::Pair& g = gates.at((x >> 1) - n - 1);
            std::string ca = ref(g[0]);
            std::string cb = ref(g[1]);
            std::string name = (denot ? "b" : "e") + std::to_string(x);
            bindings.push_back({name, ca, cb});
            memo[x] = name;
            return name;
        }
        memo[x] = r;
        return r;
    };
    std::string root = ref(l);
    if (bindings.empty()) return root;
    std::string body;
    for (const auto& b : bindings)
        body += "let " + b[0] + " : " + ty + " := (" +
                (denot ? b[1] + " && " + b[2] : ".and " + b[1] + " " + b[2]) + "); ";
    return "(" + body + root + ")";
}

AstPair ast_pair(unsigned n, const std::vector<aig::Pair>& gates, const std::vector<Lit>& pins, Lit l,
                 long* budget, std::unordered_map<Lit, AstPair>* memo) {
    if (budget) {
        if (--*budget < 0) throw std::runtime_error("Local expression exceeds the expansion budget");
    }
    if (l == 0) return {".ff", "false"};
    if (l == 1) return {"(.neg .ff)", "true"};
    if (long j = index_of(pins, l); j >= 0)
        return {"(.arg " + std::to_string(j) + ")", "(F.denote i " + std::to_string(l) + ")"};
    if (long j = index_of(pins, l ^ 1); j >= 0)
        return {"(.invArg " + std::to_string(j) + ")", "(!F.denote i " + std::to_string(l ^ 1) + ")"};
    if (l & 1) {
        AstPair c = ast_pair(n, gates, pins, l ^ 1, budget, memo);
        return {"(.neg " + c.expr + ")", "(!" + c.denot + ")"};
    }
    if (memo) {
        if (auto it = memo->find(l); it != memo->end()) return it->second;
    }
    if ((l >> 1) <= n) throw std::runtime_error("Incomplete local cut");
    const aig::Pair& g = gates.at((l >> 1) - n - 1);
    AstPair x = ast_pair(n, gates, pins, g[0], budget, memo);
    AstPair y = ast_pair(n, gates, pins, g[1], budget, memo);
    AstPair r{"(.and " + x.expr + " " + y.expr + ")", "(" + x.denot + " && " + y.denot + ")"};
    if (static_cast<long>(r.expr.size()) > kAstCharCap)
        throw std::runtime_error("Local expression exceeds the size cap");
    if (memo) (*memo)[l] = r;
    return r;
}

}  // namespace

// ---- module_prefix ----------------------------------------------------------
std::string module_name(const std::string& name, const std::string& prefix) {
    return prefix.empty() ? name : prefix + "." + name;
}
std::string namespace_name(const std::string& name, const std::string& prefix) {
    return "AffinityEngine." + module_name(name, prefix);
}
fs::path prefixed_dir(const fs::path& root, const std::string& prefix) {
    fs::path d = root;
    if (!prefix.empty()) {
        std::stringstream ss(prefix);
        std::string part;
        while (std::getline(ss, part, '.')) d /= part;
    }
    fs::create_directories(d);
    return d;
}
fs::path dest(const fs::path& root, const std::string& name, const std::string& prefix) {
    return prefixed_dir(root, prefix) / (name + ".lean");
}
std::string validated_prefix(const std::string& prefix) {
    if (prefix.empty()) return "";
    auto ident = [](const std::string& s) {
        if (s.empty()) return false;
        if (!(std::isalpha(static_cast<unsigned char>(s[0])) || s[0] == '_')) return false;
        for (char c : s)
            if (!(std::isalnum(static_cast<unsigned char>(c)) || c == '_')) return false;
        return true;
    };
    std::stringstream ss(prefix);
    std::string part;
    while (std::getline(ss, part, '.'))
        if (!ident(part))
            throw std::runtime_error("--module-prefix must be dot-separated Lean identifiers");
    return prefix;
}

// ---- ast / arrays -----------------------------------------------------------
AstText ast_text(unsigned n, const std::vector<aig::Pair>& gates, const std::vector<Lit>& pins,
                 Lit lit, std::optional<long> budget) {
    if (!budget) {
        std::unordered_map<Lit, long> len_memo;
        if (ast_len(n, gates, pins, lit, len_memo, false) > kAstCharCap)
            return {shared_ast(n, gates, pins, lit, false), shared_ast(n, gates, pins, lit, true)};
    }
    long b = budget ? *budget : 0;
    std::unordered_map<Lit, AstPair> memo;
    AstPair r = ast_pair(n, gates, pins, lit, budget ? &b : nullptr, &memo);
    return {r.expr, r.denot};
}
std::string array_text(const std::vector<Lit>& xs) {
    std::vector<std::string> parts;
    parts.reserve(xs.size());
    for (Lit x : xs) parts.push_back(std::to_string(x));
    return "#[" + join(parts, ", ") + "]";
}
std::string list_text(const std::vector<Lit>& xs) {
    std::vector<std::string> parts;
    for (Lit x : xs) parts.push_back(std::to_string(x));
    return "[" + join(parts, ", ") + "]";
}

// ---- leaf_name --------------------------------------------------------------
std::string leaf_name(const fs::path& folder) {
    fs::path resolved = fs::weakly_canonical(folder);
    std::string s = resolved.string();
    const std::string tmp = "/tmp";
    if (s.rfind(tmp + "/", 0) != 0) throw std::runtime_error("path is not under /tmp: " + s);
    std::string rel = s.substr(tmp.size() + 1);
    std::vector<std::string> parts;
    std::stringstream ss(rel);
    std::string part;
    while (std::getline(ss, part, '/')) {
        std::string clean;
        for (char c : part)
            clean += (std::isalnum(static_cast<unsigned char>(c)) || c == '_') ? c : '_';
        parts.push_back(clean);
    }
    return "Run_" + join(parts, "_");
}

// ---- screen_rup -------------------------------------------------------------
namespace {
thread_local const run::RunControl* active_rup_control = nullptr;

void rup_checkpoint() {
    if (const int stop = run::poll(active_rup_control); stop != 0)
        throw RupCheckStopped{stop};
}
}  // namespace

RupControlScope::RupControlScope(const run::RunControl* control) : previous_(active_rup_control) {
    active_rup_control = control;
}
RupControlScope::~RupControlScope() { active_rup_control = previous_; }

namespace {
[[nodiscard]] bool units_conflict(const std::set<long>& candidate, const std::vector<long>& hints,
                                  const std::map<long, std::set<long>>& db) {
    rup_checkpoint();
    std::set<long> assumed;
    std::size_t steps = 0;
    for (long v : candidate) {
        if ((steps++ & 63) == 0) rup_checkpoint();
        assumed.insert(-v);
    }
    for (long v : assumed)
        if (assumed.count(-v)) return true;
    for (long hint : hints) {
        rup_checkpoint();
        if (hint <= 0 || !db.count(hint)) return false;
        const std::set<long>& clause = db.at(hint);
        for (long v : assumed)
            if (clause.count(v)) return false;
        std::set<long> left;
        steps = 0;
        for (long v : clause) {
            if ((steps++ & 63) == 0) rup_checkpoint();
            if (!assumed.count(-v)) left.insert(v);
        }
        if (left.empty()) return true;
        if (left.size() != 1) return false;
        assumed.insert(*left.begin());
    }
    return false;
}
}  // namespace

bool screen_rup_check(const fs::path& cnf, std::string_view proof) {
    rup_checkpoint();
    std::map<long, std::set<long>> db;
    {
        std::ifstream src(cnf);
        if (!src) throw std::runtime_error("cannot read CNF " + cnf.string());
        std::vector<long> clauses;
        bool have_header = false;
        long maxvar = 0, count = 0;
        std::string line;
        while (std::getline(src, line)) {
            rup_checkpoint();
            std::istringstream ss(line);
            std::string first;
            if (!(ss >> first)) continue;
            if (first == "c") continue;
            if (first == "p") {
                std::string kind, m, c, extra;
                if (!(ss >> kind >> m >> c) || kind != "cnf" || have_header) return false;
                if (ss >> extra) return false;
                maxvar = std::stol(m);
                count = std::stol(c);
                have_header = true;
                if (std::min(maxvar, count) < 0) return false;
                continue;
            }
            std::istringstream ns(line);
            long n;
            std::size_t steps = 0;
            while (ns >> n) {
                if ((steps++ & 63) == 0) rup_checkpoint();
                if (n == 0) {
                    db[static_cast<long>(db.size()) + 1] = {clauses.begin(), clauses.end()};
                    clauses.clear();
                } else if (!have_header || n < -maxvar || n > maxvar) {
                    return false;
                } else {
                    clauses.push_back(n);
                }
            }
        }
        if (!clauses.empty() || static_cast<long>(db.size()) != count) return false;
        for (auto& [k, v] : db) {
            rup_checkpoint();
            if (v.empty()) return true;
        }
    }
    long last = static_cast<long>(db.size());
    std::stringstream ps{std::string(proof)};
    std::string line;
    while (std::getline(ps, line)) {
        rup_checkpoint();
        std::istringstream ss(line);
        std::vector<std::string> tok;
        std::string t;
        std::size_t steps = 0;
        while (ss >> t) {
            if ((steps++ & 63) == 0) rup_checkpoint();
            tok.push_back(t);
        }
        if (tok.empty() || tok[0] == "c") continue;
        long cid = std::stol(tok[0]);
        if (tok.size() < 2 || tok.back() != "0") return false;
        if (tok[1] == "d") {
            for (std::size_t i = 2; i + 1 < tok.size(); ++i) {
                if ((i & 63) == 0) rup_checkpoint();
                db.erase(std::stol(tok[i]));
            }
            continue;
        }
        std::vector<long> nums;
        for (std::size_t i = 1; i < tok.size(); ++i) {
            if ((i & 63) == 0) rup_checkpoint();
            nums.push_back(std::stol(tok[i]));
        }
        auto it0 = std::find(nums.begin(), nums.end(), 0L);
        // Both the clause and its hints must have a terminator. Every
        // literal admitted to the database must have a representable negation.
        if (it0 == nums.end() || it0 + 1 == nums.end()) return false;
        if (std::find(nums.begin(), it0, std::numeric_limits<long>::min()) != it0)
            return false;
        rup_checkpoint();
        std::set<long> candidate(nums.begin(), it0);
        std::vector<long> hints(it0 + 1, nums.end() - 1);
        if (cid <= last || !units_conflict(candidate, hints, db)) return false;
        if (candidate.empty()) {
            rup_checkpoint();
            return true;
        }
        db[cid] = candidate;
        last = cid;
    }
    rup_checkpoint();
    return false;
}

// ---- read_route -------------------------------------------------------------
namespace {
[[nodiscard]] std::string state_key(const Json& state) {
    std::string key = std::to_string(state.at("cut").as_int().get_si()) + "," +
                      std::to_string(state.at("width").as_int().get_si()) + "," +
                      state.at("offset").as_int().get_str() + ",[";
    bool first = true;
    for (const Json& term : state.at("terms").as_array()) {
        if (!first) key += ";";
        first = false;
        key += "(" + std::to_string(term.as_array()[0].as_int().get_si()) + "," +
               term.as_array()[1].as_int().get_str() + ")";
    }
    return key + "]";
}
const std::string kZeroKey = "0,0,0,[]";
}  // namespace

Route read_route(const fs::path& evidence) {
    Route route;
    Json terminal_index = parse_json(read_file(evidence / "terminal" / "result.json"), true);
    const Json* chosen = nullptr;
    for (const Json& item : terminal_index.at("attempts").as_array())
        if (item.at("status").as_string() == "rup_checked") {
            chosen = &item;
            break;
        }
    if (!chosen) throw std::runtime_error("no rup_checked terminal attempt");
    route.terminal = *chosen;

    std::map<std::string, RouteStep> parents;
    Json edge_index = parse_json(read_file(evidence / "edges" / "index.json"), true);
    for (const Json& edge : edge_index.at("attempts").as_array()) {
        if (edge.at("status").as_string() != "screened") continue;
        parents[state_key(edge.at("target"))] =
            RouteStep{edge.at("base"), edge.at("target"),
                      evidence / "edges" / edge.at("path").as_string(), false};
    }
    Json tail_index = parse_json(read_file(evidence / "tail" / "index.json"), true);
    for (const Json& edge : tail_index.at("refinements_and_tail_edges").as_array()) {
        if (edge.at("status").as_string() != "screened") continue;
        RouteStep step;
        if (edge.find("dest")) {
            fs::path p = edge.at("path").as_string();
            step = RouteStep{edge.at("source"), edge.at("dest"), evidence / "tail" / p.filename(), false};
        } else {
            step = RouteStep{edge.at("src"), edge.at("dst"),
                             evidence / "endpoint" / edge.at("path").as_string(), true};
        }
        parents[state_key(step.target)] = step;
    }

    std::string current = state_key(route.terminal.at("candidate"));
    std::vector<RouteStep> steps;
    while (current != kZeroKey) {
        auto it = parents.find(current);
        if (it == parents.end())
            throw std::runtime_error("missing checked path to carry state " + current);
        const RouteStep& step = it->second;
        if (step.source.at("cut").as_int().get_si() >= step.target.at("cut").as_int().get_si())
            throw std::runtime_error("missing checked path to carry state " + current);
        steps.push_back(step);
        current = state_key(step.source);
    }
    std::reverse(steps.begin(), steps.end());
    route.steps = std::move(steps);
    return route;
}

// ---- emit_screened_lrat -----------------------------------------------------
namespace {
[[nodiscard]] long json_root_or_neg(const Json& receipt) {
    if (const Json* r = receipt.find("root"); r && !r->is_null()) return r->as_int().get_si();
    if (const Json* q = receipt.find("query"); q && q->is_object())
        if (const Json* r = q->find("root"); r && !r->is_null()) return r->as_int().get_si();
    return -1;
}

void ensure_lrat(const fs::path& folder) {
    fs::path l = folder / "proof.lrat";
    if (fs::exists(l)) return;
    // M5 deps phase3: in-process libzstd (was `zstd -dc <proof.lrat.zst> > <proof.lrat>`).
    if (!decompress_zst(folder / "proof.lrat.zst", l))
        throw std::runtime_error("zstd failed for " + folder.string());
}

std::string aig_hex_bytes(const fs::path& hex_path) {
    std::string hex = read_file(hex_path);
    std::string bytes;
    for (std::size_t i = 0; i + 1 < hex.size(); i += 2)
        bytes.push_back(static_cast<char>(std::stoi(hex.substr(i, 2), nullptr, 16)));
    return bytes;
}
}  // namespace

std::optional<fs::path> emit_screened_lrat_artifact(const fs::path& folder, const fs::path& out,
                                                    const fs::path& raw, const std::string& prefix) {
    Json receipt = parse_json(read_file(folder / "receipt.json"), true);
    if (receipt.at("status").as_string() != "rup_checked") return std::nullopt;
    const std::string name = leaf_name(folder);
    const std::string ns = namespace_name(name, prefix);
    fs::path src = dest(out, name, prefix);

    if (receipt.find("cofactor_split")) {
        const Json& query = receipt.at("query");
        long root = query.at("root").as_int().get_si();
        const Json& roots = receipt.at("cofactor_split").at("roots");
        std::map<std::string, std::string> modules;
        for (const char* label : {"zero", "one", "cover"}) {
            fs::path leaf = folder / "cofactors" / label;
            Json branch = parse_json(read_file(leaf / "receipt.json"), true);
            if (branch.at("root").as_int().get_si() != roots.at(label).as_int().get_si() ||
                branch.at("status").as_string() != "rup_checked")
                throw std::runtime_error(std::string("Missing checked cofactor premise ") + label);
            auto p = emit_screened_lrat_artifact(leaf, out, raw, prefix);
            if (!p) throw std::runtime_error("missing checked cofactor premise");
            modules[label] = p->stem().string();
        }
        auto g = aig::Aig::parse(aig_hex_bytes(folder / "cofactors" / "cover" / "graph.hex"));
        unsigned n = g.input_count;
        std::vector<Lit> pins;
        for (long lit : {root, roots.at("zero").as_int().get_si(), roots.at("one").as_int().get_si()})
            if (lit > 1) pins.push_back(lit & ~Lit{1});
        std::sort(pins.begin(), pins.end());
        pins.erase(std::unique(pins.begin(), pins.end()), pins.end());
        AstText cover = ast_text(n, g.ands, pins, roots.at("cover").as_int().get_si(), std::optional<long>{64});
        std::ostringstream s;
        for (const char* label : {"zero", "one", "cover"})
            s << "import " << module_name(modules[label], prefix) << "\n";
        auto ref = [&](const std::string& lbl) { return module_name(modules.at(lbl), prefix); };
        s << "open PacSat AffinityEngine.Original AffinityEngine.FreeCutTruth\n"
          << "namespace " << ns << "\n"
          << "set_option maxHeartbeats 0\n"
          << "set_option maxRecDepth 100000\n"
          << "opaque original : Aig := fromFile (include_str \"" << raw.string() << "\") #[] #[]\n"
          << "opaque graph : Aig := fromFile (include_str \"" << (folder / "graph.hex").string()
          << "\") #[] #[]\n"
          << "abbrev G := AffinityEngine." << ref("cover") << ".graph\n"
          << "private def pins : Array Nat := " << array_text(pins) << "\n"
          << "private def body : Expr := " << cover.expr << "\n"
          << "theorem extendsRaw : prefixCheck original graph = true := by native_decide\n"
          << "theorem rootFalse (i : Nat → Bool) : graph.denote i " << root << " = false := by\n"
          << "  rw [prefixDenote (show prefixCheck graph G = true by native_decide) i " << root
          << " (by native_decide)]\n"
          << "  have zeroFalse : G.denote i " << roots.at("zero").as_int().get_si() << " = false :=\n"
          << "    (prefixDenote (show prefixCheck AffinityEngine." << ref("zero")
          << ".graph G = true by native_decide)\n"
          << "      i " << roots.at("zero").as_int().get_si()
          << " (by native_decide)).symm.trans (AffinityEngine." << ref("zero") << ".rootFalse i)\n"
          << "  have oneFalse : G.denote i " << roots.at("one").as_int().get_si() << " = false :=\n"
          << "    (prefixDenote (show prefixCheck AffinityEngine." << ref("one")
          << ".graph G = true by native_decide)\n"
          << "      i " << roots.at("one").as_int().get_si()
          << " (by native_decide)).symm.trans (AffinityEngine." << ref("one") << ".rootFalse i)\n"
          << "  have h := verifySound G pins i body " << roots.at("cover").as_int().get_si()
          << " (by native_decide)\n"
          << "  rw [AffinityEngine." << ref("cover") << ".rootFalse i] at h\n"
          << "  cases p : G.denote i " << root << " <;>\n"
          << "    simp_all [body, pins, Expr.eval, Aig.denote_zero, Aig.denote_one]\n"
          << "#print axioms rootFalse\n"
          << "end " << ns << "\n";
        write_file(src, s.str());
        return src;
    }

    ensure_lrat(folder);
    fs::path l = folder / "proof.lrat";
    long root = json_root_or_neg(receipt);
    if (root < 0) throw std::runtime_error("Missing root: " + folder.string());
    std::ostringstream s;
    s << "import TseitinLast\n"
      << "import FreeCutTruth\n"
      << "open PacSat AffinityEngine.Original AffinityEngine.FreeCutTruth AffinityEngine.Tseitin "
         "AffinityEngine.CertifiedLRAT\n"
      << "namespace " << ns << "\n"
      << "set_option maxHeartbeats 0\n"
      << "set_option maxRecDepth 100000\n"
      << "opaque original : Aig := fromFile (include_str \"" << raw.string() << "\") #[] #[]\n"
      << "opaque graph : Aig := fromFile (include_str \"" << (folder / "graph.hex").string()
      << "\") #[] #[]\n"
      << "private def C := include_str \"" << (folder / "mismatch.cnf").string() << "\"\n"
      << "private def P := include_str \"" << l.string() << "\"\n"
      << "private def ns := readNodes (include_str \"" << (folder / "nodes").string() << "\")\n"
      << "theorem extendsRaw : prefixCheck original graph = true := by native_decide\n"
      << "theorem rootFalse (i : Nat → Bool) : graph.denote i " << root << " = false :=\n"
      << "  parsedUnsat_root_false_last graph (by native_decide) " << root
      << " (by native_decide) ns\n"
      << "    (by\n"
      << "      have H : ns.all (fun k => decide (k < graph.ands.size)) = true := by native_decide\n"
      << "      simpa [List.all_eq_true] using H)\n"
      << "    C (by native_decide) (exactCheck_sound _ P.toUTF8 (by native_decide)) i\n"
      << "#print axioms rootFalse\n"
      << "end " << ns << "\n";
    write_file(src, s.str());
    return src;
}

// ---- emit_pack_replay -------------------------------------------------------
std::string emit_pack_replay(unsigned n, const std::vector<aig::Pair>& gates,
                             const std::vector<std::array<Lit, 6>>& steps, const std::string& start,
                             const std::string& finish, const std::string& graph,
                             const std::string& lemma) {
    std::vector<std::string> rows;
    for (const auto& step : steps) {
        Lit column = step[0], a = step[1], b = step[2], c = step[3], total = step[4], carry = step[5];
        std::vector<Lit> pins = node_pins({a, b, c});
        auto equation = linear_map({{a, 1}, {b, 1}, {c, 1}, {total, -1}, {carry, -2}});
        std::vector<std::string> terms;
        for (const auto& [lit, coef] : equation) {
            if (lit == -1)
                terms.push_back("⟨0, " + coef.get_str() + ", .ff⟩");
            else
                terms.push_back("⟨" + std::to_string(lit) + ", " + coef.get_str() + ", " +
                                ast_text(n, gates, pins, lit).expr + "⟩");
        }
        rows.push_back("(" + ("-" + p2str(column)) + ", ⟨" + array_text(pins) + ", [" +
                       join(terms, ", ") + "]⟩)");
    }
    return "\nprivate def packRelations : List (Int × AffinityEngine.AffineCertificate.Rel) := [\n  " +
           join(rows, ",\n  ") + "\n]\nprivate theorem " + lemma +
           " (i : Nat → Bool) : total " + graph + " i " + start + " = total " + graph + " i " +
           finish + " := by\n"
           "  have H := AffinityEngine.AffineCertificate.traceSound " + graph + " i\n"
           "    (wpLinear " + start + ") (normal (wpLinear " + finish + ")) packRelations\n"
           "    (by native_decide) (by native_decide)\n"
           "  rw [evalNormal,wpSound,wpSound] at H\n"
           "  exact Int.ofNat_inj.mp H\n";
}

// ---- emit_weighted_chain ----------------------------------------------------
void emit_weighted_chain(const fs::path& evidence, const fs::path& out,
                         const std::string& frontier_module, const std::string& bridge_module,
                         const std::string& terminal_module, const std::string& prefix) {
    const fs::path E = fs::weakly_canonical(evidence);
    const Route route = read_route(E);
    const Json& tail = route.terminal;
    const long high = tail.at("candidate").at("cut").as_int().get_si();
    const std::string oname = namespace_name(out.filename().stem().string(), prefix);
    const std::string front = module_name(frontier_module, prefix);
    const std::string term = namespace_name(terminal_module, prefix);
    const long n = tail.at("orig").as_int().get_si();
    const Json spec = parse_json(read_file(E / "frontier" / "summary.json"), true);
    const long target = spec.at("product_bit").as_int().get_si();
    const long order = spec.at("output_index").as_int().get_si();

    std::vector<std::string> modules = {front, module_name(terminal_module, prefix)};
    std::vector<std::string> names;
    for (const RouteStep& step : route.steps) {
        std::string stem;
        if (step.bridge) {
            std::string fname = step.folder.filename().string();
            std::replace(fname.begin(), fname.end(), '-', '_');
            stem = bridge_module + "_" + fname;
        } else {
            stem = "CheckedEdge_" + sanitize_code(step.folder);
        }
        const std::string name = module_name(stem, prefix);
        modules.push_back(name);
        names.push_back("AffinityEngine." + name);
    }
    std::vector<std::string> uniq;
    for (const std::string& m : modules)
        if (std::find(uniq.begin(), uniq.end(), m) == uniq.end()) uniq.push_back(m);

    std::ostringstream s;
    for (const std::string& m : uniq) s << "import " << m << "\n";
    s << "\nopen PacSat AffinityEngine.Original AffinityEngine.FreeCutTruth AffinityEngine.WeightedTraceGeneric\n"
      << "open AffinityEngine.CarryArithmetic AffinityEngine.LinearTrace AffinityEngine.SearchArithmetic\n"
      << "namespace " << oname << "\n"
      << "set_option maxHeartbeats 0\n"
      << "set_option maxRecDepth 75000\n"
      << "abbrev F := AffinityEngine." << front << ".F\n"
      << "abbrev source := " << term << ".source\n\n";
    if (!route.steps.empty()) {
        const std::string first = names.front();
        const std::string last = names.back();
        s << "\nprivate theorem atCarry (i : Nat → Bool) :\n    " << last << "."
          << (route.steps.back().bridge ? ("s" + std::to_string(high)) : "upperResult") << " i := by\n"
          << "  have h0 : " << first << ".lowerInput i := by\n"
          << "    simp [" << first << ".lowerInput, InCarry, " << first << ".srcTerms, " << first
          << ".srcLin,\n      total,eval,valuation]\n";
        for (std::size_t index = 0; index < route.steps.size(); ++index) {
            const RouteStep& step = route.steps[index];
            const long src = step.source.at("cut").as_int().get_si();
            const long dst = step.target.at("cut").as_int().get_si();
            if (step.bridge) {
                std::vector<long> args = {src};
                std::size_t prev = index;
                while (route.steps[prev].source.at("width").as_int().get_si()) {
                    --prev;
                    args.push_back(route.steps[prev].source.at("cut").as_int().get_si());
                }
                std::vector<std::string> call;
                for (auto it = args.rbegin(); it != args.rend(); ++it) call.push_back("h" + std::to_string(*it));
                s << "  have h" << dst << " := " << names[index] << ".compose i " << join(call, " ") << "\n";
            } else {
                s << "  have h" << dst << " := " << names[index] << ".follows i h" << src << "\n";
            }
        }
        s << "  exact h" << high << "\n";
    }
    s << "\nprivate theorem graphPrefix : prefixCheck F " << term << ".G = true := by native_decide\n\n"
      << "private theorem terminalPremise (i : Nat → Bool) :\n"
      << "    Int.ofNat (total " << term << ".G i " << term << ".lowTokens / " << p2str(high) << ") =\n"
      << "    eval (valuation " << term << ".G i) " << term << ".carryLin := by\n";
    if (route.steps.empty()) {
        s << "  simp [" << term << ".lowTokens, " << term << ".carryLin, total, eval, valuation]\n";
    } else {
        const std::string last = names.back();
        const std::string tms = route.steps.back().bridge ? ("terms" + std::to_string(high)) : "dstTerms";
        const std::string lin = route.steps.back().bridge ? ("lin" + std::to_string(high)) : "dstLin";
        s << "  have H := atCarry i\n"
          << "  change InCarry (Int.ofNat (total F i " << last << "." << tms << " / " << p2str(high)
          << "))\n    (eval (valuation F i) " << last << "." << lin << ") 0 at H\n"
          << "  have h : Int.ofNat (total F i " << last << "." << tms << " / " << p2str(high)
          << ") =\n      eval (valuation F i) " << last << "." << lin
          << " := le_antisymm (by simpa only [add_zero] using H.2) H.1\n"
          << "  have t := totalPrefix F " << term << ".G graphPrefix i " << last << "." << tms
          << " (by native_decide)\n"
          << "  have r := affinePrefix F " << term << ".G graphPrefix i " << last << "." << lin
          << " (by native_decide)\n"
          << "  change Int.ofNat (total " << term << ".G i " << last << "." << tms << " / "
          << p2str(high) << ") =\n    eval (valuation " << term << ".G i) " << last << "." << lin
          << "\n  rw [← t,← r]\n  exact h\n";
    }
    s << "\n\ntheorem bitProof (i : Nat → Bool) :\n"
      << "    total F i AffinityEngine." << front << ".frontier / " << p2str(target) << " % 2 =\n"
      << "    bitN (source.denote i " << n << ") := by\n"
      << "  have t := totalPrefix F " << term << ".G graphPrefix i AffinityEngine." << front
      << ".frontier (by native_decide)\n  rw [t]\n  exact " << term << ".closedFromCarry i (terminalPremise i)\n\n"
      << "theorem retained (i : Nat → Bool) :\n"
      << "    (source.outputs[" << order << "]?).map (source.denote i) =\n"
      << "    some (decide (total F i AffinityEngine." << front << ".frontier / " << p2str(target)
      << " % 2 = 1)) := by\n"
      << "  rw [show source.outputs[" << order << "]? = some " << n << " by native_decide]\n"
      << "  change some (source.denote i " << n << ") = _\n  apply congrArg some\n"
      << "  have B := congrArg (fun v : Nat => decide (v = 1)) (bitProof i)\n"
      << "  have E : source.denote i " << n << " = decide (bitN (source.denote i " << n << ") = 1) := by\n"
      << "    cases source.denote i " << n << " <;> decide\n  exact E.trans B.symm\n\n"
      << "#print axioms retained\nend " << oname << "\n";
    write_file(out, s.str());
}

// ---- emit_terminal_bound ----------------------------------------------------
namespace {
void remove_pair(std::vector<std::pair<Lit, Lit>>& xs, const std::pair<Lit, Lit>& value) {
    for (auto it = xs.begin(); it != xs.end(); ++it)
        if (*it == value) {
            xs.erase(it);
            return;
        }
}
}  // namespace

void emit_terminal_bound(const fs::path& result, const fs::path& frontier,
                         const std::string& cnf_module, const fs::path& out,
                         const std::string& prefix) {
    Json r = parse_json(read_file(result / "receipt.json"), true);
    if (r.at("status").as_string() != "rup_checked")
        throw std::runtime_error("terminal receipt is not rup_checked");
    Json F = parse_json(read_file(frontier), true);
    std::vector<std::pair<Lit, Lit>> low, mid, whole;
    const long cut = r.at("candidate").at("cut").as_int().get_si();
    const long d = r.at("window_width").as_int().get_si() - 1;
    const std::string M = p2str(d + 1);
    for (const Json& col : F.at("after").as_array()) {
        const long j = col.as_array()[0].as_int().get_si();
        const long l = col.as_array()[1].as_int().get_si();
        const long m = col.as_array()[2].as_int().get_si();
        for (long t = 0; t < m; ++t) {
            whole.push_back({j, l});
            (j < cut ? low : mid).push_back({j < cut ? j : j - cut, l});
        }
    }
    const std::string bytes = aig_hex_bytes(result / "graph.hex");
    write_file(result / "terminal.aig", bytes);
    const aig::Aig graph = aig::Aig::parse(bytes);
    const unsigned n = graph.input_count;
    const long src = r.at("orig").as_int().get_si();
    const long target = r.at("expected").as_int().get_si();
    const long bad = r.at("root").as_int().get_si();
    aig::Builder b(n);
    b.set_gates_with_canon(graph.ands);
    const aig::Lit h1 = b.land(src, target ^ 1);
    const aig::Lit h2 = b.land(src ^ 1, target);
    if (b.lor(h1, h2) != static_cast<aig::Lit>(bad) || b.gates() != graph.ands)
        throw std::runtime_error("terminal graph does not encode src XOR target");

    std::vector<std::pair<Lit, Lit>> active, ps;
    for (const Json& t : r.at("normalized_terms").as_array())
        active.push_back({t.as_array()[0].as_int().get_si(), t.as_array()[1].as_int().get_si()});
    ps = active;
    std::vector<std::array<Lit, 6>> pack_steps;
    for (const Json& st : r.at("pack_trace").as_array()) {
        const Lit w = st.as_array()[0].as_int().get_si();
        const Lit l = st.as_array()[1].as_int().get_si();
        const Lit m = st.as_array()[2].as_int().get_si();
        const Lit c = st.as_array()[3].as_int().get_si();
        const Lit s = st.as_array()[4].as_int().get_si();
        const Lit k = st.as_array()[5].as_int().get_si();
        for (Lit u : {l, m, c})
            if (u) remove_pair(active, {w, u});
        active.insert(active.begin(), std::pair<Lit, Lit>{w, s});
        active.insert(active.begin() + 1, std::pair<Lit, Lit>{w + 1, k});
        pack_steps.push_back({w, l, m, c, s, k});
    }

    const std::string mod = namespace_name(out.filename().stem().string(), prefix);
    const std::string cnf = module_name(cnf_module, prefix);
    std::vector<std::pair<Lit, Lit>> carry;
    std::vector<std::pair<Lit, Lit>> carry_terms;
    for (const Json& t : r.at("candidate").at("terms").as_array())
        carry_terms.push_back({t.as_array()[0].as_int().get_si(), t.as_array()[1].as_int().get_si()});
    carry.push_back({0, r.at("candidate").at("offset").as_int().get_si()});
    for (const auto& t : carry_terms) carry.push_back(t);
    std::vector<std::pair<Lit, Lit>> wc;
    const Json& word = r.at("word");
    for (std::size_t i = 0; i < word.as_array().size(); ++i)
        wc.push_back({static_cast<Lit>(i), word.as_array()[i].as_int().get_si()});

    std::ostringstream s;
    s << "import " << cnf << "\nimport SearchArithmetic\nimport ModularWeights\nimport LinearBinding\n"
      << "import PairCheck\nimport AffineCertificate\n"
      << "open PacSat AffinityEngine.FreeCutTruth AffinityEngine.WeightedTraceGeneric AffinityEngine.Original\n"
      << "open AffinityEngine.CarryArithmetic AffinityEngine.SearchArithmetic\n"
      << "open AffinityEngine.ModularWeights AffinityEngine.LinearTrace AffinityEngine.LinearBinding\n"
      << "open AffinityEngine.PairCheck\n"
      << "namespace " << mod << "\n"
      << "set_option maxHeartbeats 0\n"
      << "set_option maxRecDepth 80000\n"
      << "abbrev G := AffinityEngine." << cnf << ".graph\n"
      << "abbrev source := AffinityEngine." << cnf << ".original\n"
      << "def frontier : List Term := " << fmt_pairs(whole) << "\n"
      << "def lowTokens : List Term := " << fmt_pairs(low) << "\n"
      << "def midTokens : List Term := " << fmt_pairs(mid) << "\n"
      << "def carryLin : Linear := " << fmt_pairs(carry) << "\n"
      << "def start : List Term := " << fmt_pairs(ps) << "\n"
      << "def finish : List Term := " << fmt_pairs(active) << "\n"
      << "def wordTerms : List Term := " << fmt_pairs(wc) << "\n";
    s << emit_pack_replay(n, graph.ands, pack_steps, "start", "finish", "G", "route");
    s << "\n\nprivate theorem split (i : Nat → Bool) :\n"
      << "  total G i frontier = total G i lowTokens + 2^" << cut << " * total G i midTokens := by\n"
      << "  have H := sameTotal G i frontier (lowTokens ++ midTokens.map (bump " << cut
      << ")) (by native_decide)\n  rw [H,totalAppend,totalShift]\n\n"
      << "private theorem rawWord (i : Nat → Bool)\n"
      << "    (carryExact : Int.ofNat (total G i lowTokens / 2^" << cut
      << ") = eval (valuation G i) carryLin) :\n"
      << "    (total G i lowTokens / 2^" << cut << " + total G i midTokens) % " << M
      << " = (total G i wordTerms) % " << M << " := by\n"
      << "  have eq := canonicalModuloSound (valuation G i) (" << M
      << ":Int) (carryLin ++ wpLinear midTokens)\n    (wpLinear start) (by native_decide)\n"
      << "  rw [evalAppend,wpSound,wpSound,←carryExact] at eq\n"
      << "  change Int.ofNat (total G i lowTokens / 2^" << cut << " + total G i midTokens) % " << M
      << "\n    = Int.ofNat (total G i start) % " << M << " at eq\n"
      << "  have E : (total G i lowTokens / 2^" << cut << " + total G i midTokens) % " << M
      << " =\n    total G i start % " << M << " := Int.ofNat_inj.mp eq\n"
      << "  rw [E,route i]\n  exact totalMod G i " << M
      << " finish wordTerms (by native_decide)\n\n"
      << "private theorem rawToTerminal (i : Nat → Bool) : source.denote i " << src
      << " = G.denote i " << target << " :=\n"
      << "  (prefixDenote AffinityEngine." << cnf << ".extendsRaw i " << src
      << " (by native_decide)).trans\n    (pairSound G ⟨" << src << "," << target << "," << bad << ","
      << h1 << "," << h2 << "⟩ (by native_decide) i (AffinityEngine." << cnf << ".rootFalse i))\n\n"
      << "theorem closedFromCarry (i : Nat → Bool)\n"
      << "    (carryExact : Int.ofNat (total G i lowTokens / 2^" << cut
      << ") = eval (valuation G i) carryLin) :\n"
      << "    (total G i frontier / " << p2str(cut + d) << ") % 2 = bitN (source.denote i " << src
      << ") := by\n"
      << "  have D := rawWord i carryExact\n"
      << "  have Q : total G i frontier / 2^(" << cut << "+" << d
      << ") =\n       (total G i lowTokens / 2^" << cut << " + total G i midTokens) / 2^" << d
      << " := by\n    rw [split i,quotientAt]\n  norm_num only [Nat.reducePow,Nat.reduceAdd] at Q\n"
      << "  rw [Q,rawToTerminal i]\n"
      << "  have m : (total G i lowTokens / 2^" << cut << " + total G i midTokens) / " << p2str(d)
      << " % 2 =\n    total G i wordTerms / " << p2str(d) << " % 2 := by omega\n"
      << "  norm_num only [Nat.reducePow] at m\n  rw [m]\n";
    std::vector<Lit> word_lits;
    for (const Json& w : word.as_array()) word_lits.push_back(w.as_int().get_si());
    std::sort(word_lits.begin(), word_lits.end());
    const bool distinct = std::adjacent_find(word_lits.begin(), word_lits.end()) == word_lits.end();
    if (distinct) {
        s << "  have A (b : Bool) : bitN b ≤ 1 := by cases b <;> decide\n"
          << "  simp only [wordTerms,total,weightAt,Nat.reducePow,Nat.add_zero,one_mul]\n";
        for (const auto& [j, l] : wc)
            s << "  have h" << j << " := A (G.denote i " << l << ")\n";
        s << "  omega\n";
    } else {
        s << "  have hlen : " << d << " < (" << list_text(word_lits) << " : List Nat).length := by decide\n"
          << "  have h := AffinityEngine.WeightedTraceGeneric.total_mapIdx_digit G i ("
          << list_text(word_lits) << " : List Nat) " << d << " hlen\n"
          << "  simpa [wordTerms, List.mapIdx_cons] using h\n";
    }
    s << "#print axioms closedFromCarry\nend " << mod << "\n";
    write_file(out, s.str());
}

// ---- emit_frontier_bound ----------------------------------------------------
namespace {
[[nodiscard]] std::string fmt_terms(const std::vector<std::pair<Lit, std::string>>& terms) {
    std::vector<std::string> parts;
    for (const auto& [l, e] : terms) parts.push_back("(" + std::to_string(l) + ", " + e + ")");
    return "[" + join(parts, ", ") + "]";
}

[[nodiscard]] long row_count(const std::string& model, long width) {
    int stride = model == "radix8" ? 3 : model == "radix4" ? 2 : 1;
    return model == "simple" ? width : (width + stride) / stride;
}
[[nodiscard]] long row_width(const std::string& model, long width) {
    int stride = model == "radix8" ? 3 : model == "radix4" ? 2 : 1;
    return model == "simple" ? width : width + stride;
}
[[nodiscard]] bool cross_term_row(const spec::InputSpec& s) {
    return s.a.signed_ && s.b.signed_ &&
           static_cast<long>(s.result_width) > static_cast<long>(s.a.width) + static_cast<long>(s.b.width);
}

// The ordered row shifts (partial_product_model.row_layout).
[[nodiscard]] std::vector<long> row_layout(const std::string& model, const spec::InputSpec& s,
                                           bool swapped) {
    const spec::Operand& recoder = swapped ? s.b : s.a;
    const spec::Operand& data = swapped ? s.a : s.b;
    const long nr = recoder.width, nd = data.width;
    std::vector<std::string> kinds;
    const long data_rows = model == "simple" ? static_cast<long>(recoder.width) : row_count(model, nr);
    for (long i = 0; i < data_rows; ++i) kinds.push_back("data");
    if (model == "simple" && recoder.signed_) kinds.push_back("corr_recoder");
    if (data.signed_) kinds.push_back("corr_data");
    if (cross_term_row(s)) kinds.push_back("cross");
    std::vector<long> shifts;
    long data_index = 0;
    for (const std::string& kind : kinds) {
        if (kind == "data") {
            shifts.push_back(model == "simple" ? data_index
                                               : (model == "radix8" ? 3 : model == "radix4" ? 2 : 1) *
                                                         data_index);
            ++data_index;
        } else if (kind == "corr_recoder") {
            shifts.push_back(nr);
        } else if (kind == "corr_data") {
            shifts.push_back(nd);
        } else {
            shifts.push_back(nr + nd);
        }
    }
    return shifts;
}

// input_spec.signed_addend_terms.
[[nodiscard]] std::vector<std::pair<Lit, Lit>> signed_addend_terms(const spec::InputSpec& s, long width) {
    std::vector<std::pair<Lit, Lit>> terms;
    if (!s.c.has_value()) return terms;
    const spec::Operand& c = *s.c;
    for (long k = 0; k < std::min<long>(c.width, width); ++k) {
        unsigned lit = c.pu_literal(static_cast<unsigned>(k));
        if (lit) terms.push_back({k, static_cast<Lit>(lit)});
    }
    if (c.signed_ && width > static_cast<long>(c.width)) {
        unsigned sign_lit = c.pu_literal(c.width - 1);
        mpz_class margin = (mpz_class(1) << width) - (mpz_class(1) << c.width);
        terms.push_back({static_cast<Lit>(c.width), static_cast<Lit>(sign_lit ^ 1u)});
        for (long col = 0; col < width; ++col)
            if (((margin >> col) & 1) == 1) terms.push_back({col, 1});
    }
    return terms;
}
}  // namespace

void emit_frontier_bound(const fs::path& original, const fs::path& frontier_dir, const fs::path& out,
                         const std::string& prefix) {
    const fs::path d = fs::weakly_canonical(frontier_dir);
    const fs::path rawHex = out.parent_path() / "fresh-source.hex";
    write_file(rawHex, [&] {
        std::string bytes = read_file(original);
        static const char* hexd = "0123456789abcdef";
        std::string hx;
        for (unsigned char ch : bytes) {
            hx += hexd[ch >> 4];
            hx += hexd[ch & 15];
        }
        return hx;
    }());
    const fs::path h = out.parent_path() / "fresh-augmented.hex";
    {
        std::string bytes = read_file(d / "augmented.aig");
        static const char* hexd = "0123456789abcdef";
        std::string hx;
        for (unsigned char ch : bytes) {
            hx += hexd[ch >> 4];
            hx += hexd[ch & 15];
        }
        write_file(h, hx);
    }
    auto ar = aig::Aig::parse(read_file(d / "augmented.aig"));
    auto orig = aig::Aig::parse(read_file(original));
    const unsigned n = ar.input_count;
    if (n != orig.input_count || ar.ands.size() < orig.ands.size() ||
        !std::equal(orig.ands.begin(), orig.ands.end(), ar.ands.begin()))
        throw std::runtime_error("augmented graph does not extend the original");
    const Json m = parse_json(read_file(d / "summary.json"), true);
    const long width = m.at("product_bit").as_int().get_si() + 1;
    const std::string model = m.find("model") ? m.at("model").as_string() : "radix8";
    spec::InputSpec sp;
    if (m.find("spec")) {
        sp = spec::input_spec_from_obj(m.at("spec"));
    } else {
        long nw = m.at("input_widths").as_array()[0].as_int().get_si();
        long nbw = m.at("input_widths").as_array()[1].as_int().get_si();
        long ncw = m.find("c_width") ? m.at("c_width").as_int().get_si() : 0;
        sp = ncw ? spec::mac_unsigned(nw, nbw, ncw, 0, 0) : spec::legacy_unsigned(nw, nbw, 0, 0);
    }
    const bool swapped = m.find("swap_operands") && m.at("swap_operands").as_bool();
    const std::vector<long> shifts = row_layout(model, sp, swapped);

    Json rows = parse_json(read_file(d / "row-aliases.json"), true);
    Json ints = parse_json(read_file(d / "compressors.json"), true);
    Json ws = parse_json(read_file(d / "weighted-frontiers.json"), true);

    // supports(n, gates): primary-input support of every node.
    std::vector<std::set<Lit>> sup(n + 1 + ar.ands.size() + 1);
    for (unsigned j = 1; j <= n; ++j) sup[j] = {2 * static_cast<Lit>(j)};
    for (std::size_t i = 0; i < ar.ands.size(); ++i) {
        const aig::Pair& g = ar.ands[i];
        std::set<Lit> s = sup[g[0] >> 1];
        s.insert(sup[g[1] >> 1].begin(), sup[g[1] >> 1].end());
        sup[n + 1 + i] = std::move(s);
    }

    std::vector<std::pair<Lit, Lit>> orig_tokens;
    for (const Json& row : rows.as_array()) {
        const long row_id = row.at("row").as_int().get_si();
        const long k = shifts.at(row_id);
        const long sign = row.at("sign").as_int().get_si();
        const Json& bits = row.at("reference_bits");
        std::map<Lit, Lit> alt;
        for (const Json& pair : row.at("aliases").as_array())
            alt[pair.as_array()[0].as_int().get_si()] = pair.as_array()[1].as_int().get_si();
        if (k >= width) continue;
        if (sign) orig_tokens.push_back({k, sign});
        for (long col = k; col < width; ++col) {
            long d0 = col - k;
            Lit l;
            if (d0 < static_cast<long>(bits.as_array().size())) {
                Lit b = bits.as_array()[d0].as_int().get_si();
                auto it = alt.find(b);
                l = it == alt.end() ? b : it->second;
            } else {
                l = sign;
            }
            if (l) orig_tokens.push_back({col, l});
        }
    }
    for (const auto& [col, lit] : signed_addend_terms(sp, width)) orig_tokens.push_back({col, lit});
    std::vector<std::pair<Lit, Lit>> active = orig_tokens;

    std::vector<std::pair<Lit, Lit>> moves;
    std::vector<std::string> row_source;
    for (const Json& item : ints.at("steps").as_array()) {
        std::vector<Lit> consumed;
        for (const Json& x : item.at("consumed").as_array()) consumed.push_back(x.as_int().get_si());
        if (consumed.size() > 3 || item.at("carry_terms").as_array().size() != 1)
            throw std::runtime_error("unexpected compressor step shape");
        const Lit bcol = item.at("column").as_int().get_si();
        const Lit s = item.at("sum").as_int().get_si();
        const Lit c = item.at("carry_terms").as_array()[0].as_int().get_si();
        std::vector<Lit> pins = consumed;
        std::vector<std::pair<Lit, std::string>> terms;
        std::string sum_expr, carry_expr;
        std::string pins_text;
        try {
            sum_expr = ast_text(n, ar.ands, consumed, s).expr;
            carry_expr = ast_text(n, ar.ands, consumed, c).expr;
            pins_text = array_text(consumed);
            for (std::size_t kk = 0; kk < consumed.size(); ++kk)
                terms.push_back({consumed[kk], "(.arg " + std::to_string(kk) + ")"});
        } catch (const std::exception&) {
            std::set<Lit> leafset;
            for (Lit l : [&] {
                     std::vector<Lit> v = consumed;
                     v.push_back(s);
                     v.push_back(c);
                     return v;
                 }())
                leafset.insert(sup[l >> 1].begin(), sup[l >> 1].end());
            std::vector<Lit> leaves(leafset.begin(), leafset.end());
            for (Lit l : consumed) terms.push_back({l, ast_text(n, ar.ands, leaves, l).expr});
            sum_expr = ast_text(n, ar.ands, leaves, s).expr;
            carry_expr = ast_text(n, ar.ands, leaves, c).expr;
            pins_text = array_text(leaves);
        }
        moves.push_back({static_cast<Lit>(row_source.size()), bcol});
        row_source.push_back("⟨" + pins_text + ", " + fmt_terms(terms) + ", " + std::to_string(s) +
                             ", " + std::to_string(c) + ", " + sum_expr + ", " + carry_expr + "⟩");
        for (Lit l : consumed)
            if (l) remove_pair(active, {bcol, l});
        active.insert(active.begin(), std::pair<Lit, Lit>{bcol, s});
        active.insert(active.begin() + 1, std::pair<Lit, Lit>{bcol + 1, c});
    }
    std::vector<std::pair<Lit, Lit>> frontier;
    for (const Json& col : ws.at("after").as_array()) {
        const long j = col.as_array()[0].as_int().get_si();
        const long l = col.as_array()[1].as_int().get_si();
        const long mcount = col.as_array()[2].as_int().get_si();
        for (long t = 0; t < mcount; ++t) frontier.push_back({j, l});
    }
    const std::string full = namespace_name(out.filename().stem().string(), prefix);
    std::ostringstream s;
    s << "import ModularWeights\nimport CarryArithmetic\nimport AffineFrontier\n"
      << "open PacSat AffinityEngine.FreeCutTruth AffinityEngine.Original AffinityEngine.WeightedTraceGeneric\n"
      << "open AffinityEngine.CarryArithmetic AffinityEngine.ModularWeights AffinityEngine.AffineFrontier\n"
      << "namespace " << full << "\n"
      << "set_option maxHeartbeats 0\n"
      << "set_option maxRecDepth 100000\n"
      << "opaque source : Aig := fromFile (include_str \"" << rawHex.string() << "\") #[] #[]\n"
      << "opaque F : Aig := fromFile (include_str \"" << h.string() << "\") #[] #[]\n"
      << "def rows : List Rel := [\n  " << join(row_source, ", \n  ") << "\n]\n"
      << "def moves : List Move := " << fmt_pairs(moves) << "\n"
      << "def start : List Term := " << fmt_pairs(orig_tokens) << "\n"
      << "def finish : List Term := " << fmt_pairs(active) << "\n"
      << "def frontier : List Term := " << fmt_pairs(frontier) << "\n"
      << "theorem extendsRaw : prefixCheck source F = true := by native_decide\n"
      << "theorem rowChecks : rows.all (Rel.check F) = true := by native_decide\n"
      << "theorem moveChecks : replay rows moves start = some finish := by native_decide\n"
      << "theorem exactMoves (i : Nat → Bool) : total F i start = total F i finish :=\n"
      << "  replaySound F rows (fun r hr => List.all_eq_true.mp rowChecks r hr) i moves start finish "
         "moveChecks\n"
      << "theorem modulo (i : Nat → Bool) : total F i start % " << p2str(width)
      << " = total F i frontier % " << p2str(width) << " := by\n"
      << "  rw [exactMoves i]\n"
      << "  exact totalMod F i " << p2str(width) << " finish frontier (by native_decide)\n"
      << "#print axioms modulo\nend " << full << "\n";
    write_file(out, s.str());
}



// ---- emit_edge_composition --------------------------------------------------
namespace {
[[nodiscard]] std::vector<std::pair<Lit, Lit>> encode_linear(const Json& state) {
    std::vector<std::pair<Lit, Lit>> out;
    out.push_back({0, state.at("offset").as_int().get_si()});
    for (const Json& t : state.at("terms").as_array())
        out.push_back({t.as_array()[0].as_int().get_si(), t.as_array()[1].as_int().get_si()});
    return out;
}
}  // namespace

void emit_edge_composition(const fs::path& folder, const fs::path& frontier,
                           const std::string& lo_module, const std::string& hi_module,
                           const fs::path& out, const std::string& frontier_module,
                           const std::string& prefix) {
    Json v = parse_json(read_file(folder / "receipt.json"), true);
    const Json& src = v.at("source");
    const Json& dst = v.at("dest");
    const long q0 = src.at("cut").as_int().get_si();
    const long q1 = dst.at("cut").as_int().get_si();
    const long d = q1 - q0;
    const std::string D = p2str(d);
    mpz_class hb = mpz_class(dst.at("width").as_int().get_si() + 1) * (mpz_class(1) << d);
    hb -= mpz_class(src.at("width").as_int().get_si());
    const std::string hi_bound = hb.get_str();
    const std::string lo = namespace_name(lo_module, prefix);
    const std::string hi = namespace_name(hi_module, prefix);
    const std::string name = out.filename().stem().string();
    const std::string frontier_m = module_name(frontier_module, prefix);
    Json W = parse_json(read_file(frontier), true);
    std::vector<std::pair<Lit, Lit>> first, whole, mid;
    for (const Json& col : W.at("after").as_array()) {
        const long j = col.as_array()[0].as_int().get_si();
        const long k = col.as_array()[1].as_int().get_si();
        const long m = col.as_array()[2].as_int().get_si();
        for (long t = 0; t < m; ++t) {
            if (j < q0) first.push_back({j, k});
            if (j < q1) whole.push_back({j, k});
            if (q0 <= j && j < q1) mid.push_back({j - q0, k});
        }
    }
    std::ostringstream s;
    s << "import " << frontier_m << "\nimport " << module_name(lo_module, prefix) << "\nimport "
      << module_name(hi_module, prefix) << "\nimport SearchArithmetic\nimport LinearBinding\n"
      << "open PacSat AffinityEngine.Original AffinityEngine.FreeCutTruth AffinityEngine.WeightedTraceGeneric\n"
      << "open AffinityEngine.CarryArithmetic AffinityEngine.SearchArithmetic\n"
      << "open AffinityEngine.LinearBinding AffinityEngine.LinearTrace\n"
      << "namespace " << namespace_name(name, prefix) << "\n"
      << "set_option maxHeartbeats 700000\n"
      << "set_option maxRecDepth 90000\n"
      << "abbrev F := AffinityEngine." << frontier_m << ".F\n"
      << "def srcTerms : List Term := " << fmt_pairs(first) << "\n"
      << "def dstTerms : List Term := " << fmt_pairs(whole) << "\n"
      << "def midTerms : List Term := " << fmt_pairs(mid) << "\n"
      << "def srcLin : Linear := " << fmt_pairs(encode_linear(src)) << "\n"
      << "def dstLin : Linear := " << fmt_pairs(encode_linear(dst)) << "\n"
      << "def start : Linear := srcLin ++ wpLinear midTerms ++ scale (-" << D << ") dstLin\n\n"
      << "def lowerInput (i : Nat → Bool) : Prop :=\n"
      << "  InCarry (Int.ofNat (total F i srcTerms / " << p2str(q0) << "))\n"
      << "    (eval (valuation F i) srcLin) " << src.at("width").as_int().get_si() << "\n\n"
      << "def upperResult (i : Nat → Bool) : Prop :=\n"
      << "  InCarry (Int.ofNat (total F i dstTerms / " << p2str(q1) << "))\n"
      << "    (eval (valuation F i) dstLin) " << dst.at("width").as_int().get_si() << "\n\n"
      << "private theorem window (i : Nat → Bool) :\n"
      << "    Int.ofNat (total F i dstTerms / " << p2str(q1) << ") =\n"
      << "    (Int.ofNat (total F i srcTerms / " << p2str(q0) << ") + Int.ofNat (total F i "
         "midTerms)) / "
      << D << " := by\n"
      << "  have W := sameTotal F i dstTerms (srcTerms ++ midTerms.map (bump " << q0
      << ")) (by native_decide)\n"
      << "  rw [totalAppend,totalShift] at W\n  rw [W]\n"
      << "  exact intQuotientAt (total F i srcTerms) (total F i midTerms) " << q0 << " " << d << "\n\n"
      << "private theorem startEval (i : Nat → Bool) :\n"
      << "  eval (valuation F i) start =\n"
      << "  eval (valuation F i) srcLin + Int.ofNat (total F i midTerms) -\n"
      << "    " << D << " * eval (valuation F i) dstLin := by\n"
      << "  simp only [start,evalAppend,wpSound,evalScale,Int.neg_mul,Int.sub_eq_add_neg]\n\n"
      << "private theorem loPrefix : prefixCheck F " << lo << ".F = true := by native_decide\n"
      << "private theorem hiPrefix : prefixCheck F " << hi << ".F = true := by native_decide\n\n"
      << "private theorem loBound (i : Nat → Bool) : 0 ≤ eval (valuation F i) start := by\n"
      << "  have E := equalAffine F i start " << lo << ".initial (by native_decide)\n"
      << "  have B := affinePrefix F " << lo << ".F loPrefix i " << lo << ".initial (by native_decide)\n"
      << "  rw [E,B]\n  exact " << lo << ".bound i\n\n"
      << "private theorem hiBound (i : Nat → Bool) :\n"
      << "    eval (valuation F i) start < ("
      << hi_bound
      << ":Int) := by\n"
      << "  have E := equalAffine F i start " << hi << ".initial (by native_decide)\n"
      << "  have B := affinePrefix F " << hi << ".F hiPrefix i " << hi << ".initial (by native_decide)\n"
      << "  rw [E,B]\n  exact " << hi << ".bound i\n\n"
      << "theorem follows (i : Nat → Bool) (H : lowerInput i) : upperResult i := by\n"
      << "  unfold upperResult\n  rw [window]\n  have lo := loBound i\n  have hi := hiBound i\n"
      << "  rw [startEval i] at lo hi\n"
      << "  exact bridge (Int.ofNat (total F i srcTerms / " << p2str(q0)
      << ")) (Int.ofNat (total F i midTerms))\n"
      << "    (eval (valuation F i) srcLin) (" << src.at("width").as_int().get_si()
      << ":Int) (eval (valuation F i) dstLin)\n"
      << "    (" << dst.at("width").as_int().get_si() << ":Int) (" << D << ":Int) (by decide) H lo hi\n\n"
      << "#print axioms follows\nend " << namespace_name(name, prefix) << "\n";
    write_file(out, s.str());
}

// ---- emit_edge_bound.py -----------------------------------------------------
namespace {
[[nodiscard]] std::string py_pairs(const std::vector<std::pair<long, mpz_class>>& xs) {
    std::vector<std::string> parts;
    parts.reserve(xs.size());
    for (const auto& [a, b] : xs) parts.push_back("(" + std::to_string(a) + ", " + b.get_str() + ")");
    return "[" + join(parts, ", ") + "]";
}
[[nodiscard]] std::string fmt_json_linear(const Json& arr) {
    std::vector<std::pair<long, mpz_class>> xs;
    for (const Json& e : arr.as_array()) {
        const long l = e.as_array()[0].as_int().get_si();
        xs.push_back({l == -1 ? 0 : l, e.as_array()[1].as_int()});
    }
    return py_pairs(xs);
}
[[nodiscard]] std::string chip_lit(Lit l) { return "(F.denote i " + std::to_string(l) + ")"; }
[[nodiscard]] std::map<Lit, mpz_class> linear_json_scaled(const Json& arr, const mpz_class& scale) {
    std::vector<std::pair<Lit, mpz_class>> terms;
    for (const Json& e : arr.as_array())
        terms.push_back({static_cast<Lit>(e.as_array()[0].as_int().get_si()),
                         e.as_array()[1].as_int() * scale});
    return linear_map(terms);
}
[[nodiscard]] std::map<Lit, mpz_class> linear_row(const Json& row) {
    return linear_json_scaled(row, mpz_class(1));
}

// peel_miter.table: the truth table of the cone at ``root`` over ``stop`` pins.
[[nodiscard]] mpz_class truth_table(long n, const std::vector<aig::Pair>& g,
                                    const std::vector<Lit>& stop, Lit root) {
    std::map<long, mpz_class> mem;
    mem[0] = 0;
    const long L = static_cast<long>(stop.size());
    const mpz_class mask = (mpz_class(1) << (1L << L)) - 1;
    for (long j = 0; j < L; ++j) {
        const long node = static_cast<long>(stop[static_cast<std::size_t>(j)]) / 2;
        mpz_class val = 0;
        for (long k = 0; k < (1L << L); ++k)
            if (((k >> j) & 1) == 1) val |= (mpz_class(1) << k);
        mem[node] = val;
    }
    std::function<mpz_class(Lit)> ev = [&](Lit l) -> mpz_class {
        const long i = static_cast<long>(l) / 2;
        auto it = mem.find(i);
        if (it == mem.end()) {
            if (!(n < i && i <= n + static_cast<long>(g.size()) && i - n - 1 >= 0 &&
                  static_cast<std::size_t>(i - n - 1) < g.size()))
                throw std::runtime_error("incomplete local cut in truth table");
            const aig::Pair& p = g[static_cast<std::size_t>(i - n - 1)];
            mpz_class v = ev(static_cast<Lit>(p[0])) & ev(static_cast<Lit>(p[1]));
            it = mem.emplace(i, v).first;
        }
        mpz_class r = it->second;
        if (l & 1) r ^= mask;
        return r;
    };
    return ev(root);
}

struct ExprPair {
    std::string e;
    std::string d;
};
// emit_booth_math.ast with an expansion budget and no memoisation (byte-exact).
[[nodiscard]] ExprPair ast_nomemo(long N, const std::vector<aig::Pair>& G, const std::vector<Lit>& pins,
                                  Lit l, long* budget) {
    if (budget) {
        if (--*budget < 0) throw std::runtime_error("Local expression exceeds the expansion budget");
    }
    if (l == 0) return {".ff", "false"};
    if (l == 1) return {"(.neg .ff)", "true"};
    if (long j = index_of(pins, l); j >= 0)
        return {"(.arg " + std::to_string(j) + ")", "(F.denote i " + std::to_string(l) + ")"};
    if (long j = index_of(pins, l ^ 1); j >= 0)
        return {"(.invArg " + std::to_string(j) + ")", "(!F.denote i " + std::to_string(l ^ 1) + ")"};
    if (l & 1) {
        ExprPair c = ast_nomemo(N, G, pins, l ^ 1, budget);
        return {"(.neg " + c.e + ")", "(!" + c.d + ")"};
    }
    if (!(static_cast<long>(l / 2) > N && l / 2 - N - 1 >= 0 &&
          static_cast<std::size_t>(l / 2 - N - 1) < G.size()))
        throw std::runtime_error("Incomplete local cut");
    const aig::Pair& p = G[static_cast<std::size_t>(l / 2 - N - 1)];
    ExprPair x = ast_nomemo(N, G, pins, static_cast<Lit>(p[0]), budget);
    ExprPair y = ast_nomemo(N, G, pins, static_cast<Lit>(p[1]), budget);
    ExprPair r{"(.and " + x.e + " " + y.e + ")", "(" + x.d + " && " + y.d + ")"};
    if (static_cast<long>(r.e.size()) > kAstCharCap)
        throw std::runtime_error("Local expression exceeds the size cap");
    return r;
}

[[nodiscard]] std::string dag_render(const std::pair<std::string, long>& r) {
    if (r.first == "ff" || r.first == "tt")
        return "AffinityEngine.AffineCertificate.DagRef." + r.first;
    return "AffinityEngine.AffineCertificate.DagRef." + r.first + " " + std::to_string(r.second);
}
struct DagCone {
    std::vector<std::array<std::string, 3>> nodes;
    std::string root;
};
// emit_edge_bound.dag_cone: a topological ``Dag`` certificate for the cone at
// ``l`` over ``pins`` (shared node list + root reference).
[[nodiscard]] DagCone dag_cone(long n, const std::vector<aig::Pair>& G, const std::vector<Lit>& pins,
                               Lit l) {
    std::vector<std::array<std::string, 3>> nodes;
    std::map<Lit, std::pair<std::string, long>> memo;
    std::function<std::pair<std::string, long>(Lit)> ref =
        [&](Lit x) -> std::pair<std::string, long> {
        if (auto it = memo.find(x); it != memo.end()) return it->second;
        std::pair<std::string, long> r;
        if (x == 0) r = {"ff", 0};
        else if (x == 1) r = {"tt", 0};
        else if (long j = index_of(pins, x); j >= 0) r = {"pin", j};
        else if (long j = index_of(pins, x ^ 1); j >= 0) r = {"npin", j};
        else if (x & 1) {
            auto y = ref(x ^ 1);
            if (y.first == "neg") r = {"npin", y.second};
            else if (y.first == "pin") r = {"npin", y.second};
            else if (y.first == "npin") r = {"pin", y.second};
            else if (y.first == "ff") r = {"tt", 0};
            else r = {"ff", 0};
        } else {
            if (!(static_cast<long>(x / 2) > n && x / 2 - n - 1 >= 0 &&
                  static_cast<std::size_t>(x / 2 - n - 1) < G.size()))
                throw std::runtime_error("Incomplete local cut");
            const aig::Pair& p = G[static_cast<std::size_t>(x / 2 - n - 1)];
            auto la = ref(static_cast<Lit>(p[0]));
            auto lb = ref(static_cast<Lit>(p[1]));
            r = {"node", static_cast<long>(nodes.size())};
            nodes.push_back({std::to_string(x), dag_render(la), dag_render(lb)});
        }
        memo[x] = r;
        return r;
    };
    std::pair<std::string, long> root = ref(l);
    return {std::move(nodes), dag_render(root)};
}

// emit_edge_bound.resolve_rule_table: accept a rule-bank order only when the
// complete integer trace replay reproduces the claimed reduced linear row.
[[nodiscard]] std::vector<Json> resolve_rule_table(const std::vector<fs::path>& rule_files,
                                                   const Json& initial, const Json& reduced,
                                                   const Json& rewrites, const mpz_class& scale) {
    std::vector<std::vector<Json>> banks;
    for (const fs::path& p : rule_files) {
        std::vector<Json> bank;
        std::string text = read_file(p);
        std::stringstream ss(text);
        std::string line;
        while (std::getline(ss, line)) {
            if (line.find_first_not_of(" \t\r\n") == std::string::npos) continue;
            bank.push_back(parse_json(line, true));
        }
        banks.push_back(std::move(bank));
    }
    const std::map<Lit, mpz_class> expected = linear_json_scaled(reduced, scale);
    for (int rev = 0; rev < 2; ++rev) {
        std::vector<Json> table;
        if (rev == 0) {
            for (const auto& b : banks) for (const Json& row : b) table.push_back(row);
        } else {
            for (auto it = banks.rbegin(); it != banks.rend(); ++it)
                for (const Json& row : *it) table.push_back(row);
        }
        std::map<Lit, mpz_class> state = linear_json_scaled(initial, scale);
        bool broke = false;
        for (const Json& rw : rewrites.as_array()) {
            const long j = rw.as_array()[0].as_int().get_si();
            if (j < 0 || j >= static_cast<long>(table.size())) {
                broke = true;
                break;
            }
            const mpz_class coefficient = rw.as_array()[1].as_int();
            for (const auto& [l, c] : linear_row(table[static_cast<std::size_t>(j)].at("row"))) {
                auto it = state.find(l);
                mpz_class value = it == state.end() ? mpz_class(0) : it->second;
                value += coefficient * c;
                if (value != 0) state[l] = value;
                else if (it != state.end()) state.erase(it);
            }
        }
        if (!broke && state == expected) return table;
    }
    throw std::runtime_error("No rule-bank order reproduces the receipt's reduced linear row");
}

// emit_edge_bound.finite_threshold_body: a truth-table certificate, emitted only
// when the pins can be treated independently.
[[nodiscard]] std::optional<std::string> finite_threshold_body(
    long n, const std::vector<aig::Pair>& g, const std::vector<Lit>& pins, Lit root,
    const std::vector<std::pair<long, mpz_class>>& coef, const mpz_class& offset,
    const mpz_class& threshold, const std::string& side) {
    std::string body;
    mpz_class actual;
    try {
        long budget = 512;
        body = ast_nomemo(n, g, pins, root, &budget).e;
        actual = truth_table(n, g, pins, root);
    } catch (const std::exception&) {
        return std::nullopt;
    }
    for (long assignment = 0; assignment < (1L << pins.size()); ++assignment) {
        mpz_class value = offset;
        for (const auto& [i, c] : coef)
            if (((assignment >> i) & 1) == 1) value += c;
        const bool expected = side == "lower" ? (value < threshold) : (value >= threshold);
        const bool got = mpz_tstbit(actual.get_mpz_t(), static_cast<unsigned long>(assignment)) != 0;
        if (got != expected) return std::nullopt;
    }
    return body;
}

[[nodiscard]] std::string strip_prefix(std::string s, const std::string& prefix) {
    return (s.rfind(prefix, 0) == 0) ? s.substr(prefix.size()) : s;
}
[[nodiscard]] std::string strip_suffix(std::string s, const std::string& suffix) {
    return (s.size() >= suffix.size() && s.compare(s.size() - suffix.size(), suffix.size(), suffix) == 0)
               ? s.substr(0, s.size() - suffix.size())
               : s;
}
}  // namespace

void emit_edge_bound(const fs::path& folder, const std::vector<fs::path>& rule_files,
                     const std::string& cnfmod, const fs::path& out, bool bind_only,
                     const std::optional<fs::path>& base_aig, const std::string& prefix) {
    Json r = parse_json(read_file(folder / "receipt.json"), true);
    Json rewrites = r.find("rewrites") ? r.at("rewrites")
                   : r.find("rewrite") ? r.at("rewrite") : Json::array({});
    mpz_class scale = r.find("rewrite_scale") ? r.at("rewrite_scale").as_int() : mpz_class(1);
    if (scale <= 0) throw std::runtime_error("Expected a positive integer rewrite scale");
    std::vector<Json> rule_table =
        resolve_rule_table(rule_files, r.at("initial"), r.at("reduced"), rewrites, scale);
    const bool reflected = r.find("status") && r.at("status").as_string() == "arithmetic_screen_checked";

    long n = 0;
    std::vector<aig::Pair> G;
    std::vector<aig::Lit> po;
    Json X, Z;
    mpz_class T = 0;
    Lit root = 0, queryRoot = 0;
    std::string side, graph_field;
    Lit assumption = 1;
    mpz_class target = 0;
    if (reflected) {
        side = r.at("side").as_string();
        target = r.at("threshold").as_int();
        graph_field = "F";
        if (!base_aig) throw std::runtime_error("arithmetic-only bound requires the rebuilt AIG");
        aig::Aig g = aig::Aig::parse(read_file(*base_aig));
        n = static_cast<long>(g.input_count);
        G = std::move(g.ands);
        po = std::move(g.outputs);
    } else {
        X = r.find("query") ? r.at("query") : r.at("comparison");
        Z = X.at("pack");
        root = X.at("root").as_int().get_si();
        T = X.at("threshold").as_int();
        side = X.at("side").as_string();
        target = T + X.at("offset").as_int();
        assumption = r.find("assumption") ? r.at("assumption").as_int().get_si() : 1;
        queryRoot = r.find("root") ? r.at("root").as_int().get_si() : root;
        if (r.find("unit_substitution"))
            throw std::runtime_error("reflect guarded unit substitutions before typing");
        std::string bytes = aig_hex_bytes(folder / "graph.hex");
        write_file(folder / "edge-rebuild.aig", bytes);
        aig::Aig g = aig::Aig::parse(bytes);
        n = static_cast<long>(g.input_count);
        G = std::move(g.ands);
        po = std::move(g.outputs);
        if (!bind_only && !(po.size() == 1 && po[0] == static_cast<aig::Lit>(queryRoot)))
            throw std::runtime_error("edge graph output does not match the query root");
        graph_field = "graph";
    }

    const std::string header = assumption == 1
        ? "(i : Nat → Bool)"
        : "(i : Nat → Bool) (guard : F.denote i " + std::to_string(assumption) + " = true)";
    const std::string name = out.filename().stem().string();
    const std::string ns = namespace_name(name, prefix);
    const std::string cm = module_name(cnfmod, prefix);
    aig::Builder b(n);
    b.set_gates_with_canon(G);
    const std::string AL = "AffinityEngine.AffineCertificate.";

    std::ostringstream s;
    s << "import " << cm << "\n"
      << "import SearchArithmetic\n"
      << "import FreshBoothBase\n"
      << "import LinearBinding\n"
      << "import FiniteThreshold\n"
      << "import AffineCertificate\n"
      << "import PairCheck\n"
      << "open PacSat AffinityEngine.Original AffinityEngine.FreeCutTruth AffinityEngine.WeightedTraceGeneric\n"
      << "open AffinityEngine.LinearTrace AffinityEngine.LinearBinding\n"
      << "open AffinityEngine.FreshBoothBase AffinityEngine.SearchArithmetic\n"
      << "namespace " << ns << "\n"
      << "set_option maxHeartbeats 0\n"
      << "set_option maxRecDepth 50000\n"
      << "set_option linter.unusedSimpArgs false\n"
      << "abbrev F := AffinityEngine." << cm << "." << graph_field << "\n"
      << "private theorem vConst (i : Nat → Bool) : valuation F i 0 = 1 := rfl\n"
      << "private theorem vLit (i : Nat → Bool) (l : Nat) (h : l≠0) : valuation F i l = bi "
         "(F.denote i l) := if_neg h\n"
      << "private theorem addCast (x y : Nat) : Int.ofNat (x+y) = Int.ofNat x + Int.ofNat y := rfl\n"
      << "private theorem mulCast (x y : Nat) : Int.ofNat (x*y) = Int.ofNat x * Int.ofNat y := rfl\n"
      << "\n"
      << "def initial : Linear := " << fmt_json_linear(r.at("initial")) << "\n"
      << "def reduced : Linear := " << fmt_json_linear(r.at("reduced")) << "\n";

    std::string closure;
    if (bind_only || reflected) {
        closure = "";
    } else if (assumption == 1) {
        if (root != queryRoot) throw std::runtime_error("edge query root mismatch");
        closure = "private theorem deny " + header + " : F.denote i " + std::to_string(root)
                + " = false := AffinityEngine." + cm + ".rootFalse i";
    } else {
        aig::Lit prod = b.land(static_cast<aig::Lit>(assumption), static_cast<aig::Lit>(root));
        if (static_cast<Lit>(prod) != queryRoot || b.gates().size() != G.size())
            throw std::runtime_error("guarded edge query is not assumption ∧ root");
        if (root == 0) {
            closure = "private theorem deny " + header + " : F.denote i 0 = false := Aig.denote_zero F i";
        } else if (root == queryRoot) {
            closure = "private theorem deny " + header + " : F.denote i " + std::to_string(root)
                    + " = false := AffinityEngine." + cm + ".rootFalse i";
        } else {
            closure = "\nprivate theorem deny " + header + " : F.denote i " + std::to_string(root)
                    + " = false := by\n"
                      "  have A := AffinityEngine.PairCheck.andValue F " + std::to_string(queryRoot)
                    + " " + std::to_string(assumption) + " " + std::to_string(root)
                    + " (by native_decide) i\n"
                      "  rw [AffinityEngine." + cm + ".rootFalse i,guard] at A\n"
                      "  simpa using A.symm\n";
        }
    }
    s << closure << "\n";

    const std::string cargs = assumption != 1 ? "i guard" : "i";
    std::vector<long> row_ids;
    for (const Json& rw : rewrites.as_array()) {
        const long j = rw.as_array()[0].as_int().get_si();
        if (std::find(row_ids.begin(), row_ids.end(), j) == row_ids.end()) row_ids.push_back(j);
    }
    struct RowEntry {
        Lit lit;  // 0 for the constant term (-1 in the receipt)
        std::string coef;
        std::string expr;
    };
    struct RowDef {
        std::vector<Lit> pins;
        std::vector<RowEntry> entries;
    };
    std::map<long, RowDef> row_defs;
    bool use_dag = false;
    for (long row_id : row_ids) {
        const Json& row = rule_table.at(static_cast<std::size_t>(row_id));
        std::set<Lit> pinset;
        for (const Json& l : row.at("leaves").as_array()) {
            const Lit v = l.as_int().get_si();
            if (v >= 2) pinset.insert(v & ~Lit{1});
        }
        RowDef rd;
        rd.pins.assign(pinset.begin(), pinset.end());
        for (const auto& [lit, c] : linear_row(row.at("row"))) {
            if (lit == -1) {
                rd.entries.push_back({0, c.get_str(), ".ff"});
            } else {
                std::string e = ast_text(static_cast<unsigned>(n), G, rd.pins, lit).expr;
                if (e.rfind("(let ", 0) == 0) use_dag = true;
                rd.entries.push_back({lit, c.get_str(), e});
            }
        }
        row_defs[row_id] = std::move(rd);
    }
    std::vector<std::string> pending;
    auto cert = [&](const std::vector<Lit>& pins, const std::string& e, Lit l) {
        pending.push_back("⟨" + array_text(pins) + ", " + e + ", " + std::to_string(l) + "⟩");
        return "(verifyAt " + std::to_string(pending.size() - 1) + " (by decide))";
    };
    for (long row_id : row_ids) {
        const RowDef& rd = row_defs[row_id];
        if (use_dag) {
            std::vector<std::string> terms;
            for (const RowEntry& ent : rd.entries) {
                if (ent.lit == 0) {
                    terms.push_back("⟨0, " + ent.coef + ", [], AffinityEngine.AffineCertificate.DagRef.ff⟩");
                } else {
                    DagCone dc = dag_cone(n, G, rd.pins, ent.lit);
                    std::vector<std::string> node_texts;
                    for (const auto& nd : dc.nodes)
                        node_texts.push_back("⟨" + nd[0] + ", " + nd[1] + ", " + nd[2] + "⟩");
                    terms.push_back("⟨" + std::to_string(ent.lit) + ", " + ent.coef + ", [" +
                                    join(node_texts, ", ") + "], " + dc.root + "⟩");
                }
            }
            s << "def row" << row_id << " : " << AL << "DagRel := ⟨" << array_text(rd.pins)
              << ", [" << join(terms, ", ") << "]⟩\n";
        } else {
            std::vector<std::string> terms;
            for (const RowEntry& ent : rd.entries)
                terms.push_back("⟨" + std::to_string(ent.lit) + ", " + ent.coef + ", " + ent.expr + "⟩");
            s << "def row" << row_id << " : " << AL << "Rel := ⟨" << array_text(rd.pins) << ", ["
              << join(terms, ", ") << "]⟩\n";
        }
    }
    std::vector<std::string> move_parts;
    for (const Json& rw : rewrites.as_array())
        move_parts.push_back("(" + rw.as_array()[1].as_int().get_str() + ",row" +
                             std::to_string(rw.as_array()[0].as_int().get_si()) + ")");
    s << "\ndef moves : List (Int × " << AL << (use_dag ? "DagRel" : "Rel") << ") := ["
      << join(move_parts, ", ") << "]\n";
    s << "theorem reduce (i : Nat → Bool) : eval (valuation F i) initial = eval (valuation F i) "
         "reduced :=\n";
    const std::string trace_sound = AL + (use_dag ? "dagTraceSound" : "traceSound");
    if (scale == 1) {
        s << "  " << trace_sound << " F i initial reduced moves (by native_decide) (by native_decide)\n";
    } else {
        s << "  by\n    have h := " << trace_sound << " F i (scale " << scale.get_str() << " initial)\n"
          << "      (scale " << scale.get_str()
          << " reduced) moves (by native_decide) (by native_decide)\n"
          << "    simp only [evalScale] at h\n    omega\n";
    }

    auto write_source = [&]() {
        std::string text = s.str();
        std::size_t at = text.find("def initial : Linear");
        std::string decls;
        if (!pending.empty()) {
            decls = "private def verifyBank : List (Array Nat × Expr × Nat) := [\n  " +
                    join(pending, ",\n  ") + "\n]\n" +
                    "private theorem verifyBankOK : verifyBank.all (fun t => verify F t.1 t.2.2 t.2.1) "
                    "= true := by native_decide\n" +
                    "private theorem verifyAt (k : Nat) (h : k < verifyBank.length) :\n"
                    "  verify F verifyBank[k].1 verifyBank[k].2.2 verifyBank[k].2.1 = true :=\n"
                    "  List.all_eq_true.mp verifyBankOK _ (List.getElem_mem h)\n";
        }
        text = text.substr(0, at) + decls + text.substr(at);
        write_file(out, text);
    };

    if (reflected) {
        const std::string cmp = side == "lower"
            ? "(" + target.get_str() + ":Int) ≤ eval (valuation F i) initial"
            : "eval (valuation F i) initial < (" + target.get_str() + ":Int)";
        const std::string pl = side == "lower"
            ? "have P : (" + target.get_str() + ":Int) ≤ low reduced := by native_decide"
            : "have P : high reduced < (" + target.get_str() + ":Int) := by native_decide";
        s << "\ntheorem bound " << header << " : " << cmp << " := by\n"
          << "  rw [reduce i]\n"
          << "  have H := bounds F i reduced\n"
          << "  " << pl << "\n"
          << "  omega\n"
          << "#print axioms bound\nend " << ns << "\n";
        write_source();
        return;
    }

    std::vector<Lit> ps;
    for (const Json& e : r.at("reduced").as_array()) {
        const Lit l = e.as_array()[0].as_int().get_si();
        if (l != -1) ps.push_back(l);
    }
    if (ps.size() <= 10 && !bind_only) {
        std::vector<std::pair<long, mpz_class>> coef;
        mpz_class bias = 0;
        for (const Json& e : r.at("reduced").as_array()) {
            const Lit l = e.as_array()[0].as_int().get_si();
            if (l != -1) coef.push_back({index_of(ps, l), e.as_array()[1].as_int()});
            else bias = e.as_array()[1].as_int();
        }
        auto body = finite_threshold_body(n, G, ps, root, coef, bias, target, side);
        if (body) {
            const std::string be = side == "lower" ? "true" : "false";
            const std::string cmp = side == "lower"
                ? "(" + target.get_str() + ":Int) ≤ eval (valuation F i) initial"
                : "eval (valuation F i) initial < (" + target.get_str() + ":Int)";
            const std::string proof = side == "lower" ? "le_of_not_gt" : "lt_of_not_ge";
            s << "\ndef finite : AffinityEngine.FiniteThreshold.Cert :=\n"
              << "  ⟨" << array_text(ps) << ", " << root << ", " << *body << ", " << bias.get_str()
              << ", " << py_pairs(coef) << ", " << target.get_str() << ", " << be << "⟩\n\n"
              << "private theorem checker : AffinityEngine.FiniteThreshold.check F finite = true := by "
                 "native_decide\n\n"
              << "theorem bound " << header << " :\n    " << cmp << " := by\n"
              << "  have S := AffinityEngine.FiniteThreshold.sound F i finite checker\n"
              << "  have H := equalAffine F i (AffinityEngine.FiniteThreshold.symbolic finite) reduced "
                 "(by native_decide)\n"
              << "  rw [H] at S\n"
              << "  have Z := deny " << cargs << "\n"
              << "  change F.denote i " << root << " = AffinityEngine.FiniteThreshold.expectation "
              << be << " " << target.get_str() << " (eval (valuation F i) reduced) at S\n"
              << "  rw [Z] at S\n"
              << "  rw [reduce i]\n"
              << "  have FF := of_decide_eq_false S.symm\n"
              << "  exact " << proof << " FF\n"
              << "#print axioms bound\nend " << ns << "\n";
            write_source();
            return;
        }
    }

    const Json& bits = Z.at("bits");
    const long nbits = static_cast<long>(bits.as_array().size());
    std::vector<std::pair<Lit, Lit>> pack_in, word_terms;
    for (const Json& e : Z.at("initial").as_array())
        pack_in.push_back({e.as_array()[0].as_int().get_si(), e.as_array()[1].as_int().get_si()});
    for (long i = 0; i < nbits; ++i)
        word_terms.push_back({i, bits.as_array()[static_cast<std::size_t>(i)].as_int().get_si()});
    std::vector<std::array<Lit, 6>> seq;
    for (const Json& st : Z.at("seq").as_array())
        seq.push_back({st.as_array()[0].as_int().get_si(), st.as_array()[1].as_int().get_si(),
                       st.as_array()[2].as_int().get_si(), st.as_array()[3].as_int().get_si(),
                       st.as_array()[4].as_int().get_si(), st.as_array()[5].as_int().get_si()});
    s << "\ndef packIn : List Term := " << fmt_pairs(pack_in) << "\n"
      << "def wordTerms : List Term := " << fmt_pairs(word_terms) << "\n";
    s << emit_pack_replay(static_cast<unsigned>(n), G, seq, "packIn", "wordTerms", "F", "packReplay");
    const std::string xoff = X.at("offset").as_int().get_str();
    s << "\nprivate theorem reducedVal (i : Nat → Bool) :\n"
      << "    eval (valuation F i) reduced = Int.ofNat (total F i wordTerms) + (" << xoff
      << " : Int) := by\n"
      << "  rw [← packReplay i]\n"
      << "  exact wpPack F i packIn (" << xoff << ") reduced (by native_decide)\n";

    std::vector<std::pair<Lit, mpz_class>> packed_terms;
    for (long i = 0; i < nbits; ++i)
        packed_terms.push_back({bits.as_array()[static_cast<std::size_t>(i)].as_int().get_si(),
                                mpz_class(1) << i});
    const std::map<Lit, mpz_class> packed = linear_map(packed_terms);
    std::vector<Lit> wpins;
    mpz_class wbias = 0;
    for (const auto& [l, c] : packed) {
        if (l != -1) wpins.push_back(l);
        else wbias = c;
    }
    if (wpins.size() <= 15) {
        std::vector<std::pair<long, mpz_class>> wcoeff;
        for (Lit l : wpins) wcoeff.push_back({index_of(wpins, l), packed.at(l)});
        auto wbody = finite_threshold_body(n, G, wpins, root, wcoeff, wbias, T, side);
        if (wbody) {
            const std::string be = side == "lower" ? "true" : "false";
            s << "\ndef wordCertificate : AffinityEngine.FiniteThreshold.Cert :=\n"
              << "   ⟨" << array_text(wpins) << ", " << root << ", " << *wbody << ", " << wbias.get_str()
              << ", " << py_pairs(wcoeff) << ", " << T.get_str() << ", " << be << "⟩\n"
              << "private theorem wordCertificateOK : AffinityEngine.FiniteThreshold.check F "
                 "wordCertificate = true := by native_decide\n\n"
              << "private theorem certValue (i : Nat → Bool) :\n"
              << "    eval (valuation F i) (AffinityEngine.FiniteThreshold.symbolic wordCertificate)\n"
              << "      = Int.ofNat (total F i wordTerms) := by\n"
              << "  rw [← wpSound]\n"
              << "  exact equalAffine F i _ _ (by native_decide)\n\n";
            const std::string expected = side == "lower"
                ? "eval (valuation F i) initial < (" + target.get_str() + ":Int)"
                : "(" + target.get_str() + ":Int) ≤ eval (valuation F i) initial";
            const std::string lhs = side == "lower" ? "number < (" + T.get_str() + ":Int)"
                                                     : "(" + T.get_str() + ":Int) ≤ number";
            if (bind_only) {
                const std::string rhs = side == "lower"
                    ? "number + (" + xoff + ":Int) < (" + target.get_str() + ":Int)"
                    : "(" + target.get_str() + ":Int) ≤ number + (" + xoff + ":Int)";
                s << "\ntheorem interpreted (i : Nat → Bool) : F.denote i " << root << " = decide ("
                  << expected << ") := by\n"
                  << "  rw [reduce i,reducedVal i]\n"
                  << "  have H := AffinityEngine.FiniteThreshold.sound F i wordCertificate "
                     "wordCertificateOK\n"
                  << "  rw [certValue i] at H\n"
                  << "  generalize valueEq : Int.ofNat (total F i wordTerms) = number at H ⊢\n"
                  << "  change F.denote i " << root << " = decide (" << lhs << ") at H\n"
                  << "  rw [H]\n"
                  << "  change decide (" << lhs << ") = decide (" << rhs << ")\n"
                  << "  exact " << (side == "lower" ? "shiftedLess" : "shiftedLe") << " number ("
                  << T.get_str() << ":Int) (" << xoff << ":Int)\n"
                  << "#print axioms interpreted\nend " << ns << "\n";
                write_source();
                return;
            }
            const std::string cmp = side == "lower" ? "number < (" + T.get_str() + ":Int)"
                                                     : "(" + T.get_str() + ":Int) ≤ number";
            const std::string stmt = side == "lower"
                ? "(" + target.get_str() + ":Int) ≤ eval (valuation F i) initial"
                : "eval (valuation F i) initial < (" + target.get_str() + ":Int)";
            s << "\ntheorem bound " << header << " :\n    " << stmt << " := by\n"
              << "  rw [reduce i,reducedVal i]\n"
              << "  have H := AffinityEngine.FiniteThreshold.sound F i wordCertificate "
                 "wordCertificateOK\n"
              << "  rw [certValue i] at H\n"
              << "  generalize valueEq : Int.ofNat (total F i wordTerms) = number at H ⊢\n"
              << "  change F.denote i " << root << " = decide (" << cmp << ") at H\n"
              << "  rw [deny " << cargs << "] at H\n"
              << "  have HD := H.symm\n"
              << "  change decide (" << cmp << ") = false at HD\n"
              << "  have HN := of_decide_eq_false HD\n"
              << "  exact " << (side == "lower" ? "lowerShift" : "upperShift") << " number ("
              << T.get_str() << ":Int) (" << xoff << ":Int) HN\n"
              << "#print axioms bound\nend " << ns << "\n";
            write_source();
            return;
        }
    }
    if (!(T > 0 && T < (mpz_class(1) << static_cast<unsigned long>(nbits)))
        || nbits == 0)
        throw std::runtime_error("Degenerate threshold; use direct coefficient interval binder");

    s << "def w0 (_ : Nat → Bool) : Nat := 0\n"
      << "private theorem less0 (i : Nat → Bool) : F.denote i 0 = decide (w0 i < 0) := "
         "Aig.denote_zero F i\n"
      << "private theorem eq0 (i : Nat → Bool) : F.denote i 1 = decide (w0 i = 0) := "
         "Aig.denote_one F i\n"
      << "private theorem ltDouble (a : Nat) (x : Bool) (b : Nat) :\n"
         "    decide (a < b) = decide (prefixWord a x < 2 * b) := by\n"
         "  unfold prefixWord\n"
         "  cases x <;> simp only [bitN] <;>\n"
         "    by_cases h : a < b <;> simp [h] <;> omega\n";
    Lit less = 0, eq = 1;
    bool zero_prefix = true;
    for (long j = 1; j <= nbits; ++j) {
        const Lit x = bits.as_array()[static_cast<std::size_t>(nbits - j)].as_int().get_si();
        const long kk = nbits - j;
        const long t = mpz_tstbit(T.get_mpz_t(), static_cast<unsigned long>(kk)) != 0 ? 1 : 0;
        const Lit lv = t ? static_cast<Lit>(b.lor(static_cast<aig::Lit>(less),
                                                  static_cast<aig::Lit>(b.land(static_cast<aig::Lit>(eq),
                                                                               static_cast<aig::Lit>(x ^ 1)))))
                         : less;
        const Lit ev = static_cast<Lit>(b.land(static_cast<aig::Lit>(eq),
                                               static_cast<aig::Lit>(x ^ (t ^ 1))));
        std::vector<Lit> cps;
        for (Lit l : {less, eq, x})
            if (l > 1 && std::find(cps.begin(), cps.end(), l) == cps.end()) cps.push_back(l);
        std::vector<std::string> argo;
        for (Lit l : cps) argo.push_back(chip_lit(l));
        const std::string args = join(argo, " ");
        const std::string binder = cps.empty() ? "" : "∀ (" + [&] {
            std::vector<std::string> v;
            for (Lit l : cps) v.push_back("v" + std::to_string(l));
            return join(v, " ");
        }() + " : Bool), ";
        auto bit = [](Lit l) {
            if (l == 1) return std::string("true");
            if (l == 0) return std::string("false");
            return "v" + std::to_string(l);
        };
        auto convert = [&](std::string q) {
            for (Lit l : cps) {
                std::size_t pos = 0;
                const std::string from = chip_lit(l);
                while ((pos = q.find(from, pos)) != std::string::npos) {
                    q.replace(pos, from.size(), bit(l));
                    pos += bit(l).size();
                }
                pos = 0;
                const std::string from2 = "F.denote i " + std::to_string(l) + ")";
                while ((pos = q.find(from2, pos)) != std::string::npos) {
                    q.replace(pos, from2.size(), bit(l) + ")");
                    pos += bit(l).size() + 1;
                }
            }
            return q;
        };
        ExprPair ex = ast_nomemo(n, G, cps, ev, nullptr);
        ExprPair lx = ast_nomemo(n, G, cps, lv, nullptr);
        s << "\ndef w" << j << " (i : Nat → Bool) : Nat := prefixWord (w" << (j - 1) << " i) "
          << chip_lit(x) << "\n";
        if (zero_prefix && x > 1) {
            std::vector<std::string> prev;
            for (long index = 0; index < j; ++index) prev.push_back("w" + std::to_string(index));
            s << "\nprivate theorem zeroPrefix" << j << " (i : Nat → Bool) : w" << (j - 1)
              << " i = 0 := by\n  simp only [" << join(prev, ",")
              << ", prefixWord, Aig.denote_zero, bitN, Nat.mul_zero, Nat.zero_add] <;> decide\n";
            for (int which = 0; which < 2; ++which) {
                const std::string label = which == 0 ? "less" : "eq";
                const std::string op = which == 0 ? "<" : "=";
                const Lit output = which == 0 ? lv : ev;
                const std::string expression = which == 0 ? lx.e : ex.e;
                const std::string value = which == 0 ? lx.d : ex.d;
                const std::string helper = "initial" + label + std::to_string(j);
                s << "\nprivate theorem " << helper << " : ∀ (v" << x << " : Bool), "
                  << convert(value) << " =\n    decide (prefixWord 0 v" << x << " " << op << " "
                  << mpz_class(T >> kk).get_str() << ") := by decide\n"
                  << "private theorem " << label << j << " (i : Nat → Bool) : F.denote i " << output
                  << " = decide (w" << j << " i " << op << " " << mpz_class(T >> kk).get_str()
                  << ") := by\n";
                std::string step = helper + " " + chip_lit(x);
                if (output != x) {
                    s << "  have h := verifySound F " << array_text(cps) << " i " << expression << " "
                      << output << " " << cert(cps, expression, output) << "\n"
                      << "  change " << value << " = F.denote i " << output << " at h\n";
                    step = "h.symm.trans (" + step + ")";
                }
                s << "  exact (" << step << ").trans\n"
                  << "    (congrArg (fun a => decide (prefixWord a " << chip_lit(x) << " " << op
                  << " " << mpz_class(T >> kk).get_str() << ")) (zeroPrefix" << j << " i).symm)\n";
            }
            less = lv;
            eq = ev;
            zero_prefix = false;
            continue;
        }
        zero_prefix = zero_prefix && (x == 0);
        const std::string tB = t ? "true" : "false";
        std::string less_block;
        if (t) {
            less_block =
                "private theorem less" + std::to_string(j) + " (i : Nat → Bool) : F.denote i " +
                std::to_string(lv) + " = decide (w" + std::to_string(j) + " i < " +
                mpz_class(T >> kk).get_str() + ") := by\n"
                "  have h := verifySound F " + array_text(cps) + " i " + lx.e + " " +
                std::to_string(lv) + " " + cert(cps, lx.e, lv) + "\n"
                "  change " + lx.d + " = F.denote i " + std::to_string(lv) + " at h\n"
                "  have e := appendLT (w" + std::to_string(j - 1) + " i) " +
                mpz_class(T >> (kk + 1)).get_str() + " " + chip_lit(x) + " " + tB + "\n"
                "  rw [← less" + std::to_string(j - 1) + " i, ← eq" + std::to_string(j - 1) + " i] at e\n"
                "  change decide (w" + std::to_string(j) + " i < " + mpz_class(T >> kk).get_str() +
                ") = _ at e\n"
                "  exact h.symm.trans ((gateLT" + std::to_string(j) + " " + args + ").trans (by\n"
                "    simpa only [Aig.denote_zero,Aig.denote_one] using e.symm))\n";
        } else {
            less_block =
                "private theorem less" + std::to_string(j) + " (i : Nat → Bool) : F.denote i " +
                std::to_string(lv) + " = decide (w" + std::to_string(j) + " i < " +
                mpz_class(T >> kk).get_str() + ") := by\n"
                "  exact (less" + std::to_string(j - 1) + " i).trans (ltDouble (w" +
                std::to_string(j - 1) + " i) " + chip_lit(x) + " " +
                mpz_class(T >> (kk + 1)).get_str() + ")\n";
        }
        s << "\nprivate theorem gateLT" << j << " : " << binder << convert(lx.d) << " = ("
          << bit(less) << " || (" << bit(eq) << " && (!" << bit(x) << " && " << tB << "))) := by "
             "decide\n"
          << "private theorem gateEQ" << j << " : " << binder << convert(ex.d) << " = ("
          << bit(eq) << " && (" << bit(x) << " == " << tB << ")) := by decide\n"
          << less_block
          << "private theorem eq" << j << " (i : Nat → Bool) : F.denote i " << ev
          << " = decide (w" << j << " i = " << mpz_class(T >> kk).get_str() << ") := by\n"
          << "  have h := verifySound F " << array_text(cps) << " i " << ex.e << " " << ev << " "
          << cert(cps, ex.e, ev) << "\n"
          << "  change " << ex.d << " = F.denote i " << ev << " at h\n"
          << "  have e := appendEQ (w" << (j - 1) << " i) " << mpz_class(T >> (kk + 1)).get_str()
          << " " << chip_lit(x) << " " << tB << "\n"
          << "  rw [← eq" << (j - 1) << " i] at e\n"
          << "  change decide (w" << j << " i = " << mpz_class(T >> kk).get_str() << ") = _ at e\n"
          << "  exact h.symm.trans ((gateEQ" << j << " " << args << ").trans (by\n"
          << "    simpa only [Aig.denote_zero,Aig.denote_one] using e.symm))\n";
        less = lv;
        eq = ev;
    }
    if (b.gates().size() != G.size()) throw std::runtime_error("comparator chain added gates");
    if (root != (side == "lower" ? less : (less ^ 1)))
        throw std::runtime_error("comparator root does not match the side");
    std::vector<std::string> wnames;
    for (long index = 0; index <= nbits; ++index) wnames.push_back("w" + std::to_string(index));
    s << "\nprivate theorem wVal (i : Nat → Bool) : w" << nbits << " i = total F i wordTerms := by\n"
      << "  simp only [" << join(wnames, ",") << ",prefixWord,wordTerms,total,weightAt]\n"
      << "  ring\n\n"
      << "private theorem lessRoot (i : Nat → Bool) : F.denote i " << less
      << " = decide (total F i wordTerms < " << T.get_str() << ") := by\n"
      << "  rw [← wVal i]\n"
      << "  exact less" << nbits << " i\n\n";
    if (bind_only) {
        const std::string expected = side == "lower"
            ? "eval (valuation F i) initial < (" + target.get_str() + ":Int)"
            : "(" + target.get_str() + ":Int) ≤ eval (valuation F i) initial";
        const std::string rhs = side == "lower"
            ? "Int.ofNat (total F i wordTerms) + (" + xoff + ":Int) < (" + target.get_str() + ":Int)"
            : "(" + target.get_str() + ":Int) ≤ Int.ofNat (total F i wordTerms) + (" + xoff
                  + ":Int)";
        s << "\ntheorem interpreted (i : Nat → Bool) : F.denote i " << root << " = decide ("
          << expected << ") := by\n"
          << "  rw [reduce i,reducedVal i]\n";
        if (side == "lower") {
            s << "  rw [lessRoot i]\n";
        } else {
            s << "  have N := AffinityEngine.OrTree.negVal F i " << less << "\n"
              << "  change F.denote i " << root << " = !F.denote i " << less << " at N\n"
              << "  rw [N,lessRoot i]\n";
        }
        s << "  exact " << (side == "lower" ? "shiftedNatLess" : "shiftedNatGreater")
          << " (total F i wordTerms) " << T.get_str() << " (" << xoff << ":Int)\n"
          << "#print axioms interpreted\nend " << ns << "\n";
        write_source();
        return;
    }
    s << "\ntheorem bound " << header << " :\n    "
      << (side == "lower" ? "(" + target.get_str() + ":Int) ≤ eval (valuation F i) initial"
                          : "eval (valuation F i) initial < (" + target.get_str() + ":Int)")
      << " := by\n"
      << "  rw [reduce i, reducedVal i]\n"
      << "  have P := deny " << cargs << "\n";
    if (side == "lower") {
        s << "  rw [lessRoot i] at P\n"
          << "  have H := of_decide_eq_false P\n"
          << "  have HC := Int.ofNat_le.mpr (Nat.le_of_not_gt H)\n"
          << "  change (" << T.get_str() << ":Int) ≤ Int.ofNat (total F i wordTerms) at HC\n"
          << "  exact Int.add_le_add_right HC (" << xoff << ":Int)\n";
    } else {
        s << "  have C := AffinityEngine.OrTree.negVal F i " << less << "\n"
          << "  change F.denote i " << root << " = !F.denote i " << less << " at C\n"
          << "  have P3 : F.denote i " << less << " = true := by\n"
          << "    simpa using congrArg Bool.not (C.symm.trans P)\n"
          << "  have H : total F i wordTerms < " << T.get_str()
          << " := of_decide_eq_true ((lessRoot i).symm.trans P3)\n"
          << "  have HC := Int.ofNat_lt.mpr H\n"
          << "  change Int.ofNat (total F i wordTerms) < (" << T.get_str() << ":Int) at HC\n"
          << "  exact upperShiftLt (Int.ofNat (total F i wordTerms)) (" << T.get_str() << ":Int) ("
          << xoff << ":Int) HC\n";
    }
    s << "#print axioms bound\nend " << ns << "\n";
    write_source();
}

// ---- emit_direct_chain.py ---------------------------------------------------
void emit_direct_chain(const fs::path& direct_paths, const fs::path& frontier, const fs::path& out,
                       const std::vector<fs::path>& rule_files, const std::string& prefix) {
    Json paths = parse_json(read_file(direct_paths), true);
    const std::optional<fs::path> base_aig = fs::weakly_canonical(frontier).parent_path() / "augmented.aig";
    for (const Json& raw : paths.as_array()) {
        fs::path edge = raw.as_string();
        Json top = parse_json(read_file(edge / "receipt.json"), true);
        if (top.at("status").as_string() != "cert_screen_pass") continue;
        std::vector<fs::path> children;
        std::vector<std::string> child_stems;
        for (const char* side : {"lower", "upper"}) {
            fs::path leaf = edge / side;
            Json chk = parse_json(read_file(leaf / "receipt.json"), true);
            const std::string status = chk.at("status").as_string();
            if (status != "rup_checked" && status != "arithmetic_screen_checked") break;
            const std::string cnf = leaf_name(leaf);
            const std::string use = status == "arithmetic_screen_checked"
                                        ? std::string("FreshRawInput") : cnf;
            const std::string stem = "CheckedBound_" + strip_prefix(cnf, "Run_");
            fs::path target = dest(out, stem, prefix);
            emit_edge_bound(leaf, rule_files, use, target, false, base_aig, prefix);
            children.push_back(target);
            child_stems.push_back(stem);
        }
        if (children.size() != 2) {
            std::cerr << "SKIP " << edge.string()
                      << " (no typed arithmetic-only emitter here)\n";
            continue;
        }
        const std::string name = "CheckedEdge_" +
                                 strip_suffix(strip_prefix(children[0].stem().string(),
                                                            "CheckedBound_"), "_lower");
        fs::path target = dest(out, name, prefix);
        emit_edge_composition(edge, frontier, child_stems[0], child_stems[1], target, "FreshRawInput",
                              prefix);
        std::cout << children[0].string() << "\t" << children[1].string() << "\t" << target.string()
                  << "\n";
    }
}

// ---- emit_guard_selectors.py / emit_guard_bridge.py -------------------------
namespace {
// The /tmp-relative sanitised path parts joined with '_' (module_prefix style).
[[nodiscard]] std::string rel_sanitized_join(const fs::path& path) {
    fs::path resolved = fs::weakly_canonical(path);
    std::string s = resolved.string();
    const std::string tmp = "/tmp";
    if (s.rfind(tmp + "/", 0) != 0) throw std::runtime_error("path is not under /tmp: " + s);
    std::vector<std::string> parts;
    std::stringstream ss(s.substr(tmp.size() + 1));
    std::string part;
    while (std::getline(ss, part, '/')) {
        std::string clean;
        for (char c : part)
            clean += (std::isalnum(static_cast<unsigned char>(c)) || c == '_') ? c : '_';
        parts.push_back(clean);
    }
    return join(parts, "_");
}
[[nodiscard]] std::string nm(const std::string& pre, const fs::path& p) { return pre + rel_sanitized_join(p); }
[[nodiscard]] std::string checkkey(const Json& x) {
    std::string key = std::to_string(x.at("cut").as_int().get_si()) + "," +
                      std::to_string(x.at("offset").as_int().get_si()) + "," +
                      std::to_string(x.at("width").as_int().get_si()) + ",[";
    bool first = true;
    for (const Json& t : x.at("terms").as_array()) {
        if (!first) key += ";";
        first = false;
        key += "(" + std::to_string(t.as_array()[0].as_int().get_si()) + "," +
               t.as_array()[1].as_int().get_str() + ")";
    }
    return key + "]";
}
[[nodiscard]] std::string coeff(const Json& x) {
    std::vector<std::pair<long, mpz_class>> xs;
    xs.push_back({0, x.at("offset").as_int()});
    for (const Json& t : x.at("terms").as_array())
        xs.push_back({t.as_array()[0].as_int().get_si(), t.as_array()[1].as_int()});
    return py_pairs(xs);
}
[[nodiscard]] std::string align(const std::string& label, const std::string& other, long k,
                                const std::string& prefix) {
    const std::string p2 = namespace_name(other, prefix);
    return "\nprivate theorem " + label + " (i : Nat → Bool) :\n    eval (valuation " + p2 +
           ".F i) " + p2 + ".initial = diff" + std::to_string(k) + " i := by\n"
           "  have H := affinePrefix F " + p2 + ".F (by native_decide) i " + p2 +
           ".initial (by native_decide)\n"
           "  exact H.symm.trans (equalAffine F i " + p2 + ".initial diffLin" + std::to_string(k) +
           " (by native_decide))\n";
}
}  // namespace

void emit_guard_selectors(const fs::path& refinement, const fs::path& out,
                          const std::vector<fs::path>& rule_files, const std::string& prefix) {
    const fs::path p0 = fs::weakly_canonical(refinement);
    const fs::path outdir = fs::weakly_canonical(out);
    fs::create_directories(outdir);
    for (const char* tag : {"lower", "upper"}) {
        const fs::path ep = p0 / (std::string(tag) + "-endpoint");
        const Json ck = parse_json(read_file(ep / "status.json"), true);
        const fs::path branch = ep / ck.at("path").as_string();
        const bool direct = branch.filename().string() == "direct-remainder";
        const fs::path remainder = direct ? branch : branch / "remainder";
        struct Todo {
            fs::path g;
            fs::path meta;
            bool has_meta;
            std::string kind;
        };
        std::vector<Todo> todo;
        if (direct) todo.push_back({remainder / "coarse", branch / "selector.json", true, "direct"});
        else todo.push_back({branch / "implies_guard", {}, false, "guard"});
        std::vector<fs::path> eps;
        for (const auto& entry : fs::recursive_directory_iterator(remainder))
            if (entry.path().filename() == "endpoint.json") eps.push_back(entry.path());
        std::sort(eps.begin(), eps.end());
        for (const fs::path& sub : eps)
            todo.push_back({sub.parent_path() / "inner" / "coarse", sub, true, "inner"});
        for (const Todo& t : todo) {
            const Json a0 = t.has_meta ? parse_json(read_file(t.meta), true)
                                       : parse_json(read_file(t.g / "receipt.json"), true);
            const std::string G = nm("Run_", t.g);
            const std::string select = nm("Select_", t.g);
            const fs::path outmod = dest(outdir, select, prefix);
            std::vector<std::string> names;
            for (const char* side : {"lower", "upper"}) {
                const Json v = a0.at(side);
                const std::string nms = select + "_" + side;
                fs::path tmp = prefixed_dir(outdir, prefix) / nms;
                fs::create_directories(tmp);
                fs::copy_file(t.g / "graph.hex", tmp / "graph.hex", fs::copy_options::overwrite_existing);
                std::vector<std::pair<std::string, Json>> members;
                members.emplace_back("initial", a0.at("initial"));
                members.emplace_back("reduced", a0.at("reduced"));
                members.emplace_back("rewrites", a0.at("rewrites"));
                members.emplace_back("comparison", v);
                members.emplace_back("root", v.at("root"));
                write_file(tmp / "receipt.json", Json::object(std::move(members)).canonical_dump());
                emit_edge_bound(tmp, rule_files, G, dest(outdir, nms, prefix), true, std::nullopt,
                                prefix);
                names.push_back(module_name(nms, prefix));
            }
            const std::string lower = names[0], upper = names[1];
            const long L = a0.at("lower").at("root").as_int().get_si();
            const long U = a0.at("upper").at("root").as_int().get_si();
            const Json z = t.has_meta ? a0.at("root") : a0.at("condition");
            const mpz_class k = a0.at("lower").at("threshold").as_int() +
                                a0.at("lower").at("offset").as_int();
            if (a0.at("upper").at("threshold").as_int() + a0.at("upper").at("offset").as_int() != k + 1)
                throw std::runtime_error("selector thresholds are not adjacent");
            std::ostringstream msg;
            msg << "import " << lower << "\nimport " << upper << "\nimport PairCheck\n"
                << "open PacSat AffinityEngine.PairCheck AffinityEngine.LinearTrace\n"
                << "open AffinityEngine.OrTree AffinityEngine.SearchArithmetic\n"
                << "namespace " << namespace_name(select, prefix) << "\n"
                << "set_option maxHeartbeats 0\n"
                << "set_option maxRecDepth 45000\n"
                << "abbrev F := AffinityEngine." << module_name(G, prefix) << ".graph\n"
                << "abbrev initial := AffinityEngine." << lower << ".initial\n"
                << "theorem selects (i : Nat → Bool) :\n"
                << "  F.denote i " << z.as_int().get_str() << " = decide (eval (valuation F i) initial = ("
                << k.get_str() << ":Int)) := by\n"
                << "  have V := andValue F " << z.as_int().get_str() << " " << (L ^ 1) << " " << (U ^ 1)
                << " (by native_decide) i\n"
                << "  have LE := (negVal F i " << L << ").trans (congrArg Bool.not (AffinityEngine."
                << lower << ".interpreted i))\n"
                << "  have UR := (negVal F i " << U << ").trans (congrArg Bool.not (AffinityEngine."
                << upper << ".interpreted i))\n"
                << "  have C : AffinityEngine." << upper << ".initial = initial := rfl\n"
                << "  have UE := UR.trans (congrArg (fun lin : Linear => !decide (("
                << mpz_class(k + 1).get_str()
                << ":Int) ≤ eval (valuation F i) lin)) C)\n"
                << "  exact V.trans ((andBoth LE UE).trans (eqWithinUnit _ _))\n";
            if (t.kind == "guard") {
                const long u = a0.at("root").as_int().get_si();
                const long g0 = a0.at("guard_lit").as_int().get_si();
                msg << "\ntheorem explains (i : Nat → Bool) (H : eval (valuation F i) initial = ("
                    << k.get_str() << ":Int)) :\n"
                    << "  F.denote i " << g0 << " = true := by\n"
                    << "  have e : F.denote i " << z.as_int().get_str()
                    << " = true := (selects i).trans (decide_eq_true_eq.mpr H)\n"
                    << "  have A := andValue F " << u << " " << z.as_int().get_str() << " " << (g0 ^ 1)
                    << " (by native_decide) i\n"
                    << "  have N := negVal F i " << g0 << "\n"
                    << "  change F.denote i " << (g0 ^ 1) << " = !F.denote i " << g0 << " at N\n"
                    << "  rw [N, e, AffinityEngine." << module_name(G, prefix) << ".rootFalse i] at A\n"
                    << "  cases z0 : F.denote i " << g0 << "\n"
                    << "  · simp [z0] at A\n"
                    << "  · rfl\n";
            } else if (t.kind == "direct") {
                const Json g_touch = parse_json(read_file(t.g / "receipt.json"), true);
                if (z.as_int() != g_touch.at("assumption").as_int())
                    throw std::runtime_error("direct selector does not match the guard literal");
                msg << "\ntheorem explains (i : Nat → Bool) (H : eval (valuation F i) initial = ("
                    << k.get_str() << ":Int)) :\n"
                    << "    F.denote i " << z.as_int().get_str() << " = true :=\n"
                    << "  (selects i).trans (decide_eq_true_eq.mpr H)\n";
            } else {
                const long cond = a0.at("combined_condition").as_int().get_si();
                const Json child = parse_json(read_file(t.g / "receipt.json"), true);
                if (child.at("assumption").as_int().get_si() != cond)
                    throw std::runtime_error("inner selector does not match its child guard");
                const Json parent = parse_json(read_file(t.meta.parent_path() / "coarse" / "receipt.json"),
                                               true);
                msg << "\ntheorem explains (i : Nat → Bool) (H : eval (valuation F i) initial = ("
                    << k.get_str() << ":Int))\n"
                    << "    (P : F.denote i " << parent.at("assumption").as_int().get_str()
                    << " = true) :\n"
                    << "    F.denote i " << cond << " = true := by\n"
                    << "  have e : F.denote i " << z.as_int().get_str()
                    << " = true := (selects i).trans (decide_eq_true_eq.mpr H)\n"
                    << "  have A := andValue F " << cond << " " << parent.at("assumption").as_int().get_str()
                    << " " << z.as_int().get_str() << " (by native_decide) i\n"
                    << "  simp only [P,e,Bool.and_true] at A\n"
                    << "  exact A\n";
            }
            msg << "#print axioms explains\nend " << namespace_name(select, prefix) << "\n";
            write_file(outmod, msg.str());
            std::cout << dest(outdir, select + "_lower", prefix).string() << "\t"
                      << dest(outdir, select + "_upper", prefix).string() << "\t" << outmod.string()
                      << "\n";
        }
    }
}

void emit_guard_bridge(const fs::path& evidence, const fs::path& out,
                       const std::string& endpoint_path, const std::string& frontier_module,
                       const std::string& prefix) {
    const fs::path E = fs::weakly_canonical(evidence);
    const Json alljson = parse_json(read_file(E / "edges" / "index.json"), true);
    const Json endpoints = parse_json(read_file(E / "endpoint" / "index.json"), true);
    const Json* endpoint = nullptr;
    for (const Json& x : endpoints.at("attempts").as_array())
        if (x.at("status").as_string() == "screened" &&
            (endpoint_path.empty() || x.at("path").as_string() == endpoint_path)) {
            endpoint = &x;
            break;
        }
    if (!endpoint) throw std::runtime_error("no screened endpoint refinement selected");
    const fs::path folder = E / "endpoint" / endpoint->at("path").as_string();
    std::map<std::string, Json> by;
    for (const Json& x : alljson.at("attempts").as_array())
        if (x.at("status").as_string() == "screened" && !by.count(checkkey(x.at("target"))))
            by[checkkey(x.at("target"))] = x.at("base");
    const Json dst = endpoint->at("dst");
    const Json start = endpoint->at("src");
    std::vector<Json> rev = {dst, start};
    while (rev.back().at("width").as_int().get_si() != 0) {
        auto it = by.find(checkkey(rev.back()));
        if (it == by.end()) throw std::runtime_error("endpoint chain has a missing precursor");
        rev.push_back(it->second);
    }
    std::vector<Json> chain(rev.rbegin(), rev.rend());
    if (chain.size() < 3) throw std::runtime_error("endpoint chain is too short");
    std::vector<long> cuts;
    for (const Json& z : chain) cuts.push_back(z.at("cut").as_int().get_si());
    const Json FJ = parse_json(read_file(E / "frontier" / "weighted-frontiers.json"), true).at("after");
    std::vector<std::string> imports;
    const fs::path lower = folder / "coarse-lower", upper = folder / "coarse-upper";
    for (const fs::path& f : {lower, upper}) imports.push_back(module_name(nm("Bound_", f), prefix));
    struct Stage {
        long j;
        fs::path ctx;
        std::string B;
        Json details;
        std::string nextSel;
        bool has_next;
    };
    struct Branch {
        fs::path c0;
        std::vector<Stage> stages;
    };
    std::map<std::string, Branch> branches;
    for (const char* tag : {"lower", "upper"}) {
        const fs::path ep = folder / (std::string(tag) + "-endpoint");
        const fs::path branch =
            ep / parse_json(read_file(ep / "status.json"), true).at("path").as_string();
        const bool direct = branch.filename().string() == "direct-remainder";
        fs::path ctx = direct ? branch : branch / "remainder";
        const fs::path c0 = direct ? ctx / "coarse" : branch / "implies_guard";
        imports.push_back(module_name(nm("Select_", c0), prefix));
        Branch br;
        br.c0 = c0;
        for (long j = static_cast<long>(chain.size()) - 2; j >= 1; --j) {
            const fs::path proof = ctx / "coarse";
            Stage st;
            st.j = j;
            st.ctx = ctx;
            st.B = nm("Bound_", proof);
            st.details = parse_json(read_file(proof / "receipt.json"), true);
            st.has_next = false;
            if (j > 1) {
                const fs::path other = ctx / "inner" / "coarse";
                st.nextSel = nm("Select_", other);
                st.has_next = true;
                imports.push_back(module_name(st.nextSel, prefix));
            }
            br.stages.push_back(st);
            imports.push_back(module_name(st.B, prefix));
            ctx = ctx / "inner";
        }
        branches[tag] = br;
    }
    const std::string mod = out.filename().stem().string();
    std::vector<std::string> uniq;
    for (const std::string& m : imports)
        if (std::find(uniq.begin(), uniq.end(), m) == uniq.end()) uniq.push_back(m);
    std::ostringstream s;
    for (const std::string& m : uniq) s << "import " << m << "\n";
    s << "import " << module_name(frontier_module, prefix) << "\n"
      << "import SearchArithmetic\n"
      << "import LinearBinding\n"
      << "open PacSat AffinityEngine.Original AffinityEngine.FreeCutTruth AffinityEngine.WeightedTraceGeneric\n"
      << "open AffinityEngine.CarryArithmetic AffinityEngine.LinearBinding AffinityEngine.LinearTrace\n"
      << "open AffinityEngine.SearchArithmetic\n"
      << "namespace " << namespace_name(mod, prefix) << "\n"
      << "set_option maxHeartbeats 0\n"
      << "set_option maxRecDepth 80000\n"
      << "set_option linter.unusedSimpArgs false\n"
      << "abbrev F := AffinityEngine." << module_name(frontier_module, prefix) << ".F\n";
    auto low_terms = [&](long k) {
        std::vector<std::pair<Lit, Lit>> low;
        for (const Json& col : FJ.as_array()) {
            const long j = col.as_array()[0].as_int().get_si();
            const long l = col.as_array()[1].as_int().get_si();
            const long m = col.as_array()[2].as_int().get_si();
            if (j < k)
                for (long t = 0; t < m; ++t) low.push_back({j, l});
        }
        return low;
    };
    auto pow2 = [](long e) {
        mpz_class v = mpz_class(1) << e;
        return v.get_str();
    };
    for (const Json& z : chain) {
        const long k = z.at("cut").as_int().get_si();
        s << "\ndef terms" << k << " : List Term := " << fmt_pairs(low_terms(k)) << "\n"
          << "def lin" << k << " : Linear := " << coeff(z) << "\n"
          << "def q" << k << " (i : Nat → Bool) : Int := Int.ofNat (total F i terms" << k << " / "
          << pow2(k) << ")\n"
          << "def l" << k << " (i : Nat → Bool) : Int := eval (valuation F i) lin" << k << "\n"
          << "def s" << k << " (i : Nat → Bool) : Prop := InCarry (q" << k << " i) (l" << k << " i) "
          << z.at("width").as_int().get_str() << "\n";
    }
    for (std::size_t i = 1; i < cuts.size(); ++i) {
        const long a0 = cuts[i - 1], b0 = cuts[i];
        const long gap = b0 - a0;
        std::vector<std::pair<Lit, Lit>> M;
        for (const Json& col : FJ.as_array()) {
            const long j = col.as_array()[0].as_int().get_si();
            const long l = col.as_array()[1].as_int().get_si();
            const long m = col.as_array()[2].as_int().get_si();
            if (a0 <= j && j < b0)
                for (long t = 0; t < m; ++t) M.push_back({j - a0, l});
        }
        s << "\ndef mid" << b0 << " : List Term := " << fmt_pairs(M) << "\n"
          << "def mix" << b0 << " (i : Nat → Bool) : Int := Int.ofNat (total F i mid" << b0 << ")\n"
          << "def diffLin" << b0 << " : Linear := lin" << a0 << " ++ wpLinear mid" << b0
          << " ++ scale (-" << pow2(gap) << ") lin" << b0 << "\n"
          << "def diff" << b0 << " (i : Nat → Bool) : Int := eval (valuation F i) diffLin" << b0
          << "\n"
          << "theorem diffVal" << b0 << " (i : Nat → Bool) :\n"
          << "  diff" << b0 << " i = l" << a0 << " i + mix" << b0 << " i - (" << pow2(gap)
          << ":Int) * l" << b0 << " i := by\n"
          << "  simp only [diff" << b0 << ",diffLin" << b0 << ",l" << a0 << ",l" << b0 << ",mix" << b0
          << ",evalAppend,wpSound,evalScale,Int.neg_mul,Int.sub_eq_add_neg]\n"
          << "theorem trans" << b0 << " (i : Nat → Bool) :\n"
          << "  q" << b0 << " i = (q" << a0 << " i + mix" << b0 << " i) / (" << pow2(gap)
          << ":Int) := by\n"
          << "  have W := sameTotal F i terms" << b0 << " (terms" << a0 << " ++ mid" << b0
          << ".map (bump " << a0 << ")) (by native_decide)\n"
          << "  rw [totalAppend,totalShift] at W\n"
          << "  unfold q" << b0 << "\n"
          << "  rw [W]\n"
          << "  exact intQuotientAt (total F i terms" << a0 << ") (total F i mid" << b0 << ") " << a0
          << " " << gap << "\n"
          << "theorem residual" << b0 << " (i : Nat → Bool) :\n"
          << "    q" << b0 << " i - l" << b0 << " i = (diff" << b0 << " i + (q" << a0 << " i - l"
          << a0 << " i)) / (" << pow2(gap) << ":Int) := by\n"
          << "  have Q : diff" << b0 << " i + (q" << a0 << " i-l" << a0 << " i) = q" << a0 << " i+mix"
          << b0 << " i-(" << pow2(gap) << ":Int)*l" << b0 << " i := by\n"
          << "    rw [diffVal" << b0 << "]; ring\n"
          << "  rw [Q,Int.sub_mul_ediv_left _ _ (by decide),trans" << b0 << " i]\n";
    }
    const long dcut = dst.at("cut").as_int().get_si();
    s << align("topAlignL", nm("Bound_", lower), dcut, prefix);
    s << align("topAlignU", nm("Bound_", upper), dcut, prefix);
    std::vector<std::string> prev_hyp, prev_args;
    for (std::size_t i = 0; i + 1 < cuts.size(); ++i) {
        prev_hyp.push_back("(hs" + std::to_string(cuts[i]) + " : s" + std::to_string(cuts[i]) + " i)");
        prev_args.push_back("hs" + std::to_string(cuts[i]));
    }
    const std::string prevHyp = join(prev_hyp, " ");
    const std::string prevArgs = join(prev_args, " ");
    for (const auto& [direction, br] : branches) {
        const std::string tag = direction == "lower" ? "L" : "U";
        const int desired = tag == "L" ? 1 : 0;
        s << align("endpointAlign" + tag, nm("Select_", br.c0), dcut, prefix);
        for (auto it = br.stages.rbegin(); it != br.stages.rend(); ++it) {
            const Stage& st = *it;
            const long cut = cuts[static_cast<std::size_t>(st.j)];
            const long prev = cuts[static_cast<std::size_t>(st.j - 1)];
            const mpz_class Pp = mpz_class(1) << (cut - prev);
            s << align("boundAlign" + tag + std::to_string(cut), st.B, cut, prefix);
            if (st.has_next) s << align("selAlign" + tag + std::to_string(cut), st.nextSel, cut, prefix);
            const long assumption = st.details.at("assumption").as_int().get_si();
            const std::string M0 = namespace_name(st.B, prefix);
            const std::string Htag = "need" + tag + std::to_string(cut);
            s << "\nprivate theorem " << Htag << " (i : Nat → Bool) " << prevHyp << "\n"
              << "    (guard : " << M0 << ".F.denote i " << assumption << " = true) :\n"
              << "    q" << cut << " i - l" << cut << " i = " << desired << " := by\n"
              << "  have R := " << M0 << ".bound i" << (assumption != 1 ? " guard" : "") << "\n"
              << "  rw [boundAlign" << tag << cut << " i] at R\n"
              << "  have pd := hs" << prev << "\n"
              << "  have cur := hs" << cut << "\n"
              << "  unfold s" << prev << " InCarry at pd\n"
              << "  unfold s" << cut << " InCarry at cur\n";
            const std::string rhs = desired
                ? "(" + Pp.get_str() + ":Int) ≤ diff" + std::to_string(cut) + " i + (q" +
                      std::to_string(prev) + " i - l" + std::to_string(prev) + " i)"
                : "diff" + std::to_string(cut) + " i + (q" + std::to_string(prev) + " i-l" +
                      std::to_string(prev) + " i) < (" + Pp.get_str() + ":Int)";
            s << "  have attr : " << rhs << " := by\n";
            if (!st.has_next) {
                s << "    omega\n";
            } else {
                const std::string sel = namespace_name(st.nextSel, prefix);
                const long Pnext =
                    parse_json(read_file(st.ctx / "inner" / "coarse" / "receipt.json"), true)
                        .at("assumption").as_int().get_si();
                s << "    by_cases h : diff" << cut << " i = (" << mpz_class(Pp - 1).get_str()
                  << ":Int)\n"
                  << "    · have h0 : eval (valuation " << sel << ".F i) " << sel
                  << ".initial = (" << mpz_class(Pp - 1).get_str() << ":Int) := by\n"
                  << "        rw [selAlign" << tag << cut << " i]\n"
                  << "        exact h\n"
                  << "      have p := prefixDenote (by native_decide : prefixCheck " << M0 << ".F "
                  << sel << ".F = true) i " << assumption << " (by native_decide)\n"
                  << "      have gp : " << sel << ".F.denote i " << assumption
                  << " = true := p.symm.trans guard\n"
                  << "      have nextG : " << sel << ".F.denote i " << Pnext << " = true := " << sel
                  << ".explains i h0 gp\n"
                  << "      have V := need" << tag << prev << " i " << prevArgs << " nextG\n"
                  << "      omega\n"
                  << "    · omega\n";
            }
            if (desired) {
                s << "  have result : 1 ≤ q" << cut << " i - l" << cut << " i := by\n"
                  << "    rw [residual" << cut << " i]\n"
                  << "    exact (Int.le_ediv_iff_mul_le (by decide : (0:Int) < " << Pp.get_str()
                  << ")).mpr (by simpa using attr)\n"
                  << "  omega\n";
            } else {
                s << "  have result : q" << cut << " i - l" << cut << " i < 1 := by\n"
                  << "    rw [residual" << cut << " i]\n"
                  << "    exact (Int.ediv_lt_iff_lt_mul (by decide : (0:Int) < " << Pp.get_str()
                  << ")).mpr (by simpa using attr)\n"
                  << "  omega\n";
            }
        }
    }
    const long top = cuts.back(), bl = cuts[cuts.size() - 2];
    const mpz_class Dd = mpz_class(1) << (top - bl);
    s << "\ntheorem compose (i : Nat → Bool) " << prevHyp << " : s" << top << " i := by\n"
      << "  have Lo := " << namespace_name(nm("Bound_", lower), prefix) << ".bound i\n"
      << "  have Hi := " << namespace_name(nm("Bound_", upper), prefix) << ".bound i\n"
      << "  rw [topAlignL i] at Lo\n"
      << "  rw [topAlignU i] at Hi\n"
      << "  have hB := hs" << bl << "\n"
      << "  unfold s" << bl << " InCarry at hB\n";
    for (const auto& [direction, br2] : branches) {
        const std::string tag = direction == "lower" ? "L" : "U";
        const std::string S0 = namespace_name(nm("Select_", br2.c0), prefix);
        const int desired = tag == "L" ? 1 : 0;
        const std::string rhs = desired
            ? "0 ≤ diff" + std::to_string(top) + " i + (q" + std::to_string(bl) + " i-l" +
                  std::to_string(bl) + " i)"
            : "diff" + std::to_string(top) + " i + (q" + std::to_string(bl) + " i-l" +
                  std::to_string(bl) + " i) < (" + Dd.get_str() + ":Int)";
        const mpz_class hval = desired ? mpz_class(-1) : mpz_class(Dd - 1);
        const std::string bb = br2.stages.front().B;
        const long guard = br2.stages.front().details.at("assumption").as_int().get_si();
        s << "  have end" << tag << " : " << rhs << " := by\n"
          << "    by_cases H : diff" << top << " i = (" << hval.get_str() << ":Int)\n"
          << "    · have H0 : eval (valuation " << S0 << ".F i) " << S0 << ".initial = ("
          << hval.get_str() << ":Int) := by rw [endpointAlign" << tag << " i]; exact H\n"
          << "      have predicate := " << S0 << ".explains i H0\n"
          << "      have p := prefixDenote (by native_decide :\n"
          << "          prefixCheck " << S0 << ".F AffinityEngine." << module_name(bb, prefix)
          << ".F = true) i " << guard << " (by native_decide)\n"
          << "      have result := need" << tag << bl << " i " << prevArgs
          << " (p.symm.trans predicate)\n"
          << "      omega\n"
          << "    · omega\n";
    }
    s << "  have Z : q" << top << " i-l" << top << " i = 0 := by\n"
      << "    rw [residual" << top << " i]\n"
      << "    have A : (0:Int) ≤ (diff" << top << " i + (q" << bl << " i-l" << bl << " i)) / ("
      << Dd.get_str() << ":Int) :=\n"
      << "      (Int.le_ediv_iff_mul_le (by decide : (0:Int)<" << Dd.get_str()
      << ")).mpr (by simpa using endL)\n"
      << "    have B : (diff" << top << " i + (q" << bl << " i-l" << bl << " i)) / ("
      << Dd.get_str() << ":Int) < 1 :=\n"
      << "      (Int.ediv_lt_iff_lt_mul (by decide : (0:Int)<" << Dd.get_str()
      << ")).mpr (by simpa using endU)\n"
      << "    omega\n"
      << "  unfold s" << top << " InCarry\n"
      << "  omega\n\n"
      << "#print axioms compose\nend " << namespace_name(mod, prefix) << "\n";
    write_file(out, s.str());
}

}  // namespace affinity_engine::detail::emit
