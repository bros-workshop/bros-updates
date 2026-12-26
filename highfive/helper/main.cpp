// highfive stop | turn     watches for a hand, then exits
//
//   stop   Big Bro starts this while he talks. An open palm prints "stop". Closing its input ends it.
//   turn   Kickflip's hand mode. A whole hand swipes sideways and the cube goes with it. A minute without a hand ends it.
//
//   --models DIR     palm.net and marks.net (default: beside this program)
//   --patience SEC   how long hand mode waits for an open hand (default 60)
//   --reach CM       how far a hand swipes for one side of the cube (default 18)
//   --pretend FILE   pictures from a file or a pipe instead of a camera
//
// This is the only program in BrOS that opens a camera, and it does so in one place, below. By then the desktop is
// unlocked and awake, and Top Shelf has drawn the sign. It stops as soon as one of those ends, when another program opens
// the camera, or when the sign is clicked. Pictures stay in memory: the kernel refuses it any network.
#include "../engine/gestures.hpp"
#include "camera.hpp"
#include "desk.hpp"

#include <algorithm>
#include <cerrno>
#include <csignal>
#include <cstddef>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <filesystem>

#include <fcntl.h>
#include <linux/audit.h>
#include <linux/filter.h>
#include <linux/seccomp.h>
#include <poll.h>
#include <sys/file.h>
#include <sys/inotify.h>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <sys/signalfd.h>
#include <sys/socket.h>
#include <sys/syscall.h>
#include <systemd/sd-daemon.h>
#include <unistd.h>

using namespace highfive;

namespace {
    constexpr double SIGN_WAIT = 3, SIGN_LOST = 0.7;  // seconds for the bar to draw the sign, and to miss it
    constexpr double PICTURE_WAIT = 4;                // a camera that sends nothing this long is not working

