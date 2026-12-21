// Internal: M5 P4 proof-source generators (see detail/emit.hpp).
#include "affinity_engine/detail/emit.hpp"

#include "affinity_engine/detail/io.hpp"

#include <algorithm>
#include <array>
#include <cctype>
#include <cstdlib>
#include <fstream>
#include <functional>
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
[[nodiscard]] bool units_conflict(const std::set<long>& candidate, const std::vector<long>& hints,
                                  const std::map<long, std::set<long>>& db) {
    std::set<long> assumed;
    for (long v : candidate) assumed.insert(-v);
    for (long v : assumed)
        if (assumed.count(-v)) return true;
    for (long hint : hints) {
        if (hint <= 0 || !db.count(hint)) return false;
        const std::set<long>& clause = db.at(hint);
        for (long v : assumed)
            if (clause.count(v)) return false;
        std::set<long> left;
        for (long v : clause)
            if (!assumed.count(-v)) left.insert(v);
        if (left.empty()) return true;
        if (left.size() != 1) return false;
        assumed.insert(*left.begin());
    }
    return false;
}
}  // namespace

bool screen_rup_check(const fs::path& cnf, std::string_view proof) {
    std::map<long, std::set<long>> db;
    {
        std::ifstream src(cnf);
        if (!src) throw std::runtime_error("cannot read CNF " + cnf.string());
        std::vector<long> clauses;
        bool have_header = false;
        long maxvar = 0, count = 0;
        std::string line;
        while (std::getline(src, line)) {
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
            while (ns >> n) {
                if (n == 0) {
                    db[static_cast<long>(db.size()) + 1] = {clauses.begin(), clauses.end()};
                    clauses.clear();
                } else if (!have_header || std::labs(n) > maxvar) {
                    return false;
                } else {
                    clauses.push_back(n);
                }
            }
        }
        if (!clauses.empty() || static_cast<long>(db.size()) != count) return false;
        for (auto& [k, v] : db)
            if (v.empty()) return true;
    }
    long last = static_cast<long>(db.size());
    std::stringstream ps{std::string(proof)};
    std::string line;
    while (std::getline(ps, line)) {
        std::istringstream ss(line);
        std::vector<std::string> tok;
        std::string t;
        while (ss >> t) tok.push_back(t);
        if (tok.empty() || tok[0] == "c") continue;
        long cid = std::stol(tok[0]);
        if (tok.size() < 2 || tok.back() != "0") return false;
        if (tok[1] == "d") {
            for (std::size_t i = 2; i + 1 < tok.size(); ++i) db.erase(std::stol(tok[i]));
            continue;
        }
        std::vector<long> nums;
        for (std::size_t i = 1; i < tok.size(); ++i) nums.push_back(std::stol(tok[i]));
        auto it0 = std::find(nums.begin(), nums.end(), 0L);
        if (it0 == nums.end()) return false;
        std::set<long> candidate(nums.begin(), it0);
        std::vector<long> hints(it0 + 1, nums.end() - 1);
        if (cid <= last || !units_conflict(candidate, hints, db)) return false;
        if (candidate.empty()) return true;
        db[cid] = candidate;
        last = cid;
    }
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
    std::string cmd = "zstd -dc '" + (folder / "proof.lrat.zst").string() + "' > '" + l.string() + "'";
    if (std::system(cmd.c_str()) != 0) throw std::runtime_error("zstd failed for " + folder.string());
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
        rows.push_back("(" + std::to_string(-(1LL << column)) + ", ⟨" + array_text(pins) + ", [" +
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
      << "    Int.ofNat (total " << term << ".G i " << term << ".lowTokens / " << (1LL << high) << ") =\n"
      << "    eval (valuation " << term << ".G i) " << term << ".carryLin := by\n";
    if (route.steps.empty()) {
        s << "  simp [" << term << ".lowTokens, " << term << ".carryLin, total, eval, valuation]\n";
    } else {
        const std::string last = names.back();
        const std::string tms = route.steps.back().bridge ? ("terms" + std::to_string(high)) : "dstTerms";
        const std::string lin = route.steps.back().bridge ? ("lin" + std::to_string(high)) : "dstLin";
        s << "  have H := atCarry i\n"
          << "  change InCarry (Int.ofNat (total F i " << last << "." << tms << " / " << (1LL << high)
          << "))\n    (eval (valuation F i) " << last << "." << lin << ") 0 at H\n"
          << "  have h : Int.ofNat (total F i " << last << "." << tms << " / " << (1LL << high)
          << ") =\n      eval (valuation F i) " << last << "." << lin
          << " := le_antisymm (by simpa only [add_zero] using H.2) H.1\n"
          << "  have t := totalPrefix F " << term << ".G graphPrefix i " << last << "." << tms
          << " (by native_decide)\n"
          << "  have r := affinePrefix F " << term << ".G graphPrefix i " << last << "." << lin
          << " (by native_decide)\n"
          << "  change Int.ofNat (total " << term << ".G i " << last << "." << tms << " / "
          << (1LL << high) << ") =\n    eval (valuation " << term << ".G i) " << last << "." << lin
          << "\n  rw [← t,← r]\n  exact h\n";
    }
    s << "\n\ntheorem bitProof (i : Nat → Bool) :\n"
      << "    total F i AffinityEngine." << front << ".frontier / " << (1LL << target) << " % 2 =\n"
      << "    bitN (source.denote i " << n << ") := by\n"
      << "  have t := totalPrefix F " << term << ".G graphPrefix i AffinityEngine." << front
      << ".frontier (by native_decide)\n  rw [t]\n  exact " << term << ".closedFromCarry i (terminalPremise i)\n\n"
      << "theorem retained (i : Nat → Bool) :\n"
      << "    (source.outputs[" << order << "]?).map (source.denote i) =\n"
      << "    some (decide (total F i AffinityEngine." << front << ".frontier / " << (1LL << target)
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
    const long long M = 1LL << (d + 1);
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
      << "    (total G i frontier / " << (1LL << (cut + d)) << ") % 2 = bitN (source.denote i " << src
      << ") := by\n"
      << "  have D := rawWord i carryExact\n"
      << "  have Q : total G i frontier / 2^(" << cut << "+" << d
      << ") =\n       (total G i lowTokens / 2^" << cut << " + total G i midTokens) / 2^" << d
      << " := by\n    rw [split i,quotientAt]\n  norm_num only [Nat.reducePow,Nat.reduceAdd] at Q\n"
      << "  rw [Q,rawToTerminal i]\n"
      << "  have m : (total G i lowTokens / 2^" << cut << " + total G i midTokens) / " << (1LL << d)
      << " % 2 =\n    total G i wordTerms / " << (1LL << d) << " % 2 := by omega\n"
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
      << "theorem modulo (i : Nat → Bool) : total F i start % " << (1LL << width)
      << " = total F i frontier % " << (1LL << width) << " := by\n"
      << "  rw [exactMoves i]\n"
      << "  exact totalMod F i " << (1LL << width) << " finish frontier (by native_decide)\n"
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
    const long long D = 1LL << d;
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
      << "  InCarry (Int.ofNat (total F i srcTerms / " << (1LL << q0) << "))\n"
      << "    (eval (valuation F i) srcLin) " << src.at("width").as_int().get_si() << "\n\n"
      << "def upperResult (i : Nat → Bool) : Prop :=\n"
      << "  InCarry (Int.ofNat (total F i dstTerms / " << (1LL << q1) << "))\n"
      << "    (eval (valuation F i) dstLin) " << dst.at("width").as_int().get_si() << "\n\n"
      << "private theorem window (i : Nat → Bool) :\n"
      << "    Int.ofNat (total F i dstTerms / " << (1LL << q1) << ") =\n"
      << "    (Int.ofNat (total F i srcTerms / " << (1LL << q0) << ") + Int.ofNat (total F i "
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
      << ((dst.at("width").as_int().get_si() + 1) * D - src.at("width").as_int().get_si())
      << ":Int) := by\n"
      << "  have E := equalAffine F i start " << hi << ".initial (by native_decide)\n"
      << "  have B := affinePrefix F " << hi << ".F hiPrefix i " << hi << ".initial (by native_decide)\n"
      << "  rw [E,B]\n  exact " << hi << ".bound i\n\n"
      << "theorem follows (i : Nat → Bool) (H : lowerInput i) : upperResult i := by\n"
      << "  unfold upperResult\n  rw [window]\n  have lo := loBound i\n  have hi := hiBound i\n"
      << "  rw [startEval i] at lo hi\n"
      << "  exact bridge (Int.ofNat (total F i srcTerms / " << (1LL << q0)
      << ")) (Int.ofNat (total F i midTerms))\n"
      << "    (eval (valuation F i) srcLin) (" << src.at("width").as_int().get_si()
      << ":Int) (eval (valuation F i) dstLin)\n"
      << "    (" << dst.at("width").as_int().get_si() << ":Int) (" << D << ":Int) (by decide) H lo hi\n\n"
      << "#print axioms follows\nend " << namespace_name(name, prefix) << "\n";
    write_file(out, s.str());
}

}  // namespace affinity_engine::detail::emit
