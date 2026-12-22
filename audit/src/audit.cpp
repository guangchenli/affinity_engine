// Out-of-library independent Lean auditor (M5 P5c, hardened in M5 fix-audit).
//
// Reads a *committed* unaudited proof bundle (its build manifest, the generated
// Lean sources, the original AIG and the specification), independently rebuilds
// the proof identity, reconstructs the expected proposition from the trusted
// AIG + specification, asks the Lean kernel to type-check that the generated
// entry theorem proves exactly that proposition, and audits the theorem's axiom
// dependency set against schemas/axiom-policy.json.
//
// Only this program may write independently_audited=true; it never links the
// AffinityEngine generation library, and it does not run any of the generator
// code.  It emits its own stage manifest so a run workspace can recover it.
//
// M5 fix (docs/M5-audit-report.md §4, §9.1–§9.2):
//  * The axiom verdict is no longer a name-substring test.  The auditor embeds
//    the same Lean environment introspection as search/lean_build_graph.py:
//    every candidate native_decide stub is proven to originate from a real,
//    non-axiom parent declaration whose proof value uses it and whose shape is
//    the closed ``decide _ = true`` the trusted evaluator emits.  The exact
//    ``Lean.collectAxioms`` result is read through a lossless structured channel
//    (``AE_AXIOM`` JSON lines + an ``AE_AXIOM_END`` completeness sentinel), the
//    frozen native_decide regex and ``native_decide_provenance_required=true``
//    are enforced, and a replaced axiom policy is refused.
//  * The proposition bit/order are parsed from the *trusted specification* and
//    cross-checked against the manifest (never taken from the manifest alone),
//    operand widths are bound, and each generated source file's sha256 is bound
//    into the audit output.
//
// Usage:
//   ae-audit --manifest BUILD_MANIFEST.json --raw RAW.aig --spec SPEC.json
//            --policy axiom-policy.json --schema statement-schema.json
//            --out AUDIT_DIR [--lean LEAN] [--lean-path DIR]...
#include "support.hpp"

#include <algorithm>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <map>
#include <optional>
#include <regex>
#include <set>
#include <sstream>
#include <string>
#include <vector>

#include <fcntl.h>
#include <sys/wait.h>
#include <unistd.h>

namespace fs = std::filesystem;
using aeaudit::Jv;

