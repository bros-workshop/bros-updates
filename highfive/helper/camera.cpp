#include "camera.hpp"

#include <algorithm>
#include <cerrno>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <ctime>
#include <filesystem>
#include <fstream>

#include <fcntl.h>
#include <linux/videodev2.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/timerfd.h>
#include <unistd.h>

namespace highfive {

    double seconds() {
        timespec t;
        clock_gettime(CLOCK_MONOTONIC, &t);
        return t.tv_sec + t.tv_nsec * 1e-9;
    }

    int   Calls::open(const char* path) { return ::open(path, O_RDWR | O_NONBLOCK | O_CLOEXEC); }
    int   Calls::close(int fd) { return ::close(fd); }
    void* Calls::map(size_t size, int fd, off_t at) { return mmap(nullptr, size, PROT_READ, MAP_SHARED, fd, at); }
    void  Calls::unmap(void* at, size_t size) { munmap(at, size); }
    int   Calls::ask(int fd, unsigned long what, void* data) {
        int r;
        do
            r = ioctl(fd, what, data);
        while (r < 0 && errno == EINTR);
        return r;
    }

    namespace {
        constexpr int WIDTH = 640, HEIGHT = 480, WAITING = 4;

        class Real : public Camera {
          public:
            Real(Calls& calls, std::string list, std::string devices) : m_calls(calls), m_list(std::move(list)), m_devices(std::move(devices)) {}
            ~Real() override { close(); }

            bool open(std::string& why, const Ours& ours) override {
                std::vector<int>                    numbers;
                std::error_code                     none;
                for (const auto& entry : std::filesystem::directory_iterator(m_list, none)) {
                    const auto name = entry.path().filename().string();
                    int        n = -1, part = 1;
                    std::ifstream(entry.path() / "index") >> part; // a camera's later parts carry no pictures
                    if (std::sscanf(name.c_str(), "video%d", &n) == 1 && part == 0)
                        numbers.push_back(n);
                }
                std::ranges::sort(numbers);
                why = numbers.empty() ? "This PC has no camera." : "This camera sends no pictures High Five can read.";
                for (int n : numbers) {
                    const auto node = m_devices + "video" + std::to_string(n);
                    m_fd            = m_calls.open(node.c_str());
                    if (m_fd < 0) {
                        why = errno == EBUSY ? "Another app is using the camera." : "The camera did not open.";
                        continue;
                    }
                    ours(node);
                    if (start())
                        return true;
                    const bool busy = errno == EBUSY;
                    close();
                    if (busy) { // somebody has it: no looking for a second one
                        why = "Another app is using the camera.";
                        return false;
                    }
                }
                return false;
            }

            int fd() const override { return m_fd; }

            Got next(Frame& f, double& taken) override {
                if (m_fd < 0)
                    return ENDED;
                back();
                for (;;) { // when looking took longer than a picture, only the newest one matters
                    v4l2_buffer b = buffer(0);
                    if (m_calls.ask(m_fd, VIDIOC_DQBUF, &b) < 0) {
                        if (errno != EAGAIN && errno != EIO)
                            return ENDED; // unplugged
                        break;
                    }
                    if (b.index >= m_maps.size())
                        return ENDED;
                    const bool whole = !(b.flags & V4L2_BUF_FLAG_ERROR) && b.bytesused >= m_needs;
                    if (!whole) {
                        m_calls.ask(m_fd, VIDIOC_QBUF, &b);
                        continue;
                    }
                    back();
                    m_out   = b;
                    m_taken = b.timestamp.tv_sec + b.timestamp.tv_usec * 1e-6;
                }
                if (!m_out)
                    return NOTHING;
                f = {m_kind, m_width, m_height, m_stride, m_maps[m_out->index].at};
                // Some drivers stamp pictures with another clock. Then the time of arrival has to do.
                const double now = seconds();
                taken = m_taken <= now && now - m_taken < 1 ? m_taken : now;
                return PICTURE;
            }

            void close() override {
                if (m_fd < 0)
                    return;
                int type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
                if (m_running)
                    m_calls.ask(m_fd, VIDIOC_STREAMOFF, &type);
                for (const auto& m : m_maps)
                    m_calls.unmap(m.at, m.size);
                m_maps.clear();
                m_out.reset();
                m_running = false;
                m_calls.close(m_fd);
                m_fd = -1;
            }

          private:
            struct Map {
                uint8_t* at;
                size_t   size;
            };

            static v4l2_buffer buffer(unsigned index) {
                v4l2_buffer b{};
                b.type   = V4L2_BUF_TYPE_VIDEO_CAPTURE;
                b.memory = V4L2_MEMORY_MMAP;
                b.index  = index;
                return b;
            }

            void back() {
                if (m_out)
                    m_calls.ask(m_fd, VIDIOC_QBUF, &*m_out);
                m_out.reset();
            }

