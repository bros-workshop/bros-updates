#include "wallpapers.hpp"

#include <hyprgraphics/image/Image.hpp>
#include <hyprland/src/render/Renderer.hpp>

#include <cairo/cairo.h>

#include <algorithm>
#include <format>

// everything of ours is hidden: hot-reloaded builds never bind to each other's symbols
#pragma GCC visibility push(hidden)

namespace kickflip {

    CWallpaperStore::~CWallpaperStore() {
        shutdown();
        // textures need the GL context: the owner calls clear() with it current before destroying us; any
        // cairo surfaces left are plain memory
        for (auto& [k, e] : m_entries)
            if (e.surf)
                cairo_surface_destroy(e.surf), e.surf = nullptr;
    }

    std::string CWallpaperStore::keyOf(const std::string& path, int w, int h, config::eFit fit) {
        return std::format("{}@{}x{}/{}", path, w, h, (int)fit);
    }

    void CWallpaperStore::enqueue(const std::string& key, const std::string& path, int w, int h, config::eFit fit, config::SColor bars) {
        // m_mutex held
        m_entries[key] = SEntry{};
        m_jobs.push_back(SJob{key, path, w, h, fit, bars});
        if (!m_worker.joinable()) {
            m_stop   = false;
            m_worker = std::thread([this] { run(); });
        }
        m_cv.notify_one();
    }

    void CWallpaperStore::prefetch(const std::string& path, int w, int h, config::eFit fit, config::SColor bars) {
        if (path.empty() || w < 2 || h < 2)
            return;
        std::lock_guard lk(m_mutex);
        const auto      KEY = keyOf(path, w, h, fit);
        if (!m_entries.contains(KEY))
            enqueue(KEY, path, w, h, fit, bars);
    }

    SP<Render::ITexture> CWallpaperStore::get(const std::string& path, int w, int h, config::eFit fit, config::SColor bars) {
        if (path.empty() || w < 2 || h < 2)
            return nullptr;
        cairo_surface_t* upload = nullptr;
        const auto       KEY    = keyOf(path, w, h, fit);
        {
            std::lock_guard lk(m_mutex);
            auto            it = m_entries.find(KEY);
            if (it == m_entries.end()) {
                enqueue(KEY, path, w, h, fit, bars);
                return nullptr;
            }
            auto& e = it->second;
            if (e.state == SEntry::UPLOADED)
                return e.tex;
            if (e.state == SEntry::PENDING) {
                // someone is waiting for this one (a monitor's visible workspace): decode it next, before the rest of
                // the decode-ahead queue
                if (const auto J = std::ranges::find_if(m_jobs, [&](const SJob& j) { return j.key == KEY; }); J != m_jobs.end() && J != m_jobs.begin()) {
                    SJob job = std::move(*J);
                    m_jobs.erase(J);
                    m_jobs.push_front(std::move(job));
                }
                return nullptr;
            }
            if (e.state != SEntry::READY)
                return nullptr;
            upload = e.surf;
            e.surf = nullptr;
        }
        // upload outside the lock (GL, render thread); a monitor-sized texture, done once per image and size
        SP<Render::ITexture> tex = g_pHyprRenderer ? g_pHyprRenderer->createTexture(upload) : nullptr;
        cairo_surface_destroy(upload);
        std::lock_guard lk(m_mutex);
        auto&           e = m_entries[KEY];
        if (tex) {
            e.state = SEntry::UPLOADED;
            e.tex   = tex;
        } else {
            e.state = SEntry::FAILED;
            e.error = "texture upload failed";
        }
        return tex;
    }

    bool CWallpaperStore::failed(const std::string& path, int w, int h, config::eFit fit) {
        std::lock_guard lk(m_mutex);
        const auto      IT = m_entries.find(keyOf(path, w, h, fit));
        return IT != m_entries.end() && IT->second.state == SEntry::FAILED;
    }

    void CWallpaperStore::clear() {
        std::lock_guard lk(m_mutex);
        m_jobs.clear();
        for (auto& [k, e] : m_entries)
            if (e.surf)
                cairo_surface_destroy(e.surf);
        m_entries.clear(); // textures are released here (caller made the GL context current)
        ++m_generation;
    }

