// wordgrab: a picture comes in on standard input, the words in it go out on standard output, and that is all it can do.
//
//   in    "BROSPIX WIDTH HEIGHT\n" and WIDTH * HEIGHT * 4 bytes, red green blue and one unused
//   out   one JSON object: {"words": [[text, before, x, y, w, h, sure, line], ...], "things": [{...}, ...]}
//
// It opens one file, its network. No picture and no word is written anywhere else.
#include "letters.hpp"
#include "words.hpp"

#include <ZXing/ReadBarcode.h>

#include <cerrno>
#include <cstddef>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fcntl.h>
#include <linux/audit.h>
#include <linux/filter.h>
#include <linux/seccomp.h>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <sys/syscall.h>
#include <thread>
#include <unistd.h>

using namespace wordgrab;

namespace {
    // From here on it can use memory, start its own threads, read what it was handed and answer. The rest is refused as if the
    // system didn't have it: files (to read, change or remove), connections, other programs. No crash file and no debugger either.
    bool sealed() {
        constexpr unsigned may[] = {SYS_read, SYS_write, SYS_close, SYS_fstat, SYS_futex, SYS_mmap, SYS_munmap, SYS_mprotect, SYS_mremap, SYS_madvise,
                                    SYS_brk, SYS_clone, SYS_clone3, SYS_set_robust_list, SYS_rseq, SYS_sched_getaffinity, SYS_sched_yield, SYS_rt_sigprocmask,
                                    SYS_rt_sigaction, SYS_rt_sigreturn, SYS_restart_syscall, SYS_getrandom, SYS_getpid, SYS_gettid, SYS_tgkill, SYS_exit, SYS_exit_group};
        std::vector<sock_filter> rules{
            BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(seccomp_data, arch)),
            BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, AUDIT_ARCH_X86_64, 1, 0),
            BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_KILL_PROCESS),
            BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(seccomp_data, nr)),
        };
        for (unsigned call : may) {
            rules.push_back(BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, call, 0, 1));
            rules.push_back(BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW));
        }
        rules.push_back(BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ERRNO | ENOSYS));
        const sock_fprog all{(unsigned short)rules.size(), rules.data()};
        const rlimit     none{0, 0};
        return setrlimit(RLIMIT_CORE, &none) == 0 && prctl(PR_SET_DUMPABLE, 0) == 0 && prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) == 0 &&
            prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, &all) == 0 && socket(AF_INET, SOCK_STREAM, 0) < 0 && open("/dev/null", O_RDONLY) < 0;
    }

    void quote(std::string& out, const std::string& s) {
        out += '"';
        for (unsigned char c : s) {
            if (c == '"' || c == '\\')
                out += '\\', out += (char)c;
            else if (c < 0x20) {
                char code[8];
                std::snprintf(code, sizeof code, "\\u%04x", c);
                out += code;
            } else
                out += (char)c;
        }
        out += '"';
    }

    void place(std::string& out, const Box& b) {
        out += std::to_string(b.x0) + "," + std::to_string(b.y0) + "," + std::to_string(b.w()) + "," + std::to_string(b.h());
    }

    bool fill(uint8_t* to, size_t size) {
        for (size_t at = 0; at < size;) {
            const ssize_t n = read(STDIN_FILENO, to + at, size - at);
            if (n < 0 && errno == EINTR)
                continue;
            if (n <= 0)
                return false;
            at += (size_t)n;
        }
        return true;
    }

    int stop(const char* why) {
        std::fprintf(stderr, "wordgrab: %s\n", why);
        return 1;
    }
}

