// HyprBro plugin safety gate + crash-guard session sentinel. See safety.hpp. Reusable as-is: configure with the
// SAFETY_* macros below (-D on the compiler command line); defaults are drip's.
#include "safety.hpp"

#ifndef SAFETY_PLUGIN
#define SAFETY_PLUGIN "hypr-drip"            // shown in messages
#endif
#ifndef SAFETY_STATE_SUBDIR
#define SAFETY_STATE_SUBDIR "hyprbro"        // under $XDG_STATE_HOME (default ~/.local/state); HyprBro's loader
#endif                                       // reads <state>/armed for its crash ladder (shared by all plugins)
#ifndef SAFETY_ENV_PREFIX
#define SAFETY_ENV_PREFIX "HYPRBRO_DRIP"     // ${PREFIX}_STATE_DIR, ${PREFIX}_SENTINEL
#endif
#ifndef SAFETY_BUILDINFO_TAG
#define SAFETY_BUILDINFO_TAG "HYPRDRIP_BUILDINFO"
#endif

#ifndef HBSAFETY_UNIT_TEST
#include <hyprland/src/plugins/PluginAPI.hpp> // __hyprland_api_get_hash (Hyprland) / _client_hash (inline), version.h
#else
// tools/test_safety.cpp: Hyprland's headers have static initializers that need the compositor, so the unit
// test only takes version.h and provides both hash functions itself.
#include <hyprland/src/version.h>
extern "C" const char* __hyprland_api_get_hash();
extern "C" const char* __hyprland_api_get_client_hash();
#endif

#include <algorithm>
#include <cerrno>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <dlfcn.h>
#include <fcntl.h>
#include <string>
#include <sys/stat.h>
#include <unistd.h>
#include <vector>

// ===================================================================================================
// TESTED HYPRLAND FEATURE RELEASES. This is the line to bump during maintenance (README.md, "Maintenance").
// Space-separated. "0.57" = every 0.57.x patch release; "0.58.1" = exactly that release.
#ifndef SAFETY_ALLOWLIST
#define SAFETY_ALLOWLIST "0.57"
#endif
#define HB_ALLOWLIST SAFETY_ALLOWLIST
// ===================================================================================================

// Read by tools/check_so.sh and the install/doctor hooks (`strings -a hypr-drip-*.so`).
[[gnu::used]] static const char kBuildInfo[] = SAFETY_BUILDINFO_TAG " commit=" GIT_COMMIT_HASH " tag=" GIT_TAG " allow=" HB_ALLOWLIST " ;";

namespace {

struct SVer {
    int  major = -1, minor = -1, patch = -1; // patch -1 = not given
    bool ok    = false;
};

// "v0.57.2" / "0.57.2" / "v0.57.2-12-gdeadbee" / "0.57" -> {0,57,2}
SVer parseVersion(const std::string& in) {
    SVer        v;
    size_t      i = 0;
    const auto& s = in;
    while (i < s.size() && (s[i] == ' ' || s[i] == '\t'))
        ++i;
    if (i < s.size() && (s[i] == 'v' || s[i] == 'V'))
        ++i;
    int* parts[3] = {&v.major, &v.minor, &v.patch};
    for (int k = 0; k < 3; ++k) {
        if (i >= s.size() || s[i] < '0' || s[i] > '9')
            break;
        long n = 0;
        while (i < s.size() && s[i] >= '0' && s[i] <= '9' && n < 100000)
            n = n * 10 + (s[i++] - '0');
        *parts[k] = (int)n;
        if (k < 2) {
            if (i < s.size() && s[i] == '.')
                ++i;
            else
                break;
        }
    }
    v.ok = v.major >= 0 && v.minor >= 0;
    return v;
}

std::string fmt(const SVer& v) {
    std::string r = std::to_string(v.major) + "." + std::to_string(v.minor);
    if (v.patch >= 0)
        r += "." + std::to_string(v.patch);
    return r;
}

bool onAllowlist(const SVer& v) {
    const std::string list = HB_ALLOWLIST;
    size_t            pos  = 0;
    while (pos < list.size()) {
        size_t end = list.find(' ', pos);
        if (end == std::string::npos)
            end = list.size();
        const SVer e = parseVersion(list.substr(pos, end - pos));
        pos          = end + 1;
        if (!e.ok)
            continue;
        if (e.major == v.major && e.minor == v.minor && (e.patch < 0 || e.patch == v.patch))
            return true;
    }
    return false;
}

std::string allowlistHuman() {
    std::string r, list = HB_ALLOWLIST;
    size_t      pos = 0;
    while (pos < list.size()) {
        size_t end = list.find(' ', pos);
        if (end == std::string::npos)
            end = list.size();
        std::string e = list.substr(pos, end - pos);
        pos           = end + 1;
        if (e.empty())
            continue;
        if (!r.empty())
            r += ", ";
        r += std::count(e.begin(), e.end(), '.') == 1 ? e + ".x" : e;
    }
    return r;
}

} // namespace

