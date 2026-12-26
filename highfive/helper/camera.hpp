// Where pictures come from. The helper only ever talks to this, so tests never need a camera.
#pragma once

#include "../engine/hands.hpp"

#include <functional>
#include <memory>
#include <string>
#include <vector>

#include <sys/types.h>

namespace highfive {

    class Camera {
      public:
        enum Got { PICTURE, NOTHING, ENDED };
        virtual ~Camera() = default;
        // Turns it on. `why` says in plain words what went wrong. `ours` hears the device file's name as soon as that is open,
        // before the camera is asked for anything: from then on, another program opening it is news.
        using Ours = std::function<void(const std::string& node)>;
        virtual bool        open(std::string& why, const Ours& ours = [](const std::string&) {}) = 0;
        // Readable when a picture is waiting.
        virtual int         fd() const = 0;
        // The newest picture and when it was taken, in seconds. It stays valid until the next call or close().
        virtual Got         next(Frame& f, double& taken) = 0;
        virtual void        close() = 0;
    };

    // The system calls a camera needs. Tests put a drawn one behind them.
    struct Calls {
        virtual ~Calls() = default;
        virtual int   open(const char* path);
        virtual int   close(int fd);
        virtual int   ask(int fd, unsigned long what, void* data); // ioctl
        virtual void* map(size_t size, int fd, off_t at);
        virtual void  unmap(void* at, size_t size);
    };

    // The first ordinary camera this PC has. `list` is where the system names them; reading it opens no camera.
    std::unique_ptr<Camera> realCamera(Calls& calls, std::string list = "/sys/class/video4linux", std::string devices = "/dev/");

    // A file or a pipe: "HIGHFIVE width height pictures-a-second\n", then the pictures as RGB, played at their own speed.
    std::unique_ptr<Camera> pretendCamera(std::string path);

    double seconds(); // the monotonic clock
}
