// A runtime for exactly two networks: the palm finder and the hand landmark model, packed by tools/pack-model.py.
// Floats in, floats out, all memory taken when the file is loaded.
#pragma once

#include "kernels.hpp"

#include <array>
#include <atomic>
#include <functional>
#include <memory>
#include <string>
#include <thread>
#include <vector>

namespace highfive {

    // Shares one job between the caller and a few helper threads. The helpers sleep between frames.
    class Crew {
      public:
        explicit Crew(int threads);
        ~Crew();
        Crew(const Crew&) = delete;
        // Calls job(0) ... job(parts - 1), each once, from whichever thread is free.
        void run(int parts, const std::function<void(int)>& job);
        int  threads() const { return (int)m_threads.size() + 1; }

      private:
        void                             help();
        void                             take();
        std::vector<std::thread>         m_threads;
        const std::function<void(int)>*  m_job   = nullptr;
        int                              m_parts = 0;
        std::atomic<int>                 m_next{0}, m_busy{0};
        std::atomic<unsigned>            m_round{0};
        std::atomic<bool>                m_done{false};
    };

    class Net {
      public:
        // Null, with the reason in `why`, when the file is missing or not one of ours.
        static std::unique_ptr<Net> load(const std::string& path, Crew& crew, std::string& why, const char* kernels = nullptr);

        float*       input() { return &m_memory[m_tensors[0].at]; }
        int          inputSize() const { return m_tensors[0].h; }
        void         run();
        const float* output(int i) const { return &m_memory[m_tensors[m_outputs[i]].at]; }
        int          outputCount() const { return (int)m_outputs.size(); }
        int          outputSize(int i) const {
            const auto& t = m_tensors[m_outputs[i]];
            return t.h * t.w * t.c;
        }
        const char*  kernels() const { return m_k->name; }
        size_t       bytes() const;
        // Only one network runs at a time, so both can work in the same place. False when `other` has less room.
        bool         share(const Net& other);
        // Everything a picture turns into on its way through is in that one place. hold() keeps it out of swap, false when
        // the system won't. wipe() overwrites it.
        bool         hold() const;
        void         wipe() const;

      private:
        struct Tensor {
            int h, w, c, at;
        };
        struct Step {
            int                kind, a, b, out, kh, kw, stride, top, left, act;
            std::vector<float> weights, bias, slope;
        };
        Net(Crew& crew) : m_crew(crew) {}
        void conv(const Step&), depth(const Step&), sum(const Step&), pool(const Step&), grow(const Step&), mean(const Step&), full(const Step&);

        Crew&                    m_crew;
        const Kernels*           m_k = nullptr;
        std::vector<Tensor>      m_tensors;
        std::vector<Step>        m_steps;
        std::vector<int>         m_outputs;
        std::shared_ptr<float[]> m_memory;
        size_t                   m_size = 0, m_spare = 0; // all of it, and where the tensors end
    };
}