int main(int argc, char** argv) {
    if (argc != 2)
        return stop("usage: wordgrab NETWORK < picture");
    std::string why;
    const auto  net = Letters::load(argv[1], why);
    if (!net)
        return stop(why.c_str());
    if (!sealed())
        return stop("could not shut itself in");

    char head[64] = {};
    for (size_t i = 0; i + 1 < sizeof head; ++i) {
        if (!fill((uint8_t*)head + i, 1))
            return stop("no picture");
        if (head[i] == '\n')
            break;
    }
    int w = 0, h = 0, n = 0;
    if (std::sscanf(head, "BROSPIX %d %d%n", &w, &h, &n) != 2 || head[n] != '\n' || w < 1 || h < 1 || w > 32768 || h > 32768 || (int64_t)w * h > 64'000'000)
        return stop("not a picture");
    std::vector<uint8_t> pixels((size_t)w * h * 4);
    if (!fill(pixels.data(), pixels.size()))
        return stop("the picture ends early");

    const Picture picture{pixels.data(), w, h, w * 4};
    const int     threads = std::clamp((int)std::thread::hardware_concurrency(), 1, 8);
    std::vector<ZXing::Barcode> codes;
    std::thread                 patterns([&] {
        try {
            codes = ZXing::ReadBarcodes(ZXing::ImageView(pixels.data(), w, h, ZXing::ImageFormat::RGBA, w * 4),
                                                        ZXing::ReaderOptions().setTryHarder(w * h < 4'000'000).setMaxNumberOfSymbols(8));
        } catch (...) {} // words matter more than a pattern that can't be read
    });
    std::vector<Line> lines = findLines(picture);
    patterns.join();
    std::erase_if(codes, [](const auto& c) { return !c.isValid(); });
    std::vector<Box> places;
    for (const auto& c : codes) {
        Box box{w, h, 0, 0};
        for (const auto& q : c.position())
            box.add({std::clamp(q.x, 0, w - 1), std::clamp(q.y, 0, h - 1), std::clamp(q.x + 1, 1, w), std::clamp(q.y + 1, 1, h)});
        places.push_back(box);
        // Its squares would pass for letters and take the words beside it along.
        const uint8_t* rim = &pixels[((size_t)std::max(0, box.y0 - 2) * w + std::max(0, box.x0 - 2)) * 4];
        const uint32_t ground = (uint32_t)rim[0] | (uint32_t)rim[1] << 8 | (uint32_t)rim[2] << 16 | 0xFF000000U;
        for (int y = std::max(0, box.y0 - 1); y < std::min(h, box.y1 + 1); ++y)
            for (int x = std::max(0, box.x0 - 1); x < std::min(w, box.x1 + 1); ++x)
                std::memcpy(&pixels[((size_t)y * w + x) * 4], &ground, 4);
    }
    if (!codes.empty())
        lines = findLines(picture);
    Page page = readPage(picture, lines, *net, threads);
    for (size_t i = 0; i < codes.size(); ++i)
        barcode(codes[i].text(), ZXing::ToString(codes[i].format()), places[i], page);

    std::string out = "{\"words\":[";
    for (size_t i = 0; i < page.words.size(); ++i) {
        const Word& word = page.words[i];
        out += i ? ",[" : "[";
        quote(out, word.text);
        out += ',';
        quote(out, word.before);
        out += ',';
        place(out, word.box);
        out += "," + std::to_string((int)(word.sure * 100)) + "," + std::to_string(word.line) + "]";
    }
    out += "],\"things\":[";
    for (size_t i = 0; i < page.things.size(); ++i) {
        const Thing& t = page.things[i];
        out += i ? ",{" : "{";
        for (const auto& [name, value] : {std::pair{"kind", &t.kind}, {"text", &t.text}, {"note", &t.note}, {"open", &t.open}}) {
            out += "\"" + std::string(name) + "\":";
            quote(out, *value);
            out += ',';
        }
        out += "\"words\":[" + std::to_string(t.first) + "," + std::to_string(t.last) + "],\"box\":[";
        place(out, t.box);
        out += "]}";
    }
    out += "]}\n";
    std::fwrite(out.data(), 1, out.size(), stdout);
    return std::fflush(stdout) == 0 ? 0 : 1;
}
