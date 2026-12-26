#include "desk.hpp"
#include "camera.hpp"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>

#include <fcntl.h>
#include <sys/random.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <systemd/sd-bus.h>
#include <unistd.h>

namespace highfive {
    namespace {
        const Json NOTHING;

        std::string from(const char* name, const std::string& otherwise) {
            const char* v = std::getenv(name);
            return v && *v ? v : otherwise;
        }

        void space(std::string_view& t) {
            while (!t.empty() && std::isspace((unsigned char)t.front()))
                t.remove_prefix(1);
        }

        long long wall() { // milliseconds, the shell's clock
            timespec t;
            clock_gettime(CLOCK_REALTIME, &t);
            return t.tv_sec * 1000LL + t.tv_nsec / 1000000;
        }

        std::string talk(const std::string& path, const std::string& request, bool finish, size_t limit) {
            std::string answer;
            sockaddr_un to{};
            to.sun_family = AF_UNIX;
            if (path.empty() || path.size() >= sizeof(to.sun_path))
                return answer;
            std::strcpy(to.sun_path, path.c_str());
            const int     s = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
            const timeval patience{0, 60000};
            setsockopt(s, SOL_SOCKET, SO_RCVTIMEO, &patience, sizeof(patience));
            setsockopt(s, SOL_SOCKET, SO_SNDTIMEO, &patience, sizeof(patience));
            if (connect(s, (sockaddr*)&to, sizeof(to)) == 0 && send(s, request.data(), request.size(), MSG_NOSIGNAL) == (ssize_t)request.size()) {
                if (finish)
                    shutdown(s, SHUT_WR);
                char    part[8192];
                ssize_t n;
                while (answer.size() < limit && (n = recv(s, part, sizeof(part), 0)) > 0)
                    answer.append(part, n);
            }
            close(s);
            return answer;
        }
    }

    std::string readFile(const std::string& path, size_t limit) {
        std::string   text(limit, 0);
        std::ifstream in(path, std::ios::binary);
        in.read(text.data(), (std::streamsize)limit);
        text.resize((size_t)std::max<std::streamsize>(in.gcount(), 0));
        return text;
    }

    Json Json::read(std::string_view& t) {
        space(t);
        if (t.empty())
            return {};
        const char c = t.front();
        if (c == '{' || c == '[') {
            t.remove_prefix(1);
            std::map<std::string, Json> named;
            std::vector<Json>           listed;
            for (;;) {
                space(t);
                if (t.empty())
                    return {};
                if (t.front() == ',') {
                    t.remove_prefix(1);
                    continue;
                }
                if (t.front() == '}' || t.front() == ']') {
                    t.remove_prefix(1);
                    if (c == '{')
                        return {named};
                    return {listed};
                }
                const size_t before = t.size();
                Json         v      = read(t);
                if (c == '{') {
                    space(t);
                    if (t.empty() || t.front() != ':')
                        return {};
                    t.remove_prefix(1);
                    named[v.words()] = read(t);
                } else
                    listed.push_back(std::move(v));
                if (t.size() == before)
                    return {};
            }
        }
        if (c == '"') {
            std::string s;
            for (t.remove_prefix(1); !t.empty() && t.front() != '"'; t.remove_prefix(1)) {
                if (t.front() == '\\' && t.size() > 1)
                    t.remove_prefix(1); // names of displays and keys hold nothing that needs more
                s += t.front();
            }
            if (!t.empty())
                t.remove_prefix(1);
            return {s};
        }
        size_t n = 0;
        while (n < t.size() && (std::isalnum((unsigned char)t[n]) || std::strchr("+-.", t[n])))
            ++n;
        const std::string word(t.substr(0, n));
        t.remove_prefix(n);
        if (word == "true" || word == "false")
            return {word == "true"};
        char*        end   = nullptr;
        const double value = std::strtod(word.c_str(), &end);
        if (word.empty() || *end || !std::isfinite(value))
            return {};
        return {value};
    }

    const Json& Json::operator[](const std::string& key) const {
        if (const auto* m = std::get_if<std::map<std::string, Json>>(&is))
            if (const auto at = m->find(key); at != m->end())
                return at->second;
        return NOTHING;
    }
    const Json& Json::operator[](size_t i) const {
        const auto* v = std::get_if<std::vector<Json>>(&is);
        return v && i < v->size() ? (*v)[i] : NOTHING;
    }
    size_t Json::size() const {
        const auto* v = std::get_if<std::vector<Json>>(&is);
        return v ? v->size() : 0;
    }

