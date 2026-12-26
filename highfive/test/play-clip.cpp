// Stands in for a camera: draws a clip, then plays it into a pipe whenever somebody opens the other end.
//
//   play-clip CLIP SEED PIPE     CLIP: empty, palm, slow (a swipe that slows down and goes on for a second and a half),
//                                or one of the clips in paths.cpp (right, left, twice, short, and back, lost, wave ...)
//
// Prints "drawn", then "on TIME" and "off TIME" as the other end opens and closes, which is when a camera light would go
// on and off. The last picture repeats for as long as somebody watches.
#include "pretend.hpp"

#include <cerrno>
#include <csignal>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <thread>

#include <fcntl.h>
#include <unistd.h>

namespace {
    constexpr int W = 320, H = 240;

    double now() {
        timespec t;
        clock_gettime(CLOCK_MONOTONIC, &t);
        return t.tv_sec + t.tv_nsec * 1e-9;
    }

    bool put(int f, const void* data, size_t n) {
        for (const char* p = (const char*)data; n;) {
            const ssize_t w = write(f, p, n);
            if (w <= 0)
                return false;
            p += w;
            n -= w;
        }
        return true;
    }
}

int main(int argc, char** argv) {
    if (argc != 4)
        return 64;
    signal(SIGPIPE, SIG_IGN);
    const std::string name = argv[1];
    const unsigned    seed = std::strtoul(argv[2], nullptr, 10);
    std::vector<pretend::Pose> poses;
    pretend::Pose              still;
    still.x     = 0.10;
    still.shown = name != "empty";
    if (name == "empty")
        poses = {still};
    else if (name == "palm") {
        pretend::Pose away = still;
        away.shown         = false;
        poses              = std::vector(20, away);
        poses.push_back(still);
    } else if (name == "slow") {
        still.x = 0.24;
        poses   = std::vector(16, still);
        for (int i = 1; i <= 60; ++i) {
            still.x -= (i < 6 ? 0.9 : 0.22) / 30;
            poses.push_back(still);
        }
    } else
        for (const auto& group : {pretend::deliberate(seed), pretend::undone(seed), pretend::everyday(seed)})
            for (const auto& c : group)
                if (poses.empty() && c.name == name)
                    for (double t = 0; t < c.seconds; t += 1 / 30.0)
                        poses.push_back(c.at(t));
    if (poses.empty())
        return 64;
    std::vector<pretend::Picture> pictures(poses.size());
    pretend::Look                 look;
    look.seed    = seed;
    look.threads = 1;
    std::vector<std::thread> hands;
    for (int k = 0; k < 2; ++k)
        hands.emplace_back([&, k] {
            for (size_t i = k; i < poses.size(); i += 2)
                if (i == 0 || std::memcmp(&poses[i], &poses[i - 1], sizeof(poses[i])) != 0)
                    pictures[i] = pretend::draw(poses[i], look, W, H);
        });
    for (auto& h : hands)
        h.join();
    for (size_t i = 1; i < pictures.size(); ++i)
        if (pictures[i].rgb.empty())
            pictures[i] = pictures[i - 1];
    std::puts("drawn");
    std::fflush(stdout);
    for (;;) {
        const int f = open(argv[3], O_WRONLY); // waits for somebody to look
        if (f < 0)
            return 1;
        std::printf("on %.3f\n", now());
        std::fflush(stdout);
        bool good = dprintf(f, "HIGHFIVE %d %d 30\n", W, H) > 0;
        for (size_t i = 0; good; i = std::min(i + 1, pictures.size() - 1))
            good = put(f, pictures[i].rgb.data(), pictures[i].rgb.size());
        close(f);
        std::printf("off %.3f\n", now());
        std::fflush(stdout);
    }
}