    void CWallpaperStore::shutdown() {
        {
            std::lock_guard lk(m_mutex);
            m_stop = true;
            m_jobs.clear();
        }
        m_cv.notify_all();
        if (m_worker.joinable())
            m_worker.join(); // a decode in flight finishes first (<~200 ms for a 4K image)
    }

    CWallpaperStore::SStatus CWallpaperStore::status() {
        std::lock_guard lk(m_mutex);
        SStatus result;
        for (const auto& [k, e] : m_entries) {
            if (e.state == SEntry::UPLOADED || e.state == SEntry::READY)
                ++result.ready;
            else if (e.state == SEntry::PENDING)
                ++result.decoding;
            else {
                ++result.failed;
                if (result.errors.size() < 200)
                    result.errors += std::format(" [{}: {}]", k.substr(0, k.find('@')), e.error);
            }
        }
        return result;
    }

    std::string CWallpaperStore::SStatus::line() const {
        return std::format("per-face wallpapers: {} ready, {} decoding, {} failed{}", ready, decoding, failed, errors);
    }

    void CWallpaperStore::run() {
        for (;;) {
            SJob     job;
            uint64_t gen = 0;
            {
                std::unique_lock lk(m_mutex);
                m_cv.wait(lk, [this] { return m_stop || !m_jobs.empty(); });
                if (m_stop)
                    return;
                job = m_jobs.front();
                m_jobs.pop_front();
                gen = m_generation;
            }
            std::string      err;
            cairo_surface_t* surf = decodeScaled(job, err);
            std::lock_guard  lk(m_mutex);
            auto             it = m_entries.find(job.key);
            if (m_stop || gen != m_generation || it == m_entries.end()) {
                if (surf)
                    cairo_surface_destroy(surf);
                if (m_stop)
                    return;
                continue;
            }
            if (surf) {
                it->second.state = SEntry::READY;
                it->second.surf  = surf;
            } else {
                it->second.state = SEntry::FAILED;
                it->second.error = err;
            }
        }
    }

    // decode (hyprgraphics: png/jpeg/webp/jxl/avif/bmp/svg) and scale into a w x h ARGB32 surface the way a
    // wallpaper client shows it: cover = fill + center crop, contain = whole image on bars, stretch
    cairo_surface_t* CWallpaperStore::decodeScaled(const SJob& j, std::string& err) {
        try {
            Hyprgraphics::CImage img(j.path, Hyprutils::Math::Vector2D{(double)j.w, (double)j.h});
            if (!img.success()) {
                err = img.getError();
                return nullptr;
            }
            const auto SRC = img.cairoSurface();
            if (!SRC || !SRC->cairo()) {
                err = "no image data";
                return nullptr;
            }
            const auto   SZ = SRC->size();
            const double IW = std::max(1.0, SZ.x), IH = std::max(1.0, SZ.y);
            cairo_surface_t* out = cairo_image_surface_create(CAIRO_FORMAT_ARGB32, j.w, j.h);
            if (cairo_surface_status(out) != CAIRO_STATUS_SUCCESS) {
                cairo_surface_destroy(out);
                err = "out of memory";
                return nullptr;
            }
            cairo_t* cr = cairo_create(out);
            cairo_set_source_rgb(cr, j.bars.r, j.bars.g, j.bars.b);
            cairo_paint(cr);
            double sx = j.w / IW, sy = j.h / IH;
            if (j.fit == config::eFit::COVER)
                sx = sy = std::max(sx, sy);
            else if (j.fit == config::eFit::CONTAIN)
                sx = sy = std::min(sx, sy);
            cairo_translate(cr, (j.w - IW * sx) / 2.0, (j.h - IH * sy) / 2.0);
            cairo_scale(cr, sx, sy);
            cairo_set_source_surface(cr, SRC->cairo(), 0, 0);
            cairo_pattern_set_filter(cairo_get_source(cr), CAIRO_FILTER_BEST);
            cairo_pattern_set_extend(cairo_get_source(cr), CAIRO_EXTEND_PAD);
            cairo_rectangle(cr, 0, 0, IW, IH);
            cairo_fill(cr);
            cairo_destroy(cr);
            cairo_surface_flush(out);
            return out;
        } catch (const std::exception& e) {
            err = e.what();
        } catch (...) { err = "decode failed"; }
        return nullptr;
    }
}

#pragma GCC visibility pop