    // ------------------------------------------------------------------------------------------ the session

    namespace {
        constexpr auto LOGIN = "org.freedesktop.login1", MANAGER = "org.freedesktop.login1.Manager", SESSION = "org.freedesktop.login1.Session",
                       MANAGER_AT = "/org/freedesktop/login1";
        constexpr uint64_t PATIENCE = 400000; // microseconds
    }

    struct Mail { // what the login service sends
        static int locked(sd_bus_message*, void* desk, sd_bus_error*) {
            ((Desk*)desk)->m_locked = true;
            return 0;
        }
        static int asleep(sd_bus_message* m, void* desk, sd_bus_error*) {
            int going = 1;
            sd_bus_message_read(m, "b", &going);
            ((Desk*)desk)->m_asleep = going;
            return 0;
        }
        static int changed(sd_bus_message*, void* desk, sd_bus_error*) {
            ((Desk*)desk)->session();
            return 0;
        }
    };

    Desk::Desk() {
        const std::string home = from("HOME", "/nowhere");
        runtime                = from("XDG_RUNTIME_DIR", "/nowhere");
        state                  = from("HYPRBRO_STATE", from("XDG_STATE_HOME", home + "/.local/state") + "/hyprbro");
        const std::string name = from("HYPRLAND_INSTANCE_SIGNATURE", "");
        if (!name.empty() && name.find('/') == std::string::npos && name != "." && name != "..") {
            m_compositor              = runtime + "/hypr/" + name + "/.socket.sock";
            const std::string about   = readFile(runtime + "/hypr/" + name + "/hyprland.lock", 256);
            const size_t      line    = about.find('\n');
            std::string       display = line == std::string::npos ? "" : about.substr(line + 1, about.find('\n', line + 1) - line - 1);
            m_owner                   = std::atoi(about.c_str());
            if (!display.empty() && display.find('/') == std::string::npos)
                m_shell = runtime + "/noctalia-" + display + ".sock";
        }
        if (sd_bus_open_system(&m_bus) < 0) {
            m_bus = nullptr; // then it stays locked as far as this is concerned
            return;
        }
        sd_bus_set_method_call_timeout(m_bus, PATIENCE);
        sd_bus_message* reply = nullptr;
        const char*     path  = nullptr;
        if (sd_bus_call_method(m_bus, LOGIN, MANAGER_AT, MANAGER, "GetSessionByPID", nullptr, &reply, "u", (uint32_t)m_owner) >= 0 && sd_bus_message_read(reply, "o", &path) >= 0)
            m_session = path;
        sd_bus_message_unref(reply);
        if (m_session.empty()) { // the compositor can live in the user manager's group
            reply                  = nullptr;
            const char*       id   = nullptr;
            const std::string user = std::string(MANAGER_AT) + "/user/_" + std::to_string(getuid());
            if (sd_bus_get_property(m_bus, LOGIN, user.c_str(), "org.freedesktop.login1.User", "Display", nullptr, &reply, "(so)") >= 0 && sd_bus_message_read(reply, "(so)", &id, &path) >= 0)
                m_session = path;
            sd_bus_message_unref(reply);
        }
        if (m_session.size() < 2)
            return;
        // Listening starts before asking, so nothing falls between the two.
        sd_bus_match_signal(m_bus, nullptr, LOGIN, m_session.c_str(), SESSION, "Lock", Mail::locked, this);
        sd_bus_match_signal(m_bus, nullptr, LOGIN, m_session.c_str(), "org.freedesktop.DBus.Properties", "PropertiesChanged", Mail::changed, this);
        sd_bus_match_signal(m_bus, nullptr, LOGIN, MANAGER_AT, MANAGER, "PrepareForSleep", Mail::asleep, this);
        int going = 1;
        m_asleep  = sd_bus_get_property_trivial(m_bus, LOGIN, MANAGER_AT, MANAGER, "PreparingForSleep", nullptr, 'b', &going) < 0 || going;
        session();
    }

    Desk::~Desk() {
        sd_bus_flush_close_unref(m_bus);
    }

