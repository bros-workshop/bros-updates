// SPDX-License-Identifier: MIT
// What a living wallpaper hears: the watcher's lines on standard input, and the pointer while it moves.
#pragma once
#include <algorithm>
#include <cerrno>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fcntl.h>
#include <string>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>
#include <utility>
#include <vector>

struct DesktopEvent {
    enum Kind { Opened, Closed, Covered } kind;
    double x, y, w, h;  // logical pixels from this screen's top left corner
};

// rain/watch.py writes one line per event: "screen LEFT TOP", "open X Y W H", "close X Y W H" or "covered".
struct DesktopEvents {
    int fd = -1;
    double left = 0, top = 0;  // where this screen lies on the desktop
    std::string partial;
    std::vector<DesktopEvent> heard;

    void listen(int from) {
        fd = from;
        fcntl(fd, F_SETFL, fcntl(fd, F_GETFL) | O_NONBLOCK);
        read();
    }
    void read() {
        char block[4096];
        ssize_t n;
        while ((n = ::read(fd, block, sizeof block)) > 0)
            partial.append(block, size_t(n));
        if (n == 0 || (n < 0 && errno != EAGAIN && errno != EINTR))
            fd = -1;  // nobody will write again; poll() skips a negative descriptor
        size_t end;
        while ((end = partial.find('\n')) != std::string::npos) {
            line(partial.substr(0, end));
            partial.erase(0, end + 1);
        }
    }
    void line(const std::string &s) {
        char word[16];
        double x = 0, y = 0, w = 0, h = 0;
        const int n = std::sscanf(s.c_str(), "%15s %lf %lf %lf %lf", word, &x, &y, &w, &h);
        if (n == 3 && !strcmp(word, "screen"))
            left = x, top = y;
        else if (n == 5 && !strcmp(word, "open"))
            heard.push_back({DesktopEvent::Opened, x, y, w, h});
        else if (n == 5 && !strcmp(word, "close"))
            heard.push_back({DesktopEvent::Closed, x, y, w, h});
        else if (n == 1 && !strcmp(word, "covered"))
            heard.push_back({DesktopEvent::Covered, 0, 0, 0, 0});
    }
    std::vector<DesktopEvent> take() { return std::exchange(heard, {}); }
};

// The mouse effect in use, as bro mouse wrote it down for cursor-fluid (fluid/EFFECTS.md). The plasma needs no file.
inline std::string mouseEffect() {
    const char *config = getenv("XDG_CONFIG_HOME"), *home = getenv("HOME");
    const std::string path = (config && *config ? std::string(config) : std::string(home ? home : ".") + "/.config") + "/cursor-fluid/config.effect";
    char text[4096], name[32];
    const int fd = open(path.c_str(), O_RDONLY | O_CLOEXEC);
    const ssize_t n = fd < 0 ? 0 : ::read(fd, text, sizeof text - 1);
    if (fd >= 0)
        close(fd);
    text[std::max<ssize_t>(0, n)] = 0;
    const char *line = strstr(text, "\neffect = ");
    return line && std::sscanf(line, "\neffect = %31[a-z0-9-]", name) == 1 ? name : "plasma";
}

// Asks Hyprland where the pointer is, 15 times a second while it moves and never while nobody touches anything.
struct PointerWatch {
    using Clock = std::chrono::steady_clock;
    bool awake = true, last = false;
    double x = -1, y = -1;
    std::chrono::milliseconds wait{66};
    Clock::time_point due{};

    void wake() { awake = true, wait = std::chrono::milliseconds(66), due = {}; }
    void rest() { awake = false, last = true, due = {}; }  // one more look: where it came to rest
    int next() const {
        if (!awake && !last)
            return -1;
        return std::max(0, int(std::chrono::duration_cast<std::chrono::milliseconds>(due - Clock::now()).count()) + 1);
    }
    bool moved(double &toX, double &toY) {
        if ((!awake && !last) || Clock::now() < due)
            return false;
        last = false;
        double nx, ny;
        const bool known = ask(nx, ny), changed = known && (nx != x || ny != y);
        // Typing is input too. Look less and less often until the pointer itself moves.
        wait = changed ? std::chrono::milliseconds(66) : std::min(wait * 2, std::chrono::milliseconds(1000));
        due = Clock::now() + wait;
        if (changed)
            toX = x = nx, toY = y = ny;
        return changed;
    }

  private:
    static bool ask(double &x, double &y) {
        const char *run = getenv("XDG_RUNTIME_DIR"), *instance = getenv("HYPRLAND_INSTANCE_SIGNATURE");
        sockaddr_un at{};
        at.sun_family = AF_UNIX;
        if (!run || !instance || size_t(snprintf(at.sun_path, sizeof at.sun_path, "%s/hypr/%s/.socket.sock", run, instance)) >= sizeof at.sun_path)
            return false;
        const int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
        const timeval patience{0, 200000};
        char said[64] = {};
        bool ok = false;
        if (fd >= 0) {
            setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &patience, sizeof patience);
            ok = connect(fd, reinterpret_cast<sockaddr *>(&at), sizeof at) == 0 && write(fd, "cursorpos", 9) == 9 &&
                 ::read(fd, said, sizeof said - 1) > 0 && std::sscanf(said, "%lf, %lf", &x, &y) == 2;
            close(fd);
        }
        return ok;
    }
};