namespace hbsafety {

const char* buildInfo() {
    return kBuildInfo;
}

bool versionAllowed(const std::string& hyprlandVersion, std::string& why) {
    why.clear();
    try {
        const std::string server  = __hyprland_api_get_hash() ? __hyprland_api_get_hash() : "";
        const std::string client  = __hyprland_api_get_client_hash();
        const bool        abiOk   = !server.empty() && server == client;

        SVer              v       = parseVersion(hyprlandVersion);
        if (!v.ok && abiOk) // non-git build without a tag: the running build == our headers, use their tag
            v = parseVersion(GIT_TAG);

        std::vector<std::string> problems;
        if (!v.ok)
            problems.push_back("cannot tell which Hyprland version is running (version string '" + hyprlandVersion + "')");
        else if (!onAllowlist(v))
            problems.push_back("Hyprland " + fmt(v) + " has not been tested with " SAFETY_PLUGIN " yet (tested: " + allowlistHuman() +
                               "); stays off until the allowlist in plugin/safety.cpp is bumped");
        if (!abiOk)
            problems.push_back("this " SAFETY_PLUGIN " build is for a different Hyprland build (plugin " + client.substr(0, 12) + ", running " +
                               (server.empty() ? std::string("unknown") : server.substr(0, 12)) +
                               "); after a Hyprland upgrade log out and back in, or rebuild it");

        if (problems.empty())
            return true;
        for (size_t i = 0; i < problems.size(); ++i)
            why += (i ? "; " : "") + problems[i];
        return false;
    } catch (const std::exception& e) {
        why = std::string("version check failed: ") + e.what();
        return false;
    } catch (...) {
        why = "version check failed";
        return false;
    }
}

} // namespace hbsafety

// ===================================================================================================
// Crash-guard session sentinel.
//
// While this .so is mapped into a Hyprland process, that process has one line in
//   ${<PREFIX>_STATE_DIR:-${HYPRBRO_STATE:-${XDG_STATE_HOME:-~/.local/state}/<SAFETY_STATE_SUBDIR>}}/armed
//   "<boot_id> <pid> <starttime> <unix_time> <so_path>"
// added by the constructor below (runs at dlopen, before pluginInit) and removed by the destructor.
// Hyprland 0.57.2 runs the destructor on every clean path: `exit` dispatcher and SIGTERM both end in
// CCompositor::cleanup() -> unloadAllPlugins() -> dlclose(); a failed pluginInit is ejected -> dlclose().
// On a crash (SIGSEGV/SIGABRT -> crash reporter -> abort()), SIGKILL, power loss or a hard freeze the
// destructor never runs, so the line stays behind. the Lua loader finds lines whose process is
// gone at the next config load and refuses to load the plugin until the guard is reset.
//
// Env: <PREFIX>_SENTINEL / HYPRBRO_SENTINEL = off disables it, = force enables it in non-Hyprland processes (tests);
//      <PREFIX>_STATE_DIR overrides the state dir (use a scratch dir for nested test instances!).
// Only POSIX calls, no Hyprland API, never throws.
// ===================================================================================================
namespace {

bool readSmallFile(const char* path, std::string& out) {
    out.clear();
    const int fd = ::open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0)
        return false;
    char    buf[4096];
    ssize_t n;
    while ((n = ::read(fd, buf, sizeof buf)) > 0 && out.size() < (1 << 20))
        out.append(buf, (size_t)n);
    ::close(fd);
    return true;
}

std::string trim(std::string s) {
    while (!s.empty() && (s.back() == '\n' || s.back() == ' ' || s.back() == '\r' || s.back() == '\t'))
        s.pop_back();
    return s;
}

void mkdirs(const std::string& dir) {
    for (size_t pos = 1; pos <= dir.size(); ++pos) {
        if (pos == dir.size() || dir[pos] == '/') {
            const std::string sub = dir.substr(0, pos);
            if (::mkdir(sub.c_str(), 0755) != 0 && errno != EEXIST)
                return;
        }
    }
}

class CSessionSentinel {
  public:
    CSessionSentinel() noexcept {
        try {
            arm();
        } catch (...) {}
    }
    ~CSessionSentinel() {
        try {
            disarm();
        } catch (...) {}
    }

