#include "affinity_engine/detail/workspace.hpp"

#include "affinity_engine/version.hpp"
#include "affinity_engine/detail/sha256.hpp"

#include <algorithm>
#include <atomic>
#include <cerrno>
#include <cstring>
#include <fstream>
#include <map>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

namespace affinity_engine::detail {
namespace {

std::string unique_nonce() {
    static std::atomic<unsigned long long> counter{0};
    const unsigned long long n = counter.fetch_add(1);
    return std::to_string(static_cast<long long>(::getpid())) + "-" + std::to_string(n);
}

// Enumerate every regular file under ``root`` (which must exist), forward-slash
// relative paths, sorted ascending.
std::vector<std::pair<std::string, fs::path>> list_files(const fs::path& root) {
    std::vector<std::pair<std::string, fs::path>> out;
    if (!fs::exists(root)) return out;
    for (const auto& entry : fs::recursive_directory_iterator(root)) {
        if (!entry.is_regular_file()) continue;
        std::string rel = fs::relative(entry.path(), root).generic_string();
        out.emplace_back(std::move(rel), entry.path());
    }
    std::sort(out.begin(), out.end(),
              [](const auto& a, const auto& b) { return a.first < b.first; });
    return out;
}

// Write ``contents`` to ``path`` atomically: a sibling ``.part`` file in the
// same directory, then rename.  A short/failed write leaves no visible file.
void atomic_write(const fs::path& path, const std::string& contents) {
    if (path.has_parent_path()) {
        std::error_code ec;
        fs::create_directories(path.parent_path(), ec);
        if (ec)
            throw WorkspaceError("cannot create directory " + path.parent_path().string() + ": " +
                                 ec.message());
    }
    const fs::path part = path.string() + ".part";
    {
        std::ofstream out(part, std::ios::binary | std::ios::trunc);
        if (!out) throw WorkspaceError("cannot open for write: " + part.string());
        out.write(contents.data(), static_cast<std::streamsize>(contents.size()));
        if (!out) {
            std::error_code ignored;
            fs::remove(part, ignored);
            throw WorkspaceError("short write (disk full?): " + part.string());
        }
    }
    std::error_code ec;
    fs::rename(part, path, ec);
    if (ec) {
        std::error_code ignored;
        fs::remove(part, ignored);
        throw WorkspaceError("cannot commit file " + path.string() + ": " + ec.message());
    }
}

}  // namespace

Json StageManifest::to_json() const {
    std::vector<FileRecord> sorted = files;
    std::sort(sorted.begin(), sorted.end(),
              [](const FileRecord& a, const FileRecord& b) { return a.relpath < b.relpath; });
    std::vector<Json> file_json;
    file_json.reserve(sorted.size());
    for (const FileRecord& f : sorted) {
        file_json.push_back(Json::object({
            {"sha256", Json::string(f.sha256)},
            {"length", Json::integer(static_cast<long long>(f.length))},
            {"relpath", Json::string(f.relpath)},
        }));
    }
    return Json::object({
        {"stage", Json::string(stage)},
        {"raw_sha256", Json::string(raw_sha256)},
        {"spec_sha256", Json::string(spec_sha256)},
        {"spec_version", Json::integer(spec_version)},
        {"cert_mode", Json::string(cert_mode)},
        {"producer_version", Json::string(producer_version)},
        {"files", Json::array(std::move(file_json))},
    });
}

std::string StageManifest::canonical() const { return to_json().canonical_dump(); }

StageManifest StageManifest::from_json(const Json& object) {
    if (!object.is_object()) throw WorkspaceError("stage manifest is not a JSON object");
    StageManifest m;
    if (const Json* v = object.find("stage"); v && v->is_string()) m.stage = v->as_string();
    else throw WorkspaceError("stage manifest is missing 'stage'");
    if (const Json* v = object.find("raw_sha256"); v && v->is_string())
        m.raw_sha256 = v->as_string();
    if (const Json* v = object.find("spec_sha256"); v && v->is_string())
        m.spec_sha256 = v->as_string();
    if (const Json* v = object.find("spec_version"); v && v->is_int())
        m.spec_version = static_cast<int>(v->as_int().get_si());
    if (const Json* v = object.find("cert_mode"); v && v->is_string())
        m.cert_mode = v->as_string();
    if (const Json* v = object.find("producer_version"); v && v->is_string())
        m.producer_version = v->as_string();
    if (const Json* v = object.find("files"); v && v->is_array()) {
        for (const Json& f : v->as_array()) {
            if (!f.is_object()) throw WorkspaceError("stage manifest file record is not an object");
            FileRecord rec;
            rec.relpath = f.at("relpath").as_string();
            rec.length = static_cast<std::uint64_t>(f.at("length").as_int().get_ui());
            rec.sha256 = f.at("sha256").as_string();
            m.files.push_back(std::move(rec));
        }
    }
    return m;
}

// ---- StageWriter ------------------------------------------------------------

StageWriter::StageWriter(fs::path run_dir, fs::path temp, fs::path final_dir, std::string stage,
                         std::string nonce, bool in_place)
    : run_dir_(std::move(run_dir)),
      temp_(std::move(temp)),
      final_dir_(std::move(final_dir)),
      stage_(std::move(stage)),
      nonce_(std::move(nonce)),
      in_place_(in_place) {}

StageWriter::StageWriter(StageWriter&& other) noexcept
    : run_dir_(std::move(other.run_dir_)),
      temp_(std::move(other.temp_)),
      final_dir_(std::move(other.final_dir_)),
      stage_(std::move(other.stage_)),
      nonce_(std::move(other.nonce_)),
      in_place_(other.in_place_),
      committed_(other.committed_) {
    other.temp_.clear();
    other.committed_ = true;
}

StageWriter& StageWriter::operator=(StageWriter&& other) noexcept {
    if (this != &other) {
        discard();
        run_dir_ = std::move(other.run_dir_);
        temp_ = std::move(other.temp_);
        final_dir_ = std::move(other.final_dir_);
        stage_ = std::move(other.stage_);
        nonce_ = std::move(other.nonce_);
        in_place_ = other.in_place_;
        committed_ = other.committed_;
        other.temp_.clear();
        other.committed_ = true;
    }
    return *this;
}

StageWriter::~StageWriter() { discard(); }

void StageWriter::write(const std::string& relpath, const std::string& contents) {
    if (committed_) throw WorkspaceError("stage writer already committed");
    atomic_write(temp_ / fs::path(relpath), contents);
}

void StageWriter::commit(StageManifest manifest, bool replace) {
    if (committed_) throw WorkspaceError("stage writer already committed");
    if (manifest.stage != stage_) throw WorkspaceError("stage manifest name mismatch");
    if (!in_place_ && fs::exists(final_dir_)) {
        if (!replace)
            throw WorkspaceError("stage already committed: " + final_dir_.string());
        std::error_code ec;
        fs::remove_all(final_dir_, ec);
        if (ec) throw WorkspaceError("cannot replace stage " + final_dir_.string() + ": " + ec.message());
    }
    // Digest every staged regular file, then publish the manifest last.
    std::vector<FileRecord> records;
    for (const auto& [rel, path] : list_files(temp_)) {
        if (path.filename() == "stage-manifest.json") continue;
        const std::string bytes = read_file(path);
        records.push_back(FileRecord{rel, static_cast<std::uint64_t>(bytes.size()),
                                     sha256_hex(bytes)});
    }
    manifest.files = std::move(records);
    if (manifest.producer_version.empty())
        manifest.producer_version = AFFINITY_ENGINE_VERSION_STRING;
    atomic_write(temp_ / "stage-manifest.json", manifest.canonical() + "\n");

    if (!in_place_) {
        std::error_code ec;
        fs::rename(temp_, final_dir_, ec);
        if (ec)
            throw WorkspaceError("cannot commit stage " + final_dir_.string() + ": " + ec.message());
    }
    temp_.clear();
    committed_ = true;
}

void StageWriter::discard() noexcept {
    if (committed_ || temp_.empty()) return;
    std::error_code ec;
    fs::remove_all(temp_, ec);
    temp_.clear();
    committed_ = true;
}

// ---- RunSession -------------------------------------------------------------

RunSession RunSession::create(const fs::path& run_dir, const std::string& nonce) {
    const fs::path dir = run_dir;
    if (dir.has_parent_path()) {
        std::error_code ec;
        fs::create_directories(dir.parent_path(), ec);
    }
    // Atomic exclusivity: mkdir fails if the directory already exists, so two
    // calls contending for the same output directory cannot both win.
    std::error_code ec;
    if (!fs::create_directory(dir, ec)) {
        if (ec) throw WorkspaceError("cannot create run directory " + dir.string() + ": " + ec.message());
        throw WorkspaceError("run directory already exists (contended): " + dir.string());
    }
    const std::string owner = nonce.empty() ? unique_nonce() : nonce;
    const fs::path lock = dir / ".owner";
    const int fd = ::open(lock.c_str(), O_CREAT | O_EXCL | O_WRONLY, 0644);
    if (fd < 0) {
        std::error_code ignored;
        fs::remove_all(dir, ignored);
        throw WorkspaceError("cannot lock run directory " + dir.string() + ": " + std::strerror(errno));
    }
    if (::write(fd, owner.data(), owner.size()) < 0) { /* best-effort owner tag */ }
    ::close(fd);
    return RunSession(dir);
}

RunSession RunSession::reopen(const fs::path& run_dir) {
    if (!fs::is_directory(run_dir))
        throw WorkspaceError("run directory does not exist: " + run_dir.string());
    return RunSession(run_dir);
}

fs::path RunSession::stage_dir(const std::string& stage) const { return dir_ / stage; }

bool RunSession::has_stage(const std::string& stage) const {
    return fs::is_regular_file(stage_dir(stage) / "stage-manifest.json");
}

StageWriter RunSession::begin_stage(const std::string& stage, bool replace, bool in_place) {
    const std::string nonce = unique_nonce();
    const fs::path final_dir = dir_ / stage;
    if (in_place) {
        if (fs::exists(final_dir)) {
            if (!replace)
                throw WorkspaceError("stage already committed: " + final_dir.string());
            std::error_code ec;
            fs::remove_all(final_dir, ec);
            if (ec)
                throw WorkspaceError("cannot replace stage " + final_dir.string() + ": " + ec.message());
        }
        std::error_code ec;
        if (!fs::create_directory(final_dir, ec))
            throw WorkspaceError("cannot create stage " + final_dir.string() + ": " + ec.message());
        return StageWriter(dir_, final_dir, final_dir, stage, nonce, /*in_place=*/true);
    }
    const fs::path temp = dir_ / (".tmp-" + stage + "-" + nonce);
    if (fs::exists(final_dir) && !replace)
        throw WorkspaceError("stage already committed: " + final_dir.string());
    std::error_code ec;
    if (!fs::create_directory(temp, ec))
        throw WorkspaceError("cannot create stage temp " + temp.string() + ": " + ec.message());
    return StageWriter(dir_, temp, final_dir, stage, nonce, /*in_place=*/false);
}

// ---- recovery / verification ------------------------------------------------

StageManifest verify_stage(const fs::path& run_dir, const std::string& stage) {
    const fs::path dir = run_dir / stage;
    const fs::path manifest_path = dir / "stage-manifest.json";
    if (!fs::is_regular_file(manifest_path))
        throw WorkspaceError("stage manifest missing: " + manifest_path.string());
    StageManifest manifest = StageManifest::from_json(parse_json(read_file(manifest_path)));
    if (manifest.stage != stage)
        throw WorkspaceError("stage manifest names '" + manifest.stage + "', expected '" + stage + "'");
    for (const FileRecord& rec : manifest.files) {
        const fs::path file = dir / fs::path(rec.relpath);
        if (!fs::is_regular_file(file))
            throw WorkspaceError("committed file missing: " + file.string());
        const std::string bytes = read_file(file);
        if (bytes.size() != rec.length)
            throw WorkspaceError("length mismatch for " + rec.relpath);
        if (sha256_hex(bytes) != rec.sha256)
            throw WorkspaceError("digest mismatch for " + rec.relpath);
    }
    return manifest;
}

void publish_run_manifest(const fs::path& run_dir, const StageManifest& template_manifest,
                          const std::vector<std::string>& stages) {
    StageManifest run = template_manifest;
    run.stage = "run";
    if (run.producer_version.empty()) run.producer_version = AFFINITY_ENGINE_VERSION_STRING;
    run.files.clear();
    for (const std::string& stage : stages) {
        const StageManifest m = verify_stage(run_dir, stage);
        if (!m.raw_sha256.empty() && !run.raw_sha256.empty() && m.raw_sha256 != run.raw_sha256)
            throw WorkspaceError("stage " + stage + " was produced for a different request");
        for (const FileRecord& rec : m.files) {
            FileRecord copy = rec;
            copy.relpath = stage + "/" + rec.relpath;
            run.files.push_back(std::move(copy));
        }
    }
    atomic_write(run_dir / "run-manifest.json", run.canonical() + "\n");
}

}  // namespace affinity_engine::detail
