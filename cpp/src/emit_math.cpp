// Internal: M5 P4 proof-source generators for the partial-product rows and the
// row/word join (emit_row_aliases.py, emit_booth_math.py, emit_math_join.py).
// The geometry helpers mirror partial_product_model.py / booth_candidates.py /
// input_spec.py; the string templates mirror the Python emitters byte for byte.
#include "affinity_engine/detail/emit.hpp"

#include "affinity_engine/detail/io.hpp"
#include "affinity_engine/detail/sha256.hpp"
#include "m5deps/cadical_solver.hpp"

#include <algorithm>
#include <array>
#include <cstdlib>
#include <fstream>
#include <map>
#include <set>
#include <sstream>
#include <stdexcept>
#include <sys/wait.h>

#include <gmpxx.h>

namespace affinity_engine::detail::emit {

namespace {

using spec::BitSource;
using spec::InputSpec;
using spec::Operand;

[[nodiscard]] std::string joinstr(const std::vector<std::string>& parts, const std::string& sep) {
    std::string out;
    for (std::size_t i = 0; i < parts.size(); ++i) {
        if (i) out += sep;
        out += parts[i];
    }
    return out;
}

[[nodiscard]] std::vector<std::string> strlist(const std::vector<Lit>& xs) {
    std::vector<std::string> p;
    for (Lit x : xs) p.push_back(std::to_string(x));
    return p;
}

[[nodiscard]] std::vector<std::string> strlist(const std::vector<long>& xs) {
    std::vector<std::string> p;
    for (long x : xs) p.push_back(std::to_string(x));
    return p;
}

// Python ``str([a, b, ...])`` for integer lists (", " separators).
[[nodiscard]] std::string fmt_list(const std::vector<long>& xs) {
    return "[" + joinstr(strlist(xs), ", ") + "]";
}

// Python ``str([(a, b), ...])``.
[[nodiscard]] std::string fmt_pairs(const std::vector<std::pair<long, long>>& xs) {
    std::vector<std::string> parts;
    for (const auto& [a, b] : xs)
        parts.push_back("(" + std::to_string(a) + ", " + std::to_string(b) + ")");
    return "[" + joinstr(parts, ", ") + "]";
}

// ``2^e`` as an exact decimal string.
[[nodiscard]] std::string p2str(long e) {
    mpz_class v = mpz_class(1) << e;
    return v.get_str();
}

// A ``⟨a, b, c, d⟩`` QuadLit term.
[[nodiscard]] std::string quad(const std::vector<long>& xs) {
    return "⟨" + joinstr(strlist(xs), ", ") + "⟩";
}

[[nodiscard]] std::string hexstr(const std::string& bytes) {
    static const char* hexd = "0123456789abcdef";
    std::string hx;
    for (unsigned char ch : bytes) {
        hx += hexd[ch >> 4];
        hx += hexd[ch & 15];
    }
    return hx;
}

}  // namespace

// ---- partial_product_model.py geometry --------------------------------------
int model_stride(const std::string& model) {
    if (model == "radix8") return 3;
    if (model == "radix4") return 2;
    return 1;
}
long model_row_count(const std::string& model, long width) {
    const int stride = model_stride(model);
    return model == "simple" ? width : (width + stride) / stride;
}
long model_row_width(const std::string& model, long width) {
    return model == "simple" ? width : width + model_stride(model);
}
bool cross_term_row(const InputSpec& sp) {
    return sp.a.signed_ && sp.b.signed_ &&
           static_cast<long>(sp.result_width) >
               static_cast<long>(sp.a.width) + static_cast<long>(sp.b.width);
}
std::pair<const Operand*, const Operand*> operand_roles(const InputSpec& sp, bool swap) {
    return swap ? std::make_pair(&sp.b, &sp.a) : std::make_pair(&sp.a, &sp.b);
}
bool operand_is_contiguous(const Operand& op) {
    for (const BitSource& b : op.bits)
        if (b.kind != BitSource::Kind::Pi) return false;
    if (op.bits.empty()) return false;
    const int first = op.bits[0].index;
    for (unsigned k = 0; k < op.width; ++k)
        if (op.bits[k].index != first + static_cast<int>(k)) return false;
    return true;
}
std::vector<Lit> operand_literals(const Operand& op) {
    std::vector<Lit> lits;
    for (unsigned k = 0; k < op.width; ++k) lits.push_back(op.pu_literal(k));
    return lits;
}
std::string lean_input_word(long offset, long width) {
    return "inputNat i " + std::to_string(offset) + " " + std::to_string(width);
}
std::string lean_operand_word(const Operand& op) {
    if (operand_is_contiguous(op)) return lean_input_word(op.bits[0].index, op.width);
    return "wordOf i [" + joinstr(strlist(operand_literals(op)), ", ") + "]";
}
// The `AEAudit.Bit` list literal of an operand (for an `AEAudit.Operand` value).
std::string lean_operand_literal(const Operand& op) {
    std::vector<std::string> bits;
    for (unsigned k = 0; k < op.width; ++k) {
        const BitSource& b = op.bits[k];
        if (b.kind == BitSource::Kind::Const)
            bits.push_back(std::string("AEAudit.Bit.const ") + (b.value ? "true" : "false"));
        else
            bits.push_back("AEAudit.Bit.pi " + std::to_string(b.index));
    }
    return joinstr(bits, ", ");
}
std::vector<std::string> row_kinds(const std::string& model, const InputSpec& sp, bool swap) {
    const auto [recoder, data] = operand_roles(sp, swap);
    std::vector<std::string> kinds;
    const long nrows = model == "simple" ? static_cast<long>(recoder->width)
                                         : model_row_count(model, recoder->width);
    for (long i = 0; i < nrows; ++i) kinds.push_back("data");
    if (model == "simple" && recoder->signed_) kinds.push_back("corr_recoder");
    if (data->signed_) kinds.push_back("corr_data");
    if (cross_term_row(sp)) kinds.push_back("cross");
    return kinds;
}
std::vector<Lit> control_pins(const Operand& op, long row, int stride) {
    const Lit msb = op.signed_ ? op.pu_literal(op.width - 1) : 0;
    auto pin = [&](long idx) -> Lit {
        if (idx < 0) return 0;
        if (idx < static_cast<long>(op.width)) return op.pu_literal(static_cast<unsigned>(idx));
        return msb;
    };
    std::vector<Lit> pins;
    for (long j = -1; j < stride; ++j) pins.push_back(pin(stride * row + j));
    if (stride == 1 || stride == 3) return pins;
    return {pins[0], pins[1], 0, pins[2]};  // stride == 2
}

// ---- emit_row_aliases.py ----------------------------------------------------
void emit_row_aliases(const fs::path& manifest, const fs::path& prefix_aig, const fs::path& out,
                      const std::string& solver, const std::string& base_module,
                      const std::string& base_field, const std::string& prefix,
                      const fs::path& reference_base) {
    const aig::Aig aig = aig::Aig::parse(read_file(prefix_aig));
    const unsigned n = aig.input_count;
    const Json rows = parse_json(read_file(manifest), true);
    const fs::path base = prefixed_dir(out, prefix);
    // The whole-word aggregate regenerates the row modules into a scratch tree so
    // it can byte-compare them against the independently audited sources; those
    // audited sources bake the *evidence directory* into every `include_str`.
    // ``reference_base`` splits the two roots: evidence is still written under
    // ``base`` (and must match the referenced bytes), while the generated Lean
    // names the audited module directory the committed certificate actually
    // compiled against.
    const bool verify_reference = !reference_base.empty();
    const fs::path ref_base = verify_reference ? reference_base : base;

    long ri = 0;
    for (const Json& row : rows.as_array()) {
        std::vector<std::pair<Lit, Lit>> aliases;
        for (const Json& pair : row.at("aliases").as_array())
            aliases.push_back({pair.as_array()[0].as_int().get_si(),
                               pair.as_array()[1].as_int().get_si()});
        const long sign = row.at("sign").as_int().get_si();
        const long ref_sign =
            row.find("reference_sign") ? row.at("reference_sign").as_int().get_si() : sign;
        if (ref_sign != sign) aliases.push_back({ref_sign, sign});
        const std::string ns = namespace_name("FreshAlias" + std::to_string(ri), prefix);
        const std::string bm = module_name(base_module, prefix);
        const fs::path module = base / ("FreshAlias" + std::to_string(ri) + ".lean");
        if (aliases.empty()) {
            write_file(module,
                "\nimport PairCheck\nimport " + bm + "\n"
                "open PacSat AffinityEngine.PairCheck\nnamespace " + ns + "\n"
                "abbrev F := AffinityEngine." + bm + "." + base_field + "\n"
                "def pairs : List Pair := []\n"
                "theorem exact (i : Nat → Bool) (p : Pair) (h : p ∈ pairs) :\n"
                "    F.denote i p.left = F.denote i p.right := by\n"
                "  simp [pairs] at h\n"
                "end " + ns + "\n");
            ++ri;
            continue;
        }
        aig::Builder b(n);
        b.set_gates_with_canon(aig.ands);
        Lit root = 0;
        std::string tree = "(.leaf 0)";
        std::vector<std::array<Lit, 5>> pairs;
        const fs::path f = base / ("row" + std::to_string(ri));
        const fs::path rf = ref_base / ("row" + std::to_string(ri));
        fs::create_directories(f);
        for (const auto& [l, r] : aliases) {
            const Lit x = b.land(l, static_cast<Lit>(r ^ 1));
            const Lit y = b.land(static_cast<Lit>(l ^ 1), r);
            const Lit z = b.lor(x, y);
            pairs.push_back({l, r, z, x, y});
            const Lit neu = b.lor(root, z);
            if (root == 0) {
                tree = "(.leaf " + std::to_string(z) + ")";
            } else if (neu != root) {
                const std::string old = "(.leaf " + std::to_string(z) + ")";
                const aig::Pair& g = b.gates().at((neu >> 1) - n - 1);
                if (!((g[0] == (root ^ 1) && g[1] == (z ^ 1)) ||
                      (g[1] == (root ^ 1) && g[0] == (z ^ 1))))
                    throw std::runtime_error("alias tree does not reconverge");
                tree = (g[0] == (root ^ 1))
                           ? ("(.or " + std::to_string(neu) + " " + tree + " " + old + ")")
                           : ("(.or " + std::to_string(neu) + " " + old + " " + tree + ")");
            }
            root = neu;
        }
        const std::string cnf = aig::dimacs(b.gates(), n, root);
        const std::vector<unsigned> live_nodes = aig::cone(b.gates(), n, root);
        write_file(f / "graph.hex", hexstr(b.encode({static_cast<aig::Lit>(root)})));
        write_file(f / "mismatch.cnf", cnf);
        std::string nodes;
        for (std::size_t k = 0; k < live_nodes.size(); ++k) {
            nodes += std::to_string(static_cast<long long>(live_nodes[k]) -
                                    static_cast<long long>(n) - 1);
            if (k + 1 < live_nodes.size()) nodes += " ";
        }
        write_file(f / "nodes", nodes);
        std::vector<std::string> ple;
        for (const auto& p : pairs) {
            std::vector<std::string> q;
            for (Lit v : p) q.push_back(std::to_string(v));
            ple.push_back("⟨" + joinstr(q, ", ") + "⟩");
        }
        const std::string pairs_lean = "[" + joinstr(ple, ", ") + "]";
        // M5 deps phase3: in-process CaDiCaL (was `cadical --lrat --no-binary
        // <cnf> <proof> > solve.log`); reproduce the redirect and result lines.
        (void)solver;
        const fs::path cnf_path = f / "mismatch.cnf";
        const fs::path proof = f / "proof.lrat";
        m5deps::StdoutRedirect redirect(f / "solve.log");
        const m5deps::CadicalOutcome outcome = m5deps::run_cadical_inproc(
            cnf_path, proof, /*conflicts=*/0, /*lrat=*/true, /*no_binary=*/true,
            /*quiet=*/false, /*seed=*/-1, /*seconds=*/0.0, /*proof_cap_bytes=*/-1,
            /*cancel=*/{}, /*print_result=*/true);
        const int code = outcome.status;
        if (code != 20)
            throw std::runtime_error("row " + std::to_string(ri) + " solver status " +
                                     std::to_string(code));
        write_file(module,
            "\nimport TseitinLast\nimport PairCheck\nimport " + bm + "\n"
            "open PacSat AffinityEngine.Original AffinityEngine.Tseitin AffinityEngine.CertifiedLRAT\n"
            "open AffinityEngine.OrTree AffinityEngine.PairCheck AffinityEngine.FreeCutTruth\n"
            "namespace " + ns + "\n"
            "set_option maxHeartbeats 0\n"
            "set_option maxRecDepth 100000\n"
            "abbrev F := AffinityEngine." + bm + "." + base_field + "\n"
            "opaque graph : Aig := fromFile (include_str \"" + (rf / "graph.hex").string() +
            "\") #[] #[]\n"
            "theorem graphPrefix : prefixCheck F graph = true := by native_decide\n"
            "private def C := include_str \"" + (rf / "mismatch.cnf").string() + "\"\n"
            "private def P := include_str \"" + (rf / "proof.lrat").string() + "\"\n"
            "private def ns := readNodes (include_str \"" + (rf / "nodes").string() + "\")\n"
            "def tree : Tree := " + tree + "\n"
            "def pairs : List Pair := " + pairs_lean + "\n"
            "private theorem treeOk : tree.check graph = true := by native_decide\n"
            "private theorem treeHead : tree.head = " + std::to_string(root) +
            " := by native_decide\n"
            "private theorem pairsOk : pairs.all (pairCheck graph) = true := by native_decide\n"
            "private theorem covered : pairs.all (fun a => decide (a.bad ∈ tree.leaves)) = true "
            ":= by native_decide\n"
            "private theorem pairBound : pairs.all (fun a => decide (a.left < 2*F.M ∧ a.right < "
            "2*F.M)) = true := by native_decide\n"
            "theorem rootFalse (i : Nat → Bool) : graph.denote i " + std::to_string(root) +
            " = false :=\n"
            "  parsedUnsat_root_false_last graph (by native_decide) " + std::to_string(root) +
            " (by native_decide) ns\n"
            "    (by\n"
            "      have H : ns.all (fun k => decide (k < graph.ands.size)) = true := by "
            "native_decide\n"
            "      simpa [List.all_eq_true] using H)\n"
            "    C (by native_decide) (exactCheck_sound _ P.toUTF8 (by native_decide)) i\n"
            "theorem exact (i : Nat → Bool) (p : Pair) (h : p ∈ pairs) :\n"
            "    F.denote i p.left = F.denote i p.right := by\n"
            "  have b := of_decide_eq_true (List.all_eq_true.mp pairBound p h)\n"
            "  have q := of_decide_eq_true (List.all_eq_true.mp covered p h)\n"
            "  have falseBad := leafFalse graph tree treeOk i (treeHead ▸ rootFalse i) _ q\n"
            "  exact (prefixDenote graphPrefix i _ b.1).trans\n"
            "    ((pairSound graph p (List.all_eq_true.mp pairsOk p h) i falseBad).trans\n"
            "      (prefixDenote graphPrefix i _ b.2).symm)\n"
            "end " + ns + "\n");
        if (verify_reference) {
            // The Lean above references the audited evidence directory, not this
            // scratch copy.  Require every referenced byte to be exactly what was
            // just regenerated, so a tampered `graph.hex`/`mismatch.cnf`/
            // `proof.lrat`/`nodes` cannot be smuggled in through `include_str`
            // (those inputs are not covered by the audit index's source hashes).
            for (const char* name : {"graph.hex", "mismatch.cnf", "proof.lrat", "nodes"}) {
                if (!fs::is_regular_file(rf / name))
                    throw std::runtime_error("the audited row evidence " + (rf / name).string() +
                                             " referenced by the regenerated module is missing");
                if (read_file(f / name) != read_file(rf / name))
                    throw std::runtime_error("the regenerated row evidence " + std::string(name) +
                                             " disagrees with the audited " + (rf / name).string());
            }
        }
        ++ri;
    }
}

// ---- emit_booth_math.py -----------------------------------------------------
namespace {

const char* kPre =
    "open scoped BigOperators\n"
    "open PacSat AffinityEngine.FreeCutTruth AffinityEngine.Original AffinityEngine.WeightedTraceGeneric\n"
    "open AffinityEngine.CarryArithmetic AffinityEngine.BoothArithmetic\n"
    "open AffinityEngine.FreshBoothBase\n"
    "set_option maxHeartbeats 0\n"
    "set_option maxRecDepth 40000\n"
    "set_option linter.unusedSimpArgs false\n";

// The fixed ``FreshWord`` proof machine, parameterised only by ``n`` (and ``2n``).
[[nodiscard]] std::string word_block(unsigned n) {
    const std::string nn = std::to_string(n);
    const std::string twon = std::to_string(2 * n);
    return
        "theorem pi (i : Nat → Bool) (l : Nat) (even : l%2=0) (nn : l≠0) (b : l≤" + twon + ") :\n"
        "  F.denote i l = i l := Aig.denote_input F i even nn (inputCount.symm ▸ b)\n"
        "\n"
        "def inputNat (i : Nat → Bool) (off width : Nat) : Nat :=\n"
        "  ∑ k ∈ Finset.range width, bitN (i (2*(off+k+1))) * 2^k\n"
        "\n"
        "def wordOf (i : Nat → Bool) : List Nat → Nat\n"
        "  | [] => 0\n"
        "  | l :: ls => bitN (F.denote i l) + 2 * wordOf i ls\n"
        "\n"
        "theorem wordOf_wh (i : Nat → Bool) (ls : List Nat) :\n"
        "    Int.ofNat (wordOf i ls) = wh F i ls := by\n"
        "  induction ls with\n"
        "  | nil => simp [wordOf,wh,val]\n"
        "  | cons l ls ih =>\n"
        "    have ih' : (↑(wordOf i ls) : Int) = val (List.map (F.denote i) ls) := by\n"
        "      rw [← Int.ofNat_eq_natCast]; exact ih\n"
        "    simp only [wordOf,wh,List.map_cons,val,bi]\n"
        "    simp only [Int.ofNat_eq_natCast, Nat.cast_add, Nat.cast_mul, Nat.cast_ofNat]\n"
        "    rw [ih']\n"
        "\n"
        "theorem wordFun_wordOf (i : Nat → Bool) (ls : List Nat) :\n"
        "    word (fun k => F.denote i (ls.getD k 0)) ls.length = Int.ofNat (wordOf i ls) := by\n"
        "  induction ls with\n"
        "  | nil => simp [word,wordOf]\n"
        "  | cons l ls ih =>\n"
        "    unfold word\n"
        "    rw [List.length_cons, Finset.sum_range_succ']\n"
        "    have htail : (∑ k ∈ Finset.range ls.length,\n"
        "        bval (fun k => F.denote i ((l::ls).getD k 0)) (k+1) * (2:Int)^(k+1))\n"
        "      = 2 * Int.ofNat (wordOf i ls) := by\n"
        "      have hcongr : (∑ k ∈ Finset.range ls.length,\n"
        "            bval (fun k => F.denote i ((l::ls).getD k 0)) (k+1) * (2:Int)^(k+1))\n"
        "          = (∑ k ∈ Finset.range ls.length,\n"
        "            (bval (fun k => F.denote i (ls.getD k 0)) k * (2:Int)^k) * 2) := by\n"
        "        apply Finset.sum_congr rfl\n"
        "        intro k hk\n"
        "        simp only [bval, List.getD_cons_succ]\n"
        "        rw [pow_succ]\n"
        "        ring\n"
        "      rw [hcongr, ← Finset.sum_mul]\n"
        "      rw [show (∑ k ∈ Finset.range ls.length, bval (fun k => F.denote i (ls.getD k 0)) k * (2:Int)^k)\n"
        "            = word (fun k => F.denote i (ls.getD k 0)) ls.length by rfl]\n"
        "      rw [ih]\n"
        "      ring\n"
        "    rw [htail]\n"
        "    have e0 : bval (fun k => F.denote i ((l::ls).getD k 0)) 0 * (2:Int)^0 = bi (F.denote i l) := by\n"
        "      simp only [List.getD_cons_zero, pow_zero, mul_one, bval, bi]\n"
        "      cases F.denote i l <;> rfl\n"
        "    rw [e0]\n"
        "    rw [show Int.ofNat (wordOf i (l::ls)) = Int.ofNat (bitN (F.denote i l) + 2 * wordOf i ls) by rfl]\n"
        "    simp only [Int.ofNat_eq_natCast, Nat.cast_add, Nat.cast_mul, Nat.cast_ofNat]\n"
        "    cases F.denote i l <;> simp [bitN,bi] <;> ring\n";
    (void)nn;
}

[[nodiscard]] std::string ast_expr(unsigned n, const std::vector<aig::Pair>& G,
                                   const std::vector<Lit>& pins, Lit l) {
    return ast_text(n, G, pins, l).expr;
}

[[nodiscard]] std::string local_receipt(unsigned n, const std::vector<aig::Pair>& G,
                                        const std::vector<Lit>& pins0, const std::vector<Lit>& d,
                                        Lit r) {
    std::vector<Lit> keys;
    auto add = [&](const std::vector<Lit>& xs) {
        for (Lit l : xs)
            if (l > 1 && std::find(keys.begin(), keys.end(), l) == keys.end()) keys.push_back(l);
    };
    add(pins0);
    add(d);
    std::vector<std::string> q0, qd;
    for (Lit l : pins0) q0.push_back(ast_expr(n, G, keys, l));
    for (Lit l : d) qd.push_back(ast_expr(n, G, keys, l));
    return "⟨" + array_text(keys) + ", " + std::to_string(r) + ", " + ast_expr(n, G, keys, r) +
           ", ⟨" + joinstr(q0, ", ") + "⟩, ⟨" + joinstr(qd, ", ") + "⟩⟩";
}

}  // namespace

// The signed recoder geometry lemmas (emit_booth_math._wordS_aInput / _word_aInput).
[[nodiscard]] std::string wordS_aInput(const Operand& recoder_op, long na, long recoder);
[[nodiscard]] std::string word_aInput(const Operand& recoder_op, long na, long recoder);

// emit_booth_math.emit_words -> the quad ``words`` list (writes FreshWord.lean).
[[nodiscard]] std::vector<std::array<long, 4>> emit_words(
    unsigned n, const std::vector<aig::Pair>& G, aig::Builder& b, const Operand& recoder_op,
    const Operand& data_op, const fs::path& folder, const std::string& base_module,
    const std::string& base_field, const std::string& model, const std::string& prefix,
    bool signed_spec) {
    const long na = static_cast<long>(recoder_op.width), nb = static_cast<long>(data_op.width);
    const std::string bm = module_name(base_module, prefix);
    const std::string fw = namespace_name("FreshWord", prefix);
    const long recoder = recoder_op.bits[0].index;
    const long data = data_op.bits[0].index;
    const bool signed_any = recoder_op.signed_ || data_op.signed_;
    const long W = model_row_width(model, nb);
    std::vector<long> w1, w2, w4, rec_lits_v;
    for (long k = 0; k < W; ++k) w1.push_back(k < nb ? data_op.pu_literal(k) : 0);
    w2.push_back(0);
    for (long k = 0; k + 1 < W; ++k) w2.push_back(w1[k]);
    if (model == "radix8") {
        w4 = {0, 0};
        for (long k = 0; k + 2 < W; ++k) w4.push_back(w1[k]);
    } else {
        w4.assign(W, 0);
    }
    for (long k = 0; k < na; ++k) rec_lits_v.push_back(recoder_op.pu_literal(k));
    std::vector<long> w3;
    std::vector<std::pair<long, long>> actual, S;
    // Python ``[(k, l) for ws in [w1, w2] for k, l in enumerate(ws) if l]``.
    for (const std::vector<long>* ws : {&w1, &w2})
        for (long k = 0; k < W; ++k)
            if ((*ws)[k]) actual.push_back({k, (*ws)[k]});
    S = actual;
    long carry = 0;
    std::vector<std::string> row_source;
    if (model == "radix8") {
        for (long k = 0; k < W; ++k) {
            const long x = w1[k], y = w2[k];
            auto [s, c] = b.full_adder(x, y, carry);
            std::vector<Lit> pins = {static_cast<Lit>(x), static_cast<Lit>(y), static_cast<Lit>(carry)};
            for (Lit z : pins) {
                if (!z) continue;
                auto it = std::find(actual.begin(), actual.end(),
                                    std::make_pair(k, static_cast<long>(z)));
                if (it != actual.end()) actual.erase(it);
            }
            actual.insert(actual.begin(), {k, s});
            actual.insert(actual.begin() + 1, {k + 1, c});
            row_source.push_back("⟨" + array_text(pins) + ", " + std::to_string(s) + ", " +
                                 std::to_string(c) + ", " + ast_expr(n, G, pins, s) + ", " +
                                 ast_expr(n, G, pins, c) + "⟩");
            w3.push_back(s);
            carry = c;
        }
        if (carry != 0 || b.gates().size() != G.size())
            throw std::runtime_error("radix8 Booth reference gates drifted");
    }
    std::vector<std::array<long, 4>> words;
    for (long k = 0; k < W; ++k)
        words.push_back({w1[k], w2[k], model == "radix8" ? w3[k] : 0, w4[k]});

    std::string s;
    s += "import " + bm + "\nimport FreshBoothBase\nimport FiniteMux\nimport LinearBinding\n";
    if (signed_any) s += "import SignedArithmetic\n";
    s += kPre;
    s += "\nopen AffinityEngine.LinearBinding\nopen AffinityEngine.LinearTrace AffinityEngine.FiniteMux\n"
         "namespace " + fw + "\nabbrev F := AffinityEngine." + bm + "." + base_field +
         "\ntheorem inputCount : F.ninputs = " + std::to_string(n) + " := by native_decide\n\n";
    s += word_block(n);
    s += "def w1 : List Nat := " + fmt_list(w1) + "\n";
    s += "def w2 : List Nat := " + fmt_list(w2) + "\n";
    s += "def w3 : List Nat := " + fmt_list(w3) + "\n";
    s += "def w4 : List Nat := " + fmt_list(w4) + "\n";
    if (model == "radix8") {
        std::vector<std::pair<long, long>> moves;
        for (long k = 0; k < W; ++k) moves.push_back({k, k});
        s += "def rows : List Row := [\n  " + joinstr(row_source, ",\n  ") +
             "\n]\ndef moves : List WeightedTraceGeneric.Move := " + fmt_pairs(moves) + "\n";
        s += "def initial : List Term := " + fmt_pairs(S) + "\ndef final : List Term := " +
             fmt_pairs(actual) + "\n";
        s += "\nprivate theorem rowsCheck : rows.all (Row.check F) = true := by native_decide\n"
             "private theorem replayCheck : replay rows moves initial = some final := by native_decide\n"
             "private theorem triple (i : Nat → Bool) : total F i initial = total F i final :=\n"
             "  replaySound F rows (fun r hr => List.all_eq_true.mp rowsCheck r hr) i moves initial final replayCheck\n";
    }
    // Recoder/operand interface.
    if (operand_is_contiguous(recoder_op)) {
        if (recoder_op.signed_ || signed_spec)
            s += "\ndef recoderLits : List Nat := " + fmt_list(rec_lits_v) + "\n";
        if (recoder_op.signed_)
            s += "\ndef aInput (i : Nat → Bool) (k : Nat) : Bool :=\n    if k < " + std::to_string(na) +
                 " then i (2*(" + std::to_string(recoder) + "+k+1)) else i (2*(" +
                 std::to_string(recoder) + "+" + std::to_string(na) + "))\n";
        else
            s += "\ndef aInput (i : Nat → Bool) (k : Nat) : Bool :=\n    if k < " + std::to_string(na) +
                 " then i (2*(" + std::to_string(recoder) + "+k+1)) else false\n";
    } else {
        s += "\ndef recoderLits : List Nat := " + fmt_list(rec_lits_v) + "\n";
        if (recoder_op.signed_)
            s += "def aInput (i : Nat → Bool) (k : Nat) : Bool :=\n    if k < " + std::to_string(na) +
                 " then F.denote i (recoderLits.getD k 0) else F.denote i (recoderLits.getD " +
                 std::to_string(na - 1) + " 0)\n";
        else
            s += "def aInput (i : Nat → Bool) (k : Nat) : Bool := F.denote i (recoderLits.getD k 0)\n";
    }
    if (recoder_op.signed_) s += wordS_aInput(recoder_op, na, recoder);
    else if (signed_spec) s += word_aInput(recoder_op, na, recoder);
    // ySpec.
    if (operand_is_contiguous(data_op)) {
        s += "\ntheorem ySpec (i : Nat → Bool) : wh F i w1 = Int.ofNat (" +
             lean_input_word(data, nb) + ") := by\n";
        std::vector<std::string> hl, hn;
        for (long k = 0; k < W; ++k)
            if (w1[k]) {
                hl.push_back("  have h" + std::to_string(k) + " := pi i " + std::to_string(w1[k]) +
                             " (by decide) (by decide) (by decide)");
                hn.push_back("h" + std::to_string(k));
            }
        s += joinstr(hl, "\n");
        s += "\n  simp only [wh,w1,List.map_cons,List.map_nil,val,Aig.denote_zero," +
             joinstr(hn, ",") + "]\n";
        s += "  simp only [inputNat,Finset.sum_range_succ,Finset.sum_range_zero,Int.natCast_add,"
             "Int.natCast_mul,Int.natCast_pow]\n";
        s += "  norm_num [show bi false = 0 by decide] <;> ring\n";
    } else {
        s += "\ntheorem ySpec (i : Nat → Bool) : wh F i w1 = Int.ofNat (wordOf i w1) := "
             "(wordOf_wh i w1).symm\n";
    }
    // m{j}
    std::vector<std::pair<long, long>> mk;
    if (model == "radix8") mk = {{2, 1}, {4, 2}};
    else if (model == "radix4" || model == "radix2") mk = {{2, 1}};
    for (const auto& [j, k] : mk)
        s += "\ntheorem m" + std::to_string(j) + " (i : Nat → Bool) : wh F i w" + std::to_string(j) +
             " = " + p2str(k) + " * wh F i w1 := by\n"
             "  have e := sameTotal F i (cols w" + std::to_string(j) + " 0) (cols w1 " +
             std::to_string(k) + ") (by native_decide)\n"
             "  have c := congrArg Int.ofNat e\n"
             "  rw [valTotal, valTotal] at c\n"
             "  norm_num [wh] at c ⊢\n"
             "  exact c\n";
    if (model == "radix8")
        s += "\ntheorem m3 (i : Nat → Bool) : wh F i w3 = 3 * wh F i w1 := by\n"
             "  have u := sameTotal F i (cols w1 0 ++ cols w2 0) initial (by native_decide)\n"
             "  have v := sameTotal F i final (cols w3 0) (by native_decide)\n"
             "  have c := congrArg Int.ofNat (u.trans ((triple i).trans v))\n"
             "  rw [totalAppend] at c\n"
             "  change Int.ofNat (total F i (cols w1 0)) + Int.ofNat (total F i (cols w2 0)) =\n"
             "    Int.ofNat (total F i (cols w3 0)) at c\n"
             "  rw [valTotal,valTotal,valTotal] at c\n"
             "  simp only [pow_zero,one_mul] at c\n"
             "  change wh F i w1 + wh F i w2 = wh F i w3 at c\n"
             "  rw [m2 i] at c\n"
             "  omega\n";
    std::vector<std::string> wq;
    for (const auto& w : words) {
        std::vector<std::string> q;
        for (long v : w) q.push_back(std::to_string(v));
        wq.push_back("⟨" + joinstr(q, ", ") + "⟩");
    }
    s += "def dataLits : List QuadLit := [" + joinstr(wq, ", ") + "]\n";
    s += "def data (i : Nat → Bool) : List Quad := dataLits.map (QuadLit.read F i)\n";
    const long ndata = model == "radix8" ? 4 : (model == "radix4" || model == "radix2") ? 2 : 1;
    for (long j = 0; j < ndata; ++j)
        s += "\ntheorem data" + std::to_string(j + 1) + " (i : Nat → Bool) : vw (data i) Quad.p" +
             std::to_string(j) + " = wh F i w" + std::to_string(j + 1) + " := by\n"
             "  simp only [vw,data,dataLits,QuadLit.read,wh,w" + std::to_string(j + 1) +
             ",List.map_cons,List.map_nil]\n";
    if (signed_any || signed_spec) {
        std::vector<std::string> rq;
        for (long l : rec_lits_v) rq.push_back("⟨" + std::to_string(l) + ", 0, 0, 0⟩");
        s += "def wRec : List Nat := " + fmt_list(rec_lits_v) + "\n";
        s += "def dataRecLits : List QuadLit := [" + joinstr(rq, ", ") + "]\n";
        s += "def dataRec (i : Nat → Bool) : List Quad := dataRecLits.map (QuadLit.read F i)\n";
        s += "theorem dataRec1 (i : Nat → Bool) : vw (dataRec i) Quad.p0 = wh F i wRec := by\n";
        s += "  simp only [vw,dataRec,dataRecLits,QuadLit.read,wh,wRec,List.map_cons,List.map_nil]\n";
    }
    s += "end " + fw + "\n";
    write_file(folder / "FreshWord.lean", s);
    return words;
}

void emit_row(long j, unsigned n, const std::vector<aig::Pair>& G, const Operand& recoder_op,
              const std::vector<std::array<long, 4>>& words, const fs::path& out, const Json& row,
              bool math_sign, const std::string& model, const std::string& prefix) {
    const std::string J = "FreshRow" + std::to_string(j);
    const long W = static_cast<long>(words.size());
    std::vector<Lit> pins0;
    if (model == "simple") {
        pins0 = {static_cast<Lit>(recoder_op.pu_literal(static_cast<unsigned>(j))), 0, 0, 0};
    } else {
        std::vector<Lit> p = control_pins(recoder_op, j, model_stride(model));
        if (model == "radix2")
            pins0 = {p[0], p[1], 0, p[1]};
        else
            pins0 = p;
    }
    const long neg = row.at("sign").as_int().get_si();
    const long ref_sign = row.find("reference_sign") ? row.at("reference_sign").as_int().get_si() : neg;
    std::string extra_import;
    if (model != "radix8") extra_import = "import PartialProductModels\n";
    else if (math_sign) extra_import = "import BoothMathSign\n";
    const std::string model_open = model != "radix8" ? "open AffinityEngine.PartialProductModels\n" : "";
    const std::string fw = namespace_name("FreshWord", prefix);
    const std::string nd = namespace_name("FreshAlias" + std::to_string(j), prefix);

    std::string s;
    s += "import " + module_name("FreshWord", prefix) + "\n"
         "import " + module_name("FreshAlias" + std::to_string(j), prefix) + "\n"
         "import FiniteMux\nimport ListAlias\n" + extra_import + kPre +
         "\nopen " + fw + " AffinityEngine.FiniteMux\n" + model_open + "\n"
         "namespace " + namespace_name(J, prefix) + "\n"
         "def ctlLit : QuadLit := ⟨" + joinstr(strlist(pins0), ", ") + "⟩\n"
         "def control (i : Nat → Bool) : Quad := ctlLit.read F i\n";
    std::vector<std::string> receipts;
    const Json& ref_bits = row.at("reference_bits");
    for (long k = 0; k < W; ++k) {
        std::vector<Lit> d;
        for (long v : words[k]) d.push_back(static_cast<Lit>(v));
        receipts.push_back(local_receipt(n, G, pins0, d, ref_bits.as_array()[k].as_int().get_si()));
    }
    s += "\nprivate def localChecks : List Local := [\n  " + joinstr(receipts, ",\n  ") + "\n]\n";
    std::vector<long> orig, rep;
    for (const Json& b : ref_bits.as_array()) orig.push_back(b.as_int().get_si());
    std::map<long, long> alt;
    for (const Json& pair : row.at("aliases").as_array())
        alt[pair.as_array()[0].as_int().get_si()] = pair.as_array()[1].as_int().get_si();
    for (long l : orig) rep.push_back(alt.count(l) ? alt.at(l) : l);
    s += "def allBits : List Nat := " + fmt_list(orig) + "\ndef aliases : List Nat := " +
         fmt_list(rep) + "\ndef sign : Nat := " + std::to_string(neg) + "\n";

    const char* phase = math_sign ? "true" : "false";
    std::string check, sound, mux_fn, pick, code, digit;
    if (model == "radix8") {
        check = math_sign ? "BoothMathSign.checkMathRow" : "checkRow";
        sound = math_sign ? "BoothMathSign.mathRowSound" : "checkRowSound";
        mux_fn = math_sign ? "BoothMathSign.muxMath" : "mux";
        pick = math_sign ? "BoothMathSign.pickWordMath" : "pickWord";
        code = "code"; digit = "digit";
    } else if (model == "radix4") {
        mux_fn = std::string("(mux4 ") + phase + ")";
        check = "BoothMathSign.checkRowWith " + mux_fn;
        sound = "BoothMathSign.rowSoundWith " + mux_fn;
        pick = std::string("pickWord4 ") + phase;
        code = "code4"; digit = "digit4";
    } else if (model == "radix2") {
        mux_fn = std::string("(mux4 ") + phase + ")";
        check = "BoothMathSign.checkRowWith " + mux_fn;
        sound = "BoothMathSign.rowSoundWith " + mux_fn;
        pick = std::string("pickWord4 ") + phase;
        code = "code4"; digit = "digit2";
    } else {
        mux_fn = "muxSimple";
        check = "BoothMathSign.checkRowWith muxSimple";
        sound = "BoothMathSign.rowSoundWith muxSimple";
        pick = "pickWordSimple";
        code = "codeSimple"; digit = "bval";
    }
    s += "\nprivate theorem aliasChecks : AffinityEngine.ListAlias.checkList " + nd +
         ".pairs allBits aliases = true := by native_decide\n\n"
         "theorem aliasVal (i : Nat → Bool) : wh F i aliases = wh F i allBits := by\n"
         "  have h := AffinityEngine.ListAlias.equals F i " + nd + ".pairs allBits aliases (" + nd +
         ".exact i) aliasChecks\n"
         "  exact congrArg val h.symm\n\n"
         "private theorem localOK : " + check + " F ctlLit dataLits allBits localChecks = true := by native_decide\n\n"
         "theorem bitsVal (i : Nat → Bool) : wh F i allBits = vw (data i) (" + mux_fn +
         " (control i)) :=\n"
         "  congrArg val (" + sound + " F i ctlLit dataLits allBits localChecks localOK)\n";
    if (model == "simple") {
        // assert neg==ref_sign==0; no sign theorem.
    } else if (math_sign) {
        const std::string neg_fn = model == "radix8" ? "BoothMathSign.sign" : "(negative4 true)";
        const std::string sign_sound = model == "radix8"
            ? "BoothMathSign.signSound"
            : "BoothMathSign.signSoundWith (mux4 true) (negative4 true) (zero4 true)";
        s += "\nprivate def signCheck : Local := " +
             local_receipt(n, G, pins0, {0, 0, 0, 0}, static_cast<Lit>(ref_sign)) + "\n\n"
             "theorem signEq (i : Nat → Bool) : " + neg_fn + " (control i) = F.denote i sign := by\n"
             "  have H := " + sign_sound + " F i ctlLit " + std::to_string(ref_sign) +
             " signCheck (by native_decide)\n"
             "  exact H.trans (AffinityEngine.ListAlias.slotEq F i " + nd + ".pairs " +
             std::to_string(ref_sign) + " sign\n    (" + nd + ".exact i) (by native_decide))\n";
    } else {
        s += "\ntheorem signEq (i : Nat → Bool) : (control i).p3 = F.denote i sign := rfl\n";
    }
    const std::string powW = p2str(W);
    if (model == "simple") {
        s += "\ntheorem valSigned (i : Nat → Bool) :\n"
             "  wh F i aliases + bi (F.denote i sign) - " + powW + " * bi (F.denote i sign) =\n"
             "  " + code + " (control i) * wh F i w1 := by\n"
             "  simp only [sign,Aig.denote_zero,show bi false = 0 by decide,add_zero,mul_zero,sub_zero]\n"
             "  rw [aliasVal i,bitsVal i,pickWordSimple,data1 i]\n";
    } else {
        const std::string tail_args = model == "radix8"
            ? " ((data3 i).trans (m3 i)) ((data4 i).trans (m4 i))" : "";
        const std::string neg_def = (math_sign || model == "radix8")
            ? "" : "  change _ + bi (control i).p3 - _ = _ at H\n";
        s += "\ntheorem valSigned (i : Nat → Bool) :\n"
             "  wh F i aliases + bi (F.denote i sign) - " + powW + " * bi (F.denote i sign) =\n"
             "  " + code + " (control i) * wh F i w1 := by\n"
             "  have H := " + pick + " (control i) (data i) (wh F i w1)\n"
             "    ((data1 i).trans rfl) ((data2 i).trans (m2 i))" + tail_args + "\n"
             "  have L : (data i).length = " + std::to_string(W) + " := by unfold data; rw [List.length_map]; decide\n"
             + neg_def + "  rw [L,signEq i] at H\n"
             "  change vw (data i) (" + mux_fn + " (control i)) + bi (F.denote i sign) -\n"
             "    " + powW + " * bi (F.denote i sign) = _ at H\n"
             "  have K := (aliasVal i).trans (bitsVal i)\n"
             "  exact (congrArg (fun x => x + bi (F.denote i sign) - " + powW +
             " * bi (F.denote i sign)) K).trans H\n\n";
    }
    std::vector<Lit> c;
    for (Lit l : pins0)
        if (l > 1) c.push_back(l);
    s += "\ntheorem digitEq (i : Nat → Bool) : " + code + " (control i) = " + digit +
         " (aInput i) " + std::to_string(j) + " := by\n";
    for (Lit l : c)
        s += "  have b" + std::to_string(l) + " := pi i " + std::to_string(l) +
             " (by decide) (by decide) (by decide)\n";
    std::vector<std::string> names = {"control", "ctlLit", "QuadLit.read", code, digit, "aInput", "bval",
                                      "bitN", "Aig.denote_zero", "Aig.denote_one"};
    for (Lit l : c) names.push_back("b" + std::to_string(l));
    if (!operand_is_contiguous(recoder_op)) names.push_back("recoderLits");
    if (model == "radix4") names.push_back("overlap4");
    else if (model == "radix2") { names.push_back("overlap2"); names.push_back("block2"); }
    else if (model == "radix8") names.push_back("overlap");
    s += "  norm_num [" + joinstr(names, ",") + "]\n";
    s += "end " + namespace_name(J, prefix) + "\n";
    write_file(out / (J + ".lean"), s);
}

void emit_corr_row(long j, unsigned n, const std::vector<aig::Pair>& G, const fs::path& out,
                   const std::string& prefix, const std::vector<std::array<long, 4>>& mag_quads,
                   const std::string& mag_lits, const std::string& mag_data,
                   const std::string& mag_word, const std::string& mag_lemma, long mag_len,
                   const Json& row, const std::string& digit_target, bool recoder_contiguous) {
    const std::string J = "FreshRow" + std::to_string(j);
    const std::string ns = namespace_name(J, prefix);
    const std::string fw = namespace_name("FreshWord", prefix);
    const std::string nd = namespace_name("FreshAlias" + std::to_string(j), prefix);
    const long sigma = row.at("sign").as_int().get_si();
    std::vector<Lit> pins0 = {static_cast<Lit>(sigma), 0, 0, 0};
    std::vector<std::string> receipts;
    const Json& ref_bits = row.at("reference_bits");
    for (std::size_t k = 0; k < mag_quads.size(); ++k) {
        std::vector<Lit> d;
        for (long v : mag_quads[k]) d.push_back(static_cast<Lit>(v));
        receipts.push_back(local_receipt(n, G, pins0, d, ref_bits.as_array()[k].as_int().get_si()));
    }
    std::vector<long> orig, rep;
    for (const Json& b : ref_bits.as_array()) orig.push_back(b.as_int().get_si());
    std::map<long, long> alt;
    for (const Json& pair : row.at("aliases").as_array())
        alt[pair.as_array()[0].as_int().get_si()] = pair.as_array()[1].as_int().get_si();
    for (long l : orig) rep.push_back(alt.count(l) ? alt.at(l) : l);
    std::string digit_block;
    if (!digit_target.empty()) {
        const std::string biblemma = sigma > 1
            ? ("  have b" + std::to_string(sigma) + " := pi i " + std::to_string(sigma) +
               " (by decide) (by decide) (by decide)\n")
            : "";
        const std::string bnames = std::string(sigma > 1 ? ",b" + std::to_string(sigma) : "") +
                                   (recoder_contiguous ? "" : ",recoderLits");
        digit_block = "\ntheorem digitEq (i : Nat → Bool) : SignedArithmetic.codeNeg (control i) = " +
                      digit_target + " := by\n" + biblemma +
                      "  norm_num [control,ctlLit,QuadLit.read,SignedArithmetic.codeNeg,bi,bval,aInput,bitN,Aig.denote_zero,Aig.denote_one" +
                      bnames + "]\n";
    }
    std::string s;
    s += "import " + module_name("FreshWord", prefix) + "\n"
         "import " + module_name("FreshAlias" + std::to_string(j), prefix) + "\n"
         "import FiniteMux\nimport ListAlias\nimport BoothMathSign\nimport SignedArithmetic\n" + kPre +
         "\nopen " + fw + " AffinityEngine.FiniteMux AffinityEngine.SignedArithmetic\n"
         "namespace " + ns + "\n"
         "def ctlLit : QuadLit := ⟨" + joinstr(strlist(pins0), ", ") + "⟩\n"
         "def control (i : Nat → Bool) : Quad := ctlLit.read F i\n"
         "private def localChecks : List Local := [\n  " + joinstr(receipts, ",\n  ") + "\n]\n"
         "def allBits : List Nat := " + fmt_list(orig) + "\ndef aliases : List Nat := " +
         fmt_list(rep) + "\ndef sign : Nat := " + std::to_string(sigma) + "\n";
    s += "\nprivate theorem aliasChecks : AffinityEngine.ListAlias.checkList " + nd +
         ".pairs allBits aliases = true := by native_decide\n\n"
         "theorem aliasVal (i : Nat → Bool) : wh F i aliases = wh F i allBits := by\n"
         "  have h := AffinityEngine.ListAlias.equals F i " + nd + ".pairs allBits aliases (" + nd +
         ".exact i) aliasChecks\n"
         "  exact congrArg val h.symm\n\n"
         "private theorem localOK : BoothMathSign.checkRowWith SignedArithmetic.muxNeg F ctlLit " +
         mag_lits + " allBits localChecks = true := by native_decide\n\n"
         "theorem bitsVal (i : Nat → Bool) : wh F i allBits = vw (" + mag_data +
         " i) (SignedArithmetic.muxNeg (control i)) :=\n"
         "  congrArg val (BoothMathSign.rowSoundWith SignedArithmetic.muxNeg F i ctlLit " + mag_lits +
         " allBits localChecks localOK)\n\n"
         "theorem valSigned (i : Nat → Bool) :\n"
         "  wh F i aliases + bi (F.denote i sign) - " + p2str(mag_len) +
         " * bi (F.denote i sign) =\n"
         "  SignedArithmetic.codeNeg (control i) * wh F i " + mag_word + " := by\n"
         "  rw [aliasVal i, bitsVal i]\n"
         "  have H := SignedArithmetic.pickWordNeg (control i) (" + mag_data + " i)\n"
         "  have L : (" + mag_data + " i).length = " + std::to_string(mag_len) +
         " := by unfold " + mag_data + "; rw [List.length_map]; decide\n"
         "  rw [L, " + mag_lemma + " i] at H\n"
         "  simp only [sign, control, ctlLit, QuadLit.read] at H ⊢\n"
         "  exact H\n" + digit_block + "end " + ns + "\n";
    write_file(out / (J + ".lean"), s);
}

void emit_cross_row(long j, unsigned n, const std::vector<aig::Pair>& G, const fs::path& out,
                    const std::string& prefix, const InputSpec& sp, bool swap, const Json& row) {
    const std::string J = "FreshRow" + std::to_string(j);
    const std::string ns = namespace_name(J, prefix);
    const std::string fw = namespace_name("FreshWord", prefix);
    const std::string nd = namespace_name("FreshAlias" + std::to_string(j), prefix);
    const auto [recoder, data] = operand_roles(sp, swap);
    const Lit sa = recoder->pu_literal(recoder->width - 1);
    const Lit sb = data->pu_literal(data->width - 1);
    const Json& ref_bits = row.at("reference_bits");
    const Lit qth = ref_bits.as_array()[0].as_int().get_si();
    const std::string cert = local_receipt(n, G, {sa, sb, 0, 0}, {0, 0, 0, 0}, qth);
    std::vector<long> orig, rep;
    for (const Json& b : ref_bits.as_array()) orig.push_back(b.as_int().get_si());
    std::map<long, long> alt;
    for (const Json& pair : row.at("aliases").as_array())
        alt[pair.as_array()[0].as_int().get_si()] = pair.as_array()[1].as_int().get_si();
    for (long l : orig) rep.push_back(alt.count(l) ? alt.at(l) : l);
    std::string s;
    s += "import " + module_name("FreshWord", prefix) + "\n"
         "import " + module_name("FreshAlias" + std::to_string(j), prefix) + "\n"
         "import FiniteMux\nimport ListAlias\nimport BoothMathSign\nimport SignedArithmetic\n" + kPre +
         "\nopen " + fw + " AffinityEngine.FiniteMux AffinityEngine.SignedArithmetic\n"
         "namespace " + ns + "\n"
         "def ctlLit : QuadLit := ⟨" + std::to_string(sa) + ", " + std::to_string(sb) + ", 0, 0⟩\n"
         "def control (i : Nat → Bool) : Quad := ctlLit.read F i\n"
         "def zeroBits : List QuadLit := [⟨0, 0, 0, 0⟩]\n"
         "def allBits : List Nat := " + fmt_list(orig) + "\ndef aliases : List Nat := " +
         fmt_list(rep) + "\ndef sign : Nat := 0\n"
         "\nprivate def localChecks : List Local := [\n  " + cert + "\n]\n"
         "\nprivate theorem aliasChecks : AffinityEngine.ListAlias.checkList " + nd +
         ".pairs allBits aliases = true := by native_decide\n\n"
         "theorem aliasVal (i : Nat → Bool) : wh F i aliases = wh F i allBits := by\n"
         "  have h := AffinityEngine.ListAlias.equals F i " + nd + ".pairs allBits aliases (" + nd +
         ".exact i) aliasChecks\n"
         "  exact congrArg val h.symm\n\n"
         "private theorem crossLocalOK : BoothMathSign.checkRowWith SignedArithmetic.muxCross F ctlLit "
         "zeroBits allBits localChecks = true := by native_decide\n\n"
         "theorem bitsAnd (i : Nat → Bool) : wh F i allBits = vw (zeroBits.map (QuadLit.read F i)) "
         "(SignedArithmetic.muxCross (control i)) :=\n"
         "  congrArg val (BoothMathSign.rowSoundWith SignedArithmetic.muxCross F i ctlLit zeroBits "
         "allBits localChecks crossLocalOK)\n\n"
         "theorem valSigned (i : Nat → Bool) :\n"
         "  wh F i aliases = bi (F.denote i " + std::to_string(sa) + ") * bi (F.denote i " +
         std::to_string(sb) + ") := by\n"
         "  rw [aliasVal i, bitsAnd i]\n"
         "  simp only [zeroBits, List.map_cons, List.map_nil, vw, val, control, ctlLit, QuadLit.read,\n"
         "    SignedArithmetic.muxCross, mul_zero, add_zero]\n"
         "  rw [SignedArithmetic.andBi]\n"
         "end " + ns + "\n";
    write_file(out / (J + ".lean"), s);
}

void emit_booth_math(const fs::path& augmented, const fs::path& rows, const fs::path& out,
                     const InputSpec& sp, const std::string& base_module,
                     const std::string& base_field, const std::string& model,
                     const std::vector<long>& math_sign_rows, bool swap_operands,
                     const std::string& prefix) {
    const aig::Aig aig = aig::Aig::parse(read_file(augmented));
    const unsigned n = aig.input_count;
    const std::vector<aig::Pair>& G = aig.ands;
    aig::Builder b(n);
    b.set_gates_with_canon(G);
    const auto [recoder_op, data_op] = operand_roles(sp, swap_operands);
    // Like the Python reference, write into the given (already module-prefixed)
    // directory; ``--module-prefix`` only affects the generated module names.
    const fs::path dir = out;
    const std::vector<std::array<long, 4>> words =
        emit_words(n, G, b, *recoder_op, *data_op, dir, base_module, base_field, model, prefix,
                   sp.any_signed());
    if (b.gates().size() != G.size()) throw std::runtime_error("Booth reference gates drifted");
    const std::vector<std::string> kinds = row_kinds(model, sp, swap_operands);
    const Json source = parse_json(read_file(rows), true);
    if (kinds.size() != source.as_array().size())
        throw std::runtime_error("row manifest does not match the reference geometry");
    std::vector<std::array<long, 4>> rec_quads;
    for (long k = 0; k < static_cast<long>(recoder_op->width); ++k)
        rec_quads.push_back({static_cast<long>(recoder_op->pu_literal(k)), 0, 0, 0});
    for (std::size_t j = 0; j < source.as_array().size(); ++j) {
        const Json& row = source.as_array()[j];
        const std::string& kind = kinds[j];
        if (kind == "corr_recoder") {
            emit_corr_row(static_cast<long>(j), n, G, dir, prefix, words, "dataLits", "data", "w1",
                          "data1", static_cast<long>(data_op->width), row,
                          "- (bval (aInput i) " + std::to_string(recoder_op->width - 1) + ")",
                          operand_is_contiguous(*recoder_op));
        } else if (kind == "corr_data") {
            emit_corr_row(static_cast<long>(j), n, G, dir, prefix, rec_quads, "dataRecLits", "dataRec",
                          "wRec", "dataRec1", static_cast<long>(recoder_op->width), row, "", true);
        } else if (kind == "cross") {
            emit_cross_row(static_cast<long>(j), n, G, dir, prefix, sp, swap_operands, row);
        } else {
            emit_row(static_cast<long>(j), n, G, *recoder_op, words, dir, row,
                     std::find(math_sign_rows.begin(), math_sign_rows.end(), static_cast<long>(j)) !=
                         math_sign_rows.end(),
                     model, prefix);
        }
    }
}

// AE_EMIT_MATH_END


std::string wordS_aInput(const Operand& recoder_op, long na, long recoder) {
    std::vector<long> lits;
    for (long k = 0; k < na; ++k) lits.push_back(recoder_op.pu_literal(k));
    const std::string n = std::to_string(na);
    const std::string r = std::to_string(recoder);
    if (operand_is_contiguous(recoder_op)) {
        std::vector<std::string> hl, hn;
        for (long k = 0; k < na; ++k)
            if (lits[k] > 1) {
                hl.push_back("    have h" + std::to_string(k) + " := pi i " + std::to_string(lits[k]) +
                             " (by decide) (by decide) (by decide)");
                hn.push_back("h" + std::to_string(k));
            }
        const long signlit = lits.back();
        return "\ntheorem wordS_aInput (i : Nat → Bool) (N : Nat) (hN : " + n + " ≤ N) :\n"
            "    wordS (aInput i) N =\n"
            "      (wordOf i recoderLits : Int) - (2:Int)^" + n + " *\n"
            "        bi (F.denote i (recoderLits.getD (" + n + "-1) 0)) := by\n"
            "  have hword : word (aInput i) " + n + " = Int.ofNat (inputNat i " + r + " " + n + ") := by\n"
            "    unfold word\n"
            "    change (∑ k ∈ Finset.range " + n + ", bval (aInput i) k * (2:Int)^k) =\n"
            "      ((∑ k ∈ Finset.range " + n + ", bitN (i (2*(" + r + "+k+1))) * 2^k : Nat) : Int)\n"
            "    push_cast\n"
            "    apply Finset.sum_congr rfl\n"
            "    intro k hk\n"
            "    have h : k < " + n + " := Finset.mem_range.mp hk\n"
            "    simp only [bval,aInput,if_pos h,bitN,zero_add]\n"
            "    cases i (2*(" + r + "+k+1)) <;> simp\n"
            "  have hrec : wh F i recoderLits = Int.ofNat (inputNat i " + r + " " + n + ") := by\n" +
            joinstr(hl, "\n") + "\n"
            "    simp only [wh,recoderLits,List.map_cons,List.map_nil,val,Aig.denote_zero," +
            joinstr(hn, ",") + "]\n"
            "    simp only [inputNat,Finset.sum_range_succ,Finset.sum_range_zero,Int.natCast_add,"
            "Int.natCast_mul,Int.natCast_pow]\n"
            "    norm_num [show bi false = 0 by decide] <;> ring\n"
            "  have hsign : bval (aInput i) (" + n + "-1) = bi (F.denote i (recoderLits.getD (" + n +
            "-1) 0)) := by\n"
            "    have hS : F.denote i " + std::to_string(signlit) + " = i " +
            std::to_string(signlit) + " := pi i " + std::to_string(signlit) +
            " (by decide) (by decide) (by decide)\n"
            "    have ha : aInput i (" + n + "-1) = i " + std::to_string(signlit) +
            " := by norm_num [aInput]\n"
            "    have hd : recoderLits.getD (" + n + "-1) 0 = " + std::to_string(signlit) +
            " := by decide\n"
            "    simp only [bval, hd, hS, ha, bi]\n"
            "    cases i " + std::to_string(signlit) + " <;> rfl\n"
            "  rw [wordS_extend (aInput i) " + n + " N (by decide) hN (by\n"
            "    intro k hk\n"
            "    simp only [aInput]\n"
            "    rw [if_neg (by omega), if_pos (by norm_num)])]\n"
            "  unfold wordS\n"
            "  rw [hword, hsign]\n"
            "  have hw : (wordOf i recoderLits : Int) = Int.ofNat (inputNat i " + r + " " + n +
            ") := by\n"
            "    have h := wordOf_wh i recoderLits\n"
            "    simp only [Int.ofNat_eq_natCast] at h\n"
            "    rw [hrec] at h\n"
            "    exact h\n"
            "  rw [hw]\n";
    }
    return "\ntheorem wordS_aInput (i : Nat → Bool) (N : Nat) (hN : " + n + " ≤ N) :\n"
        "    wordS (aInput i) N =\n"
        "      (wordOf i recoderLits : Int) - (2:Int)^" + n + " *\n"
        "        bi (F.denote i (recoderLits.getD (" + n + "-1) 0)) := by\n"
        "  rw [wordS_extend (aInput i) " + n + " N (by decide) hN (by\n"
        "    intro k hk\n"
        "    simp only [aInput, if_neg (Nat.not_lt.mpr hk), if_pos (by omega)]\n"
        "    norm_num)]\n"
        "  have hword : word (aInput i) " + n + " =\n"
        "      word (fun k => F.denote i (recoderLits.getD k 0)) " + n + " := by\n"
        "    unfold word\n"
        "    apply Finset.sum_congr rfl\n"
        "    intro k hk\n"
        "    have hk' : k < " + n + " := Finset.mem_range.mp hk\n"
        "    simp only [bval, aInput, if_pos hk']\n"
        "  have hsign : bval (aInput i) (" + n + "-1) =\n"
        "      bi (F.denote i (recoderLits.getD (" + n + "-1) 0)) := by\n"
        "    have hlt : " + n + "-1 < " + n + " := by omega\n"
        "    simp only [bval, aInput, if_pos hlt, bi, bitN]\n"
        "    cases h : F.denote i (recoderLits.getD (" + n + "-1) 0) <;> rfl\n"
        "  unfold wordS\n"
        "  rw [hword, hsign]\n"
        "  rw [show " + n + " = recoderLits.length by decide, wordFun_wordOf]\n"
        "  simp only [Int.ofNat_eq_natCast]\n";
}

std::string word_aInput(const Operand& recoder_op, long na, long recoder) {
    std::vector<long> lits;
    for (long k = 0; k < na; ++k) lits.push_back(recoder_op.pu_literal(k));
    const std::string n = std::to_string(na);
    const std::string r = std::to_string(recoder);
    if (operand_is_contiguous(recoder_op)) {
        std::vector<std::string> hl, hn;
        for (long k = 0; k < na; ++k)
            if (lits[k] > 1) {
                hl.push_back("    have h" + std::to_string(k) + " := pi i " + std::to_string(lits[k]) +
                             " (by decide) (by decide) (by decide)");
                hn.push_back("h" + std::to_string(k));
            }
        return "\ntheorem word_aInput (i : Nat → Bool) (N : Nat) (hN : " + n + " ≤ N) :\n"
            "    word (aInput i) N = wh F i recoderLits := by\n"
            "  rw [word_extend (aInput i) " + n + " N hN (by\n"
            "    intro k hk\n"
            "    simp only [aInput, if_neg (Nat.not_lt.mpr hk)])]\n"
            "  have hword : word (aInput i) " + n + " = Int.ofNat (inputNat i " + r + " " + n +
            ") := by\n"
            "    unfold word\n"
            "    change (∑ k ∈ Finset.range " + n + ", bval (aInput i) k * (2:Int)^k) =\n"
            "      ((∑ k ∈ Finset.range " + n + ", bitN (i (2*(" + r + "+k+1))) * 2^k : Nat) : Int)\n"
            "    push_cast\n"
            "    apply Finset.sum_congr rfl\n"
            "    intro k hk\n"
            "    have h : k < " + n + " := Finset.mem_range.mp hk\n"
            "    simp only [bval,aInput,if_pos h,bitN,zero_add]\n"
            "    cases i (2*(" + r + "+k+1)) <;> simp\n"
            "  have hrec : wh F i recoderLits = Int.ofNat (inputNat i " + r + " " + n + ") := by\n" +
            joinstr(hl, "\n") + "\n"
            "    simp only [wh,recoderLits,List.map_cons,List.map_nil,val,Aig.denote_zero," +
            joinstr(hn, ",") + "]\n"
            "    simp only [inputNat,Finset.sum_range_succ,Finset.sum_range_zero,Int.natCast_add,"
            "Int.natCast_mul,Int.natCast_pow]\n"
            "    norm_num [show bi false = 0 by decide] <;> ring\n"
            "  rw [hword, ← hrec]\n";
    }
    return "\ntheorem word_aInput (i : Nat → Bool) (N : Nat) (hN : " + n + " ≤ N) :\n"
        "    word (aInput i) N = wh F i recoderLits := by\n"
        "  rw [word_extend (aInput i) " + n + " N hN (by\n"
        "    intro k hk\n"
        "    have hd : recoderLits.getD k 0 = 0 := by\n"
        "      rw [List.getD_eq_getElem?_getD, List.getElem?_eq_none (by\n"
        "        rw [show recoderLits.length = " + n + " by decide]; exact hk)]\n"
        "      rfl\n"
        "    simp only [aInput, hd, Aig.denote_zero])]\n"
        "  change word (fun k => F.denote i (recoderLits.getD k 0)) " + n + " = wh F i recoderLits\n"
        "  rw [show " + n + " = recoderLits.length by decide, wordFun_wordOf]\n"
        "  exact wordOf_wh i recoderLits\n";
}

// ---- emit_math_join signed helpers ------------------------------------------
namespace {

// emit_math_join._addend_module.
[[nodiscard]] std::string addend_module(const InputSpec& sp) {
    if (!sp.c) return "";
    const long nc = static_cast<long>(sp.c->width);
    std::vector<long> cnat;
    for (long k = 0; k < nc; ++k) cnat.push_back(sp.c->pu_literal(static_cast<unsigned>(k)));
    std::string clinear;
    if (sp.c->signed_) {
        const long csign = sp.c->pu_literal(static_cast<unsigned>(nc - 1));
        if (csign == 0) clinear = "wpLinear (cols cNat 0) ++ [(0, 0)]";
        else if (csign == 1) clinear = "wpLinear (cols cNat 0) ++ [(0, -(2:Int)^" + std::to_string(nc) + ")]";
        else clinear = "wpLinear (cols cNat 0) ++ [(" + std::to_string(csign) + ", -(2:Int)^" +
                       std::to_string(nc) + ")]";
    } else {
        clinear = "wpLinear (cols cNat 0)";
    }
    return "\ndef cNat : List Nat := " + fmt_list(cnat) + "\ndef cLinear : Linear := " + clinear +
           "\ndef addendS (i : Nat → Bool) : Int := eval (valuation F i) cLinear\n";
}

// emit_math_join._result_nat_spec.
[[nodiscard]] std::string result_nat_spec(const InputSpec& sp, const Operand& recoder,
                                          const Operand& data, const std::vector<std::string>& kinds,
                                          long n, long W, const std::string& prefix) {
    const long nr = static_cast<long>(recoder.width), nd = static_cast<long>(data.width);
    const bool both = recoder.signed_ && data.signed_;
    bool cross = false, corr_data_present = false;
    long corr_data = -1;
    for (std::size_t i = 0; i < kinds.size(); ++i) {
        if (kinds[i] == "cross") cross = true;
        if (kinds[i] == "corr_data") { corr_data_present = true; corr_data = static_cast<long>(i); }
    }
    const bool narrow = both && !cross;
    const std::string specA = recoder.signed_
        ? ("(wh F i wRec : Int) - (2:Int)^" + std::to_string(nr) + " * bi (F.denote i " +
           std::to_string(recoder.pu_literal(recoder.width - 1)) + ")")
        : "(wh F i wRec : Int)";
    const std::string specB = data.signed_
        ? ("(wh F i w1 : Int) - (2:Int)^" + std::to_string(nd) + " * bi (F.denote i " +
           std::to_string(data.pu_literal(data.width - 1)) + ")")
        : "(wh F i w1 : Int)";
    const std::string specC = sp.c ? "addendS i" : "0";
    std::string hA;
    if (recoder.signed_) {
        const long sa = recoder.pu_literal(recoder.width - 1);
        hA = "  have hA : wordS (aInput i) " + std::to_string(n) + " = specA i := by\n"
             "    rw [wordS_aInput i " + std::to_string(n) + " (by decide)]\n"
             "    unfold specA\n"
             "    have h : (wordOf i recoderLits : Int) = wh F i wRec := by\n"
             "      rw [show recoderLits = wRec by decide]\n"
             "      exact (by simpa only [Int.ofNat_eq_natCast] using wordOf_wh i wRec)\n"
             "    rw [h]\n"
             "    have hd : recoderLits.getD (" + std::to_string(nr) + "-1) 0 = " +
             std::to_string(sa) + " := by decide\n"
             "    rw [hd]\n";
    } else {
        hA = "  have hA : word (aInput i) " + std::to_string(n) + " = specA i := by\n"
             "    rw [word_aInput i " + std::to_string(n) + " (by decide)]\n"
             "    unfold specA\n"
             "    rw [show recoderLits = wRec by decide]\n";
    }
    std::string hc;
    if (corr_data_present) {
        const long sb = data.pu_literal(data.width - 1);
        const std::string row = namespace_name("FreshRow" + std::to_string(corr_data), prefix);
        hc = "  have hc : codeNeg (" + row + ".control i) = -bi (F.denote i " + std::to_string(sb) +
             ") := by\n    simp only [" + row + ".control, " + row + ".ctlLit,\n"
             "      AffinityEngine.FiniteMux.QuadLit.read, codeNeg]\n";
    }
    std::vector<std::string> defs = {
        "abbrev specA (i : Nat → Bool) : Int := " + specA,
        "abbrev specB (i : Nat → Bool) : Int := " + specB,
        "abbrev specC (i : Nat → Bool) : Int := " + specC};
    if (narrow) {
        defs.push_back("abbrev crossTerm (i : Nat → Bool) : Int := (2:Int)^" + std::to_string(nr + nd) +
                       " * (bi (F.denote i " + std::to_string(recoder.pu_literal(recoder.width - 1)) +
                       ") * bi (F.denote i " + std::to_string(data.pu_literal(data.width - 1)) + "))");
    }
    const std::string dstmt = narrow ? "productS i = specA i * specB i - crossTerm i"
                                     : "productS i = specA i * specB i";
    const std::string sme = both ? "rw [signedMulExpand]\n  " : "";
    std::string productSpec = "private theorem productSpec (i : Nat → Bool) : " + dstmt + " := by\n" +
        hA + hc + "  simp only [productS]\n"
        "  rw [hA" + (corr_data_present ? ", hc" : "") + "]\n"
        "  try (unfold specA specB)\n"
        "  " + sme + "try ring\n";
    std::string result;
    if (narrow) {
        const std::string rterm = sp.c ? "specA i * specB i + specC i" : "specA i * specB i";
        const std::string lterm = sp.c ? "specA i * specB i - crossTerm i + specC i"
                                       : "specA i * specB i - crossTerm i";
        const std::string tailc = sp.c ? "" : "  simp only [specC, add_zero]\n";
        result = "theorem resultNat_spec (i : Nat → Bool) :\n"
            "    resultNat i = Int.toNat ((specA i * specB i + specC i) % (2:Int)^" + std::to_string(W) + ") := by\n"
            "  unfold resultNat resultS\n  rw [productSpec]\n  congr 1\n"
            "  have he : " + lterm + " = " + rterm + " + (-(crossTerm i)) := by ring\n"
            "  rw [he]\n"
            "  have ht : (-(crossTerm i)) % (2:Int)^" + std::to_string(W) + " = 0 := by\n"
            "    apply Int.emod_eq_zero_of_dvd\n    unfold crossTerm\n"
            "    obtain ⟨k,hk⟩ := Int.dvd_of_emod_eq_zero\n"
            "      (crossTermModZero (bi (F.denote i " + std::to_string(recoder.pu_literal(recoder.width - 1)) +
            ")) (bi (F.denote i " + std::to_string(data.pu_literal(data.width - 1)) + ")) " +
            std::to_string(nr) + " " + std::to_string(nd) + " " + std::to_string(W) + " (by decide))\n"
            "    exact ⟨-k, by rw [hk]; ring⟩\n"
            "  rw [dropCross (" + rterm + ") (-(crossTerm i)) ((2:Int)^" + std::to_string(W) + ") ht]\n" +
            tailc;
    } else {
        const std::string tailc = sp.c ? "" : "  simp only [specC, add_zero]\n";
        result = "theorem resultNat_spec (i : Nat → Bool) :\n"
            "    resultNat i = Int.toNat ((specA i * specB i + specC i) % (2:Int)^" + std::to_string(W) + ") := by\n"
            "  unfold resultNat resultS\n  rw [productSpec]\n" + tailc;
    }
    return joinstr(defs, "\n") + "\n" + productSpec + "\n" + result;
}

// emit_math_join._signed_tail.
[[nodiscard]] std::string signed_tail(const std::string& fresh_input_module, const InputSpec& sp,
                                      const std::string& prefix, long target, const Operand& recoder,
                                      const Operand& data, const std::vector<std::string>& kinds,
                                      long W, const std::string& s_full, const std::string& s_arith,
                                      long n, const std::string& modpath) {
    const std::string f = namespace_name(fresh_input_module, prefix);
    const bool is_signed = sp.any_signed();
    const std::string bridge = is_signed ? result_nat_spec(sp, recoder, data, kinds, n, W, prefix) : "";
    const std::string bridge_print = is_signed ? "#print axioms resultNat_spec\n" : "";
    const std::string tp = p2str(target + 1);
    return "\nabbrev resultNat (i : Nat → Bool) : Nat := Int.toNat (resultS i % (2:Int)^" +
        std::to_string(W) + ")\n" + bridge + "\n"
        "private theorem spliceMod (i : Nat → Bool) :\n"
        "    total F i " + f + ".start % " + tp + " = resultNat i % " + tp + " := by\n"
        "  have R := canonicalModuloSound (valuation F i) ((2:Int)^(" + std::to_string(target + 1) +
        ")) (wpLinear " + f + ".start) " + s_full + " (by native_decide)\n"
        "  rw [wpSound, " + s_arith + " i] at R\n"
        "  exact signedModBridge (total F i " + f + ".start) " + std::to_string(target + 1) + " " +
        std::to_string(W) + " (resultS i) (by decide) R\n"
        "\ntheorem normalized (i : Nat → Bool) :\n"
        "    total F i " + f + ".frontier % " + tp + " = resultNat i % " + tp + " := by\n"
        "  exact (" + f + ".modulo i).symm.trans (spliceMod i)\n"
        "\n#print axioms normalized\n" + bridge_print + "end AffinityEngine." + modpath + "\n";
}

}  // namespace

void emit_signed_simple(const fs::path& out, const std::string& fresh_input_module, bool swap,
                        const InputSpec& sp, long target, const std::string& prefix) {
    const auto [recoder, data] = operand_roles(sp, swap);
    const long nr = static_cast<long>(recoder->width), nd = static_cast<long>(data->width);
    const long W = static_cast<long>(sp.result_width);
    const std::string fw = namespace_name("FreshWord", prefix);
    const std::vector<std::string> kinds = row_kinds("simple", sp, swap);
    const long nn = static_cast<long>(kinds.size());
    std::vector<std::string> rows;
    for (long j = 0; j < nn; ++j) rows.push_back(namespace_name("FreshRow" + std::to_string(j), prefix));
    const std::string base = fresh_input_module.empty() ? "FrontierOrigin" : module_name(fresh_input_module, prefix);
    const Lit sa = recoder->pu_literal(recoder->width - 1);
    const Lit sb = data->pu_literal(data->width - 1);
    long corr_rec = -1, corr_data = -1, cross = -1;
    for (long j = 0; j < nn; ++j) {
        if (kinds[j] == "corr_recoder") corr_rec = j;
        if (kinds[j] == "corr_data") corr_data = j;
        if (kinds[j] == "cross") cross = j;
    }
    std::string s;
    s += "import " + base + "\n";
    for (long j = 0; j < nn; ++j) s += "import " + module_name("FreshRow" + std::to_string(j), prefix) + "\n";
    s += "import PartialProductModels\nimport SignedArithmetic\n"
         "open scoped BigOperators\n"
         "open PacSat AffinityEngine.Original AffinityEngine.FreeCutTruth AffinityEngine.WeightedTraceGeneric\n"
         "open AffinityEngine.CarryArithmetic AffinityEngine.BoothArithmetic\n"
         "open AffinityEngine.FreshBoothBase " + fw + " AffinityEngine.PartialProductModels AffinityEngine.SignedArithmetic\n"
         "open AffinityEngine.LinearTrace AffinityEngine.ModularWeights\n"
         "namespace AffinityEngine." + module_name(out.stem().string(), prefix) + "\n"
         "set_option maxHeartbeats 0\nset_option maxRecDepth 100000\n"
         "set_option linter.unusedSimpArgs false\n";
    std::vector<std::string> rterms;
    for (long j = 0; j < nn; ++j) {
        const std::string kind = kinds[j], x = rows[j];
        if (kind == "data") {
            rterms.push_back("signedLinear " + std::to_string(j) + " " + x + ".sign " + x + ".aliases");
            s += "\nprivate theorem r" + std::to_string(j) + " (i : Nat → Bool) :\n"
                 "  eval (valuation F i) (" + rterms.back() + ") = (bval (aInput i) " +
                 std::to_string(j) + " * (2:Int)^" + std::to_string(j) + ") * wh F i w1 := by\n"
                 "  rw [signedValue]\n"
                 "  change (2:Int)^" + std::to_string(j) + " * (wh F i " + x + ".aliases + bi (F.denote i " + x +
                 ".sign) - " + p2str(nd) + " * bi (F.denote i " + x + ".sign)) = _\n"
                 "  rw [" + x + ".valSigned i, " + x + ".digitEq i]\n  norm_num <;> ring\n";
        } else if (kind == "corr_recoder") {
            rterms.push_back("signedLinear " + std::to_string(nr) + " " + x + ".sign " + x + ".aliases");
            s += "\nprivate theorem r" + std::to_string(j) + " (i : Nat → Bool) :\n"
                 "  eval (valuation F i) (" + rterms.back() + ") = (codeNeg (" + x +
                 ".control i) * (2:Int)^" + std::to_string(nr) + ") * wh F i w1 := by\n"
                 "  rw [signedValue]\n  change (2:Int)^" + std::to_string(nr) + " * (wh F i " + x +
                 ".aliases + bi (F.denote i " + x + ".sign) - " + p2str(nd) + " * bi (F.denote i " + x +
                 ".sign)) = _\n  rw [" + x + ".valSigned i]\n  ring\n";
        } else if (kind == "corr_data") {
            rterms.push_back("signedLinear " + std::to_string(nd) + " " + x + ".sign " + x + ".aliases");
            s += "\nprivate theorem r" + std::to_string(j) + " (i : Nat → Bool) :\n"
                 "  eval (valuation F i) (" + rterms.back() + ") = (codeNeg (" + x +
                 ".control i) * (2:Int)^" + std::to_string(nd) + ") * wh F i wRec := by\n"
                 "  rw [signedValue]\n  change (2:Int)^" + std::to_string(nd) + " * (wh F i " + x +
                 ".aliases + bi (F.denote i " + x + ".sign) - " + p2str(nr) + " * bi (F.denote i " + x +
                 ".sign)) = _\n  rw [" + x + ".valSigned i]\n  ring\n";
        } else if (kind == "cross") {
            rterms.push_back("signedLinear " + std::to_string(nr + nd) + " 0 " + x + ".aliases");
            s += "\nprivate theorem r" + std::to_string(j) + " (i : Nat → Bool) :\n"
                 "  eval (valuation F i) (" + rterms.back() + ") = (2:Int)^" + std::to_string(nr + nd) +
                 " * (bi (F.denote i " + std::to_string(sa) + ") * bi (F.denote i " + std::to_string(sb) +
                 ")) := by\n  rw [signedValue]\n  change (2:Int)^" + std::to_string(nr + nd) + " * (wh F i " +
                 x + ".aliases + bi (F.denote i 0) - 2 * bi (F.denote i 0)) = _\n"
                 "  rw [" + x + ".valSigned i]\n  have hz : bi (F.denote i 0) = 0 := by simp [Aig.denote_zero]\n"
                 "  simp only [hz, mul_zero, zero_mul, add_zero, sub_zero]\n";
        }
    }
    std::vector<std::string> wrapped;
    for (const std::string& r : rterms) wrapped.push_back("(" + r + ")");
    s += "\ndef grouped : Linear := " + joinstr(wrapped, " ++ ") + "\n";
    const std::string recoder_term = recoder->signed_
        ? ("(wordS (aInput i) " + std::to_string(nr) + ")") : ("(word (aInput i) " + std::to_string(nr) + ")");
    const std::string data_term = data->signed_
        ? (" + (2:Int)^" + std::to_string(nd) + " * codeNeg (" + rows[corr_data] + ".control i) * wh F i wRec") : "";
    const std::string cross_term = cross >= 0
        ? (" + (2:Int)^" + std::to_string(nr + nd) + " * (bi (F.denote i " + std::to_string(sa) +
           ") * bi (F.denote i " + std::to_string(sb) + "))") : "";
    s += "\nabbrev W : Nat := " + std::to_string(W) + "\nabbrev productS (i : Nat → Bool) : Int := " +
         recoder_term + " * wh F i w1" + data_term + cross_term + "\n";
    s += addend_module(sp);
    s += sp.c ? "\nabbrev resultS (i : Nat → Bool) : Int := productS i + addendS i\n"
              : "\nabbrev resultS (i : Nat → Bool) : Int := productS i\n";
    std::string corr_rhs;
    if (recoder->signed_)
        corr_rhs += " + (codeNeg (" + rows[corr_rec] + ".control i) * (2:Int)^" + std::to_string(nr) + ") * wh F i w1";
    if (data->signed_)
        corr_rhs += " + (codeNeg (" + rows[corr_data] + ".control i) * (2:Int)^" + std::to_string(nd) + ") * wh F i wRec";
    if (cross >= 0)
        corr_rhs += " + (2:Int)^" + std::to_string(nr + nd) + " * (bi (F.denote i " + std::to_string(sa) +
                    ") * bi (F.denote i " + std::to_string(sb) + "))";
    std::vector<std::string> rnames;
    for (long j = 0; j < nn; ++j) rnames.push_back("r" + std::to_string(j));
    s += "\nprivate theorem expandRows (i : Nat → Bool) : eval (valuation F i) grouped =\n"
         "    (∑ j ∈ Finset.range " + std::to_string(nr) + ", (bval (aInput i) j * (2:Int)^j) * wh F i w1)" +
         corr_rhs + " := by\n"
         "  simp only [grouped,evalAppend," + joinstr(rnames, ",") + ",Finset.sum_range_succ,\n"
         "    Finset.sum_range_zero,zero_add] <;> ring\n"
         "\nprivate theorem arith (i : Nat → Bool) : eval (valuation F i) grouped = productS i := by\n"
         "  rw [expandRows,productColumnsSimple (aInput i) (wh F i w1) " + std::to_string(nr) +
         (recoder->signed_ ? (", " + rows[corr_rec] + ".digitEq i") : "") + "]\n"
         "  all_goals simp only [productS" + (recoder->signed_ ? ",wordS" : "") + "]\n"
         "  all_goals ring\n";
    if (sp.c)
        s += "\ndef full : Linear := grouped ++ cLinear\n"
             "\nprivate theorem arithC (i : Nat → Bool) : eval (valuation F i) full = resultS i := by\n"
             "  simp only [full, evalAppend, arith, resultS, addendS]\n";
    s += signed_tail(fresh_input_module, sp, prefix, target, *recoder, *data, kinds, W,
                     sp.c ? "full" : "grouped", sp.c ? "arithC" : "arith", nr,
                     module_name(out.stem().string(), prefix));
    write_file(out, s);
}

void emit_signed_booth(const fs::path& out, const std::string& fresh_input_module, bool swap,
                       const InputSpec& sp, long target, const std::string& model,
                       const std::string& prefix) {
    const auto [recoder, data] = operand_roles(sp, swap);
    const long nr = static_cast<long>(recoder->width), nd = static_cast<long>(data->width);
    const long W = static_cast<long>(sp.result_width);
    const long stride = model_stride(model);
    const long n_rows = model_row_count(model, nr);
    const long n = stride * n_rows;
    const std::string fw = namespace_name("FreshWord", prefix);
    const std::vector<std::string> kinds = row_kinds(model, sp, swap);
    std::vector<std::string> rows;
    for (std::size_t j = 0; j < kinds.size(); ++j) rows.push_back(namespace_name("FreshRow" + std::to_string(j), prefix));
    const std::string base = fresh_input_module.empty() ? "FrontierOrigin" : module_name(fresh_input_module, prefix);
    const Lit sa = recoder->pu_literal(recoder->width - 1);
    const Lit sb = data->pu_literal(data->width - 1);
    const std::string digit = model == "radix8" ? "digit" : model == "radix4" ? "digit4" : "digit2";
    const std::string overlap = model == "radix8" ? "overlap" : model == "radix4" ? "overlap4" : "overlap2";
    const std::string pc = recoder->signed_
        ? (model == "radix8" ? "productColumnsS" : model == "radix4" ? "productColumnsS4" : "productColumnsS2")
        : "";
    const std::string pc_u = model == "radix8" ? "productColumns" : model == "radix4" ? "productColumns4" : "productColumns2";
    long corr_data = -1, cross = -1;
    for (std::size_t j = 0; j < kinds.size(); ++j) {
        if (kinds[j] == "corr_data") corr_data = static_cast<long>(j);
        if (kinds[j] == "cross") cross = static_cast<long>(j);
    }
    const std::string extra = model != "radix8" ? "import PartialProductModels\n" : "";
    const std::string model_open = model != "radix8" ? "AffinityEngine.PartialProductModels " : "";
    std::string s;
    s += "import " + base + "\n";
    for (std::size_t j = 0; j < kinds.size(); ++j) s += "import " + module_name("FreshRow" + std::to_string(j), prefix) + "\n";
    s += extra + "import SignedArithmetic\n"
         "open scoped BigOperators\n"
         "open PacSat AffinityEngine.Original AffinityEngine.FreeCutTruth AffinityEngine.WeightedTraceGeneric\n"
         "open AffinityEngine.CarryArithmetic AffinityEngine.BoothArithmetic\n"
         "open AffinityEngine.FreshBoothBase " + fw + " " + model_open + "AffinityEngine.SignedArithmetic\n"
         "open AffinityEngine.LinearTrace AffinityEngine.ModularWeights\n"
         "namespace AffinityEngine." + module_name(out.stem().string(), prefix) + "\n"
         "set_option maxHeartbeats 0\nset_option maxRecDepth 100000\n"
         "set_option linter.unusedSimpArgs false\n";
    std::vector<std::string> rterms;
    for (std::size_t j = 0; j < kinds.size(); ++j) {
        const std::string kind = kinds[j], x = rows[j];
        if (kind == "data") {
            rterms.push_back("signedLinear " + std::to_string(stride * static_cast<long>(j)) + " " + x + ".sign " + x + ".aliases");
            s += "\nprivate theorem r" + std::to_string(j) + " (i : Nat → Bool) :\n"
                 "  eval (valuation F i) (" + rterms.back() + ") = (" + digit + " (aInput i) " +
                 std::to_string(j) + " * (" + p2str(stride) + ":Int)^" + std::to_string(j) + ") * wh F i w1 := by\n"
                 "  rw [signedValue]\n  change (2:Int)^" + std::to_string(stride * static_cast<long>(j)) + " * (wh F i " +
                 x + ".aliases + bi (F.denote i " + x + ".sign) - " + p2str(model_row_width(model, nd)) +
                 " * bi (F.denote i " + x + ".sign)) = _\n  rw [" + x + ".valSigned i, " + x +
                 ".digitEq i]\n  norm_num <;> ring\n";
        } else if (kind == "corr_data") {
            rterms.push_back("signedLinear " + std::to_string(nd) + " " + x + ".sign " + x + ".aliases");
            s += "\nprivate theorem r" + std::to_string(j) + " (i : Nat → Bool) :\n"
                 "  eval (valuation F i) (" + rterms.back() + ") = (codeNeg (" + x + ".control i) * (2:Int)^" +
                 std::to_string(nd) + ") * wh F i wRec := by\n"
                 "  rw [signedValue]\n  change (2:Int)^" + std::to_string(nd) + " * (wh F i " + x +
                 ".aliases + bi (F.denote i " + x + ".sign) - " + p2str(nr) + " * bi (F.denote i " + x +
                 ".sign)) = _\n  rw [" + x + ".valSigned i]\n  ring\n";
        } else if (kind == "cross") {
            rterms.push_back("signedLinear " + std::to_string(nr + nd) + " 0 " + x + ".aliases");
            s += "\nprivate theorem r" + std::to_string(j) + " (i : Nat → Bool) :\n"
                 "  eval (valuation F i) (" + rterms.back() + ") = (2:Int)^" + std::to_string(nr + nd) +
                 " * (bi (F.denote i " + std::to_string(sa) + ") * bi (F.denote i " + std::to_string(sb) +
                 ")) := by\n  rw [signedValue]\n  change (2:Int)^" + std::to_string(nr + nd) + " * (wh F i " +
                 x + ".aliases + bi (F.denote i 0) - 2 * bi (F.denote i 0)) = _\n"
                 "  rw [" + x + ".valSigned i]\n  have hz : bi (F.denote i 0) = 0 := by simp [Aig.denote_zero]\n"
                 "  simp only [hz, mul_zero, zero_mul, add_zero, sub_zero]\n";
        }
    }
    std::vector<std::string> wrapped;
    for (const std::string& r : rterms) wrapped.push_back("(" + r + ")");
    s += "\ndef grouped : Linear := " + joinstr(wrapped, " ++ ") + "\n";
    const std::string recoder_term = recoder->signed_
        ? ("(wordS (aInput i) " + std::to_string(n) + ")") : ("(word (aInput i) " + std::to_string(n) + ")");
    const std::string data_term = data->signed_
        ? (" + (2:Int)^" + std::to_string(nd) + " * codeNeg (" + rows[corr_data] + ".control i) * wh F i wRec") : "";
    const std::string cross_term = cross >= 0
        ? (" + (2:Int)^" + std::to_string(nr + nd) + " * (bi (F.denote i " + std::to_string(sa) +
           ") * bi (F.denote i " + std::to_string(sb) + "))") : "";
    s += "\nabbrev W : Nat := " + std::to_string(W) + "\nabbrev productS (i : Nat → Bool) : Int := " +
         recoder_term + " * wh F i w1" + data_term + cross_term + "\n";
    s += addend_module(sp);
    s += sp.c ? "\nabbrev resultS (i : Nat → Bool) : Int := productS i + addendS i\n"
              : "\nabbrev resultS (i : Nat → Bool) : Int := productS i\n";
    std::string corr_rhs;
    if (data->signed_)
        corr_rhs += " + (codeNeg (" + rows[corr_data] + ".control i) * (2:Int)^" + std::to_string(nd) + ") * wh F i wRec";
    if (cross >= 0)
        corr_rhs += " + (2:Int)^" + std::to_string(nr + nd) + " * (bi (F.denote i " + std::to_string(sa) +
                    ") * bi (F.denote i " + std::to_string(sb) + "))";
    std::string padded;
    if (!recoder->signed_) {
        const std::string rn = overlap + ",aInput,bval" + (operand_is_contiguous(*recoder) ? "" : ",recoderLits");
        padded = "\nprivate theorem padded (i : Nat → Bool) : " + overlap + " (aInput i) " + std::to_string(n) +
                 " = 0 := by\n  norm_num [" + rn + "]\n\n";
    }
    std::vector<std::string> rnames;
    for (std::size_t j = 0; j < kinds.size(); ++j) rnames.push_back("r" + std::to_string(j));
    s += padded + "private theorem expandRows (i : Nat → Bool) : eval (valuation F i) grouped =\n"
         "    ∑ j ∈ Finset.range " + std::to_string(n_rows) + ", (" + digit + " (aInput i) j * (" +
         p2str(stride) + ":Int)^j) * wh F i w1" + corr_rhs + " := by\n"
         "  simp only [grouped,evalAppend," + joinstr(rnames, ",") + ",Finset.sum_range_succ,\n"
         "    Finset.sum_range_zero,zero_add] <;> ring\n";
    s += "\nprivate theorem arith (i : Nat → Bool) : eval (valuation F i) grouped = productS i := by\n"
         "  rw [expandRows," + (recoder->signed_ ? pc : pc_u) + " (aInput i) (wh F i w1) " +
         std::to_string(n_rows) + (recoder->signed_ ? " (by decide)" : " (padded i)") + "]\n"
         "  all_goals simp only [productS" + (recoder->signed_ ? ",wordS" : "") + "]\n"
         "  all_goals ring\n";
    if (sp.c)
        s += "\ndef full : Linear := grouped ++ cLinear\n"
             "\nprivate theorem arithC (i : Nat → Bool) : eval (valuation F i) full = resultS i := by\n"
             "  simp only [full, evalAppend, arith, resultS, addendS]\n";
    s += signed_tail(fresh_input_module, sp, prefix, target, *recoder, *data, kinds, W,
                     sp.c ? "full" : "grouped", sp.c ? "arithC" : "arith", n,
                     module_name(out.stem().string(), prefix));
    write_file(out, s);
}

void emit_math_join(const InputSpec& sp, const fs::path& out, const std::string& fresh_input_module,
                    long target, const std::string& model, bool swap, const std::string& prefix) {
    const auto [recoder, data] = operand_roles(sp, swap);
    const long recoder_width = static_cast<long>(recoder->width);
    const long data_width = static_cast<long>(data->width);
    const long x_offset = recoder->bits[0].index;
    const std::string modpath = module_name(out.stem().string(), prefix);
    if (sp.any_signed()) {
        if (model == "simple") emit_signed_simple(out, fresh_input_module, swap, sp, target, prefix);
        else emit_signed_booth(out, fresh_input_module, swap, sp, target, model, prefix);
        return;
    }
    const std::string product_words = lean_operand_word(sp.a) + " * " + lean_operand_word(sp.b);
    const long n = model_row_count(model, recoder_width);
    const long stride = model_stride(model);
    std::string digit, product_columns, overlap;
    bool has_overlap = false;
    if (model == "radix8") { digit = "digit"; product_columns = "productColumns"; overlap = "overlap"; has_overlap = true; }
    else if (model == "radix4") { digit = "digit4"; product_columns = "productColumns4"; overlap = "overlap4"; has_overlap = true; }
    else if (model == "radix2") { digit = "digit2"; product_columns = "productColumns2"; overlap = "overlap2"; has_overlap = true; }
    else { digit = "bval"; product_columns = "productColumnsSimple"; overlap = ""; }
    const std::string extra = model != "radix8" ? "import PartialProductModels\n" : "";
    const std::string model_open = model != "radix8" ? "open AffinityEngine.PartialProductModels\n" : "";
    const std::string x_index = x_offset ? (std::to_string(x_offset) + "+k+1") : "k+1";
    const std::string arith_finish = swap ? "exact Int.mul_comm _ _" : "rfl";
    const std::string tail = "AffinityEngine.FrontierOrigin";
    const std::string fw = namespace_name("FreshWord", prefix);
    std::vector<std::string> names;
    for (long j = 0; j < n; ++j) names.push_back(namespace_name("FreshRow" + std::to_string(j), prefix));
    const std::string base = fresh_input_module.empty() ? "FrontierOrigin" : module_name(fresh_input_module, prefix);
    std::string s;
    s += "import " + base + "\n" + extra;
    for (long j = 0; j < n; ++j) s += "import " + module_name("FreshRow" + std::to_string(j), prefix) + "\n";
    s += model_open +
        "\nopen scoped BigOperators\n"
        "open PacSat AffinityEngine.Original AffinityEngine.FreeCutTruth AffinityEngine.WeightedTraceGeneric\n"
        "open AffinityEngine.CarryArithmetic AffinityEngine.BoothArithmetic\n"
        "open AffinityEngine.FreshBoothBase " + fw + "\n"
        "open AffinityEngine.LinearTrace AffinityEngine.ModularWeights\n"
        "namespace AffinityEngine." + modpath + "\n"
        "set_option maxHeartbeats 0\n"
        "set_option maxRecDepth 100000\n"
        "set_option linter.unusedSimpArgs false\n";
    std::vector<std::string> rterm;
    for (long j = 0; j < n; ++j) {
        const std::string x = names[j];
        rterm.push_back("signedLinear " + std::to_string(stride * j) + " " + x + ".sign " + x + ".aliases");
        s += "\nprivate theorem r" + std::to_string(j) + " (i : Nat → Bool) :\n"
             "  eval (valuation F i) (" + rterm.back() + ") =\n"
             "    (" + digit + " (aInput i) " + std::to_string(j) + " * (" + p2str(stride) + ":Int)^" +
             std::to_string(j) + ") * wh F i w1 := by\n"
             "  rw [signedValue]\n"
             "  change (2:Int)^" + std::to_string(stride * j) + " *\n"
             "    (wh F i " + x + ".aliases + bi (F.denote i " + x + ".sign) -\n"
             "     " + p2str(model_row_width(model, data_width)) + " * bi (F.denote i " + x + ".sign)) = _\n"
             "  rw [" + x + ".valSigned i, " + x + ".digitEq i]\n"
             "  norm_num <;> ring\n";
    }
    std::vector<std::string> wrapped;
    for (const std::string& r : rterm) wrapped.push_back("(" + r + ")");
    s += "def grouped : Linear := " + joinstr(wrapped, " ++ ") + "\n";
    const long nc = sp.c ? static_cast<long>(sp.c->width) : 0;
    s += "\nabbrev M := (" + p2str(target + 1) + ":Nat)\nabbrev product (i : Nat → Bool) := " +
         product_words + "\n";
    if (nc) {
        std::vector<long> c_lits;
        for (long k = 0; k < nc; ++k) c_lits.push_back(sp.c->pu_literal(static_cast<unsigned>(k)));
        const bool c_contig = operand_is_contiguous(*sp.c);
        const std::string cw = c_contig ? lean_input_word(sp.c->bits[0].index, nc) : "wordOf i cNat";
        std::vector<std::string> hlines, hnames;
        for (long k = 0; k < nc; ++k)
            if (c_lits[k] > 1) {
                hlines.push_back("  have h" + std::to_string(k) + " := pi i " + std::to_string(c_lits[k]) +
                                 " (by decide) (by decide) (by decide)");
                hnames.push_back("h" + std::to_string(k));
            }
        const std::string cwh = c_contig
            ? ("  simp only [wh,cNat,List.map_cons,List.map_nil,val,Aig.denote_zero," +
               joinstr(hnames, ",") + "]\n"
               "  simp only [inputNat,Finset.sum_range_succ,Finset.sum_range_zero,Int.natCast_add,"
               "Int.natCast_mul,Int.natCast_pow]\n"
               "  norm_num [show bi false = 0 by decide] <;> ring")
            : "  exact (wordOf_wh i cNat).symm";
        s += "\ndef cNat : List Nat := " + fmt_list(c_lits) + "\n"
             "def cLinear : Linear := wpLinear (cols cNat 0)\n"
             "def full : Linear := grouped ++ cLinear\n"
             "abbrev addend (i : Nat → Bool) := " + cw + "\n"
             "abbrev result (i : Nat → Bool) := product i + addend i\n"
             "\nprivate theorem cWh (i : Nat → Bool) : wh F i cNat = Int.ofNat (" + cw + ") := by\n" +
             joinstr(hlines, "\n") + "\n" + cwh + "\n"
             "\nprivate theorem cEval (i : Nat → Bool) : eval (valuation F i) cLinear = Int.ofNat (" +
             cw + ") := by\n"
             "  rw [cLinear,wpSound,valTotal]\n"
             "  simp only [pow_zero,one_mul,wh]\n"
             "  exact cWh i\n";
    }
    s += "\nprivate theorem prefixF : prefixCheck F " + tail + ".F = true := by native_decide\n\n";
    if (has_overlap) {
        const std::string pad_names = overlap + ",aInput,bval" +
            (operand_is_contiguous(*recoder) ? "" : ",recoderLits");
        s += "private theorem padded (i : Nat → Bool) : " + overlap + " (aInput i) " +
             std::to_string(n) + " = 0 := by\n  norm_num [" + pad_names + "]\n\n";
    }
    if (operand_is_contiguous(*recoder)) {
        s += "private theorem xSpec (i : Nat → Bool) : word (aInput i) " + std::to_string(stride * n) +
             " = Int.ofNat (" + lean_input_word(x_offset, recoder_width) + ") := by\n  unfold word\n";
        const long pad = stride * n - recoder_width;
        if (pad > 0) {
            s += "  rw [show (" + std::to_string(stride * n) + ":Nat) = " + std::to_string(recoder_width);
            for (long k = 0; k < pad; ++k) s += "+1";
            s += " by decide";
            for (long k = 0; k < pad; ++k) s += ",Finset.sum_range_succ";
            s += "]\n";
            for (long k = 0; k < pad; ++k) {
                s += "  have X" + std::to_string(k) + " : bval (aInput i) (" + std::to_string(recoder_width);
                for (long q = 0; q < k; ++q) s += "+1";
                s += ") = 0 := by norm_num [bval,aInput]\n";
            }
            s += "  simp only [";
            for (long k = 0; k < pad; ++k)
                s += std::string(k ? ", " : "") + "X" + std::to_string(k);
            s += ", zero_mul, add_zero]\n";
        }
    } else {
        s += "private theorem xSpec (i : Nat → Bool) : word (aInput i) " + std::to_string(stride * n) +
             " = Int.ofNat (wordOf i recoderLits) := by\n";
    }
    const std::string s_rhs = nc ? "result i" : "product i";
    const std::string s_full = nc ? "full" : "grouped";
    const std::string s_arith = nc ? "arithC" : "arith";
    if (operand_is_contiguous(*recoder)) {
        s += "\n  change (∑ j ∈ Finset.range " + std::to_string(recoder_width) +
             ", bval (aInput i) j * (2:Int)^j) =\n"
             "    ((∑ j ∈ Finset.range " + std::to_string(recoder_width) + ", bitN (i (2*(" +
             std::to_string(x_offset) + "+j+1))) * 2^j : Nat):Int)\n"
             "  push_cast\n"
             "  apply Finset.sum_congr rfl\n"
             "  intro k hk\n"
             "  have h : k < " + std::to_string(recoder_width) + " := Finset.mem_range.mp hk\n"
             "  simp only [bval,aInput,if_pos h,bitN,zero_add]\n"
             "  cases i (2*(" + x_index + ")) <;> rfl\n";
    } else {
        s += "\n  unfold word\n";
        const long rpad = stride * n - recoder_width;
        if (rpad > 0) {
            s += "  rw [show (" + std::to_string(stride * n) + ":Nat) = " + std::to_string(recoder_width);
            for (long k = 0; k < rpad; ++k) s += "+1";
            s += " by decide";
            for (long k = 0; k < rpad; ++k) s += ",Finset.sum_range_succ";
            s += "]\n";
            for (long k = 0; k < rpad; ++k) {
                s += "  have X" + std::to_string(k) + " : bval (aInput i) (" + std::to_string(recoder_width);
                for (long q = 0; q < k; ++q) s += "+1";
                s += ") = 0 := by norm_num [bval,aInput,recoderLits]\n";
            }
            s += "  simp only [";
            for (long k = 0; k < rpad; ++k)
                s += std::string(k ? ", " : "") + "X" + std::to_string(k);
            s += ", zero_mul, add_zero]\n";
        }
        s += "  change word (aInput i) recoderLits.length = Int.ofNat (wordOf i recoderLits)\n"
             "  exact wordFun_wordOf i recoderLits\n";
    }
    std::vector<std::string> rnames;
    for (long j = 0; j < n; ++j) rnames.push_back("r" + std::to_string(j));
    std::string acb;
    if (nc)
        acb = "\nprivate theorem arithC (i : Nat → Bool) : eval (valuation F i) full = Int.ofNat (result i) := by\n"
              "  rw [full,evalAppend,arith i,cEval i]\n"
              "  exact (Int.natCast_add (product i) (addend i)).symm\n";
    s += "\n\nprivate theorem expandRows (i : Nat → Bool) : eval (valuation F i) grouped =\n"
         "    ∑ j ∈ Finset.range " + std::to_string(n) + ", (" + digit + " (aInput i) j * (" +
         p2str(stride) + ":Int)^j) * wh F i w1 := by\n"
         "  simp only [grouped,evalAppend," + joinstr(rnames, ",") + ",Finset.sum_range_succ,\n"
         "    Finset.sum_range_zero,zero_add] <;> ring\n"
         "\nprivate theorem arith (i : Nat → Bool) : eval (valuation F i) grouped =\n"
         "    Int.ofNat (product i) := by\n"
         "  rw [expandRows," + product_columns + " (aInput i) (wh F i w1) " + std::to_string(n) +
         (has_overlap ? " (padded i)" : "") + ",xSpec i,ySpec i]\n"
         "  " + arith_finish + "\n" + acb +
         "\nprivate theorem spliceMod (i : Nat → Bool) :\n"
         "    total F i " + tail + ".spliced % M = " + s_rhs + " % M := by\n"
         "  have R := canonicalModuloSound (valuation F i) (Int.ofNat M) (wpLinear " + tail + ".spliced)\n"
         "    " + s_full + " (by native_decide)\n"
         "  rw [wpSound," + s_arith + " i] at R\n"
         "  exact Int.ofNat_inj.mp R\n"
         "\nprivate theorem rawBit (i : Nat → Bool) : product i / " + p2str(63) + " % 2 =\n"
         "    bitN (source.denote i 13223) := by\n"
         "  have h := totalPrefix F " + tail + ".F prefixF i " + tail + ".spliced (by native_decide)\n"
         "  have m : (total " + tail + ".F i " + tail + ".spliced) % M = product i % M := by\n"
         "    rw [← h]\n"
         "    exact spliceMod i\n"
         "  exact (mod _ _ m).symm.trans (" + tail + ".bitAtOrigin i)\n"
         "\ntheorem exact (i : Nat → Bool) :\n"
         "    (source.outputs[0]?).map (source.denote i) =\n"
         "    some (decide (product i / " + p2str(63) + " % 2 = 1)) := by\n"
         "  rw [show source.outputs[0]? = some 13223 by native_decide]\n"
         "  simp only [Option.map_some,Option.some.injEq,rawBit i]\n"
         "  cases source.denote i 13223 <;> decide\n"
         "\n#print axioms exact\n"
         "end AffinityEngine." + modpath + "\n";
    if (!fresh_input_module.empty()) {
        const std::string f = namespace_name(fresh_input_module, prefix);
        const std::size_t beg = s.find("private theorem prefixF");
        const std::size_t end = s.find(has_overlap ? "private theorem padded" : "private theorem xSpec",
                                       beg);
        if (beg != std::string::npos && end != std::string::npos) s = s.substr(0, beg) + s.substr(end);
        const std::string from = tail + ".spliced", to = f + ".start";
        std::size_t pos = 0;
        while ((pos = s.find(from, pos)) != std::string::npos) {
            s.replace(pos, from.size(), to);
            pos += to.size();
        }
        const std::size_t rp = s.find("private theorem rawBit");
        if (rp != std::string::npos) {
            s = s.substr(0, rp);
            s += "\ntheorem normalized (i : Nat → Bool) :\n"
                 "    total F i " + f + ".frontier % M = " + s_rhs + " % M := by\n"
                 "  exact (" + f + ".modulo i).symm.trans (spliceMod i)\n"
                 "\n#print axioms normalized\n"
                 "end AffinityEngine." + modpath + "\n";
        }
    }
    write_file(out, s);
}




// ---- emit_cofactor_transfer.py ----------------------------------------------
namespace {

[[nodiscard]] std::string good_cube(const std::string& ns, const Json& receipt) {
    const long good = receipt.at("good").as_int().get_si();
    std::vector<long> good_lits;
    for (const Json& l : receipt.at("good_lits").as_array()) good_lits.push_back(l.as_int().get_si());
    std::vector<std::string> rws;
    if (const Json* gc = receipt.find("good_chain"); gc && gc->is_array())
        for (const Json& c : gc->as_array())
            rws.push_back("  rw [andValue graph " + c.as_array()[0].as_int().get_str() + " " +
                          c.as_array()[1].as_int().get_str() + " " + c.as_array()[2].as_int().get_str() +
                          " (by native_decide) i]");
    return "def goodLits : List Nat := " + fmt_list(good_lits) + "\n"
           "def goodLit : Nat := " + std::to_string(good) + "\n"
           "def good (i : Nat → Bool) : Bool := goodLits.all (fun l => graph.denote i l)\n"
           "private theorem goodCube (i : Nat → Bool) : graph.denote i goodLit = good i := by\n"
           "  unfold good goodLit goodLits\n" + joinstr(rws, "\n") + "\n"
           "  simp only [List.all_cons, List.all_nil, Bool.and_true]\n";
}

}  // namespace

void emit_cofactor_transfer(const fs::path& out, const Json& receipt, const std::string& core_name,
                            const std::string& core_ns, const std::string& ns,
                            const std::string& prefix) {
    const std::string cube = good_cube(ns, receipt);
    const long orig_po = receipt.at("orig_po").as_int().get_si();
    const long cof_po = receipt.at("cof_po").as_int().get_si();
    const long xor_l = receipt.at("xor").as_int().get_si();
    const long root = receipt.at("root").as_int().get_si();
    const long p = receipt.at("p").as_int().get_si();
    const long q = receipt.at("q").as_int().get_si();
    std::string s;
    s += "import " + module_name(core_name, prefix) + "\nimport PairCheck\nimport OriginalAIG\n"
         "open PacSat AffinityEngine.Original AffinityEngine.PairCheck\n"
         "namespace " + ns + "\nset_option maxHeartbeats 0\nset_option maxRecDepth 100000\n"
         "abbrev source : Aig := " + core_ns + ".original\n"
         "abbrev graph : Aig := " + core_ns + ".graph\n" + cube +
         "theorem cofactorTransfer (i : Nat → Bool) (h : good i = true) :\n"
         "    source.denote i " + std::to_string(orig_po) + " = graph.denote i " +
         std::to_string(cof_po) + " := by\n"
         "  have hg : graph.denote i goodLit = true := by rw [goodCube]; exact h\n"
         "  have hx : graph.denote i " + std::to_string(xor_l) + " = false := by\n"
         "    have had := andValue graph " + std::to_string(root) + " goodLit " + std::to_string(xor_l) +
         " (by native_decide) i\n"
         "    rw [hg] at had\n    simp only [Bool.true_and] at had\n"
         "    have hr := " + core_ns + ".rootFalse i\n"
         "    rw [had] at hr\n    exact hr\n"
         "  have px := prefixDenote " + core_ns + ".extendsRaw i " + std::to_string(orig_po) +
         " (by native_decide)\n"
         "  rw [px]\n"
         "  exact pairSound graph ⟨" + std::to_string(orig_po) + ", " + std::to_string(cof_po) + ", " +
         std::to_string(xor_l) + ",\n    " + std::to_string(p) + ", " + std::to_string(q) +
         "⟩ (by native_decide) i hx\n"
         "#print axioms cofactorTransfer\nend " + ns + "\n";
    write_file(dest(out, "CofactorTransfer", prefix), s);
}

// ---- emit_cofactor_transfer.emit_top ----------------------------------------
namespace {

[[nodiscard]] std::string lits_list(const std::vector<Lit>& lits) {
    return "[" + joinstr(strlist(lits), ", ") + "]";
}

[[nodiscard]] std::vector<std::string> den_facts(const std::vector<Lit>& lits, const std::string& tag) {
    std::vector<std::string> out;
    for (std::size_t k = 0; k < lits.size(); ++k) {
        const Lit l = lits[k];
        if (l == 0 || l == 1)
            out.push_back("  have " + tag + std::to_string(k) + " : F.denote i " + std::to_string(l) +
                          " = " + (l ? "true" : "false") + " := Aig.denote_" +
                          (l ? "one" : "zero") + " F i");
        else
            out.push_back("  have " + tag + std::to_string(k) + " : F.denote i " + std::to_string(l) +
                          " = i " + std::to_string(l) +
                          " := Aig.denote_input F i (by norm_num) (by norm_num) (by native_decide)");
    }
    return out;
}

[[nodiscard]] std::pair<std::vector<std::string>, std::vector<std::string>> hv_facts(
    const Operand& base_op, const Operand& cof_op) {
    std::vector<std::string> out, names;
    for (unsigned k = 0; k < base_op.width; ++k) {
        const BitSource& cb = cof_op.bits[k];
        const BitSource& bb = base_op.bits[k];
        if (cb.kind == BitSource::Kind::Const && bb.kind == BitSource::Kind::Pi) {
            const long pos = bb.index + 1;
            if (cb.value)
                out.push_back("  have hv" + std::to_string(k) + " : i " + std::to_string(2 * pos) +
                              " = true := by\n    have hm := hmem " + std::to_string(2 * pos) +
                              " (by decide)\n    rwa [Aig.denote_input graph i (by norm_num) (by norm_num) "
                              "(by native_decide)] at hm");
            else
                out.push_back("  have hv" + std::to_string(k) + " : i " + std::to_string(2 * pos) +
                              " = false := by\n    have hm := hmem " + std::to_string(2 * pos + 1) +
                              " (by decide)\n    rw [Aig.denote_odd graph i (by norm_num), show " +
                              std::to_string(2 * pos + 1) + " - 1 = " + std::to_string(2 * pos) +
                              " by rfl,\n        Aig.denote_input graph i (by norm_num) (by norm_num) "
                              "(by native_decide)] at hm\n    cases hb : i " + std::to_string(2 * pos) +
                              "\n    · rfl\n    · simp [hb] at hm");
            names.push_back("hv" + std::to_string(k));
        }
    }
    return {out, names};
}

[[nodiscard]] std::string wordof_bridge(const std::string& name, const std::string& cof_def,
                                        const std::vector<Lit>& cof_lits,
                                        const std::vector<Lit>& base_lits, const Operand& base_op,
                                        const Operand& cof_op) {
    std::vector<std::string> head = {
        "  have hmem : ∀ l ∈ goodLits, graph.denote i l = true := by",
        "    have hm : goodLits.all (fun l => graph.denote i l) = true := by simpa only [good] using h",
        "    exact List.all_eq_true.mp hm"};
    const auto ef = den_facts(cof_lits, "e");
    const auto df = den_facts(base_lits, "d");
    const auto [hv, hvn] = hv_facts(base_op, cof_op);
    std::vector<std::string> en, dn, list;
    for (std::size_t k = 0; k < cof_lits.size(); ++k) en.push_back("e" + std::to_string(k));
    for (std::size_t k = 0; k < base_lits.size(); ++k) dn.push_back("d" + std::to_string(k));
    for (const auto& n : en) list.push_back(n);
    for (const auto& n : dn) list.push_back(n);
    for (const auto& n : hvn) list.push_back(n);
    std::vector<std::string> body = head;
    for (const auto& x : ef) body.push_back(x);
    for (const auto& x : df) body.push_back(x);
    for (const auto& x : hv) body.push_back(x);
    return "private theorem " + name + " (i : Nat → Bool) (h : good i = true) :\n"
           "    wordOf i " + cof_def + " = wordOf i " + lits_list(base_lits) + " := by\n" +
           joinstr(body, "\n") + "\n"
           "  simp only [wordOf, " + cof_def + ", Aig.denote_zero, Aig.denote_one,\n    " +
           joinstr(list, ", ") + ", bitN, Bool.false_eq_true]\n"
           "  try (norm_num <;> ring)\n";
}

[[nodiscard]] std::string sign_bridge(const std::string& name, const Operand& cof_op,
                                      const Operand& base_op) {
    const Lit cof_sign = cof_op.signed_ ? cof_op.pu_literal(cof_op.width - 1) : 0;
    const Lit base_sign = base_op.signed_ ? base_op.pu_literal(base_op.width - 1) : 0;
    if (!cof_op.signed_ || cof_sign == base_sign) return "";
    const std::string val = cof_sign ? "true" : "false";
    const std::string hzv = cof_sign ? "one" : "zero";
    std::string hv;
    if (cof_sign)
        hv = "  have hv : i " + std::to_string(base_sign) + " = true := by\n    have hm := hmem " +
             std::to_string(base_sign) +
             " (by decide)\n    rwa [Aig.denote_input graph i (by norm_num) (by norm_num) "
             "(by native_decide)] at hm";
    else
        hv = "  have hv : i " + std::to_string(base_sign) + " = false := by\n    have hm := hmem " +
             std::to_string(base_sign + 1) + " (by decide)\n    rw [Aig.denote_odd graph i (by norm_num), "
             "show " + std::to_string(base_sign + 1) + " - 1 = " + std::to_string(base_sign) +
             " by rfl,\n        Aig.denote_input graph i (by norm_num) (by norm_num) (by native_decide)] at hm\n"
             "    cases hb : i " + std::to_string(base_sign) + "\n    · rfl\n    · simp [hb] at hm";
    return "private theorem " + name + " (i : Nat → Bool) (h : good i = true) :\n"
           "    F.denote i " + std::to_string(cof_sign) + " = F.denote i " + std::to_string(base_sign) +
           " := by\n"
           "  have hmem : ∀ l ∈ goodLits, graph.denote i l = true := by\n"
           "    have hm : goodLits.all (fun l => graph.denote i l) = true := by simpa only [good] using h\n"
           "    exact List.all_eq_true.mp hm\n"
           "  have hz : F.denote i " + std::to_string(cof_sign) + " = " + val + " := Aig.denote_" + hzv + " F i\n"
           "  have hb : F.denote i " + std::to_string(base_sign) + " = i " + std::to_string(base_sign) +
           " := Aig.denote_input F i (by norm_num) (by norm_num) (by native_decide)\n" + hv + "\n"
           "  rw [hz, hb, hv]\n";
}

[[nodiscard]] std::string addend_wordof(const std::string& inp, const std::string& name,
                                        const InputSpec& cof) {
    const Operand& c = *cof.c;
    const long nc = static_cast<long>(c.width);
    const std::string cnat = inp + ".cNat";
    const bool const_sign = c.signed_ && c.bits[nc - 1].kind == BitSource::Kind::Const;
    const std::string rhs = c.signed_
        ? ("(wordOf i " + cnat + " : Int) - (2:Int)^" + std::to_string(nc) + " * bi (F.denote i " +
           std::to_string(c.pu_literal(c.width - 1)) + ")")
        : ("(wordOf i " + cnat + " : Int)");
    std::vector<std::string> lines = {
        "private theorem " + name + " (i : Nat → Bool) :",
        "    " + inp + ".addendS i = " + rhs + " := by",
        "  unfold " + inp + ".addendS " + inp + ".cLinear"};
    if (c.signed_) lines.push_back("  rw [evalAppend]");
    lines.push_back("  have ht : Int.ofNat (total F i (cols " + cnat + " 0)) = wh F i " + cnat + " := by");
    lines.push_back("    rw [valTotal]");
    lines.push_back("    simp only [wh, pow_zero, one_mul]");
    lines.push_back("  rw [wpSound, ht]");
    lines.push_back("  rw [show wh F i " + cnat + " = Int.ofNat (wordOf i " + cnat +
                    ") from (wordOf_wh i " + cnat + ").symm]");
    if (c.signed_) {
        lines.push_back("  simp only [eval, valuation, bi, pow_zero, one_mul, Int.ofNat_eq_natCast]");
        if (const_sign) lines.push_back("  simp only [Aig.denote_zero, Aig.denote_one, bitN]");
        lines.push_back("  try (norm_num <;> ring)");
    } else {
        lines.push_back("  try (simp only [Int.ofNat_eq_natCast])");
    }
    return joinstr(lines, "\n") + "\n";
}

[[nodiscard]] std::string spec_c_bridge(const std::string& inp, const std::string& addend_name,
                                        const std::string& word_bridge,
                                        const std::string& sign_bridge_name) {
    std::vector<std::string> lines = {
        "private theorem specCEq (i : Nat → Bool) (h : good i = true) :",
        "    " + inp + ".specC i = origSpecC i := by",
        "  unfold " + inp + ".specC",
        "  rw [" + addend_name + " i]",
        "  rw [" + word_bridge + " i h]"};
    if (!sign_bridge_name.empty()) lines.push_back("  rw [" + sign_bridge_name + " i h]");
    lines.push_back("  try (simp only [bi, origSpecC, Int.ofNat_eq_natCast])");
    return joinstr(lines, "\n") + "\n";
}

[[nodiscard]] std::string spec_bridge(const std::string& inp, const std::string& lemma,
                                      const std::string& spec_name, const std::string& orig_name,
                                      bool is_signed, const std::string& cof_def,
                                      const std::string& word_bridge,
                                      const std::string& sign_bridge_name) {
    (void)cof_def;
    std::vector<std::string> lines = {
        "private theorem " + lemma + " (i : Nat → Bool) (h : good i = true) :",
        "    " + inp + "." + spec_name + " i = " + orig_name + " i := by",
        "  unfold " + inp + "." + spec_name,
        "  rw [show wh F i " + cof_def + " = Int.ofNat (wordOf i " + cof_def + ") from "
        "(wordOf_wh i " + cof_def + ").symm]",
        "  rw [" + word_bridge + " i h]"};
    if (is_signed && !sign_bridge_name.empty())
        lines.push_back("  rw [" + sign_bridge_name + " i h]");
    lines.push_back("  try (simp only [bi, " + orig_name + ", Int.ofNat_eq_natCast])");
    return joinstr(lines, "\n") + "\n";
}

[[nodiscard]] std::string orig_value(bool is_signed, const std::vector<Lit>& lits, long w, long sign) {
    if (is_signed)
        return "(wordOf i " + lits_list(lits) + " : Int) - (2:Int)^" + std::to_string(w) +
               " * bi (F.denote i " + std::to_string(sign) + ")";
    return "(wordOf i " + lits_list(lits) + " : Int)";
}

}  // namespace

// ---- unsigned scenario-B top (legacy shape, interface-v3 cofactor entry) ----
namespace {

std::pair<std::string, std::string> legacy_operand_bridge(const std::string& name,
                                                            const Operand& base,
                                                            const Operand& cof) {
    if (lean_operand_word(cof) == lean_operand_word(base)) return {"", ""};
    const long off = base.bits[0].index;
    const long w = static_cast<long>(base.width);
    const std::vector<Lit> lits = operand_literals(cof);
    const std::string lits_lean = "[" + joinstr(strlist(lits), ", ") + "]";
    std::vector<std::string> facts, enames, hvnames;
    for (std::size_t k = 0; k < lits.size(); ++k) {
        const Lit lit = lits[k];
        const long pos = off + static_cast<long>(k) + 1;
        const std::string K = std::to_string(k);
        if (lit <= 1) {
            if (lit) {
                facts.push_back("  have e" + K + " : F.denote i 1 = true := Aig.denote_one F i");
                facts.push_back("  have hv" + K + " : i " + std::to_string(2 * pos) + " = true := by\n"
                    "    have hm := hmem " + std::to_string(2 * pos) + " (by decide)\n"
                    "    rwa [Aig.denote_input graph i (by norm_num) (by norm_num) "
                    "(by native_decide)] at hm");
            } else {
                facts.push_back("  have e" + K + " : F.denote i 0 = false := Aig.denote_zero F i");
                facts.push_back("  have hv" + K + " : i " + std::to_string(2 * pos) + " = false := by\n"
                    "    have hm := hmem " + std::to_string(2 * pos + 1) + " (by decide)\n"
                    "    rw [Aig.denote_odd graph i (by norm_num), show " + std::to_string(2 * pos + 1) +
                    " - 1 = " + std::to_string(2 * pos) + " by rfl,\n"
                    "        Aig.denote_input graph i (by norm_num) (by norm_num) "
                    "(by native_decide)] at hm\n"
                    "    cases hb : i " + std::to_string(2 * pos) + "\n"
                    "    · rfl\n"
                    "    · simp [hb] at hm");
            }
            enames.push_back("e" + K);
            hvnames.push_back("hv" + K);
        } else {
            facts.push_back("  have e" + K + " : F.denote i " + std::to_string(lit) + " = i " +
                std::to_string(lit) + " := Aig.denote_input F i (by norm_num) (by norm_num) "
                "(by native_decide)");
            enames.push_back("e" + K);
        }
    }
    const std::string e_list = joinstr(enames, ", ");
    const std::string hv_list = hvnames.empty() ? "" : ", " + joinstr(hvnames, ", ");
    const std::string thm =
        "private theorem bridge_" + name + " (i : Nat → Bool) (h : good i = true) :\n"
        "    wordOf i " + lits_lean + " = inputNat i " + std::to_string(off) + " " +
        std::to_string(w) + " := by\n"
        "  have hmem : ∀ l ∈ goodLits, graph.denote i l = true := by\n"
        "    have hm : goodLits.all (fun l => graph.denote i l) = true := by simpa only [good] using h\n"
        "    exact List.all_eq_true.mp hm\n" + joinstr(facts, "\n") + "\n"
        "  simp only [wordOf, inputNat, Finset.sum_range_succ, Finset.sum_range_zero,\n"
        "             " + e_list + hv_list + ", bitN, Bool.false_eq_true]\n"
        "  norm_num\n"
        "  split_ifs <;> ring\n";
    return {thm, "\n  rw [bridge_" + name + " i h]"};
}

void emit_legacy_unsigned_top(const fs::path& out, long order, long bit, long orig_po, long cof_po,
                              const std::string& ns, const std::string& transfer_ns,
                              const Operand& base_a, const Operand& base_b,
                              const Operand& cof_a, const Operand& cof_b) {
    const std::string original_product = lean_operand_word(base_a) + " * " + lean_operand_word(base_b);
    const long W = static_cast<long>(base_a.width + base_b.width);
    const auto ba = legacy_operand_bridge("a", base_a, cof_a);
    const auto bb = legacy_operand_bridge("b", base_b, cof_b);
    std::string bridge_thms;
    for (const auto& b : {ba, bb}) if (!b.first.empty()) bridge_thms += (bridge_thms.empty() ? "" : "\n") + b.first;
    const std::string bridge_rws = ba.second + bb.second;
    const std::string s =
        "import CofactorTransfer\nimport End2End\nimport WeightedChain\nimport InputSpec\n"
        "open PacSat AffinityEngine.Original AffinityEngine.PairCheck AffinityEngine.FreshWord AffinityEngine.FreeCutTruth\n"
        "open " + transfer_ns + "\nnamespace " + ns + "\n"
        "set_option maxHeartbeats 0\nset_option maxRecDepth 100000\n"
        "abbrev cofactor : Aig := AffinityEngine.WeightedChain.source\n"
        "abbrev originalProduct (i : Nat → Bool) := " + original_product + "\n"
        "theorem cofPrefix : prefixCheck cofactor graph = true := by native_decide\n"
        "private theorem cofactorEnd (i : Nat → Bool) :\n"
        "    cofactor.denote i " + std::to_string(cof_po) +
        " = decide ((AffinityEngine.InputSpec.product i / " + p2str(bit) + ") % 2 = 1) := by\n"
        "  have E := AffinityEngine.End2End.mult i\n"
        "  unfold AEAudit.po at E\n"
        "  rw [AffinityEngine.End2End.graphEq,\n"
        "      show AffinityEngine.End2End.R.outputIndex = " + std::to_string(order) +
        " by native_decide] at E\n"
        "  rw [show cofactor.outputs[" + std::to_string(order) + "]? = some " + std::to_string(cof_po) +
        " by native_decide] at E\n"
        "  simp only [Option.map_some, Option.some.injEq] at E\n"
        "  rw [AEAudit.bit, AffinityEngine.End2End.resultRes,\n"
        "      show AffinityEngine.End2End.R.resultBit = " + std::to_string(bit) +
        " by native_decide] at E\n"
        "  have hmod : (AffinityEngine.InputSpec.product i % 2^" + std::to_string(W) +
        ") % 2^(" + std::to_string(bit) + "+1) = AffinityEngine.InputSpec.product i % 2^(" +
        std::to_string(bit) + "+1) := Nat.mod_mod_of_dvd _ (by norm_num)\n"
        "  have hbit := AEAudit.testBit_of_mod_eq hmod\n"
        "  rw [hbit, Nat.testBit_eq_decide_div_mod_eq] at E\n"
        "  exact E\n" + bridge_thms +
        "theorem productBridge (i : Nat → Bool) (h : good i = true) :\n"
        "    AffinityEngine.InputSpec.product i = originalProduct i := by\n"
        "  simp only [AffinityEngine.InputSpec.product, originalProduct]" + bridge_rws + "\n"
        "theorem multAssuming (i : Nat → Bool) (h : good i = true) :\n"
        "    (source.outputs[" + std::to_string(order) + "]?).map (source.denote i) =\n"
        "      some (decide (originalProduct i / " + p2str(bit) + " % 2 = 1)) := by\n"
        "  rw [show source.outputs[" + std::to_string(order) + "]? = some " + std::to_string(orig_po) +
        " by native_decide]\n"
        "  simp only [Option.map_some, Option.some.injEq]\n"
        "  rw [cofactorTransfer i h]\n"
        "  rw [← prefixDenote cofPrefix i " + std::to_string(cof_po) + " (by native_decide)]\n"
        "  rw [cofactorEnd i]\n"
        "  rw [productBridge i h]\n"
        "#print axioms multAssuming\nend " + ns + "\n";
    write_file(out / "End2EndAssuming.lean", s);
}

}  // namespace

void emit_cofactor_top(const fs::path& out, long order, long bit, long orig_po, long cof_po,
                       const std::string& ns, const std::string& transfer_ns,
                       const InputSpec& base, const InputSpec& cof, const std::string& model,
                       bool swap, const std::string& prefix) {
    if (!base.any_signed()) {
        if (!prefix.empty() || base.c)
            throw std::runtime_error("cofactor-top: only the empty-prefix unsigned A*B top is ported");
        emit_legacy_unsigned_top(out, order, bit, orig_po, cof_po, ns, transfer_ns,
                                 base.a, base.b, cof.a, cof.b);
        return;
    }
    const auto [recoder, data] = operand_roles(base, swap);
    const auto [cof_recoder, cof_data] = operand_roles(cof, swap);
    const long nr = static_cast<long>(recoder->width), nd = static_cast<long>(data->width);
    const long W = static_cast<long>(base.result_width);
    const std::string inp = namespace_name("InputSpec", prefix);
    const bool with_c = base.c.has_value();
    const std::string assuming = with_c ? "macAssuming" : "multAssuming";
    const std::vector<Lit> base_rec = operand_literals(*recoder);
    const std::vector<Lit> base_data = operand_literals(*data);
    const std::vector<Lit> cof_rec = operand_literals(*cof_recoder);
    std::vector<Lit> cof_w1;
    const long cof_w1_len = model == "simple" ? nd : model_row_width(model, nd);
    for (long k = 0; k < cof_w1_len; ++k) cof_w1.push_back(k < nd ? cof_data->pu_literal(k) : 0);
    const std::string cof_wmc = namespace_name("FreshWord", prefix);
    const long base_sa = recoder->signed_ ? recoder->pu_literal(recoder->width - 1) : 0;
    const long base_sb = data->signed_ ? data->pu_literal(data->width - 1) : 0;
    const std::string origA = orig_value(recoder->signed_, base_rec, nr, base_sa);
    const std::string origB = orig_value(data->signed_, base_data, nd, base_sb);
    std::string origC = "0";
    if (with_c) {
        const Operand& c = *base.c;
        origC = orig_value(c.signed_, operand_literals(c), static_cast<long>(c.width),
                           c.signed_ ? c.pu_literal(c.width - 1) : 0);
    }
    std::vector<std::string> bridges, eqs;
    bridges.push_back(wordof_bridge("wordbridge_wRec", "wRec", cof_rec, base_rec, *recoder, *cof_recoder));
    const std::string sb_rec = recoder->signed_ ? sign_bridge("signbridge_wRec", *cof_recoder, *recoder) : "";
    if (!sb_rec.empty()) bridges.push_back(sb_rec);
    eqs.push_back(spec_bridge(inp, "specAEq", "specA", "origSpecA", recoder->signed_, "wRec",
                              "wordbridge_wRec", sb_rec.empty() ? "" : "signbridge_wRec"));
    bridges.push_back(wordof_bridge("wordbridge_w1", "w1", cof_w1, base_data, *data, *cof_data));
    const std::string sb_data = data->signed_ ? sign_bridge("signbridge_w1", *cof_data, *data) : "";
    if (!sb_data.empty()) bridges.push_back(sb_data);
    eqs.push_back(spec_bridge(inp, "specBEq", "specB", "origSpecB", data->signed_, "w1",
                              "wordbridge_w1", sb_data.empty() ? "" : "signbridge_w1"));
    std::string spec_c_eq;
    if (with_c) {
        bridges.push_back(addend_wordof(inp, "addend_to_wordof", cof));
        bridges.push_back(wordof_bridge("wordbridge_cNat", inp + ".cNat", operand_literals(*cof.c),
                                        operand_literals(*base.c), *base.c, *cof.c));
        const std::string sb_c = sign_bridge("signbridge_cNat", *cof.c, *base.c);
        if (!sb_c.empty()) bridges.push_back(sb_c);
        spec_c_eq = spec_c_bridge(inp, "addend_to_wordof", "wordbridge_cNat",
                                  sb_c.empty() ? "" : "signbridge_cNat");
    }
    const std::string result_rws = "  rw [specAEq i h, specBEq i h" +
                                   std::string(with_c ? ", specCEq i h" : "") + "]";
    std::string s;
    s += "import " + module_name("CofactorTransfer", prefix) + "\n"
         "import " + module_name("End2End", prefix) + "\n"
         "import " + module_name("WeightedChain", prefix) + "\n"
         "import " + module_name("InputSpec", prefix) + "\n"
         "import SignedArithmetic\n"
         "open PacSat AffinityEngine.Original AffinityEngine.PairCheck " + cof_wmc +
         " AffinityEngine.FreeCutTruth\n"
         "open AffinityEngine.SignedArithmetic AffinityEngine.FreshBoothBase AffinityEngine.LinearTrace\n"
         "open AffinityEngine.WeightedTraceGeneric " + inp + "\n"
         "open " + transfer_ns + "\n"
         "namespace " + ns + "\nset_option maxHeartbeats 0\nset_option maxRecDepth 100000\n"
         "abbrev cofactor : Aig := " + namespace_name("WeightedChain", prefix) + ".source\n"
         "abbrev origSpecA (i : Nat → Bool) : Int := " + origA + "\n"
         "abbrev origSpecB (i : Nat → Bool) : Int := " + origB + "\n"
         "abbrev origSpecC (i : Nat → Bool) : Int := " + origC + "\n"
         "abbrev origResultNat (i : Nat → Bool) : Nat :=\n"
         "  Int.toNat ((origSpecA i * origSpecB i + origSpecC i) % (2:Int)^" + std::to_string(W) + ")\n"
         "theorem cofPrefix : prefixCheck cofactor graph = true := by native_decide\n"
         "private theorem cofactorEnd (i : Nat → Bool) :\n"
         "    cofactor.denote i " + std::to_string(cof_po) + " = decide ((" + inp +
         ".resultNat i / " + p2str(bit) + ") % 2 = 1) := by\n"
         "  have E := " + namespace_name("End2End", prefix) + "." + (with_c ? "mac" : "mult") + " i\n"
         "  unfold AEAudit.po at E\n"
         "  rw [" + namespace_name("End2End", prefix) + ".graphEq,\n"
         "      show " + namespace_name("End2End", prefix) + ".R.outputIndex = " +
         std::to_string(order) + " by native_decide] at E\n"
         "  rw [show cofactor.outputs[" + std::to_string(order) + "]? = some " + std::to_string(cof_po) +
         " by native_decide] at E\n"
         "  simp only [Option.map_some, Option.some.injEq] at E\n"
         "  rw [AEAudit.bit, " + namespace_name("End2End", prefix) + ".resultRes,\n"
         "      show " + namespace_name("End2End", prefix) + ".R.resultBit = " + std::to_string(bit) +
         " by native_decide] at E\n"
         "  rw [Nat.testBit_eq_decide_div_mod_eq] at E\n"
         "  exact E\n" +
         joinstr(bridges, "\n") + joinstr(eqs, "\n") + spec_c_eq +
         "theorem resultBridge (i : Nat → Bool) (h : good i = true) :\n"
         "    " + inp + ".resultNat i = origResultNat i := by\n"
         "  rw [" + inp + ".resultNat_spec]\n  unfold origResultNat\n  congr 1\n" + result_rws + "\n"
         "theorem " + assuming + " (i : Nat → Bool) (h : good i = true) :\n"
         "    (source.outputs[" + std::to_string(order) + "]?).map (source.denote i) =\n"
         "      some (decide (origResultNat i / " + p2str(bit) + " % 2 = 1)) := by\n"
         "  rw [show source.outputs[" + std::to_string(order) + "]? = some " + std::to_string(orig_po) +
         " by native_decide]\n"
         "  simp only [Option.map_some, Option.some.injEq]\n"
         "  rw [cofactorTransfer i h]\n"
         "  rw [← prefixDenote cofPrefix i " + std::to_string(cof_po) + " (by native_decide)]\n"
         "  rw [cofactorEnd i]\n"
         "  rw [resultBridge i h]\n"
         "#print axioms " + assuming + "\n"
         "end " + ns + "\n";
    write_file(dest(out, "End2EndAssuming", prefix), s);
}

// ---- prepare_lean.py --------------------------------------------------------
namespace {

// booth_candidates.selectors: the Booth digit -> selected literal map at a row.
[[nodiscard]] std::pair<std::map<long, Lit>, Lit> selectors(aig::Builder& b, const Operand& operand,
                                                           long row, int stride) {
    std::vector<Lit> w = control_pins(operand, row, stride);
    if (stride == 2) w = {w[0], w[1], w[3]};
    const long limit = 1L << (stride - 1);
    std::map<long, Lit> s;
    for (long d = -limit; d <= limit; ++d) s[d] = 0;
    for (long d = 0; d < (1L << (stride + 1)); ++d) {
        std::vector<long> a;
        for (int j = 0; j <= stride; ++j) a.push_back((d >> j) & 1);
        Lit cell = 1;
        for (std::size_t idx = 0; idx < w.size(); ++idx)
            cell = b.land(cell, w[idx] ^ static_cast<Lit>(1 - a[idx]));
        long value = a[0];
        for (int k = 0; k < stride - 1; ++k) value += (1L << k) * a[k + 1];
        value -= limit * a.back();
        s[value] = b.lor(s[value], cell);
    }
    return {s, w.back()};
}

[[nodiscard]] std::vector<fs::path> find_receipts(const fs::path& root) {
    std::vector<fs::path> out;
    if (!fs::exists(root)) return out;
    for (fs::recursive_directory_iterator it(root), end; it != end; ++it)
        if (it->is_regular_file() && it->path().filename() == "receipt.json") out.push_back(it->path());
    std::sort(out.begin(), out.end());
    return out;
}

[[nodiscard]] std::string json_field_str(const Json& j, const char* key) {
    const Json* p = j.find(key);
    return (p && !p->is_null()) ? p->as_string() : std::string();
}

[[nodiscard]] bool identity_matches(const Json& record, const std::string& raw_sha,
                                    const std::string& spec_sha, long spec_ver) {
    if (record.find("spec_sha256") == nullptr && record.find("spec_version") == nullptr) return true;
    if (record.find("spec_version") == nullptr) return false;
    return json_field_str(record, "raw_sha256") == raw_sha &&
           json_field_str(record, "spec_sha256") == spec_sha &&
           record.at("spec_version").as_int().get_si() == spec_ver;
}

}  // namespace

std::vector<std::pair<Lit, std::vector<Lit>>> make_rows(aig::Builder& b, const InputSpec& sp,
                                                        bool swap,
                                                        const std::vector<long>& math_sign_rows,
                                                        const std::string& model) {
    const auto [recoder, data] = operand_roles(sp, swap);
    const long na = static_cast<long>(recoder->width), nb = static_cast<long>(data->width);
    const long W = model_row_width(model, nb);
    std::vector<Lit> x;
    for (long i = 0; i < W; ++i) x.push_back(i < nb ? data->pu_literal(static_cast<unsigned>(i)) : 0);
    std::vector<std::pair<Lit, std::vector<Lit>>> rows;
    if (model == "simple") {
        for (long j = 0; j < na; ++j) {
            std::vector<Lit> mag;
            for (Lit l : x)
                mag.push_back(b.land(recoder->pu_literal(static_cast<unsigned>(j)), l));
            rows.push_back({0, mag});
        }
        if (recoder->signed_) {
            const Lit sigma = recoder->pu_literal(recoder->width - 1);
            std::vector<Lit> mag, r;
            for (long k = 0; k < nb; ++k)
                mag.push_back(b.land(sigma, data->pu_literal(static_cast<unsigned>(k))));
            for (Lit l : mag) r.push_back(b.lxor(l, sigma));
            rows.push_back({static_cast<long>(sigma), r});
        }
        if (data->signed_) {
            const Lit sigma = data->pu_literal(data->width - 1);
            std::vector<Lit> mag, r;
            for (long k = 0; k < na; ++k)
                mag.push_back(b.land(sigma, recoder->pu_literal(static_cast<unsigned>(k))));
            for (Lit l : mag) r.push_back(b.lxor(l, sigma));
            rows.push_back({static_cast<long>(sigma), r});
        }
        if (cross_term_row(sp))
            rows.push_back({0, {b.land(recoder->pu_literal(recoder->width - 1),
                                       data->pu_literal(data->width - 1))}});
        return rows;
    }
    const int stride = model_stride(model);
    std::vector<Lit> x2 = {0}, x4 = {0, 0};
    for (long i = 0; i + 1 < W; ++i) x2.push_back(x[i]);
    for (long i = 0; i + 2 < W; ++i) x4.push_back(x[i]);
    std::vector<std::vector<Lit>> words;
    if (stride == 1) {
        words.push_back(x);
    } else if (model == "radix8") {
        std::vector<aig::Pair> z;
        for (long i = 0; i < W; ++i)
            z.push_back({static_cast<aig::Lit>(x[i]), static_cast<aig::Lit>(x2[i])});
        words.push_back(x);
        words.push_back(x2);
        const std::vector<aig::Lit> rip = b.ripple(z);
        words.push_back(std::vector<Lit>(rip.begin(), rip.end()));
        words.push_back(x4);
    } else {
        words.push_back(x);
        words.push_back(x2);
    }
    for (long j = 0; j < model_row_count(model, na); ++j) {
        auto [sel, sign] = selectors(b, *recoder, j, stride);
        Lit negative = sign;
        if (std::find(math_sign_rows.begin(), math_sign_rows.end(), j) != math_sign_rows.end()) {
            negative = 0;
            for (long digit = -static_cast<long>(words.size()); digit < 0; ++digit)
                negative = b.lor(negative, sel[digit]);
        }
        std::vector<Lit> mag(W, 0);
        for (std::size_t wi = 0; wi < words.size(); ++wi) {
            const Lit pred = b.lor(sel[static_cast<long>(wi) + 1], sel[-static_cast<long>(wi) - 1]);
            for (long i = 0; i < W; ++i) mag[i] = b.lor(mag[i], b.land(pred, words[wi][i]));
        }
        std::vector<Lit> r;
        for (Lit l : mag) r.push_back(b.lxor(l, negative));
        rows.push_back({static_cast<long>(negative), r});
    }
    if (data->signed_) {
        const Lit sigma = data->pu_literal(data->width - 1);
        std::vector<Lit> mag, r;
        for (long k = 0; k < na; ++k)
            mag.push_back(b.land(sigma, recoder->pu_literal(static_cast<unsigned>(k))));
        for (Lit l : mag) r.push_back(b.lxor(l, sigma));
        rows.push_back({static_cast<long>(sigma), r});
    }
    if (cross_term_row(sp))
        rows.push_back({0, {b.land(recoder->pu_literal(recoder->width - 1),
                                   data->pu_literal(data->width - 1))}});
    return rows;
}

// ---- audit entry (interface v3: the delivered entry proves AEAudit.Claim R) -
namespace {

// `List.range <w>` peeled to `[0, ..., w-1]`.
[[nodiscard]] std::string audit_range_peel(long w) {
    std::vector<std::string> steps;
    for (long i = 0; i + 1 < w; ++i) steps.push_back("List.range_succ");
    steps.push_back("List.range_one");
    return "[" + joinstr(steps, ", ") + "]";
}

// The `AEAudit.u i <op> = <word>` and `AEAudit.v i <op> = (<word> : Int)` pair
// for an unsigned operand.  `op_expr` is the Lean operand expression (`R.a`,
// `R.b`, or a generated `cOp` abbreviation); `extra` lists the definitions the
// first `simp` must unfold to expose the operand's bit list.
[[nodiscard]] std::string audit_unsigned_operand_bridge(const Operand& op, const std::string& op_expr,
                                                        const std::string& extra,
                                                        const std::string& ulemma,
                                                        const std::string& vlemma,
                                                        const std::string& req,
                                                        const std::string& fw) {
    const std::string word = lean_operand_word(op);
    const bool contig = operand_is_contiguous(op);
    const long w = static_cast<long>(op.width);
    std::string s;
    s += "theorem " + ulemma + " (i : Nat → Bool) : AEAudit.u i " + op_expr + " = " + word +
         " := by\n";
    if (contig) {
        s += "  simp only [R, " + req + ", " + extra + "AEAudit.u, AEAudit.boolToNat, " + fw +
             ".inputNat]\n";
        s += "  conv_lhs => rw " + audit_range_peel(w) + "\n";
        s += "  simp only [List.foldl, List.foldl_append, List.foldl_cons, List.foldl_nil,\n"
             "    List.getElem?_cons_zero, List.getElem?_cons_succ, Option.map_some, Option.getD_some]\n";
        s += "  simp only [AEAudit.bitValue]\n";
        s += "  simp only [AEAudit.boolToNat, AffinityEngine.FreeCutTruth.bitN]\n";
        std::vector<std::string> fp;
        for (long k = 0; k < w; ++k) fp.push_back("Finset.sum_range_succ");
        fp.push_back("Finset.sum_range_zero");
        s += "  rw [" + joinstr(fp, ", ") + "]\n  try norm_num\n  try ring_nf\n";
    } else {
        s += "  simp only [R, " + req + ", " + extra + "AEAudit.u, AEAudit.boolToNat]\n";
        s += "  rw " + audit_range_peel(w) + "\n";
        s += "  simp only [List.foldl, List.foldl_append, List.foldl_cons, List.foldl_nil,\n"
             "    List.getElem?_cons_zero, List.getElem?_cons_succ, Option.map_some, Option.getD_some,\n"
             "    AEAudit.bitValue, AffinityEngine.FreeCutTruth.bitN, " + fw + ".wordOf,\n"
             "    Aig.denote_zero, Aig.denote_one]\n";
        std::vector<std::string> pi;
        for (unsigned k = 0; k < op.width; ++k)
            if (op.bits[k].kind == BitSource::Kind::Pi) {
                const long lit = static_cast<long>(op.pu_literal(k));
                pi.push_back(fw + ".pi i " + std::to_string(lit) +
                             " (by decide) (by decide) (by decide)");
            }
        if (!pi.empty()) s += "  rw [" + joinstr(pi, ", ") + "]\n";
        s += "  ring_nf\n";
    }
    s += "theorem " + vlemma + " (i : Nat → Bool) : AEAudit.v i " + op_expr + " = (" + word +
         " : Int) := by\n  unfold AEAudit.v\n  rw [" + ulemma + " i]\n" +
         "  have hsg : " + op_expr + ".signed = false := by native_decide\n"
         "  rw [hsg]\n  simp only [Bool.false_eq_true, if_false, Int.sub_zero]\n";
    return s;
}

// The `AEAudit.u i <op> = wordOf i <wordlist>` / `AEAudit.v i <op> = <spec> i`
// pair for a signed operand: the request operand is read through `AEAudit.u`,
// bridged onto the trusted `wordOf i <wordlist>`, then the sign bit is matched
// to the `spec` subtraction (design §3 "把操作数逐个接到 R").
[[nodiscard]] std::string audit_signed_operand_bridge(const Operand& op, const std::string& op_expr,
                                                      const std::string& extra,
                                                      const std::string& wordlist,
                                                      const std::string& ulemma,
                                                      const std::string& vlemma,
                                                      const std::string& spec_name,
                                                      const std::string& req,
                                                      const std::string& fw) {
    const long w = static_cast<long>(op.width);
    std::string s;
    s += "theorem " + ulemma + " (i : Nat → Bool) : AEAudit.u i " + op_expr + " = wordOf i " +
         wordlist + " := by\n"
         "  simp only [R, " + req + ", " + extra + "AEAudit.u, AEAudit.boolToNat]\n"
         "  rw " + audit_range_peel(w) + "\n"
         "  simp only [List.foldl, List.foldl_append, List.foldl_cons, List.foldl_nil,\n"
         "    List.getElem?_cons_zero, List.getElem?_cons_succ, Option.map_some, Option.getD_some,\n"
         "    AEAudit.bitValue, AffinityEngine.FreeCutTruth.bitN, " + fw + ".wordOf,\n"
         "    " + wordlist + ", Aig.denote_zero, Aig.denote_one, Bool.false_eq_true, if_false]\n";
    std::vector<std::string> pi;
    for (unsigned k = 0; k < op.width; ++k)
        if (op.bits[k].kind == BitSource::Kind::Pi) {
            const long lit = static_cast<long>(op.pu_literal(k));
            pi.push_back(fw + ".pi i " + std::to_string(lit) +
                         " (by decide) (by decide) (by decide)");
        }
    if (!pi.empty()) s += "  rw [" + joinstr(pi, ", ") + "]\n";
    s += "  ring_nf\n";
    s += "theorem " + vlemma + " (i : Nat → Bool) : AEAudit.v i " + op_expr + " = " + spec_name +
         " i := by\n"
         "  unfold AEAudit.v " + spec_name + "\n"
         "  rw [" + ulemma + " i]\n"
         "  simp only [R, " + req + ", " + extra +
         "List.getElem?_cons_zero, List.getElem?_cons_succ,\n"
         "    Option.map_some, Option.getD_some]\n"
         "  simp only [AEAudit.bitValue]\n"
         "  simp only [AEAudit.boolToNat]\n"
         "  have hw : (wordOf i " + wordlist + " : Int) =\n"
         "      AffinityEngine.FreshBoothBase.wh " + fw + ".F i " + wordlist + " :=\n"
         "    " + fw + ".wordOf_wh i " + wordlist + "\n"
         "  rw [hw]\n";
    if (op.signed_) {
        const long signlit = static_cast<long>(op.pu_literal(op.width - 1));
        // The correction term is `2^width * bi (sign)`.  A primary-input sign bit
        // is decomposed through `FreshWord.pi i l` (which requires an even,
        // nonzero literal within range).  A *fixed* sign bit is a constant and
        // must be reduced with `Aig.denote_zero`/`denote_one` instead; feeding the
        // constant (0/1) to `pi` makes `decide` refute `0 ≠ 0` and the trailing
        // `cases i 0` decompose a PI that does not exist.
        if (op.bits[op.width - 1].kind == BitSource::Kind::Pi) {
            s += "  rw [" + fw + ".pi i " + std::to_string(signlit) +
                 " (by decide) (by decide) (by decide)]\n"
                 "  simp only [AffinityEngine.FreeCutTruth.bitN, AffinityEngine.FreshBoothBase.bi]\n"
                 "  cases i " + std::to_string(signlit) + " <;> rfl\n";
        } else {
            s += "  simp [Aig.denote_zero, Aig.denote_one, AffinityEngine.FreshBoothBase.bi,\n"
                 "    AffinityEngine.FreeCutTruth.bitN]\n";
        }
    } else {
        s += "  simp\n";
    }
    return s;
}

// ---- the interface-v3 entry for an unsigned request -------------------------
[[nodiscard]] std::string audit_end2end_unsigned(const InputSpec& sp, long bit, long order,
                                                 const std::string& req,
                                                 const std::string& prefix) {
    const std::string e2e = namespace_name("End2End", prefix);
    const std::string fw = namespace_name("FreshWord", prefix);
    const std::string inp = namespace_name("InputSpec", prefix);
    const std::string wcm = namespace_name("WeightedChain", prefix);
    const std::string fr = namespace_name("FreshRawInput", prefix);
    const long W = static_cast<long>(sp.result_width);
    const long nc = sp.c ? static_cast<long>(sp.c->width) : 0;
    const std::string total = "AffinityEngine.WeightedTraceGeneric.total " + fr +
                              ".F i " + fr + ".frontier";
    std::string s;
    s += "import " + module_name("WeightedChain", prefix) + "\n"
         "import " + module_name("InputSpec", prefix) + "\n"
         "import AEAudit.Request\nimport AEAudit.Finish\n"
         "open PacSat " + fw + "\nnamespace " + e2e + "\nset_option maxRecDepth 100000\n\n"
         "abbrev R := " + req + "\n\n"
         "def aigEqBool (a b : Aig) : Bool :=\n"
         "  (a.ninputs == b.ninputs) && (a.ands == b.ands) && (a.outputs == b.outputs) &&\n"
         "  (a.aBits == b.aBits) && (a.bBits == b.bBits)\n\n"
         "theorem aigEqBool_sound {a b : Aig} (h : aigEqBool a b = true) : a = b := by\n"
         "  simp only [aigEqBool, Bool.and_eq_true] at h\n"
         "  obtain ⟨⟨⟨⟨h1, h2⟩, h3⟩, h4⟩, h5⟩ := h\n"
         "  cases a; cases b; simp_all [beq_iff_eq]\n\n"
         "theorem graphEq : R.graph = " + wcm + ".source := by\n"
         "  apply aigEqBool_sound; native_decide\n\n";
    s += audit_unsigned_operand_bridge(sp.a, "R.a", "", "uA_eq", "vA_eq", req, fw);
    s += audit_unsigned_operand_bridge(sp.b, "R.b", "", "uB_eq", "vB_eq", req, fw);
    if (nc)
        s += "abbrev cOp : AEAudit.Operand := { signed := false, width := " + std::to_string(nc) +
             ", bits := [" + lean_operand_literal(*sp.c) + "] }\n";
    if (nc) s += audit_unsigned_operand_bridge(*sp.c, "cOp", "cOp, ", "uC_eq", "vC_eq", req, fw);
    const std::string wa = lean_operand_word(sp.a), wb = lean_operand_word(sp.b);
    const std::string model = nc ? inp + ".result" : inp + ".product";
    const std::string factor = wa + " * " + wb;
    const std::string int_expr = nc ? ("(" + wa + " : Int) * (" + wb + " : Int) + (" +
                                          lean_operand_word(*sp.c) + " : Int)")
                                    : ("(" + wa + " : Int) * (" + wb + " : Int)");
    const std::string nat_expr = nc ? (factor + " + " + lean_operand_word(*sp.c)) : factor;
    std::string c_rw;
    if (nc)
        c_rw = "  rw [show AEAudit.addendValue i R.c = AEAudit.v i cOp by\n"
               "    unfold AEAudit.addendValue\n    simp only [R, " + req + "]]\n  rw [vC_eq i]\n";
    s += "theorem resultRes (i : Nat → Bool) : AEAudit.result R i = " + model + " i % 2^" +
         std::to_string(W) + " := by\n"
         "  unfold AEAudit.result " + model + std::string(nc ? " " + inp +
             ".product " + inp + ".addend" : "") + "\n"
         "  rw [vA_eq i, vB_eq i]\n" + c_rw +
         "  simp only [R, " + req + std::string(nc ? "" : ", AEAudit.addendValue") +
         ", Int.add_zero]\n"
         "  rw [show " + int_expr + " = ((" + nat_expr + " : Nat) : Int) by push_cast; ring]\n"
         "  have hmod : ((" + nat_expr + " : Nat) : Int) % ((2:Int)^" + std::to_string(W) + ") =\n"
         "      (((" + nat_expr + ") % 2^" + std::to_string(W) + " : Nat) : Int) :=\n"
         "    Int.natCast_emod _ _\n"
         "  rw [hmod, Int.toNat_natCast]\n\n"
         "theorem resultBridge (i : Nat → Bool) : AEAudit.result R i % " + inp + ".M =\n"
         "    " + model + " i % " + inp + ".M := by\n"
         "  rw [resultRes i]\n"
         "  rw [show " + inp + ".M = 2^" + std::to_string(bit + 1) + " by simp [" + inp + ".M]]\n"
         "  exact Nat.mod_mod_of_dvd (" + nat_expr + ") (by norm_num : 2^" +
         std::to_string(bit + 1) + " ∣ 2^" + std::to_string(W) + ")\n\n"
         "theorem retained (i : Nat → Bool) :\n"
         "    AEAudit.po R i = some (AEAudit.bit (" + total + ") R.resultBit) := by\n"
         "  unfold AEAudit.po\n  rw [graphEq]\n  simp only [R, " + req + "]\n"
         "  rw [" + wcm + ".retained i]\n"
         "  apply congrArg some\n  rw [AEAudit.bit, Nat.testBit_eq_decide_div_mod_eq]\n\n"
         "theorem normalized (i : Nat → Bool) :\n"
         "    " + total + " % 2 ^ (R.resultBit + 1) = AEAudit.result R i % 2 ^ (R.resultBit + 1) := by\n"
         "  rw [show 2 ^ (R.resultBit + 1) = " + inp + ".M by simp [R, " + req + ", " + inp +
         ".M]]\n"
         "  rw [resultBridge i]\n  exact " + inp + ".normalized i\n\n"
         "theorem " + std::string(nc ? "mac" : "mult") + " : AEAudit.Claim " + req + " :=\n"
         "  AEAudit.finish (T := fun i => " + total + ") R retained normalized\n\n"
         "end " + e2e + "\n";
    return s;
}

// ---- the interface-v3 entry for a signed request ----------------------------
[[nodiscard]] std::string audit_signed_c_bridge(const Operand& op, const std::string& op_expr,
                                                const std::string& req, const std::string& fw,
                                                const std::string& inp) {
    const long nc = static_cast<long>(op.width);
    const std::string wh = "(AffinityEngine.FreshBoothBase.wh " + fw + ".F i " + inp + ".cNat : Int)";
    const bool c_sign_pi = op.bits[op.width - 1].kind == BitSource::Kind::Pi;
    const std::string explicit_rhs = op.signed_
        ? (wh + " - (2:Int)^" + std::to_string(nc) +
           " * AffinityEngine.FreshBoothBase.bi (" + fw + ".F.denote i " +
           std::to_string(op.pu_literal(op.width - 1)) + ")")
        : wh;
    std::string s;
    s += "theorem uC_eq (i : Nat → Bool) : AEAudit.u i " + op_expr +
         " = wordOf i " + inp + ".cNat := by\n"
         "  simp only [" + op_expr + ", AEAudit.u, AEAudit.boolToNat]\n"
         "  rw " + audit_range_peel(nc) + "\n"
         "  simp only [List.foldl, List.foldl_append, List.foldl_cons, List.foldl_nil,\n"
         "    List.getElem?_cons_zero, List.getElem?_cons_succ, Option.map_some, Option.getD_some,\n"
         "    AEAudit.bitValue, AffinityEngine.FreeCutTruth.bitN, " + fw + ".wordOf,\n"
         "    " + inp + ".cNat, Aig.denote_zero, Aig.denote_one]\n";
    std::vector<std::string> pi;
    for (unsigned k = 0; k < op.width; ++k)
        if (op.bits[k].kind == BitSource::Kind::Pi)
            pi.push_back(fw + ".pi i " + std::to_string(op.pu_literal(k)) +
                         " (by decide) (by decide) (by decide)");
    if (!pi.empty()) s += "  rw [" + joinstr(pi, ", ") + "]\n";
    s += "  ring_nf\n";
    s += "theorem addendS_eq (i : Nat → Bool) : " + inp + ".addendS i = " + explicit_rhs +
         " := by\n"
         "  unfold " + inp + ".addendS " + inp + ".cLinear\n";
    s += op.signed_ ? "  rw [AffinityEngine.LinearTrace.evalAppend, AffinityEngine.LinearTrace.wpSound]\n"
                    : "  rw [AffinityEngine.LinearTrace.wpSound]\n";
    s += "  rw [show Int.ofNat (AffinityEngine.WeightedTraceGeneric.total " + fw + ".F i\n"
         "        (AffinityEngine.FreshBoothBase.cols " + inp + ".cNat 0)) =\n"
         "      (AffinityEngine.FreshBoothBase.wh " + fw + ".F i " + inp + ".cNat : Int) by\n"
         "    rw [AffinityEngine.FreshBoothBase.valTotal]\n"
         "    simp only [pow_zero, one_mul, AffinityEngine.FreshBoothBase.wh]]\n";
    // The unsigned addend is already `wh` after the `wpSound` rewrite above; only
    // a signed addend carries the `- 2^n * bi` correction that the trailing
    // `eval`/`valuation` normalisation still has to close (otherwise the last
    // tactic reports "No goals to be solved").
    if (op.signed_)
        s += "  simp only [AffinityEngine.FreshBoothBase.cols, AffinityEngine.WeightedTraceGeneric.total,\n"
             "     AffinityEngine.WeightedTraceGeneric.weightAt, AffinityEngine.LinearTrace.eval,\n"
             "     AffinityEngine.LinearTrace.valuation]\n"
             "  norm_num\n  ring\n";
    s += "theorem cOp_c (i : Nat → Bool) : AEAudit.v i " + op_expr + " = " + explicit_rhs +
         " := by\n"
         "  unfold AEAudit.v\n"
         "  rw [uC_eq i]\n"
         "  simp only [" + op_expr + ", List.getElem?_cons_zero, List.getElem?_cons_succ, "
         "Option.map_some, Option.getD_some]\n"
         "  simp only [AEAudit.bitValue]\n"
         "  simp only [AEAudit.boolToNat]\n"
         "  have hw : (wordOf i " + inp + ".cNat : Int) =\n"
         "      AffinityEngine.FreshBoothBase.wh " + fw + ".F i " + inp + ".cNat :=\n"
         "    " + fw + ".wordOf_wh i " + inp + ".cNat\n"
         "  rw [hw]\n";
    if (op.signed_) {
        const long signlit = static_cast<long>(op.pu_literal(op.width - 1));
        // Same fixed-sign-bit distinction as the operand bridge: a constant sign
        // bit is reduced with `Aig.denote_zero`/`denote_one`, only a primary input
        // is decomposed through `FreshWord.pi`.
        if (c_sign_pi) {
            s += "  rw [" + fw + ".pi i " + std::to_string(signlit) +
                 " (by decide) (by decide) (by decide)]\n"
                 "  simp only [AffinityEngine.FreeCutTruth.bitN, AffinityEngine.FreshBoothBase.bi]\n"
                 "  cases i " + std::to_string(signlit) + " <;> rfl\n";
        } else {
            s += "  simp [Aig.denote_zero, Aig.denote_one, AffinityEngine.FreshBoothBase.bi,\n"
                 "    AffinityEngine.FreeCutTruth.bitN]\n";
        }
    } else {
        s += "  simp\n";
    }
    s += "theorem cBridge (i : Nat → Bool) : AEAudit.addendValue i R.c = " + inp + ".specC i := by\n"
         "  rw [show " + inp + ".specC i = " + explicit_rhs + " from addendS_eq i]\n"
         "  rw [show AEAudit.addendValue i R.c = AEAudit.v i " + op_expr + " by\n"
         "    unfold AEAudit.addendValue\n    simp only [R, " + req + "]]\n"
         "  exact cOp_c i\n";
    return s;
}

[[nodiscard]] std::string audit_end2end_signed(const InputSpec& sp, long bit, long order,
                                               const std::string& req, bool swap,
                                               const std::string& prefix) {
    const std::string e2e = namespace_name("End2End", prefix);
    const std::string fw = namespace_name("FreshWord", prefix);
    const std::string inp = namespace_name("InputSpec", prefix);
    const std::string wcm = namespace_name("WeightedChain", prefix);
    const std::string fr = namespace_name("FreshRawInput", prefix);
    const long W = static_cast<long>(sp.result_width);
    const long nc = sp.c ? static_cast<long>(sp.c->width) : 0;
    const std::string total = "AffinityEngine.WeightedTraceGeneric.total " + fr +
                              ".F i " + fr + ".frontier";
    const std::string rec_field = swap ? "b" : "a";
    const std::string data_field = swap ? "a" : "b";
    const Operand& recoder = swap ? sp.b : sp.a;
    const Operand& data = swap ? sp.a : sp.b;
    std::string s;
    s += "import " + module_name("WeightedChain", prefix) + "\n"
         "import " + module_name("InputSpec", prefix) + "\n"
         "import AEAudit.Request\nimport AEAudit.Finish\n"
         "open PacSat " + fw + "\nnamespace " + e2e +
         "\nset_option maxRecDepth 100000\n\n" "abbrev R := " + req + "\n\n"
         "def aigEqBool (a b : Aig) : Bool :=\n"
         "  (a.ninputs == b.ninputs) && (a.ands == b.ands) && (a.outputs == b.outputs) &&\n"
         "  (a.aBits == b.aBits) && (a.bBits == b.bBits)\n\n"
         "theorem aigEqBool_sound {a b : Aig} (h : aigEqBool a b = true) : a = b := by\n"
         "  simp only [aigEqBool, Bool.and_eq_true] at h\n"
         "  obtain ⟨⟨⟨⟨h1, h2⟩, h3⟩, h4⟩, h5⟩ := h\n"
         "  cases a; cases b; simp_all [beq_iff_eq]\n\n"
         "theorem graphEq : R.graph = " + wcm + ".source := by\n"
         "  apply aigEqBool_sound; native_decide\n\n";
    s += audit_signed_operand_bridge(recoder, "R." + rec_field, "", fw + ".wRec",
                                     "uRec_eq", "vRec_eq", inp + ".specA", req, fw);
    s += audit_signed_operand_bridge(data, "R." + data_field, "", fw + ".w1",
                                     "uData_eq", "vData_eq", inp + ".specB", req, fw);
    std::string c_rw;
    if (nc) {
        s += "abbrev cOp : AEAudit.Operand := { signed := " +
             std::string(sp.c->signed_ ? "true" : "false") + ", width := " + std::to_string(nc) +
             ", bits := [" + lean_operand_literal(*sp.c) + "] }\n";
        s += audit_signed_c_bridge(*sp.c, "cOp", req, fw, inp);
        c_rw = "  rw [cBridge i]\n";
    } else {
        // No addend: AEAudit.addendValue i none and InputSpec.specC are both 0.
        c_rw = "  simp only [AEAudit.addendValue, " + inp + ".specC]\n";
    }
    const std::string mul_comm = swap
        ? "  rw [Int.mul_comm (" + inp + ".specB i) (" + inp + ".specA i)]\n"
        : "";
    s += "theorem resultRes (i : Nat → Bool) : AEAudit.result R i = " + inp +
         ".resultNat i := by\n"
         "  rw [" + inp + ".resultNat_spec i]\n"
         "  unfold AEAudit.result\n"
         "  rw [vRec_eq i, vData_eq i]\n" + c_rw +
         "  simp only [R, " + req + "]\n" + mul_comm + "\n"
         "theorem resultBridge (i : Nat → Bool) : AEAudit.result R i % 2^(R.resultBit + 1) = " +
         inp + ".resultNat i % 2^(R.resultBit + 1) := by\n"
         "  rw [resultRes i]\n\n"
         "theorem retained (i : Nat → Bool) :\n"
         "    AEAudit.po R i = some (AEAudit.bit (" + total + ") R.resultBit) := by\n"
         "  unfold AEAudit.po\n  rw [graphEq]\n  simp only [R, " + req + "]\n"
         "  rw [" + wcm + ".retained i]\n"
         "  apply congrArg some\n  rw [AEAudit.bit, Nat.testBit_eq_decide_div_mod_eq]\n\n"
         "theorem normalized (i : Nat → Bool) :\n"
         "    " + total + " % 2 ^ (R.resultBit + 1) = AEAudit.result R i % 2 ^ (R.resultBit + 1) := by\n"
         "  rw [resultRes i]\n"
         "  have hb : R.resultBit = " + std::to_string(bit) + " := rfl\n"
         "  rw [hb]\n";
     // ``InputSpec.normalized`` already states the congruence at the *bit*
     // modulus ``2^(bit+1)`` (design §3: only the low ``k+1`` bits are needed).
     // When ``W > bit+1`` the previous code rewrote both sides to
     // ``% 2^W % 2^(bit+1)`` and then failed to match the ``% 2^(bit+1)`` pattern
     // of ``InputSpec.normalized``; the direct ``exact`` is correct for every
     // ``W >= bit+1`` (the D6 audit §3.8 ``wide`` regression).
     s += "  exact " + inp + ".normalized i\n\n";
     s += "theorem " + std::string(nc ? "mac" : "mult") + " : AEAudit.Claim " + req + " :=\n"
         "  AEAudit.finish (T := fun i => " + total + ") R retained normalized\n\n"
         "end " + e2e + "\n";
    return s;
}

struct CombinedSource {
    std::set<std::string> skip;
    std::set<std::string> files;
    std::string text;
};

CombinedSource combine_source_files(const std::vector<fs::path>& paths, const std::string& prefix) {
    CombinedSource result;
    std::vector<std::string> imports, bodies;
    for (const fs::path& path : paths) result.skip.insert(module_name(path.stem().string(), prefix));
    for (const fs::path& path : paths) {
        result.files.insert(fs::weakly_canonical(path).string());
        std::istringstream input(read_file(path));
        std::string body, line;
        while (std::getline(input, line)) {
            if (line.starts_with("import ")) {
                const std::string name = line.substr(7);
                if (!result.skip.count(name) &&
                    std::find(imports.begin(), imports.end(), name) == imports.end())
                    imports.push_back(name);
            } else {
                body += line + "\n";
            }
        }
        if (!body.empty() && body.back() == '\n') body.pop_back();
        bodies.push_back(std::move(body));
    }
    for (const std::string& name : imports) result.text += "import " + name + "\n";
    result.text += joinstr(bodies, "\n") + "\n";
    return result;
}

void rewrite_combined_imports(const fs::path& out, const fs::path& aggregate,
                              const CombinedSource& combined, const std::string& module) {
    const std::string aggregate_path = fs::weakly_canonical(aggregate).string();
    for (const auto& entry : fs::recursive_directory_iterator(out)) {
        if (!entry.is_regular_file() || entry.path().extension() != ".lean") continue;
        const std::string canonical = fs::weakly_canonical(entry.path()).string();
        if (canonical == aggregate_path || combined.files.count(canonical)) continue;
        std::istringstream input(read_file(entry.path()));
        std::string line, text;
        bool changed = false, inserted = false;
        while (std::getline(input, line)) {
            if (line.starts_with("import ") && combined.skip.count(line.substr(7))) {
                if (!inserted) {
                    text += "import " + module + "\n";
                    inserted = true;
                }
                changed = true;
            } else {
                text += line + "\n";
            }
        }
        if (changed) write_file(entry.path(), text);
    }
}

}  // namespace

void combine_row_modules(const fs::path& rowdir, const fs::path& input_spec,
                         std::size_t count, const std::string& prefix) {
    if (count == 0) return;
    std::vector<fs::path> paths;
    for (std::size_t j = 0; j < count; ++j) {
        paths.push_back(rowdir / ("FreshAlias" + std::to_string(j) + ".lean"));
        paths.push_back(rowdir / ("FreshRow" + std::to_string(j) + ".lean"));
    }
    for (const fs::path& path : paths)
        if (!fs::is_regular_file(path))
            throw std::runtime_error("cannot combine incomplete FreshAlias/FreshRow modules");
    const CombinedSource combined = combine_source_files(paths, prefix);
    const fs::path aggregate = rowdir / "FreshRows.lean";
    write_file(aggregate, combined.text);

    std::istringstream input(read_file(input_spec));
    std::string line, text;
    bool inserted = false;
    while (std::getline(input, line)) {
        if (line.starts_with("import ") && combined.skip.count(line.substr(7))) {
            if (!inserted) {
                text += "import " + module_name("FreshRows", prefix) + "\n";
                inserted = true;
            }
        } else {
            text += line + "\n";
        }
    }
    if (!inserted) throw std::runtime_error("InputSpec does not import the generated row modules");
    write_file(input_spec, text);
}

void combine_edge_modules(const fs::path& out, const fs::path& datadir,
                          const std::string& prefix) {
    std::vector<fs::path> runs, bounds, edges;
    for (const auto& entry : fs::directory_iterator(datadir)) {
        if (!entry.is_regular_file() || entry.path().extension() != ".lean") continue;
        const std::string name = entry.path().filename().string();
        if (name.starts_with("Run_") && name.find("_search_edges_") != std::string::npos)
            runs.push_back(entry.path());
        else if (name.starts_with("CheckedBound_")) bounds.push_back(entry.path());
        else if (name.starts_with("CheckedEdge_")) edges.push_back(entry.path());
    }
    auto by_name = [](const fs::path& a, const fs::path& b) { return a.filename() < b.filename(); };
    std::sort(runs.begin(), runs.end(), by_name);
    std::sort(bounds.begin(), bounds.end(), by_name);
    std::sort(edges.begin(), edges.end(), by_name);
    std::vector<fs::path> paths = std::move(runs);
    paths.insert(paths.end(), bounds.begin(), bounds.end());
    paths.insert(paths.end(), edges.begin(), edges.end());
    if (paths.empty()) return;
    const CombinedSource combined = combine_source_files(paths, prefix);
    const fs::path aggregate = datadir / "CheckedEdges.lean";
    write_file(aggregate, combined.text);
    rewrite_combined_imports(out, aggregate, combined, module_name("CheckedEdges", prefix));
}

PrepareResult prepare_lean(const fs::path& raw, const fs::path& evidence, const fs::path& out,
                           const std::string& solver, const fs::path& support_dir,
                           const std::string& prefix) {
    PrepareResult result;
    const fs::path E = fs::weakly_canonical(evidence);
    const fs::path src = fs::weakly_canonical(raw);
    const fs::path odir = out;
    if (!prefix.empty()) fs::create_directories(odir);
    else if (fs::exists(odir)) throw std::runtime_error("proof-source output already exists");
    fs::create_directories(odir);
    const fs::path datadir = prefixed_dir(odir, prefix);
    const fs::path rows_root = odir / "rows";
    const fs::path rowdir = prefixed_dir(rows_root, prefix);

    const Json floor = parse_json(read_file(E / "frontier" / "summary.json"), true);
    const std::string raw_bytes = read_file(src);
    const aig::Aig raw_aig = aig::Aig::parse(raw_bytes);
    const unsigned raw_n = raw_aig.input_count;
    InputSpec sp;
    if (const Json* s = floor.find("spec"); s && !s->is_null()) sp = spec::input_spec_from_obj(*s);
    else {
        const long nw = floor.at("input_widths").as_array()[0].as_int().get_si();
        const long nb = floor.at("input_widths").as_array()[1].as_int().get_si();
        const long ncw = floor.find("c_width") ? floor.at("c_width").as_int().get_si() : 0;
        const long pb = floor.at("product_bit").as_int().get_si();
        const long oi = floor.at("output_index").as_int().get_si();
        sp = ncw ? spec::mac_unsigned(nw, nb, ncw, pb, oi) : spec::legacy_unsigned(nw, nb, pb, oi);
    }
    sp.validate(raw_n);
    const long bit = static_cast<long>(sp.result_bit), order = static_cast<long>(sp.output_index);
    const std::string sha = sha256_hex(raw_bytes);
    if (const Json* v = floor.find("original_sha256"); v && !v->is_null() && v->as_string() != sha)
        throw std::runtime_error("the supplied raw AIG is not the one in the witness");
    // The auditor names the request from SHA256(raw) and SHA256(canonical spec);
    // reproduce both from the trusted bytes here so the entry references the
    // exact constant the auditor will generate (design §1, §3).
    const std::string spec_sha = sha256_hex(sp.canonical_json());
    const long spec_ver = floor.find("spec_version") ? floor.at("spec_version").as_int().get_si() : 1;

    const Route route = read_route(E);
    const Json& terminal = route.terminal;
    const std::string leaf_path = terminal.at("path").as_string();
    const fs::path leaf = E / "terminal" / leaf_path;
    if (terminal.at("output_index").as_int().get_si() != order ||
        terminal.at("candidate").at("cut").as_int().get_si() +
                terminal.at("window_width").as_int().get_si() != bit + 1)
        throw std::runtime_error("terminal receipt does not match the selected bit and output");
    std::vector<fs::path> paths, bridges;
    for (const RouteStep& step : route.steps) (step.bridge ? bridges : paths).push_back(step.folder);

    {
        std::vector<std::string> ps;
        for (const fs::path& p : paths) ps.push_back("\"" + p.string() + "\"");
        write_file(datadir / "direct-paths.json", "[" + joinstr(ps, ", ") + "]");
    }
    const fs::path rawh = datadir / "original-source.hex";
    write_file(rawh, hex_encode(raw_bytes));

    std::size_t checked = 0;
    std::vector<fs::path> proof_leaves = paths;
    for (const fs::path& p : bridges) proof_leaves.push_back(p);
    proof_leaves.push_back(leaf);
    for (const fs::path& f : proof_leaves)
        for (const fs::path& q : find_receipts(f)) {
            const Json r = parse_json(read_file(q), true);
            if (r.find("status") && r.at("status").as_string() == "rup_checked") {
                if (!identity_matches(r, sha, spec_sha, spec_ver))
                    throw std::runtime_error("receipt " + q.string() + " was produced for a different spec");
                if (emit_screened_lrat_artifact(q.parent_path(), odir, rawh, prefix)) ++checked;
            }
        }

    const fs::path augmented = E / "frontier" / "augmented.aig";
    const fs::path row_aliases = E / "frontier" / "row-aliases.json";
    const aig::Aig aug = aig::Aig::parse(read_file(augmented));
    aig::Builder builder(aug.input_count);
    builder.set_gates_with_canon(aug.ands);
    const bool swapped = floor.find("swap_operands") && floor.at("swap_operands").as_bool();
    const std::string model = floor.find("model") ? floor.at("model").as_string() : "radix8";
    std::vector<long> math_rows;
    if (const Json* mr = floor.find("math_sign_rows"); mr && mr->is_array())
        for (const Json& x : mr->as_array()) math_rows.push_back(x.as_int().get_si());
    const auto references = make_rows(builder, sp, swapped, math_rows, model);
    if (builder.gates() != aug.ands) throw std::runtime_error("Booth reference gates are missing from the augmented AIG");

    // reconstruct_rows: keep the recorded aliases, fill the deleted rows from the geometry.
    const Json recorded = parse_json(read_file(row_aliases), true);
    std::map<long, Json> by_id;
    for (const Json& row : recorded.as_array()) by_id[row.at("row").as_int().get_si()] = row;
    if (by_id.size() != recorded.as_array().size())
        throw std::runtime_error("row-aliases.json has duplicate row ids");
    for (const auto& [j, _] : by_id)
        if (j < 0 || j >= static_cast<long>(references.size()))
            throw std::runtime_error("row-aliases.json names a row outside the reference geometry");
    std::vector<std::pair<std::string, Json>> rows_json;
    for (std::size_t j = 0; j < references.size(); ++j) {
        const auto& [sign, bits] = references[j];
        if (by_id.count(static_cast<long>(j))) {
            rows_json.emplace_back("", by_id.at(static_cast<long>(j)));
            continue;
        }
        std::vector<Json> bit_json;
        for (Lit l : bits) bit_json.push_back(Json::integer(l));
        std::vector<std::pair<std::string, Json>> obj;
        obj.emplace_back("row", Json::integer(static_cast<long>(j)));
        obj.emplace_back("sign", Json::integer(sign));
        obj.emplace_back("reference_bits", Json::array(std::move(bit_json)));
        obj.emplace_back("aliases", Json::array({}));
        rows_json.emplace_back("", Json::object(std::move(obj)));
    }
    std::vector<Json> row_values;
    for (auto& [_, v] : rows_json) row_values.push_back(v);
    const fs::path ir = datadir / "arithmetic-rows.json";
    write_file(ir, Json::array(std::move(row_values)).canonical_dump());

    const fs::path fi = E / "frontier" / "affine.jsonl";
    const fs::path wide = E / "frontier" / "affine-four.jsonl";

    emit_frontier_bound(src, E / "frontier", dest(odir, "FreshRawInput", prefix), prefix);
    emit_direct_chain(datadir / "direct-paths.json", E / "frontier" / "weighted-frontiers.json",
                      odir, {fi, wide}, prefix);
    for (const fs::path& bridge : bridges) {
        emit_guard_selectors(bridge, odir, {wide, fi}, prefix);
        for (const fs::path& p1 : find_receipts(bridge)) {
            const Json x = parse_json(read_file(p1), true);
            if (x.find("status") && x.at("status").as_string() == "rup_checked" && x.find("comparison")) {
                const std::string nm = leaf_name(p1.parent_path());
                emit_edge_bound(p1.parent_path(), {wide, fi}, nm,
                                dest(odir, "Bound_" + nm.substr(4), prefix), false, std::nullopt, prefix);
            }
        }
        const std::string name = "GuardBridge_" + bridge.filename().string();
        std::string fixed_name;
        for (char c : name) fixed_name += (c == '-') ? '_' : c;
        emit_guard_bridge(E, dest(odir, fixed_name, prefix), bridge.filename().string(),
                          "FreshRawInput", prefix);
    }
    emit_terminal_bound(leaf, E / "frontier" / "weighted-frontiers.json", leaf_name(leaf),
                        dest(odir, "RawTerminal", prefix), prefix);
    emit_weighted_chain(E, dest(odir, "WeightedChain", prefix), "FreshRawInput", "GuardBridge",
                        "RawTerminal", prefix);
    emit_row_aliases(ir, augmented, rows_root, solver, "FreshRawInput", "F", prefix);

    const bool is_signed = sp.any_signed();
    // M5 design §2: the fixed arithmetic support (BoothMathSign,
    // PartialProductModels, SignedArithmetic) is owned by the trusted
    // installation, not copied into the proof bundle.  The generated modules
    // import them from the audit package's trusted snapshot.
    (void)support_dir;

    const fs::path specfile = rowdir / "input-spec.json";
    write_file(specfile, sp.canonical_json() + "\n");
    emit_booth_math(augmented, ir, rowdir, sp, "FreshRawInput", "F", model, math_rows, swapped, prefix);
    emit_math_join(sp, dest(rows_root, "InputSpec", prefix), "FreshRawInput", bit, model, swapped, prefix);
    combine_row_modules(rowdir, dest(rows_root, "InputSpec", prefix), references.size(), prefix);
    combine_edge_modules(odir, datadir, prefix);

    const long nc = sp.c ? static_cast<long>(sp.c->width) : 0;
    const std::string top_ref = is_signed ? "resultNat" : (nc ? "result" : "product");
    const std::string top_name = nc ? "mac" : "mult";
    const std::string inp = namespace_name("InputSpec", prefix);
    const std::string wcm = module_name("WeightedChain", prefix);
    const std::string icm = module_name("InputSpec", prefix);
    const std::string e2e = namespace_name("End2End", prefix);
    const std::string top_comment = nc
        ? "/-- One-step combinational next-state relation: next_acc = A * B + acc_current "
          "(the addend C is acc_current). -/\n"
        : "";
    const fs::path top = dest(odir, "End2End", prefix);
    const std::string req = "AEAudit.Request.r_" + sha + "_" + spec_sha;
    // M5 design §3: the entry theorem's kernel type is exactly
    // ``AEAudit.Claim R``; the proof reuses the weighted chain for ``retained``
    // and bridges ``normalized`` onto the auditor-owned result.  The signed
    // (Booth/recoder) layout routes the operands through ``specA``/``specB``
    // (``result_nat_spec``).
    write_file(top, is_signed ? audit_end2end_signed(sp, bit, order, req, swapped, prefix)
                              : audit_end2end_unsigned(sp, bit, order, req, prefix));
    (void)wcm; (void)icm; (void)e2e; (void)top_comment; (void)inp; (void)top_name;
    (void)top_ref;

    std::vector<std::pair<std::string, Json>> man;
    man.emplace_back("source_sha256", Json::string(sha));
    man.emplace_back("input_widths",
                     Json::array({Json::integer(static_cast<long>(sp.a.width)),
                                  Json::integer(static_cast<long>(sp.b.width))}));
    man.emplace_back("product_bit", Json::integer(bit));
    man.emplace_back("output_index", Json::integer(order));
    if (nc) man.emplace_back("c_width", Json::integer(nc));
    // Bind the request identity to the trusted bytes (never the manifest): the
    // manifest restates SHA256(raw), SHA256(canonical spec) and the version the
    // auditor independently recomputes.
    man.emplace_back("raw_sha256", Json::string(sha));
    man.emplace_back("spec_sha256", Json::string(spec_sha));
    man.emplace_back("spec_version", Json::integer(spec_ver));
    if (is_signed) man.emplace_back("spec", sp.obj());
    man.emplace_back("entry", Json::string(top.string()));
    man.emplace_back("roots", Json::array({Json::string(odir.string()), Json::string(rows_root.string())}));
    man.emplace_back("audit_theorem", Json::string(e2e + "." + top_name));
    man.emplace_back("root_lrat_wrappers", Json::integer(static_cast<long>(checked)));
    // M5 design §6: the proof interface version is fixed at 3 (target
    // ``AEAudit.Claim R``); it may only cause the auditor to refuse.
    man.emplace_back("proof_interface_version", Json::integer(3));
    man.emplace_back("status", Json::string("sources_generated_not_audited"));
    result.manifest = datadir / "build-manifest.json";
    write_file(result.manifest, Json::object(std::move(man)).canonical_dump() + "\n");
    result.entry_module = module_name("End2End", prefix);
    result.audit_theorem = e2e + "." + top_name;
    return result;
}

// ---- prepare_lean_assumed.py ------------------------------------------------
AssumedResult prepare_lean_assumed(const fs::path& raw, const fs::path& cofactor,
                                   const fs::path& evidence, const fs::path& transfer_dir,
                                   const fs::path& out, const spec::AssumedSpec& assumed,
                                   const std::string& solver, const fs::path& support_dir,
                                   const std::string& prefix) {
    AssumedResult result;
    const fs::path odir = out;

    // 1. The unconditional certificate for the cofactor graph (creates ``out``).
    prepare_lean(cofactor, evidence, out, solver, support_dir, prefix);
    const fs::path datadir = prefixed_dir(odir, prefix);

    // 2. The transfer query (its receipt comes from the Python transfer_check).
    const fs::path orig_hex = odir / "assumed-original.hex";
    write_file(orig_hex, hex_encode(read_file(raw)));
    const Json receipt = parse_json(read_file(transfer_dir / "receipt.json"), true);
    if (!receipt.find("status") || receipt.at("status").as_string() != "rup_checked")
        throw std::runtime_error("the transfer query did not discharge; refusing to emit a "
                                 "conditional theorem");
    const std::string core_name = leaf_name(transfer_dir);
    const std::string core_ns = namespace_name(core_name, prefix);
    const std::string transfer_ns = namespace_name("Assumed", prefix);
    auto core = emit_screened_lrat_artifact(transfer_dir, odir, orig_hex, prefix);
    if (!core) throw std::runtime_error("the transfer core leaf is not rup_checked");
    emit_cofactor_transfer(odir, receipt, core_name, core_ns, transfer_ns, prefix);

    // 3. The conditional top: rewrite the cofactor operands onto the original ones.
    const InputSpec base = assumed.base;
    const long bit = static_cast<long>(base.result_bit), order = static_cast<long>(base.output_index);
    InputSpec cof = base;
    for (const spec::Pick& pick : assumed.picks) {
        Operand* op = pick.name == "a" ? &cof.a : pick.name == "b" ? &cof.b : &cof.c.value();
        op->bits[pick.bit] = BitSource::constant(pick.value);
    }
    const Json summary = parse_json(read_file(fs::weakly_canonical(evidence) / "frontier" / "summary.json"),
                                    true);
    const std::string model = summary.find("model") ? summary.at("model").as_string() : "radix8";
    const bool swap = summary.find("swap_operands") && summary.at("swap_operands").as_bool();
    const std::string ns = namespace_name("End2EndAssuming", prefix);
    emit_cofactor_top(odir, order, bit, receipt.at("orig_po").as_int().get_si(),
                      receipt.at("cof_po").as_int().get_si(), ns, transfer_ns, base, cof, model,
                      swap, prefix);

    const bool with_c = base.c.has_value();
    const std::string assuming = with_c ? "macAssuming" : "multAssuming";
    std::vector<std::pair<std::string, Json>> man;
    man.emplace_back("source_sha256", Json::string(assumed.raw_sha256));
    man.emplace_back("input_widths", Json::array({Json::integer(static_cast<long>(base.a.width)),
                                                  Json::integer(static_cast<long>(base.b.width))}));
    man.emplace_back("product_bit", Json::integer(bit));
    man.emplace_back("output_index", Json::integer(order));
    man.emplace_back("raw_sha256", Json::string(assumed.raw_sha256));
    man.emplace_back("spec_sha256", Json::string(base.spec_sha256()));
    man.emplace_back("spec_version", Json::integer(base.spec_version));
    man.emplace_back("assumption_sha256", Json::string(assumed.assumption_sha256()));
    man.emplace_back("cofactor_sha256", Json::string(assumed.cofactor_sha256));
    man.emplace_back("entry", Json::string(dest(odir, "End2EndAssuming", prefix).string()));
    man.emplace_back("roots", Json::array({Json::string(odir.string()),
                                           Json::string((odir / "rows").string())}));
    man.emplace_back("audit_theorem", Json::string(ns + "." + assuming));
    man.emplace_back("transfer_root", Json::integer(receipt.at("root").as_int().get_si()));
    man.emplace_back("status", Json::string("sources_generated_not_audited"));
    result.manifest = datadir / "build-manifest.json";
    write_file(result.manifest, Json::object(std::move(man)).canonical_dump() + "\n");
    result.audit_theorem = ns + "." + assuming;
    return result;
}

}  // namespace affinity_engine::detail::emit