    // No picture leaves this process: no crash file, no debugger, and only sockets that stay on this PC.
    bool sealed() {
        const rlimit none{0, 0};
        sock_filter  rules[] = {
            BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(seccomp_data, arch)),
            BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, AUDIT_ARCH_X86_64, 1, 0),
            BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_KILL_PROCESS),
            BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(seccomp_data, nr)),
            BPF_JUMP(BPF_JMP | BPF_JGE | BPF_K, 0x40000000, 4, 0), // the other way to number the calls
            BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, SYS_io_uring_setup, 3, 0),
            BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, SYS_socket, 0, 3),
            BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(seccomp_data, args[0])),
            BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, AF_UNIX, 1, 0),
            BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ERRNO | EACCES),
            BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW),
        };
        const sock_fprog all{sizeof(rules) / sizeof(*rules), rules};
        return setrlimit(RLIMIT_CORE, &none) == 0 && prctl(PR_SET_DUMPABLE, 0) == 0 && prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) == 0 &&
            prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, &all) == 0 && socket(AF_INET, SOCK_STREAM, 0) < 0;
    }

    void say(const char* line) {
        std::puts(line);
        std::fflush(stdout);
    }

    class Helper {
      public:
        Helper(bool turn, double reach, double patience, std::unique_ptr<Camera> camera) : m_turn(turn), m_reach(reach), m_patience(patience), m_camera(std::move(camera)) {}

        // Runs until there is a reason not to. Returns that reason.
        std::string run(const std::string& models) {
            m_news = inotify_init1(IN_NONBLOCK | IN_CLOEXEC);
            sigset_t end;
            sigemptyset(&end);
            sigaddset(&end, SIGTERM);
            sigaddset(&end, SIGINT);
            sigaddset(&end, SIGHUP);
            sigprocmask(SIG_BLOCK, &end, nullptr);
            m_end = signalfd(-1, &end, SFD_NONBLOCK | SFD_CLOEXEC);
            std::string why = m_desk.refusal();
            if (!why.empty())
                return why;
            m_off = watch("bro-hands-off", false);
            if (m_turn)
                poke("bro-hands-wanted"); // Big Bro lends it
            else
                m_wanted = watch("bro-hands-wanted", false);
            const int turn = open(at("bro-hands.lock").c_str(), O_RDWR | O_CREAT | O_CLOEXEC, 0600);
            for (int tries = 0; flock(turn, LOCK_EX | LOCK_NB) != 0; ++tries) {
                if (!m_turn)
                    return borrow(turn);
                if (tries == 15)
                    return "Hands are already on.";
                usleep(100000);
            }
            auto tracker = Tracker::open(models, 1, why);
            if (!tracker)
                return why;
            {
                Sign sign(m_desk, m_turn ? "turn" : "stop");
                why = watchHands(*tracker, sign);
                m_camera->close(); // always before the sign goes
            }
            return why;
        }

      private:
        std::string at(const char* name) const { return m_desk.runtime + "/" + name; }

        void poke(const char* name) const {
            const int f = open(at(name).c_str(), O_WRONLY | O_CREAT | O_CLOEXEC, 0600);
            if (f >= 0 && write(f, "1", 1) == 1)
                close(f);
        }

        int watch(const char* name, bool device) {
            const std::string path = device ? name : at(name);
            if (!device) // made if missing, and only read: closing a file opened for writing would be news to the others
                close(open(path.c_str(), O_RDONLY | O_CREAT | O_CLOEXEC, 0600));
            return inotify_add_watch(m_news, path.c_str(), device ? IN_OPEN | IN_DELETE_SELF : IN_CLOSE_WRITE | IN_MODIFY | IN_DELETE_SELF);
        }

        // Waits for news or a picture. Empty while everything may go on.
        std::string wait(int ms) {
            pollfd p[] = {{m_camera->fd(), POLLIN, 0}, {m_news, POLLIN, 0}, {m_end, POLLIN, 0}, {m_desk.busFd(), POLLIN, 0}, {m_turn ? -1 : STDIN_FILENO, POLLIN, 0}};
            poll(p, 5, ms);
            m_picture = p[0].revents != 0;
            if (p[2].revents)
                return "Stopped.";
            char some[64];
            if (p[4].revents && read(STDIN_FILENO, some, sizeof(some)) <= 0)
                return "Done.";
            if (p[1].revents) {
                alignas(inotify_event) char many[4096];
                for (ssize_t n; (n = read(m_news, many, sizeof(many))) > 0;)
                    for (char* e = many; e < many + n; e += sizeof(inotify_event) + ((inotify_event*)e)->len) {
                        const int from = ((inotify_event*)e)->wd;
                        if (from == m_off)
                            return "You turned it off.";
                        if (from == m_device)
                            return "Another app wants the camera.";
                        if (from == m_wanted)
                            return "Kickflip wants the camera.";
                        m_shown |= from == m_show;
                    }
            }
            const double now = seconds();
            if (p[3].revents || now - m_checked > 1) {
                m_checked = now;
                return m_desk.refusal();
            }
            return {};
        }

        // Hand mode has the camera already. Its open palms count for Big Bro too, for as long as it lasts.
        std::string borrow(int turn) {
            m_show = watch("bro-hands-show", false);
            for (;;) {
                if (const std::string why = wait(500); !why.empty())
                    return why;
                if (m_shown) {
                    say("stop");
                    return "Done.";
                }
                if (flock(turn, LOCK_EX | LOCK_NB) == 0)
                    return "Hand mode ended.";
            }
        }

        std::string watchHands(Tracker& tracker, Sign& sign) {
            std::string why;
            const double from = seconds();
            for (double seen = 0; !sign.shown();) {
                seen = seconds() - from;
                if (seen > SIGN_WAIT)
                    return "Top Shelf is out of sight, so the camera stays off.";
                if (why = wait(60); !why.empty())
                    return why;
            }
            if (why = m_desk.refusal(); !why.empty())
                return why;
            if (!m_camera->open(why, [&](const std::string& node) { m_device = watch(node.c_str(), true); })) // the one place
                return why;
            say("on");
            sd_notify(0, "READY=1\nSTATUS=on");

            Gestures gestures(m_reach);
            double   lastPicture = seconds(), lastLook = 0, lastSign = lastPicture, askedSign = 0, lastPalm = lastPicture;
            for (;;) {
                if (why = wait(120); !why.empty())
                    break;
                const double now = seconds();
                if (now - askedSign > 0.2) {
                    askedSign = now;
                    if (sign.shown())
                        lastSign = now;
                    else if (now - lastSign > SIGN_LOST) {
                        why = "Top Shelf is out of sight, so the camera went off.";
                        break;
                    }
                }
                if (m_turn && now - lastPalm > m_patience) {
                    why = "Nobody raised a hand.";
                    break;
                }
                if (now - lastPicture > PICTURE_WAIT) {
                    why = "The camera sent no pictures.";
                    break;
                }
                if (!m_picture)
                    continue;
                Frame  f{};
                double taken = 0;
                const auto got = m_camera->next(f, taken);
                if (got == Camera::ENDED) {
                    why = "The camera went away.";
                    break;
                }
                if (got == Camera::NOTHING)
                    continue;
                lastPicture = now;
                if (taken - lastLook < gestures.every() / 30.0 - 0.012)
                    continue;
                lastLook        = taken;
                const Event e   = gestures.see(tracker.look(f), taken);
                if (gestures.raised())
                    lastPalm = now;
                if (e.kind == Event::SHOW) {
                    poke("bro-hands-show");
                    if (!m_turn) {
                        say("stop");
                        why = "Done.";
                        break;
                    }
                }
                if (m_turn)
                    tell(e, taken);
            }
            m_camera->close();
            tracker.wipe();
            if (m_turn)
                tell(gestures.stop(), seconds());
            return why;
        }

        // Kickflip gets how far the hand has turned the cube, to the person's right, and when the picture was taken.
        void tell(const Event& e, double taken) {
            // A desktop that is busy for a moment answers late, and that is no reason to let go. Only a plain "no" is.
            const auto send = [&](const std::string& what) { return m_desk.compositor("/kickflip hand " + what, 256); };
            char       words[64];
            switch (e.kind) {
                case Event::PICK:
                    std::snprintf(words, sizeof(words), "pick %.4f", taken);
                    m_holds = send(words).starts_with("ok");
                    break;
                case Event::MOVE:
                    std::snprintf(words, sizeof(words), "move %.4f %.4f", taken, e.side);
                    if (m_holds)
                        m_holds = !send(words).starts_with("no"); // a key or the touchpad can take the cube over
                    break;
                case Event::DROP:
                    std::snprintf(words, sizeof(words), "drop %.4f %.4f", taken, e.side);
                    if (m_holds)
                        send(words);
                    m_holds = false;
                    break;
                case Event::CANCEL:
                    if (m_holds)
                        send("cancel");
                    m_holds = false;
                    break;
                default: break;
            }
        }

        const bool              m_turn;
        const double            m_reach, m_patience;
        Desk                    m_desk;
        std::unique_ptr<Camera> m_camera;
        int                     m_news = -1, m_end = -1, m_off = -2, m_wanted = -2, m_device = -2, m_show = -2;
        bool                    m_picture = false, m_shown = false, m_holds = false;
        double                  m_checked = 0;
    };
}

