// run-net FILE.net THREADS KERNELS ROUNDS < input floats > output floats. Times go to stderr.
#include "../engine/net.hpp"

#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>

int main(int argc, char** argv) {
    if (argc < 5)
        return 2;
    highfive::Crew crew(std::atoi(argv[2]));
    std::string    why;
    const auto     net = highfive::Net::load(argv[1], crew, why, std::strcmp(argv[3], "auto") ? argv[3] : nullptr);
    if (!net) {
        std::fprintf(stderr, "%s\n", why.c_str());
        return 1;
    }
    const int          n = net->inputSize() * net->inputSize() * 3;
    std::vector<float> in(n);
    const int          rounds = std::atoi(argv[4]);
    while (std::fread(in.data(), 4, n, stdin) == (size_t)n) {
        std::vector<double> ms;
        for (int i = 0; i < rounds; ++i) {
            std::copy(in.begin(), in.end(), net->input());
            const auto t0 = std::chrono::steady_clock::now();
            net->run();
            ms.push_back(std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t0).count());
        }
        std::ranges::sort(ms);
        std::fprintf(stderr, "%s %s threads=%s median %.2f ms best %.2f ms, %.1f MB\n", argv[1], net->kernels(), argv[2], ms[ms.size() / 2], ms[0], net->bytes() / 1e6);
        for (int i = 0; i < net->outputCount(); ++i)
            std::fwrite(net->output(i), 4, net->outputSize(i), stdout);
    }
}