  private:
    std::string m_file, m_key, m_so;
    pid_t       m_pid = 0;

    void        arm() {
        const char* mode = std::getenv(SAFETY_ENV_PREFIX "_SENTINEL");
        if (!mode || !*mode)
            mode = std::getenv("HYPRBRO_SENTINEL");
        if (mode && !std::strcmp(mode, "off"))
            return;
        std::string comm;
        readSmallFile("/proc/self/comm", comm);
        comm = trim(comm);
        if (!(mode && !std::strcmp(mode, "force")) && comm != "Hyprland" && comm != "hyprland")
            return; // not a compositor process (e.g. a tool dlopen'ing us): stay out of the way

        std::string dir;
        if (const char* d = std::getenv(SAFETY_ENV_PREFIX "_STATE_DIR"); d && *d)
            dir = d;
        else if (const char* hs = std::getenv("HYPRBRO_STATE"); hs && *hs == '/')
            dir = hs;
        else if (const char* x = std::getenv("XDG_STATE_HOME"); x && *x == '/')
            dir = std::string(x) + "/" SAFETY_STATE_SUBDIR;
        else if (const char* h = std::getenv("HOME"); h && *h == '/')
            dir = std::string(h) + "/.local/state/" SAFETY_STATE_SUBDIR;
        else
            return;

        std::string boot, stat;
        readSmallFile("/proc/sys/kernel/random/boot_id", boot);
        boot = trim(boot);
        if (!readSmallFile("/proc/self/stat", stat))
            return;
        // field 22 (starttime); fields after the ")" that closes comm start at field 3
        const size_t rp = stat.rfind(')');
        if (rp == std::string::npos)
            return;
        std::vector<std::string> f;
        size_t                   p = rp + 1;
        while (p < stat.size() && f.size() < 21) {
            while (p < stat.size() && stat[p] == ' ')
                ++p;
            size_t e = stat.find(' ', p);
            if (e == std::string::npos)
                e = stat.size();
            if (e > p)
                f.push_back(stat.substr(p, e - p));
            p = e;
        }
        if (f.size() < 20 || boot.empty())
            return;
        const std::string starttime = trim(f[19]);

        Dl_info     info{};
        std::string soPath = "?";
        if (dladdr(reinterpret_cast<const void*>(&kBuildInfo), &info) && info.dli_fname)
            soPath = info.dli_fname;

        m_pid  = ::getpid();
        m_key  = boot + " " + std::to_string(m_pid) + " " + starttime;
        m_so   = soPath;
        m_file = dir + "/armed";
        mkdirs(dir);
        const std::string line = m_key + " " + std::to_string((long long)::time(nullptr)) + " " + soPath + "\n";
        const int         fd   = ::open(m_file.c_str(), O_WRONLY | O_APPEND | O_CREAT | O_CLOEXEC, 0644);
        if (fd < 0) {
            m_key.clear();
            return;
        }
        (void)!::write(fd, line.data(), line.size()); // single small O_APPEND write: atomic
        ::fsync(fd);
        ::close(fd);
    }

    void disarm() {
        if (m_key.empty() || ::getpid() != m_pid) // a forked child that calls exit() must not disarm the parent
            return;
        std::string content;
        if (!readSmallFile(m_file.c_str(), content))
            return;
        std::string kept;
        size_t      pos = 0;
        while (pos < content.size()) {
            size_t e = content.find('\n', pos);
            if (e == std::string::npos)
                e = content.size();
            const std::string line = content.substr(pos, e - pos);
            pos                    = e + 1;
            // our line = same process key AND our .so (other HyprBro plugins in this process keep theirs)
            if (line.empty() || (line.compare(0, m_key.size() + 1, m_key + " ") == 0 && line.size() >= m_so.size() &&
                                 line.compare(line.size() - m_so.size(), m_so.size(), m_so) == 0))
                continue;
            kept += line + "\n";
        }
        if (kept.empty()) {
            ::unlink(m_file.c_str());
            return;
        }
        const std::string tmp = m_file + ".tmp." + std::to_string(m_pid);
        const int         fd  = ::open(tmp.c_str(), O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0644);
        if (fd < 0)
            return;
        (void)!::write(fd, kept.data(), kept.size());
        ::fsync(fd);
        ::close(fd);
        if (::rename(tmp.c_str(), m_file.c_str()) != 0)
            ::unlink(tmp.c_str());
    }
};

CSessionSentinel g_sessionSentinel;

} // namespace
