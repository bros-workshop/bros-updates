// The camera reader against a camera made of code: what it asks for, in which order, and that it always lets go.
// Nothing here opens a device; every system call it would make lands in Fake.
#include "../helper/camera.hpp"

#include <cerrno>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <filesystem>
#include <fstream>
#include <map>
#include <set>

#include <linux/videodev2.h>
#include <sys/mman.h>

using namespace highfive;

namespace {
    int  bad = 0;
    void check(bool good, const char* what) {
        std::printf("%s %s\n", good ? "ok   " : "WRONG", what);
        bad += !good;
    }

    struct Fake : Calls {
        unsigned             format = V4L2_PIX_FMT_YUYV, does = V4L2_CAP_VIDEO_CAPTURE | V4L2_CAP_STREAMING;
        int                  busyAt = 0, fd = -1, opened = 0, running = 0, asked = 0; // busyAt: the call that finds another app there
        std::string          node;
        std::vector<uint8_t> memory[4];
        std::set<int>        mapped;
        std::deque<int>      with, ready; // buffers the camera has, and full ones
        size_t               size = 0;
        double               stamp = 0;
        bool                 gone = false, torn = false;

        int open(const char* path) override {
            ++opened;
            node = path;
            return fd = 40 + opened;
        }
        int close(int f) override {
            if (f != fd || running || !mapped.empty())
                check(false, "closed in the wrong order");
            fd = -1;
            return 0;
        }
        void* map(size_t n, int, off_t at) override {
            memory[at].assign(n, (uint8_t)(10 + at));
            mapped.insert((int)at);
            return memory[at].data();
        }
        void unmap(void* at, size_t) override {
            for (int i = 0; i < 4; ++i)
                if (memory[i].data() == at)
                    mapped.erase(i);
        }
        int no(int why) {
            errno = why;
            return -1;
        }
        int ask(int f, unsigned long what, void* data) override {
            ++asked;
            if (f != fd)
                return no(EBADF);
            if (gone)
                return no(ENODEV);
            if (busyAt && (int)what == busyAt)
                return no(EBUSY);
            auto* b = (v4l2_buffer*)data;
            switch (what) {
                case VIDIOC_QUERYCAP: {
                    auto* c         = (v4l2_capability*)data;
                    c->capabilities = does | V4L2_CAP_DEVICE_CAPS | V4L2_CAP_VIDEO_CAPTURE;
                    c->device_caps  = does;
                    return 0;
                }
                case VIDIOC_S_FMT: {
                    auto& p       = ((v4l2_format*)data)->fmt.pix;
                    p.pixelformat = format; // a driver answers with the nearest thing it has
                    p.width       = 640;
                    p.height      = 480;
                    p.bytesperline = format == V4L2_PIX_FMT_NV12 ? 672 : format == V4L2_PIX_FMT_YUYV ? 1280 : 0;
                    size           = format == V4L2_PIX_FMT_NV12 ? 672 * 480 * 3 / 2 : 1280 * 480;
                    return 0;
                }
                case VIDIOC_S_PARM: return no(EINVAL);
                case VIDIOC_REQBUFS: return ((v4l2_requestbuffers*)data)->count = 4, 0;
                case VIDIOC_QUERYBUF:
                    b->length   = size;
                    b->m.offset = b->index;
                    return 0;
                case VIDIOC_QBUF: with.push_back((int)b->index); return 0;
                case VIDIOC_DQBUF:
                    if (ready.empty())
                        return no(EAGAIN);
                    b->index     = ready.front();
                    b->bytesused = size;
                    b->flags     = torn ? V4L2_BUF_FLAG_ERROR : 0;
                    b->timestamp = {(long)stamp, (long)((stamp - (long)stamp) * 1e6)};
                    ready.pop_front();
                    return 0;
                case VIDIOC_STREAMON: running = 1; return 0;
                case VIDIOC_STREAMOFF: running = 0; return 0;
            }
            return no(ENOTTY);
        }
        void take(double when) {
            stamp = when;
            ready.push_back(with.front());
            with.pop_front();
        }
    };