int main(int argc, char** argv) {
    const std::string what   = argc > 1 ? argv[1] : "";
    std::string       models = std::filesystem::path("/proc/self/exe").string(), pretend;
    std::error_code   none;
    models       = std::filesystem::read_symlink(models, none).parent_path().string();
    double reach = 18, patience = 60;
    for (int i = 2; i + 1 < argc; i += 2) {
        const std::string name = argv[i];
        if (name == "--models")
            models = argv[i + 1];
        else if (name == "--pretend")
            pretend = argv[i + 1];
        else if (name == "--reach")
            reach = std::clamp(std::atof(argv[i + 1]), 13.0, 40.0);
        else if (name == "--patience")
            patience = std::clamp(std::atof(argv[i + 1]), 1.0, 60.0);
        else
            return 64;
    }
    if (what != "stop" && what != "turn") {
        std::fputs("usage: highfive stop|turn [--models DIR] [--reach CM] [--patience SEC] [--pretend FILE]\n", stderr);
        return 64;
    }
    if (!sealed()) {
        std::puts("off High Five could not shut itself in.");
        return 1;
    }
    if (what == "stop")
        prctl(PR_SET_PDEATHSIG, SIGTERM); // never outlives the voice it listens for
    Calls             calls;
    Helper            helper(what == "turn", reach, patience, pretend.empty() ? realCamera(calls) : pretendCamera(pretend));
    const std::string why = helper.run(models);
    sd_notifyf(0, "STATUS=off %s", why.c_str());
    say(("off " + why).c_str());
    return 0;
}