namespace {

// ---- frozen axiom policy ---------------------------------------------------
// The trust boundary is fixed in this binary and must agree with the checked-in
// schemas/axiom-policy.json.  A passed policy file is accepted only when its
// security-critical fields reproduce these values byte for byte; any other
// replacement is refused (a widened/replaced policy cannot silently extend the
// trust boundary).  These are exactly the values in schemas/axiom-policy.json.
const char* kFrozenNativePattern =
    R"(^[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)*\._native\.native_decide\.ax_[0-9]+_[0-9]+$)";
const std::vector<std::string> kFrozenCore = {"propext", "Classical.choice", "Quot.sound"};
const std::string kFrozenForbidden = "sorryAx";

struct Options {
    std::string manifest;
    std::string raw;
    std::string spec;
    std::string policy;
    std::string schema;
    std::string out;
    std::string lean = "lean";
    std::vector<std::string> lean_path;
};

[[noreturn]] void die(const std::string& message) {
    std::cerr << "ae-audit: " << message << "\n";
    std::exit(2);
}

Options parse(int argc, char** argv) {
    Options o;
    for (int i = 1; i < argc; ++i) {
        const std::string flag = argv[i];
        auto next = [&]() -> std::string {
            if (i + 1 >= argc) die("missing value for " + flag);
            return argv[++i];
        };
        if (flag == "--manifest") o.manifest = next();
        else if (flag == "--raw") o.raw = next();
        else if (flag == "--spec") o.spec = next();
        else if (flag == "--policy") o.policy = next();
        else if (flag == "--schema") o.schema = next();
        else if (flag == "--out") o.out = next();
        else if (flag == "--lean") o.lean = next();
        else if (flag == "--lean-path") o.lean_path.push_back(next());
        else if (flag == "--jobs" || flag == "--cpus") next();  // single core, ignored
        else die("unknown argument " + flag);
    }
    if (o.manifest.empty() || o.raw.empty() || o.spec.empty() || o.policy.empty() ||
        o.schema.empty() || o.out.empty())
        die("--manifest, --raw, --spec, --policy, --schema and --out are required");
    return o;
}

void write_file(const std::string& path, const std::string& contents) {
    fs::create_directories(fs::path(path).parent_path());
    std::ofstream out(path, std::ios::binary | std::ios::trunc);
    if (!out) throw std::runtime_error("cannot write " + path);
    out.write(contents.data(), static_cast<std::streamsize>(contents.size()));
}

// Relative module name of the entry path under ``root``: strip .lean and turn
// '/' into '.' (module_prefix semantics).
std::string module_of(const std::string& entry, const std::string& root) {
    fs::path e = fs::weakly_canonical(entry);
    fs::path r = fs::weakly_canonical(root);
    fs::path rel = e.lexically_relative(r);
    std::string s = rel.generic_string();
    if (s.size() > 5 && s.substr(s.size() - 5) == ".lean") s = s.substr(0, s.size() - 5);
    std::replace(s.begin(), s.end(), '/', '.');
    return s;
}

// Run a shell command (stdout+stderr into ``log``) with a wall-clock timeout.
// Returns the exit code, or -1 on timeout.  The child environment carries the
// Lean search path; the parent process environment is never modified.
int run_lean(const std::string& command, const std::map<std::string, std::string>& env,
             int seconds, const std::string& log) {
    const int fd = ::open(log.c_str(), O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (fd < 0) return -2;
    const pid_t pid = ::fork();
    if (pid < 0) { ::close(fd); return -2; }
    if (pid == 0) {
        ::dup2(fd, 1);
        ::dup2(fd, 2);
        ::close(fd);
        for (const auto& [k, v] : env) ::setenv(k.c_str(), v.c_str(), 1);
        ::execl("/bin/sh", "sh", "-c", command.c_str(), static_cast<char*>(nullptr));
        ::_exit(127);
    }
    ::close(fd);
    const auto deadline = ::time(nullptr) + seconds;
    int status = 0;
    while (true) {
        const pid_t done = ::waitpid(pid, &status, WNOHANG);
        if (done == pid || done < 0) break;
        if (::time(nullptr) >= deadline) { ::kill(pid, SIGKILL); ::waitpid(pid, &status, 0); return -1; }
        ::usleep(1000);
    }
    if (WIFEXITED(status)) return WEXITSTATUS(status);
    if (WIFSIGNALED(status)) return -WTERMSIG(status);
    return -2;
}

// ---- independent module-graph compile --------------------------------------
// Compile every generated Lean source under ``roots`` (the proof sources) to an
// olean in dependency order, so the entry module the audit imports exists as a
// checked object.  The auditor rebuilds this itself; foundation oleans come from
// LEAN_PATH (the separately installed support modules).
struct LeanModule {
    std::string name;   // Lean module name (path stem, '/' -> '.')
    fs::path file;
    fs::path olean;
    fs::path root;
    std::vector<std::string> imports;
};

// A generated source file the rebuild compiled, with its content hash.  These
// are bound into the audit index/manifest so the audit is tied to the exact
// generated bytes (the report's "no per-file source hash binding").
struct GenSource {
    std::string module;
    std::string relpath;
    std::uint64_t length{0};
    std::string sha256;
};

std::vector<LeanModule> collect_modules(const std::string& root, const std::string& exclude) {
    std::vector<LeanModule> modules;
    const fs::path base = fs::weakly_canonical(root);
    for (const auto& entry : fs::recursive_directory_iterator(root)) {
        if (!entry.is_regular_file() || entry.path().extension() != ".lean") continue;
        if (fs::weakly_canonical(entry.path()) == fs::weakly_canonical(exclude)) continue;
        LeanModule m;
        m.file = entry.path();
        m.root = root;
        m.olean = fs::path(entry.path()).replace_extension(".olean");
        fs::path rel = fs::path(m.file).lexically_relative(base);
        std::string s = rel.generic_string();
        if (s.size() > 5 && s.substr(s.size() - 5) == ".lean") s = s.substr(0, s.size() - 5);
        std::replace(s.begin(), s.end(), '/', '.');
        m.name = s;
        std::istringstream in(aeaudit::read_text(m.file.string()));
        std::string line;
        while (std::getline(in, line)) {
            std::string trimmed = line;
            const std::size_t first = trimmed.find_first_not_of(" \t");
            if (first == std::string::npos) continue;
            trimmed = trimmed.substr(first);
            if (trimmed.rfind("import ", 0) == 0) {
                std::string name = trimmed.substr(7);
                while (!name.empty() && (name.back() == ' ' || name.back() == '\r')) name.pop_back();
                m.imports.push_back(name);
            }
        }
        modules.push_back(std::move(m));
    }
    return modules;
}

void compile_graph(const std::vector<std::string>& roots, const std::string& lean,
                   const std::string& lean_path, const std::string& exclude,
                   const std::string& log_dir, std::vector<std::string>& blocked,
                   std::vector<GenSource>& sources) {
    std::vector<LeanModule> modules;
    for (const std::string& root : roots)
        for (LeanModule& m : collect_modules(root, exclude)) {
            const std::string bytes = aeaudit::read_text(m.file.string());
            GenSource g;
            g.module = m.name;
            g.relpath = fs::path(m.file).lexically_relative(fs::path(root)).generic_string();
            g.length = static_cast<std::uint64_t>(bytes.size());
            g.sha256 = aeaudit::sha256_hex(bytes);
            sources.push_back(std::move(g));
            modules.push_back(std::move(m));
        }
    std::map<std::string, std::size_t> index;
    for (std::size_t i = 0; i < modules.size(); ++i) index[modules[i].name] = i;
    std::vector<bool> done(modules.size(), false);
    std::size_t remaining = modules.size();
    std::size_t progress = 1;
    std::map<std::string, std::string> env;
    env["LEAN_PATH"] = lean_path;
    while (remaining > 0 && progress > 0) {
        progress = 0;
        for (std::size_t i = 0; i < modules.size(); ++i) {
            if (done[i]) continue;
            bool ready = true;
            for (const std::string& imp : modules[i].imports) {
                auto it = index.find(imp);
                if (it != index.end() && !done[it->second]) { ready = false; break; }
            }
            if (!ready) continue;
            const std::string log = log_dir + "/compile-" + std::to_string(i) + ".log";
            const std::string command = "'" + lean + "' -R '" + modules[i].root.string() + "' -o '" +
                                        modules[i].olean.string() + "' '" +
                                        modules[i].file.string() + "' > '" + log + "' 2>&1";
            const int rc = run_lean(command, env, 600, log);
            if (rc != 0)
                blocked.push_back("module " + modules[i].name + " failed to compile");
            done[i] = true;
            --remaining;
            ++progress;
        }
    }
    if (remaining > 0)
        blocked.push_back("a cyclic or unsatisfied Lean module dependency remains");
}

// ---- native_decide provenance introspection --------------------------------
// The exact environment introspection of search/lean_build_graph.py.  The audit
// module runs ``aeScanNativeProvenance`` (one ``NATIVE_PROVENANCE <full-name>
// <verdict>`` line per candidate stub), ``aeEmitAxiomIdentities`` (the lossless
// ``Lean.collectAxioms`` result as ``AE_AXIOM {json}`` lines plus an
// ``AE_AXIOM_END <count>`` completeness sentinel) and ``aeEmitAuditType``.
const char* kNativeProvenanceProgram = R"LEAN_PROG(
open Lean Elab Command

def aeDeclOfNativeStub? (n : Name) : Option Name :=
  match n with
  | .str (.str (.str decl "_native") "native_decide") ax =>
    if ax.startsWith "ax_" then some decl else none
  | _ => none

def aeCheckNativeProvenance (axName : Name) : TermElabM String := do
  let env ← getEnv
  try
    let some declName := aeDeclOfNativeStub? axName | return "fail:not-a-native-stub"
    let some axCI := env.find? axName | return "fail:axiom-not-found"
    if !(match axCI with | .axiomInfo _ => true | _ => false) then
      return "fail:not-an-axiom"
    let some declCI := env.find? declName | return s!"fail:parent-{declName}-missing"
    let some parentVal := declCI.value? (allowOpaque := true)
      | return s!"fail:parent-{declName}-has-no-value"
    unless parentVal.getUsedConstants.contains axName do
      return s!"fail:parent-{declName}-does-not-use-axiom"
    match axCI.type with
    | .app (.app (.app (.const ``Eq _) (.const ``Bool _)) e) (.const ``Bool.true _) =>
      match e with
      | .app (.app (.const ``Decidable.decide _) _) _ =>
        match (← Lean.Meta.nativeEqTrue `native_decide e) with
        | .success _ => return "ok"
        | .notTrue => return "fail:proposition-false"
      | _ => return "fail:body-not-decide"
    | _ => return "fail:type-not-bool-eq-true"
  catch _ => return "fail:exception"

def aeScanNativeProvenance (auditName : Name) : CommandElabM Unit := do
  let axioms ← Lean.collectAxioms auditName
  for name in axioms do
    if (aeDeclOfNativeStub? name).isSome then
      let r ← liftTermElabM (aeCheckNativeProvenance name)
      logInfo m!"NATIVE_PROVENANCE {name} {r}"

def aeAxiomPrintForm (n : Name) : String :=
  match Lean.privateToUserName? n with
  | some u => s!"{u}✝"
  | none   => s!"{n}"

def aeEmitAxiomIdentities (auditName : Name) : CommandElabM Unit := do
  let axioms ← Lean.collectAxioms auditName
  for name in axioms do
    let obj := Json.mkObj [("name", Json.str name.toString),
                           ("print", Json.str (aeAxiomPrintForm name))]
    logInfo m!"AE_AXIOM {Json.compress obj}"
  logInfo m!"AE_AXIOM_END {axioms.size}"

def aeEmitAuditType (auditName : Name) : CommandElabM Unit := do
  let env ← getEnv
  match env.find? auditName with
  | some ci => logInfo m!"AE_AUDIT_TYPE {Json.compress (Json.str (toString ci.type))}"
  | none    => logInfo m!"AE_AUDIT_TYPE {Json.compress (Json.str "missing")}"
)LEAN_PROG";

struct AxiomRec {
    std::string env;      // exact environment declaration name
    std::string printed;  // the string ``#print axioms`` displays
};

struct StructuredAxioms {
    bool present{false};
    bool complete{false};
    long declared{0};
    std::vector<AxiomRec> records;
    std::string reason;
};

// Parse ``NATIVE_PROVENANCE <full-name> <verdict>`` lines into a verdict map
// keyed by the *complete* declaration name.  A repeated name with a conflicting
// verdict is itself an identity ambiguity.
std::map<std::string, std::string> parse_native_provenance(const std::string& log) {
    std::map<std::string, std::string> report;
    std::istringstream stream(log);
    std::string line;
    const std::string marker = "NATIVE_PROVENANCE";
    while (std::getline(stream, line)) {
        const std::size_t pos = line.find(marker);
        if (pos == std::string::npos) continue;
        std::istringstream rest(line.substr(pos + marker.size()));
        std::string name, verdict;
        if (!(rest >> name >> verdict)) continue;
        auto it = report.find(name);
        if (it != report.end() && it->second != verdict) it->second = "ambiguous:conflicting";
        else report[name] = verdict;
    }
    return report;
}

// ``scanned`` with a ``_private.<module>.<idx>.`` prefix stripped (the report's
// private/public fold), or "" when there is no such prefix.
std::string private_suffix(const std::string& scanned) {
    const std::string prefix = "_private.";
    if (scanned.compare(0, prefix.size(), prefix) != 0) return "";
    const std::string rest = scanned.substr(prefix.size());
    std::vector<std::string> segs;
    std::size_t start = 0;
    while (true) {
        const std::size_t dot = rest.find('.', start);
        segs.push_back(rest.substr(start, dot == std::string::npos ? std::string::npos : dot - start));
        if (dot == std::string::npos) break;
        start = dot + 1;
    }
    for (std::size_t i = 0; i + 1 < segs.size(); ++i) {
        const std::string& s = segs[i];
        if (!s.empty() && std::all_of(s.begin(), s.end(),
                                      [](char c) { return c >= '0' && c <= '9'; })) {
            std::string suffix;
            for (std::size_t j = i + 1; j < segs.size(); ++j) {
                if (!suffix.empty()) suffix += '.';
                suffix += segs[j];
            }
            return suffix;
        }
    }
    return "";
}

// The provenance verdict for ``name``: entries that are exactly ``name`` or
// differ from it only by a ``_private.…`` prefix.  None -> "missing", more than
// one -> "ambiguous", so a public stub and a genuine private stub that fold onto
// the same user name refuse rather than shadow one another.
std::string native_provenance_verdict(const std::string& name,
                                      const std::map<std::string, std::string>& report) {
    std::set<std::string> matched;
    for (const auto& [scanned, verdict] : report)
        if (scanned == name || private_suffix(scanned) == name) matched.insert(verdict);
    if (matched.empty()) return "missing";
    if (matched.size() > 1) return "ambiguous";
    return *matched.begin();
}

// The lossless structured ``Lean.collectAxioms`` channel: ``AE_AXIOM {json}`` per
// axiom and an ``AE_AXIOM_END <count>`` completeness sentinel.  Absent sentinel,
// malformed JSON, a non-string field or a count mismatch is a refusal.
StructuredAxioms parse_structured_axioms(const std::string& log) {
    StructuredAxioms out;
    std::istringstream stream(log);
    std::string line;
    while (std::getline(stream, line)) {
        std::string trimmed = line;
        const std::size_t first = trimmed.find_first_not_of(" \t");
        if (first == std::string::npos) continue;
        trimmed = trimmed.substr(first);
        if (trimmed.rfind("AE_AXIOM_END", 0) == 0) {
            const std::string rest = trimmed.substr(std::string("AE_AXIOM_END").size());
            try {
                out.declared = std::stol(rest);
                out.present = true;
            } catch (...) {
                out.reason = "malformed AE_AXIOM_END count";
                return out;
            }
        } else if (trimmed.rfind("AE_AXIOM ", 0) == 0) {
            const std::string body = trimmed.substr(std::string("AE_AXIOM").size());
            try {
                const Jv obj = aeaudit::json_parse(body);
                if (!obj.is_obj()) { out.reason = "AE_AXIOM line is not a JSON object"; return out; }
                const Jv* n = obj.find("name");
                const Jv* p = obj.find("print");
                if (!n || !n->is_str() || !p || !p->is_str()) {
                    out.reason = "AE_AXIOM JSON line lacks string name/print fields";
                    return out;
                }
                out.records.push_back(AxiomRec{n->text, p->text});
            } catch (const std::exception& e) {
                out.reason = std::string("malformed AE_AXIOM JSON line: ") + e.what();
                return out;
            }
        }
    }
    if (!out.present) {
        out.reason = "no AE_AXIOM_END completeness sentinel";
        return out;
    }
    if (out.declared != static_cast<long>(out.records.size())) {
        out.reason = "the Lean.collectAxioms report is incomplete";
        return out;
    }
    out.complete = true;
    return out;
}

bool matches_frozen_pattern(const std::string& name) {
    static const std::regex pattern(kFrozenNativePattern, std::regex::ECMAScript);
    return std::regex_match(name, pattern);
}

void enforce_frozen_policy(const Jv& policy, std::vector<std::string>& blocked) {
    auto fail = [&](const std::string& what) {
        blocked.push_back("the axiom policy was replaced or weakened (" + what +
                          "); the frozen schemas/axiom-policy.json boundary is required");
    };
    auto contains = [](const std::vector<Jv>& arr, const std::string& v) {
        for (const Jv& e : arr)
            if (e.is_str() && e.text == v) return true;
        return false;
    };
    const Jv* core = policy.find("core_axioms");
    if (!core || !core->is_arr() || core->array.size() != kFrozenCore.size() ||
        !std::all_of(kFrozenCore.begin(), kFrozenCore.end(),
                     [&](const std::string& c) { return contains(core->array, c); }))
        fail("core_axioms");
    const Jv* approved = policy.find("native_decide_approved");
    if (!approved || !approved->is_bool() || !approved->boolean) fail("native_decide_approved");
    const Jv* pattern = policy.find("native_decide_axiom_pattern");
    if (!pattern || !pattern->is_str() || pattern->text != kFrozenNativePattern)
        fail("native_decide_axiom_pattern");
    const Jv* provenance = policy.find("native_decide_provenance_required");
    if (!provenance || !provenance->is_bool() || !provenance->boolean)
        fail("native_decide_provenance_required");
    const Jv* forbidden = policy.find("forbidden_axioms");
    if (!forbidden || !forbidden->is_arr() || !contains(forbidden->array, kFrozenForbidden))
        fail("forbidden_axioms");
}

// ---- trusted-specification binding -----------------------------------------
// result_bit/output_index/widths are parsed from the *trusted spec* and
// cross-checked against the manifest; the proposition is reconstructed from the
// spec values, never from the generator-controlled manifest.
struct SpecBinding {
    bool ok{false};
    bool have_result_bit{false};
    bool have_output_index{false};
    long result_bit{0};
    long output_index{0};
    bool have_a{false}, have_b{false}, have_c{false};
    long a_width{0}, b_width{0}, c_width{0};
    std::string error;
};

// Look a key up on the spec object itself, or on its ``base`` (AssumedSpec).
const Jv* spec_lookup(const Jv& spec, const char* key) {
    if (const Jv* v = spec.find(key); v && !v->is_null()) return v;
    if (const Jv* base = spec.find("base"); base && base->is_obj())
        if (const Jv* v = base->find(key); v && !v->is_null()) return v;
    return nullptr;
}

bool operand_width(const Jv& spec, const char* name, long& width) {
    const Jv* operand = spec_lookup(spec, name);
    if (!operand || !operand->is_obj()) return false;
    const Jv* w = operand->find("width");
    if (!w || !w->is_int()) return false;
    width = w->integer;
    return true;
}

SpecBinding extract_spec_binding(const Jv& spec) {
    SpecBinding b;
    if (!spec.is_obj()) {
        b.error = "the trusted specification is not a JSON object";
        return b;
    }
    if (const Jv* rb = spec_lookup(spec, "result_bit"); rb && rb->is_int()) {
        b.have_result_bit = true;
        b.result_bit = rb->integer;
    }
    if (const Jv* oi = spec_lookup(spec, "output_index"); oi && oi->is_int()) {
        b.have_output_index = true;
        b.output_index = oi->integer;
    }
    b.have_a = operand_width(spec, "a", b.a_width);
    b.have_b = operand_width(spec, "b", b.b_width);
    b.have_c = operand_width(spec, "c", b.c_width);
    if (!b.have_result_bit) { b.error = "the trusted specification does not declare result_bit"; return b; }
    if (!b.have_output_index) { b.error = "the trusted specification does not declare output_index"; return b; }
    if (!b.have_a || !b.have_b) { b.error = "the trusted specification does not declare operand a/b widths"; return b; }
    b.ok = true;
    return b;
}

std::string json_string(const std::string& s) {
    std::string out = "\"";
    for (char c : s) {
        if (c == '"' || c == '\\') out += '\\';
        if (c == '\n') { out += "\\n"; continue; }
        out += c;
    }
    return out + "\"";
}

std::string json_array(const std::vector<std::string>& xs) {
    std::string out = "[";
    for (std::size_t i = 0; i < xs.size(); ++i) {
        if (i) out += ", ";
        out += json_string(xs[i]);
    }
    return out + "]";
}

struct FileRec {
    std::string relpath;
    std::uint64_t length;
    std::string sha256;
};

std::string publish_manifest(const std::vector<std::string>& stages, const std::string& raw_sha,
                             const std::string& spec_sha, int spec_version,
                             const std::string& cert_mode, const std::vector<FileRec>& files) {
    std::string out = "{\n";
    out += "  \"stage\": \"audit\",\n";
    out += "  \"raw_sha256\": " + json_string(raw_sha) + ",\n";
    out += "  \"spec_sha256\": " + json_string(spec_sha) + ",\n";
    out += "  \"spec_version\": " + std::to_string(spec_version) + ",\n";
    out += "  \"cert_mode\": " + json_string(cert_mode) + ",\n";
    out += "  \"producer_version\": " + json_string("ae-audit-independent") + ",\n";
    out += "  \"files\": [";
    for (std::size_t i = 0; i < files.size(); ++i) {
        if (i) out += ",";
        out += "\n    {\"relpath\": " + json_string(files[i].relpath) + ", \"length\": " +
               std::to_string(files[i].length) + ", \"sha256\": " + json_string(files[i].sha256) + "}";
    }
    out += "\n  ]\n}\n";
    (void)stages;
    return out;
}

}  // namespace

int main(int argc, char** argv) {
    try {
        const Options o = parse(argc, argv);
        const Jv manifest = aeaudit::json_parse(aeaudit::read_text(o.manifest));
        const std::string policy_bytes = aeaudit::read_text(o.policy);
        const Jv policy = aeaudit::json_parse(policy_bytes);
        const Jv schema = aeaudit::json_parse(aeaudit::read_text(o.schema));

        const std::string raw_bytes = aeaudit::read_text(o.raw);
        const std::string raw_sha = aeaudit::sha256_hex(raw_bytes);
        const std::string spec_bytes = aeaudit::read_text(o.spec);
        const std::string spec_sha = aeaudit::sha256_hex(spec_bytes);
        const Jv spec = aeaudit::json_parse(spec_bytes);

        std::vector<std::string> blocked;

        // The trust boundary is frozen: a replaced/weakened policy is refused.
        enforce_frozen_policy(policy, blocked);

        // Independent identity rebuild: the manifest must bind the same inputs.
        const Jv* want_raw = manifest.find("source_sha256");
        if (!want_raw) want_raw = manifest.find("raw_sha256");
        const Jv* want_spec = manifest.find("spec_sha256");
        if (!want_raw || !want_raw->is_str() || want_raw->text != raw_sha)
            blocked.push_back("raw AIG digest does not match the manifest");
        if (!want_spec || !want_spec->is_str() || want_spec->text != spec_sha)
            blocked.push_back("specification digest does not match the manifest");

        const Jv* entry_json = manifest.find("entry");
        if (!entry_json || !entry_json->is_str()) {
            blocked.push_back("the manifest does not declare an entry module");
            std::cout << "{\"independently_audited\":false}\n";
            return 1;
        }
        const std::string entry = entry_json->text;
        const std::string root = manifest.find("roots") && manifest.find("roots")->is_arr() &&
                                         !manifest.find("roots")->array.empty()
                                     ? manifest.find("roots")->array.front().text
                                     : std::string(fs::path(entry).parent_path());
        const std::string entry_module = module_of(entry, root);

        auto manifest_int = [&](const char* key, bool& have) -> long {
            const Jv* v = manifest.find(key);
            if (v && v->is_int()) { have = true; return v->integer; }
            have = false;
            return 0;
        };
        bool have_order = false, have_bit = false;
        const long man_order = manifest_int("output_index", have_order);
        const long man_bit = manifest_int("product_bit", have_bit);
        if (!have_order) blocked.push_back("the manifest does not declare output_index");
        if (!have_bit) blocked.push_back("the manifest does not declare product_bit");

        const std::string entry_ns = schema.at("entry_namespace").text;
        const std::string theorem = schema.at("theorem").text;
        const std::string front = schema.at("front_module").text;
        const std::string terminal = schema.at("terminal_module").text;
        const std::string total = schema.at("total").text;
        const std::string input_type = schema.at("input_type").text;
        const std::string theorem_name = entry_ns + "." + theorem;

        // Bind the trusted specification's semantics to the manifest.
        const SpecBinding binding = extract_spec_binding(spec);
        if (!binding.ok) {
            blocked.push_back(binding.error);
        } else {
            if (!have_bit || binding.result_bit != man_bit)
                blocked.push_back("specification result_bit " + std::to_string(binding.result_bit) +
                                  " disagrees with the manifest product_bit " + std::to_string(man_bit));
            if (!have_order || binding.output_index != man_order)
                blocked.push_back("specification output_index " + std::to_string(binding.output_index) +
                                  " disagrees with the manifest output_index " + std::to_string(man_order));
            const Jv* iw = manifest.find("input_widths");
            if (!iw || !iw->is_arr() || iw->array.size() < 2 || !iw->array[0].is_int() ||
                !iw->array[1].is_int()) {
                blocked.push_back("the manifest does not declare the operand input_widths");
            } else if (iw->array[0].integer != binding.a_width || iw->array[1].integer != binding.b_width) {
                blocked.push_back("specification operand widths disagree with the manifest input_widths");
            }
            const Jv* cw = manifest.find("c_width");
            if (cw && cw->is_int() && (!binding.have_c || binding.c_width != cw->integer))
                blocked.push_back("specification addend width disagrees with the manifest c_width");
        }

        // The proposition uses the *spec* bit/order (fall back to the manifest
        // only to build a diagnostic statement when the spec is unbound).
        const long order = binding.ok ? binding.output_index : man_order;
        const long bit = binding.ok ? binding.result_bit : man_bit;

        std::ostringstream expected;
        expected << "(" << terminal << ".source.outputs[" << order << "]?).map (" << terminal
                 << ".source.denote i)\n      = some (decide (" << total << " " << front
                 << ".F i " << front << ".frontier / 2^" << bit << " % 2 = 1))";

        std::ostringstream audit;
        audit << "import " << entry_module << "\n";
        if (const Jv* extra = schema.find("import_support"); extra && extra->is_str())
            audit << "import " << extra->text << "\n";
        audit << "import Lean\n"
              << "namespace AffinityEngine.AuditReconstruction\n"
              << "set_option maxRecDepth 100000\n"
              << "example (i : " << input_type << ") :\n    " << expected.str() << " :=\n"
              << "  " << theorem_name << " i\n"
              << "end AffinityEngine.AuditReconstruction\n"
              << kNativeProvenanceProgram << "\n"
              << "run_cmd aeScanNativeProvenance `" << theorem_name << "\n"
              << "run_cmd aeEmitAxiomIdentities `" << theorem_name << "\n"
              << "run_cmd aeEmitAuditType `" << theorem_name << "\n";

        fs::create_directories(o.out);
        const std::string check = o.out + "/AuditCheck.lean";
        const std::string log = o.out + "/lean-audit.log";
        write_file(check, audit.str());

        std::string lean_path = o.out;
        std::vector<std::string> roots;
        if (const Jv* roots_json = manifest.find("roots"); roots_json && roots_json->is_arr())
            for (const Jv& r : roots_json->array)
                if (r.is_str()) roots.push_back(r.text);
        if (roots.empty()) roots.push_back(std::string(fs::path(entry).parent_path()));
        for (const std::string& r : roots) lean_path += ":" + r;
        for (const std::string& p : o.lean_path) lean_path += ":" + p;

        std::vector<GenSource> sources;
        bool compiled = false;
        int rc = 1;
        if (blocked.empty()) {
            // Rebuild the generated module graph independently, then type-check
            // the reconstructed proposition against the real theorem and read
            // the exact axiom/provenance report.
            compile_graph(roots, o.lean, lean_path, check, o.out, blocked, sources);
        }
        if (blocked.empty()) {
            std::map<std::string, std::string> env;
            env["LEAN_PATH"] = lean_path;
            const std::string command = "'" + o.lean + "' -R '" + o.out + "' -o '" + o.out +
                                        "/AuditCheck.olean' '" + check + "' > '" + log + "' 2>&1";
            rc = run_lean(command, env, 600, log);
            compiled = rc == 0;
            if (rc == -1) blocked.push_back("the Lean type-check timed out");
            else if (!compiled) blocked.push_back("the Lean type-check of the reconstructed proposition failed");
        }
        const std::string log_text = fs::exists(log) ? aeaudit::read_text(log) : "";

        const bool typed_ok = compiled && log_text.find("error") == std::string::npos &&
                              log_text.find("declaration uses 'sorry'") == std::string::npos;

        StructuredAxioms axioms;
        if (compiled) {
            axioms = parse_structured_axioms(log_text);
            if (!axioms.complete)
                blocked.push_back("the structured Lean.collectAxioms axiom report is missing or "
                                  "incomplete (" + axioms.reason + "); cannot verify the trust boundary");
        }

        // Classify the exact environment axiom names against the *frozen*
        // policy and prove every native_decide stub's origin.
        const std::map<std::string, std::string> provenance = parse_native_provenance(log_text);
        std::vector<std::string> verified;
        std::vector<std::string> violations;
        std::map<std::string, std::string> provenance_summary;
        for (const AxiomRec& rec : axioms.records) {
            verified.push_back(rec.env);
            if (rec.env == kFrozenForbidden) {
                violations.push_back(rec.env);
            } else if (std::find(kFrozenCore.begin(), kFrozenCore.end(), rec.env) != kFrozenCore.end()) {
                // core axiom, approved
            } else if (matches_frozen_pattern(rec.env)) {
                const std::string verdict = native_provenance_verdict(rec.env, provenance);
                provenance_summary[rec.env] = verdict;
                if (verdict != "ok")
                    violations.push_back("native_decide stub " + rec.env +
                                         " has no verified origin (" + verdict + ")");
            } else {
                violations.push_back(rec.env);
            }
        }
        std::sort(verified.begin(), verified.end());

        const bool audited = typed_ok && blocked.empty() && violations.empty();

        // The audit index binds each compiled source file's content hash.
        std::ostringstream index;
        index << "{\n"
              << "  \"entry\": " << json_string(entry_module) << ",\n"
              << "  \"proof_artifacts\": {";
        bool first_artifact = true;
        auto emit_artifact = [&](const std::string& key, const std::string& status, int code,
                                 const std::string& logpath, const std::string& sha) {
            if (!first_artifact) index << ",";
            first_artifact = false;
            index << "\n    " << json_string(key) << ": {\"status\": " << json_string(status)
                  << ", \"returncode\": " << code;
            if (!logpath.empty()) index << ", \"log\": " << json_string(logpath);
            index << ", \"source_sha256\": " << json_string(sha) << "}";
        };
        emit_artifact("entry", compiled ? "pass" : "failed", rc, log,
                      aeaudit::sha256_hex(aeaudit::read_text(check)));
        for (const GenSource& s : sources)
            emit_artifact(s.module, "compiled", 0, "", s.sha256);
        index << "\n  },\n"
              << "  \"blocked\": {\"reasons\": " << json_array(blocked) << "},\n"
              << "  \"independently_audited\": " << (audited ? "true" : "false") << ",\n"
              << "  \"audit_theorem\": " << json_string(theorem_name) << ",\n"
              << "  \"verified_axioms\": " << json_array(verified) << ",\n"
              << "  \"axiom_violations\": " << json_array(violations) << ",\n";

        std::ostringstream prov_json;
        prov_json << "{";
        bool first_prov = true;
        for (const auto& [name, verdict] : provenance_summary) {
            if (!first_prov) prov_json << ", ";
            first_prov = false;
            prov_json << json_string(name) << ": " << json_string(verdict);
        }
        prov_json << "}";

        std::ostringstream binding_json;
        binding_json << "{\"result_bit\": " << bit << ", \"output_index\": " << order
                     << ", \"source\": " << json_string(binding.ok ? "spec" : "manifest") << "}";

        const Jv* policy_version = policy.find("policy_version");
        const long policy_version_value =
            policy_version && policy_version->is_int() ? policy_version->integer : -1;
        index << "  \"native_provenance\": " << prov_json.str() << ",\n"
              << "  \"statement_binding\": " << binding_json.str() << ",\n"
              << "  \"axiom_policy\": {\"policy_version\": " << policy_version_value
              << ", \"sha256\": " << json_string(aeaudit::sha256_hex(policy_bytes)) << "}\n}\n";
        write_file(o.out + "/index.json", index.str());

        // Publish the stage manifest last, binding every compiled source hash.
        std::vector<FileRec> files;
        for (const std::string& f : {std::string("AuditCheck.lean"), std::string("lean-audit.log")}) {
            const std::string path = o.out + "/" + f;
            if (!fs::exists(path)) continue;
            const std::string bytes = aeaudit::read_text(path);
            files.push_back(FileRec{f, static_cast<std::uint64_t>(bytes.size()),
                                    aeaudit::sha256_hex(bytes)});
        }
        for (const GenSource& s : sources)
            files.push_back(FileRec{s.relpath, s.length, s.sha256});
        write_file(o.out + "/stage-manifest.json",
                   publish_manifest({"audit"}, raw_sha, spec_sha, 1, "lrat", files));

        std::cout << "{\"independently_audited\":" << (audited ? "true" : "false")
                  << ",\"audit_theorem\":" << json_string(theorem_name)
                  << ",\"verified_axioms\":" << json_array(verified)
                  << ",\"axiom_violations\":" << json_array(violations) << "}\n";
        return audited ? 0 : 1;
    } catch (const std::exception& error) {
        std::cerr << "ae-audit: " << error.what() << "\n";
        return 2;
    }
}