    std::string list; // stands in for /sys/class/video4linux
    void        named(std::map<int, int> parts) {
        std::filesystem::remove_all(list);
        for (auto [n, part] : parts) {
            const auto at = list + "/video" + std::to_string(n);
            std::filesystem::create_directories(at);
            std::ofstream(at + "/index") << part << "\n";
        }
    }
}

int main() {
    char where[] = "/tmp/highfive-camera-XXXXXX";
    if (!mkdtemp(where))
        return 1;
    list = std::string(where) + "/list";
    std::string why;
    Frame       f{};
    double      taken = 0;

    std::filesystem::create_directories(list);
    {
        Fake fake;
        check(!realCamera(fake, list, "/pretend/")->open(why) && why == "This PC has no camera." && !fake.opened, "no camera: says so and opens nothing");
    }
    named({{1, 1}, {0, 0}, {2, 0}});
    for (unsigned format : {V4L2_PIX_FMT_YUYV, V4L2_PIX_FMT_NV12}) {
        Fake fake;
        fake.format = format;
        auto camera = realCamera(fake, list, "/pretend/");
        std::string told;
        check(camera->open(why, [&](const std::string& node) { told = fake.asked ? "" : node; }) && fake.running && fake.node == "/pretend/video0" && fake.opened == 1, "the first real camera opens and runs");
        check(told == fake.node, "its name is told before it is asked for anything");
        check(camera->next(f, taken) == Camera::NOTHING, "no picture yet");
        const double now = seconds();
        fake.take(now - 0.05);
        fake.take(now - 0.02);
        check(camera->next(f, taken) == Camera::PICTURE && f.data == fake.memory[1].data() && std::abs(taken - now + 0.02) < 1e-3, "the newest of two pictures, with its own time");
        check(f.w == 640 && f.h == 480 && f.kind == (format == V4L2_PIX_FMT_NV12 ? Frame::NV12 : Frame::YUYV) && f.stride == (format == V4L2_PIX_FMT_NV12 ? 672 : 1280), "its shape");
        check(fake.with.size() == 3, "the older one went straight back");
        fake.take(now + 5000);
        check(camera->next(f, taken) == Camera::PICTURE && std::abs(taken - seconds()) < 0.1, "a clock of its own is not believed");
        fake.torn = true;
        fake.take(now);
        check(camera->next(f, taken) == Camera::NOTHING && fake.with.size() == 4, "a torn picture is skipped");
        camera->close();
        check(!fake.running && fake.mapped.empty() && fake.fd < 0, "closing stops it, then lets go of everything");
    }
    for (int at : {(int)VIDIOC_S_FMT, (int)VIDIOC_REQBUFS, (int)VIDIOC_STREAMON}) {
        Fake fake;
        fake.busyAt = at;
        check(!realCamera(fake, list, "/pretend/")->open(why) && why == "Another app is using the camera." && fake.opened == 1 && fake.fd < 0 && fake.mapped.empty(), "another app has it: left alone, and no other camera is tried");
    }
    {
        Fake fake;
        fake.format = V4L2_PIX_FMT_MJPEG;
        check(!realCamera(fake, list, "/pretend/")->open(why) && why == "This camera sends no pictures High Five can read." && fake.opened == 2 && fake.fd < 0, "only packed pictures: says so");
        fake.does = V4L2_CAP_META_CAPTURE;
        check(!realCamera(fake, list, "/pretend/")->open(why) && fake.fd < 0, "not a camera at all");
    }
    {
        Fake fake;
        auto camera = realCamera(fake, list, "/pretend/");
        camera->open(why);
        fake.gone = true;
        check(camera->next(f, taken) == Camera::ENDED, "unplugged");
        fake.gone = false;
        camera.reset();
        check(fake.fd < 0 && fake.mapped.empty(), "forgetting it lets go too");
    }
    std::filesystem::remove_all(where);
    return bad != 0;
}