    void Desk::session() {
        const auto ask = [&](const char* what, bool otherwise) {
            int value = 0;
            return sd_bus_get_property_trivial(m_bus, LOGIN, m_session.c_str(), SESSION, what, nullptr, 'b', &value) < 0 ? otherwise : value != 0;
        };
        m_locked = ask("LockedHint", true);
        m_away   = !ask("Active", false) || ask("Remote", true);
    }

    int Desk::busFd() const {
        return m_bus ? sd_bus_get_fd(m_bus) : -1;
    }

    void Desk::busNews() {
        int r = 0;
        while (m_bus && (r = sd_bus_process(m_bus, nullptr)) > 0) {}
        if (r < 0)
            m_locked = true; // nobody left to tell us
    }

    std::string Desk::refusal() {
        busNews();
        if (std::filesystem::exists(state + "/bailed"))
            return "BrOS is bailed.";
        if (m_locked)
            return "The screen is locked.";
        if (m_asleep)
            return "The PC is going to sleep.";
        if (m_away)
            return "Somebody else is using this PC.";
        const std::string text = readFile(state + "/send-desktop.json");
        std::string_view  rest = text;
        const Json        send = Json::read(rest);
        if (!send["game"].no())
            return "A game is running.";
        if (send["level"].words() == "locked-in")
            return "Locked In is on.";
        return {};
    }

    std::string Desk::compositor(const std::string& request, size_t limit) const {
        return talk(m_compositor, request, false, limit);
    }

    std::string Desk::shell(const std::string& request, size_t limit) const {
        return talk(m_shell, request, true, limit);
    }

    bool Desk::barVisible(const std::string& output) const {
        std::string      text  = shell("status");
        std::string_view rest  = text;
        const Json       about = Json::read(rest);
        if (!about["barVisible"].yes() || !about["locked"].no())
            return false;
        text             = compositor("[[BATCH]]j/activeworkspace;j/monitors");
        rest             = text;
        const Json space = Json::read(rest), displays = Json::read(rest);
        if (!space["hasfullscreen"].no())
            return false;
        for (size_t i = 0; i < displays.size(); ++i) {
            const Json& d = displays[i];
            if (d["name"].words() == output && d["focused"].yes() && d["dpmsStatus"].yes())
                return d["reserved"][1].number() >= 16; // the bar's own row
        }
        return false;
    }

    // --------------------------------------------------------------------------------------------- the sign

    Sign::Sign(Desk& desk, const char* what) : m_desk(desk), m_what(what) {
        unsigned char r[16] = {};
        char          hex[3];
        if (getrandom(r, sizeof(r), 0) != sizeof(r))
            return;
        for (unsigned char c : r) {
            std::snprintf(hex, sizeof(hex), "%02x", c);
            m_word += hex;
        }
    }

    Sign::~Sign() {
        if (readFile(request(), 200).starts_with(m_word + " "))
            unlink(request().c_str());
        notify();
    }

    void Sign::notify() const {
        m_desk.shell("plugin hyprbro/topshelf:hands all refresh");
    }

    bool Sign::shown() {
        const double now = seconds();
        if (m_word.empty())
            return false;
        if (now - m_asked > 0.25 || !m_asked) { // the shell honors a request for 800 ms
            const std::string next = request() + "." + m_word;
            {
                const int   f    = open(next.c_str(), O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
                std::string line = m_word + " " + std::to_string(wall()) + " " + m_what;
                const bool  put  = f >= 0 && write(f, line.data(), line.size()) == (ssize_t)line.size();
                if (f >= 0)
                    close(f);
                if (!put || rename(next.c_str(), request().c_str()) != 0) {
                    unlink(next.c_str());
                    return false;
                }
            }
            m_asked = now;
        }
        char      word[64] = "", output[80] = "";
        long long stamp    = 0;
        // The shell rewrites this file in place, so it can be caught empty. The last frame's own time decides then.
        if (std::sscanf(readFile(frame(), 200).c_str(), "%63s %lld %79s", word, &stamp, output) == 3 && word == m_word) {
            m_stamp  = stamp;
            m_output = output;
        }
        const long long age = wall() - m_stamp;
        if (!m_output.empty() && age >= 0 && age < 800)
            return m_desk.barVisible(m_output);
        if (now - m_nudged > 1) { // the bar sleeps until somebody says there is something to show
            m_nudged = now;
            notify();
        }
        return false;
    }
}
