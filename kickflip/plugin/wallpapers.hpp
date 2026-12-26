// Per-face wallpapers (round 2): each workspace's own image as its cube face's background during a spin.
// Images are decoded and scaled to the monitor (cover / contain / stretch) on a worker thread, uploaded as a
// Hyprland texture on the render thread the first time a face needs them, and kept on the GPU (one monitor-sized
// texture per image and monitor size) until the option changes or the plugin unloads.
#pragma once

#include "globals.hpp"
#include "config.hpp"

#include <hyprland/src/render/Texture.hpp>

#include <condition_variable>
#include <deque>
#include <map>
#include <mutex>
#include <string>
#include <thread>

typedef struct _cairo_surface cairo_surface_t;

// everything of ours is hidden: hot-reloaded builds never bind to each other's symbols
#pragma GCC visibility push(hidden)

namespace kickflip KF_LOCAL {

    class CWallpaperStore {
      public:
        CWallpaperStore() = default;
        ~CWallpaperStore();
        CWallpaperStore(const CWallpaperStore&)            = delete;
        CWallpaperStore& operator=(const CWallpaperStore&) = delete;

        // The texture for `path` at w x h, or nullptr while it is being decoded (or failed). Render thread, GL
        // context current (uploads a finished decode). A first request starts the decode.
        SP<Render::ITexture> get(const std::string& path, int w, int h, config::eFit fit, config::SColor bars);
        // true once `path` could not be shown: get() stays nullptr until the option changes
        bool                 failed(const std::string& path, int w, int h, config::eFit fit);
        // start decoding without needing it now (no GL)
        void                 prefetch(const std::string& path, int w, int h, config::eFit fit, config::SColor bars);
        // forget everything (option changed). GL context must be current: textures are freed here.
        void                 clear();
        // stop the worker and wait for it (PLUGIN_EXIT: never unload with a thread inside our code)
        void                 shutdown();
        struct SStatus {
            int ready = 0, decoding = 0, failed = 0;
            std::string errors;
            std::string line() const;
        };
        SStatus status();

      private:
        struct SEntry {
            enum eState : uint8_t {
                PENDING,
                READY, // decoded, not uploaded yet
                UPLOADED,
                FAILED,
            } state                  = PENDING;
            cairo_surface_t*     surf = nullptr; // READY: the scaled image (owned)
            SP<Render::ITexture> tex;
            std::string          error;
        };
        struct SJob {
            std::string    key, path;
            int            w = 0, h = 0;
            config::eFit   fit = config::eFit::COVER;
            config::SColor bars;
        };

        std::mutex                    m_mutex;
        std::condition_variable       m_cv;
        std::map<std::string, SEntry> m_entries; // key: path@WxH/fit
        std::deque<SJob>              m_jobs;
        std::thread                   m_worker;
        bool                          m_stop = false;
        uint64_t                      m_generation = 0; // bumped by clear(): stale results are dropped

        static std::string            keyOf(const std::string& path, int w, int h, config::eFit fit);
        void                          enqueue(const std::string& key, const std::string& path, int w, int h, config::eFit fit, config::SColor bars);
        void                          run();
        static cairo_surface_t*       decodeScaled(const SJob& j, std::string& err);
    };
}

#pragma GCC visibility pop