            // False with errno saying why. EBUSY means somebody else has it.
            bool start() {
                v4l2_capability can{};
                if (m_calls.ask(m_fd, VIDIOC_QUERYCAP, &can) < 0)
                    return false;
                const auto does = can.capabilities & V4L2_CAP_DEVICE_CAPS ? can.device_caps : can.capabilities;
                errno           = 0;
                if (!(does & V4L2_CAP_VIDEO_CAPTURE) || !(does & V4L2_CAP_STREAMING))
                    return false;
                bool found = false;
                for (const auto [code, kind] : {std::pair{V4L2_PIX_FMT_YUYV, Frame::YUYV}, std::pair{V4L2_PIX_FMT_NV12, Frame::NV12}}) {
                    v4l2_format f{};
                    f.type                = V4L2_BUF_TYPE_VIDEO_CAPTURE;
                    f.fmt.pix.width       = WIDTH;
                    f.fmt.pix.height      = HEIGHT;
                    f.fmt.pix.pixelformat = code;
                    f.fmt.pix.field       = V4L2_FIELD_NONE;
                    if (m_calls.ask(m_fd, VIDIOC_S_FMT, &f) < 0) {
                        if (errno == EBUSY)
                            return false;
                        continue;
                    }
                    const auto& got = f.fmt.pix;
                    const int   row = kind == Frame::YUYV ? 2 * (int)got.width : (int)got.width;
                    if (got.pixelformat != code || got.width < 160 || got.height < 120 || got.width > 1920 || got.height > 1200)
                        continue; // the driver chose something else
                    m_kind   = kind;
                    m_width  = (int)got.width;
                    m_height = (int)got.height;
                    m_stride = std::max((int)got.bytesperline, row);
                    m_needs  = (size_t)m_stride * m_height * (kind == Frame::NV12 ? 3 : 2) / 2;
                    found    = true;
                    break;
                }
                errno = 0;
                if (!found)
                    return false;
                v4l2_streamparm pace{};
                pace.type                                  = V4L2_BUF_TYPE_VIDEO_CAPTURE;
                pace.parm.capture.timeperframe.numerator   = 1;
                pace.parm.capture.timeperframe.denominator = 30;
                m_calls.ask(m_fd, VIDIOC_S_PARM, &pace); // some cameras have only one speed
                v4l2_requestbuffers want{};
                want.count  = WAITING;
                want.type   = V4L2_BUF_TYPE_VIDEO_CAPTURE;
                want.memory = V4L2_MEMORY_MMAP;
                if (m_calls.ask(m_fd, VIDIOC_REQBUFS, &want) < 0 || want.count < 2)
                    return false;
                for (unsigned i = 0; i < want.count; ++i) {
                    v4l2_buffer b = buffer(i);
                    if (m_calls.ask(m_fd, VIDIOC_QUERYBUF, &b) < 0)
                        return false;
                    void* at = b.length < m_needs ? MAP_FAILED : m_calls.map(b.length, m_fd, b.m.offset);
                    if (at == MAP_FAILED)
                        return errno = 0, false;
                    m_maps.push_back({(uint8_t*)at, b.length});
                    if (m_calls.ask(m_fd, VIDIOC_QBUF, &b) < 0)
                        return false;
                }
                int type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
                return m_running = m_calls.ask(m_fd, VIDIOC_STREAMON, &type) == 0;
            }

            Calls&                     m_calls;
            std::string                m_list, m_devices;
            int                        m_fd = -1, m_width = 0, m_height = 0, m_stride = 0;
            size_t                     m_needs = 0;
            bool                       m_running = false;
            double                     m_taken = 0;
            Frame::Kind                m_kind = Frame::YUYV;
            std::vector<Map>           m_maps;
            std::optional<v4l2_buffer> m_out;
        };

        class Pretend : public Camera {
          public:
            explicit Pretend(std::string path) : m_path(std::move(path)) {}
            ~Pretend() override { close(); }

            bool open(std::string& why, const Ours& ours) override {
                // A pipe that is opened again while its writer still closes the last time gives leftovers, or nothing.
                double speed = 0;
                for (int tries = 0; !(speed = begin()); ++tries) {
                    close();
                    if (tries == 20) {
                        why = "No pretend pictures in " + m_path + ".";
                        return false;
                    }
                    usleep(20000);
                }
                m_picture.resize((size_t)m_width * m_height * 3);
                m_fd             = timerfd_create(CLOCK_MONOTONIC, TFD_NONBLOCK | TFD_CLOEXEC);
                const long       each = std::lround(1e9 / speed);
                const itimerspec when{{0, each}, {0, each}};
                timerfd_settime(m_fd, 0, &when, nullptr);
                ours(m_path);
                return true;
            }

            int         fd() const override { return m_fd; }

            Got next(Frame& f, double& taken) override {
                uint64_t due = 0;
                if (read(m_fd, &due, sizeof(due)) != sizeof(due))
                    return NOTHING;
                for (; due; --due) // like a camera, it does not wait for whoever is looking
                    if (std::fread(m_picture.data(), 1, m_picture.size(), m_file) != m_picture.size())
                        return ENDED;
                f     = {Frame::RGB, m_width, m_height, m_width * 3, m_picture.data()};
                taken = seconds();
                return PICTURE;
            }

            void close() override {
                if (m_file)
                    std::fclose(m_file);
                if (m_fd >= 0)
                    ::close(m_fd);
                m_file = nullptr;
                m_fd   = -1;
            }

          private:
            double begin() { // pictures a second, 0 when there are none
                char   head[80] = "";
                double speed    = 0;
                m_file          = std::fopen(m_path.c_str(), "rbe");
                const bool good = m_file && std::fgets(head, sizeof(head), m_file) && std::sscanf(head, "HIGHFIVE %d %d %lf", &m_width, &m_height, &speed) == 3;
                return good && std::min(m_width, m_height) >= 16 && std::max(m_width, m_height) <= 1920 && speed >= 1 && speed <= 240 ? speed : 0;
            }

            std::string          m_path;
            FILE*                m_file = nullptr;
            int                  m_fd = -1, m_width = 0, m_height = 0;
            std::vector<uint8_t> m_picture;
        };
    }

    std::unique_ptr<Camera> realCamera(Calls& calls, std::string list, std::string devices) {
        return std::make_unique<Real>(calls, std::move(list), std::move(devices));
    }

    std::unique_ptr<Camera> pretendCamera(std::string path) {
        return std::make_unique<Pretend>(std::move(path));
    }
}
