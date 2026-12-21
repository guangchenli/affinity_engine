// Out-of-library independent Lean auditor (M5 P5c).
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
//   ae-audit --manifest BUILD_MANIFEST.json --raw RAW.aig --spec SPEC.json \
//            --policy axiom-policy.json --schema statement-schema.json \
//            --out AUDIT_DIR [--lean LEAN] [--lean-path DIR]...
#include "support.hpp"

#include <algorithm>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <map>
#include <optional>
#include <sstream>
#include <string>
#include <vector>

#include <fcntl.h>
#include <sys/wait.h>
#include <unistd.h>

namespace fs = std::filesystem;
using aeaudit::Jv;

namespace {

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
                   const std::string& log_dir, std::vector<std::string>& blocked) {
    std::vector<LeanModule> modules;
    for (const std::string& root : roots)
        for (LeanModule& m : collect_modules(root, exclude)) modules.push_back(std::move(m));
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

// Parse the ``'Name' depends on axioms: [a, b]`` line out of the Lean log.
struct AxiomReport {
    bool found{false};
    std::vector<std::string> axioms;
};

AxiomReport parse_axioms(const std::string& log) {
    AxiomReport report;
    std::istringstream stream(log);
    std::string line;
    while (std::getline(stream, line)) {
        if (line.find("does not depend on any axioms") != std::string::npos) {
            report.found = true;
            report.axioms.clear();
        }
        const std::size_t marker = line.find("depends on axioms:");
        if (marker != std::string::npos) {
            report.found = true;
            const std::size_t lb = line.find('[', marker);
            const std::size_t rb = line.find(']', lb == std::string::npos ? marker : lb);
            if (lb != std::string::npos && rb != std::string::npos && rb > lb) {
                std::istringstream items(line.substr(lb + 1, rb - lb - 1));
                std::string item;
                while (std::getline(items, item, ',')) {
                    while (!item.empty() && item.front() == ' ') item.erase(item.begin());
                    while (!item.empty() && item.back() == ' ') item.pop_back();
                    if (!item.empty()) report.axioms.push_back(item);
                }
            }
        }
    }
    return report;
}

bool allowed_axiom(const std::string& name, const Jv& policy) {
    const Jv* core = policy.find("core_axioms");
    if (core && core->is_arr())
        for (const Jv& c : core->array)
            if (c.is_str() && c.text == name) return true;
    // native_decide stubs: names containing the elaborator path with an ax_ suffix.
    const bool native = policy.find("native_decide_approved") &&
                        policy.at("native_decide_approved").is_bool() &&
                        policy.at("native_decide_approved").boolean;
    if (native && name.find("._native.native_decide.") != std::string::npos &&
        name.find(".ax_") != std::string::npos)
        return true;
    return false;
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

std::string publish_manifest(const Options& o, const std::vector<std::string>& stages,
                             const std::string& raw_sha, const std::string& spec_sha,
                             int spec_version, const std::string& cert_mode,
                             const std::vector<FileRec>& files) {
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
        const Jv policy = aeaudit::json_parse(aeaudit::read_text(o.policy));
        const Jv schema = aeaudit::json_parse(aeaudit::read_text(o.schema));

        const std::string raw_bytes = aeaudit::read_text(o.raw);
        const std::string raw_sha = aeaudit::sha256_hex(raw_bytes);
        const std::string spec_bytes = aeaudit::read_text(o.spec);
        const std::string spec_sha = aeaudit::sha256_hex(spec_bytes);

        // Independent identity rebuild: the manifest must bind the same inputs.
        const Jv* want_raw = manifest.find("source_sha256");
        if (!want_raw) want_raw = manifest.find("raw_sha256");
        const Jv* want_spec = manifest.find("spec_sha256");
        std::vector<std::string> blocked;
        if (!want_raw || !want_raw->is_str() || want_raw->text != raw_sha)
            blocked.push_back("raw AIG digest does not match the manifest");
        if (!want_spec || !want_spec->is_str() || want_spec->text != spec_sha)
            blocked.push_back("specification digest does not match the manifest");

        const std::string entry = manifest.at("entry").text;
        const std::string root = manifest.at("roots").array.empty()
                                     ? std::string(fs::path(entry).parent_path())
                                     : manifest.at("roots").array.front().text;
        const std::string entry_module = module_of(entry, root);
        const long order = manifest.at("output_index").integer;
        const long bit = manifest.at("product_bit").integer;

        const std::string entry_ns = schema.at("entry_namespace").text;
        const std::string theorem = schema.at("theorem").text;
        const std::string front = schema.at("front_module").text;
        const std::string terminal = schema.at("terminal_module").text;
        const std::string total = schema.at("total").text;
        const std::string input_type = schema.at("input_type").text;
        const std::string theorem_name = entry_ns + "." + theorem;

        // Reconstruct the expected proposition from the trusted inputs.
        std::ostringstream expected;
        expected << "(" << terminal << ".source.outputs[" << order << "]?).map (" << terminal
                 << ".source.denote i)\n      = some (decide (" << total << " " << front
                 << ".F i " << front << ".frontier / 2^" << bit << " % 2 = 1))";

        std::ostringstream audit;
        audit << "import " << entry_module << "\n";
        if (const Jv* extra = schema.find("import_support"); extra && extra->is_str())
            audit << "import " << extra->text << "\n";
        audit << "namespace AffinityEngine.AuditReconstruction\n"
              << "set_option maxRecDepth 100000\n"
              << "example (i : " << input_type << ") :\n    " << expected.str() << " :=\n"
              << "  " << theorem_name << " i\n"
              << "#print axioms " << theorem_name << "\n"
              << "end AffinityEngine.AuditReconstruction\n";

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

        // Rebuild the generated module graph independently, then type-check the
        // reconstructed proposition against the real theorem.
        if (blocked.empty())
            compile_graph(roots, o.lean, lean_path, check, o.out, blocked);

        std::map<std::string, std::string> env;
        env["LEAN_PATH"] = lean_path;
        const std::string command = "'" + o.lean + "' -R '" + o.out + "' -o '" + o.out +
                                    "/AuditCheck.olean' '" + check + "' > '" + log + "' 2>&1";
        const int rc = run_lean(command, env, 600, log);
        const std::string log_text = fs::exists(log) ? aeaudit::read_text(log) : "";
        const AxiomReport axioms = parse_axioms(log_text);

        const bool compiled = rc == 0;
        const bool typed_ok = compiled && log_text.find("error") == std::string::npos &&
                              log_text.find("declaration uses 'sorry'") == std::string::npos;
        if (!compiled) blocked.push_back("the Lean type-check of the reconstructed proposition failed");
        if (rc == -1) blocked.push_back("the Lean type-check timed out");
        if (compiled && !axioms.found) blocked.push_back("no '#print axioms' output was parsed");

        std::vector<std::string> violations;
        for (const std::string& name : axioms.axioms) {
            const Jv* forbidden = policy.find("forbidden_axioms");
            bool is_forbidden = false;
            if (forbidden && forbidden->is_arr())
                for (const Jv& f : forbidden->array)
                    if (f.is_str() && f.text == name) is_forbidden = true;
            if (is_forbidden || !allowed_axiom(name, policy))
                violations.push_back(name);
        }

        const bool audited = typed_ok && blocked.empty() && violations.empty();

        // Write the audit index (never claims a proof the kernel did not check).
        std::ostringstream index;
        index << "{\n"
              << "  \"entry\": " << json_string(entry_module) << ",\n"
              << "  \"proof_artifacts\": {\"entry\": {\"status\": "
              << json_string(compiled ? "pass" : "failed") << ", \"returncode\": " << rc
              << ", \"log\": " << json_string(log) << ", \"source_sha256\": "
              << json_string(aeaudit::sha256_hex(aeaudit::read_text(check))) << "}},\n"
              << "  \"blocked\": {\"reasons\": " << json_array(blocked) << "},\n"
              << "  \"independently_audited\": " << (audited ? "true" : "false") << ",\n"
              << "  \"audit_theorem\": " << json_string(theorem_name) << ",\n"
              << "  \"verified_axioms\": " << json_array(axioms.axioms) << ",\n"
              << "  \"axiom_violations\": " << json_array(violations) << ",\n"
              << "  \"axiom_policy\": {\"policy_version\": " << policy.at("policy_version").integer
              << "}\n}\n";
        write_file(o.out + "/index.json", index.str());

        // Publish the stage manifest last (files: AuditCheck.lean, log).
        std::vector<FileRec> files;
        for (const std::string& f : {std::string("AuditCheck.lean"), std::string("lean-audit.log")}) {
            const std::string bytes = aeaudit::read_text(o.out + "/" + f);
            files.push_back(FileRec{f, static_cast<std::uint64_t>(bytes.size()),
                                    aeaudit::sha256_hex(bytes)});
        }
        write_file(o.out + "/stage-manifest.json",
                   publish_manifest(o, {"audit"}, raw_sha, spec_sha, 1, "lrat", files));

        std::cout << "{\"independently_audited\":" << (audited ? "true" : "false")
                  << ",\"audit_theorem\":" << json_string(theorem_name)
                  << ",\"verified_axioms\":" << json_array(axioms.axioms) << "}\n";
        return audited ? 0 : 1;
    } catch (const std::exception& error) {
        std::cerr << "ae-audit: " << error.what() << "\n";
        return 2;
    }
}
