// Cursor plane cache (`cursor_plane_cache`, default on).
//
// With a hardware cursor (eDP-1, i915: cursor:no_hardware_cursors = 2 -> hw), every animated-cursor
// frame goes CCursorManager::tickAnimatedCursor -> CPointerManager::setCursorBuffers ->
// updateCursorBackend -> attemptHardwareCursor -> renderHWCursorBuffer. That last one renders the
// cursor into a 256x256 cursor-plane buffer through a full fake render: CHyprOpenGLImpl::begin binds
// a *monitor-sized* work buffer (1920x1080 on eDP-1) and clears it, the cursor is drawn into it, and
// end() copies the whole work buffer down into the plane buffer. Measured in the nested scene with a
// cursor plane (agents/cursor/hwcur-emu): ~0.2-0.4 ms GPU per cursor frame, ~3-6 ms GPU/s at the
// 15 fps of Yolo-Rainbow, as much as the border tick itself.
//
// The plane image of an animation frame only depends on the frame's pixels (its buffer, which the
// hyprcursor shape keeps for the theme's lifetime), its size and scale, the monitor's scale and
// transform, the plane size and format and the monitor's image description. A looping 24-frame
// animation therefore renders the same 24 plane images over and over. This hook keeps the rendered
// buffer per frame and hands it back on the next loop instead of rendering again:
//  * first time a frame buffer is seen: stock path (Hyprland's own 2-buffer swapchain);
//  * second time: the stock function renders it once more, into a dedicated 1-buffer swapchain made
//    with the same allocator and options (swapped in for that one call), and that buffer is kept;
//  * later: the kept buffer is returned. It is never rendered into again, so the plane always
//    scans out a finished, immutable buffer (no front-buffer reuse question at all).
// Frames that are seen only once (xcursor animations allocate a new buffer per tick) always take
// the stock path.
//
// Client cursor surfaces (`cursor_plane_cache_client`, wl_pointer.set_cursor: Xwayland apps, GTK,
// Qt animating their theme cursor themselves) have no frame buffer that stays the same object, and
// shm is client-writable, so they are keyed by *content*: Hyprland keeps a CPU mirror of a cursor
// surface's shm pixels (CCursorSurfaceRole::cursorPixelData, updated in commitState from the same
// buffer and damage as the surface texture). The cache is used only when the surface's current
// state is a synchronous shm buffer whose last commit damaged the WHOLE buffer: then the texture the
// stock code would render holds exactly that buffer, and so does the mirror. Key = XXH3-64 of the
// mirror + its size/stride/format, buffer size, texture transform/type/filters/image description and
// everything of the theme key except the frame buffer; a hit also compares the stored pixel copy
// byte for byte. Partial-damage commits, dmabuf cursor surfaces and missing state: stock path.
// Client entries unused for CLIENT_TTL are dropped.
//
// CPU cursor buffers (Nvidia / cursor:use_cpu_buffer) are not cached. At most MAX_ENTRIES buffers
// (256 KiB each at 256x256) are kept; entries whose frame buffer only we still reference (theme
// changed) are dropped first.
#include "Pacer.hpp"

#include <hyprland/src/output/Monitor.hpp>
#include <hyprland/src/pointer/PointerManager.hpp>
#include <hyprland/src/render/Renderer.hpp>
#include <aquamarine/allocator/Swapchain.hpp>
#include <aquamarine/allocator/Allocator.hpp>
#include <aquamarine/backend/Backend.hpp>

#include <hyprland/src/protocols/core/Compositor.hpp>
#include <hyprland/src/protocols/core/Seat.hpp>
#include <hyprland/src/protocols/types/Buffer.hpp>
#include <hyprland/src/desktop/view/WLSurface.hpp>

#define XXH_INLINE_ALL
#include <xxhash.h>

#include <algorithm>
#include <chrono>
#include <cstring>
#include <format>
#include <vector>

using namespace Pacer;

namespace {
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wnon-template-friend"
    // Same idea as Access.cpp (explicit instantiation may name private members), with a deduced
    // type so the private nested CPointerManager::SMonitorPointerState never has to be spelled.
    template <typename Tag, auto Member>
    struct SStealAuto {
        friend auto stolenAuto(Tag) {
            return Member;
        }
    };
#pragma GCC diagnostic pop
    struct TImageForMonitor {
        friend auto stolenAuto(TImageForMonitor);
    };
    template struct SStealAuto<TImageForMonitor, &Pointer::CPointerManager::cursorImageForMonitor>;
    struct TMonitorStates {
        friend auto stolenAuto(TMonitorStates);
    };
    template struct SStealAuto<TMonitorStates, &Pointer::CPointerManager::m_monitorStates>;

    using StatesT = std::remove_cvref_t<decltype(std::declval<Pointer::CPointerManager&>().*stolenAuto(TMonitorStates{}))>;
    using StateSP = StatesT::value_type; // SP<SMonitorPointerState>

    // SP arguments are passed by invisible reference (Itanium ABI: non-trivial copy/dtor), the
    // result through sret: forward the argument pointers unchanged.
    using FRender = SP<Aquamarine::IBuffer> (*)(Pointer::CPointerManager*, StateSP*, SP<Render::ITexture>*);

    constexpr size_t MAX_ENTRIES = 64;
    constexpr size_t MAX_SEEN    = 512;
    // client entries have no frame buffer whose lifetime ends with the theme: drop them when unused
    constexpr auto CLIENT_TTL = std::chrono::seconds(60);

    struct SKey {
        const Aquamarine::IBuffer* frame = nullptr;
        Vector2D                   size;
        float                      scale = 1.F;
        const Monitor::CMonitor*   monitor = nullptr;
        double                     monitorScale = 1.0;
        int                        transform    = 0;
        Vector2D                   planeSize;
        uint32_t                   format = 0;
        const void*                imageDescription = nullptr;
        // client surfaces only (frame == nullptr): the content and how the texture samples it
        bool                       client = false;
        uint64_t                   hash = 0;
        size_t                     bytes = 0;
        int                        stride = 0;
        uint32_t                   shmFormat = 0;
        Vector2D                   bufferSize;
        int                        texTransform = 0, texType = 0;
        bool                       texOpaque = false;
        uint32_t                   texMag = 0, texMin = 0;
        const void*                texImageDescription = nullptr;
        bool                       operator==(const SKey&) const = default;
    };

    struct SEntry {
        SKey                       key;
        SP<Aquamarine::IBuffer>    frame; // keeps the key's frame buffer alive (no address reuse)
        PHLMONITORREF              monitor;
        SP<Aquamarine::CSwapchain> swapchain;
        SP<Aquamarine::IBuffer>    buffer;
        uint64_t                   lastUse = 0;
        std::vector<uint8_t>       pixels; // client entries: exact copy of the mirror they were rendered from
        std::chrono::steady_clock::time_point lastUseTime;
    };

    struct {
        CFunctionHook*                     hook = nullptr;
        std::vector<SEntry>                entries;
        std::vector<WP<Aquamarine::IBuffer>> seen;
        std::vector<SKey>                  seenClient;
        uint64_t                           clock = 0, hits = 0, stores = 0, firstSeen = 0, bypass = 0, failed = 0;
        uint64_t                           bypassAlloc = 0, bypassClient = 0, bypassPlane = 0;
        // client surfaces: hits / stores / first sightings, and why the stock path was taken
        uint64_t                           cHits = 0, cStores = 0, cFirstSeen = 0, cCollisions = 0;
        uint64_t                           cOff = 0, cNoState = 0, cNotShm = 0, cPartial = 0;
    } g;

    bool enabled() {
        return g_active && g_config.cursorPlaneCache && g_config.cursorPlaneCache->value();
    }

    bool clientEnabled() {
        return g_config.cursorPlaneCacheClient && g_config.cursorPlaneCacheClient->value();
    }

    void prune() {
        const auto NOW = std::chrono::steady_clock::now();
        std::erase_if(g.entries, [NOW](const SEntry& e) {
            if (!e.monitor)
                return true;
            return e.key.client ? NOW - e.lastUseTime > CLIENT_TTL : e.frame.strongRef() <= 1;
        });
        if (g.seenClient.size() > MAX_SEEN)
            g.seenClient.erase(g.seenClient.begin(), g.seenClient.begin() + (g.seenClient.size() - MAX_SEEN));
        std::erase_if(g.seen, [](const WP<Aquamarine::IBuffer>& w) { return w.expired(); });
        if (g.seen.size() > MAX_SEEN)
            g.seen.erase(g.seen.begin(), g.seen.begin() + (g.seen.size() - MAX_SEEN));
    }

    SP<Aquamarine::IBuffer> hkRender(Pointer::CPointerManager* self, StateSP* statePtr, SP<Render::ITexture>* texture) {
        const auto ORIGINAL = rc<FRender>(g.hook->m_original);

        if (!enabled() || !statePtr || !*statePtr || g_pHyprRenderer->context().active())
            return ORIGINAL(self, statePtr, texture);

        const auto MON = (*statePtr)->monitor.lock();
        if (!MON || !MON->m_output || !MON->m_cursorSwapchain || !MON->m_cursorSwapchain->getAllocator() ||
            MON->m_cursorSwapchain->getAllocator()->type() != Aquamarine::AQ_ALLOCATOR_TYPE_GBM) {
            g.bypass++;
            g.bypassAlloc++;
            return ORIGINAL(self, statePtr, texture);
        }

        const auto OPTS  = MON->m_cursorSwapchain->currentOptions();
        const auto PLANE = MON->m_output->cursorPlaneSize();
        // the stock function would reconfigure the swapchain first (plane size changed): let it
        if (PLANE == Vector2D{} || (PLANE != Vector2D{-1, -1} && PLANE != OPTS.size)) {
            g.bypass++;
            g.bypassPlane++;
            return ORIGINAL(self, statePtr, texture);
        }

        auto& image = (self->*stolenAuto(TImageForMonitor{}))(MON);

        SKey KEY{
            .frame            = image.pBuffer.get(),
            .size             = image.size,
            .scale            = image.scale,
            .monitor          = MON.get(),
            .monitorScale     = MON->m_scale,
            .transform        = sc<int>(MON->m_transform),
            .planeSize        = OPTS.size,
            .format           = OPTS.format,
            .imageDescription = MON->m_imageDescription.get(),
        };

        // client cursor surface: content key (see the top of this file), or the stock path
        const std::vector<uint8_t>* clientPixels = nullptr;
        if (!image.pBuffer) {
            // every return to the stock path below counts as a "client surface" bypass
            g.bypass++;
            g.bypassClient++;
            if (!clientEnabled()) {
                g.cOff++;
                return ORIGINAL(self, statePtr, texture);
            }
            const auto& CUR  = self->currentCursorImage();
            const auto  SURF = CUR.surface.lock();
            const auto  RES  = SURF ? SURF->resource() : nullptr;
            const auto  TEX  = texture ? *texture : nullptr;
            if (!RES || !RES->m_role || RES->m_role->role() != SURFACE_ROLE_CURSOR || !TEX || RES->m_current.texture != TEX || !RES->m_current.buffer) {
                g.cNoState++;
                return ORIGINAL(self, statePtr, texture);
            }
            auto&      st  = RES->m_current;
            const auto BUF = st.buffer.m_buffer;
            const auto SHM = BUF ? BUF->shm() : Aquamarine::SSHMAttrs{};
            if (!BUF || !BUF->isSynchronous() || !SHM.success || !TEX->m_isSynchronous || st.bufferSize.x <= 0 || st.bufferSize.y <= 0) {
                g.cNotShm++;
                return ORIGINAL(self, statePtr, texture);
            }
            // the last commit must have replaced every pixel of the texture (and of the mirror)
            const CBox BOX{{}, st.bufferSize};
            if (!st.damage.empty() || !CRegion{BOX}.subtract(st.bufferDamage).empty() || TEX->m_size != st.bufferSize) {
                g.cPartial++;
                return ORIGINAL(self, statePtr, texture);
            }
            // the mirror lives in the surface's cursor role (RES keeps it alive for this call)
            std::vector<uint8_t>* mirror = &CCursorSurfaceRole::cursorPixelData(RES);
            const auto&           PX     = *mirror;
            if (PX.empty() || SHM.stride <= 0 || PX.size() != sc<size_t>(SHM.stride) * sc<size_t>(st.bufferSize.y)) {
                g.cNoState++;
                return ORIGINAL(self, statePtr, texture);
            }
            KEY.client              = true;
            KEY.hash                = XXH3_64bits(PX.data(), PX.size());
            KEY.bytes               = PX.size();
            KEY.stride              = SHM.stride;
            KEY.shmFormat           = SHM.format;
            KEY.bufferSize          = st.bufferSize;
            KEY.texTransform        = sc<int>(TEX->m_transform);
            KEY.texType             = sc<int>(TEX->m_type);
            KEY.texOpaque           = TEX->m_opaque;
            KEY.texMag              = TEX->magFilter;
            KEY.texMin              = TEX->minFilter;
            KEY.texImageDescription = TEX->m_imageDescription.get();
            clientPixels            = &PX;
        }

        for (auto& e : g.entries) {
            if (e.key == KEY && e.monitor && e.buffer) {
                if (clientPixels && e.pixels != *clientPixels) { // 64-bit hash collision: never trust it
                    g.cCollisions++;
                    return ORIGINAL(self, statePtr, texture);
                }
                e.lastUse     = ++g.clock;
                e.lastUseTime = std::chrono::steady_clock::now();
                if (clientPixels) {
                    g.bypass--;
                    g.bypassClient--;
                    g.cHits++;
                } else
                    g.hits++;
                return e.buffer;
            }
        }

        // first sighting: stock path, remember the frame
        if (clientPixels) {
            if (std::ranges::find(g.seenClient, KEY) == g.seenClient.end()) {
                prune();
                g.seenClient.emplace_back(KEY);
                g.bypass--;
                g.bypassClient--;
                g.cFirstSeen++;
                return ORIGINAL(self, statePtr, texture);
            }
        } else {
            const bool SEEN = std::ranges::any_of(g.seen, [&](const WP<Aquamarine::IBuffer>& w) { return !w.expired() && w.get() == image.pBuffer.get(); });
            if (!SEEN) {
                prune();
                g.seen.emplace_back(image.pBuffer);
                g.firstSeen++;
                return ORIGINAL(self, statePtr, texture);
            }
        }

        // second sighting: render it once more into a buffer of its own and keep that
        auto opts   = OPTS;
        opts.length = 1;
        auto backend = MON->m_output->getBackend();
        auto primary = backend ? backend->getPrimary() : WP<Aquamarine::IBackendImplementation>{};
        auto SC      = Aquamarine::CSwapchain::create(MON->m_cursorSwapchain->getAllocator(), primary ? primary.lock() : backend);
        if (!SC || !SC->reconfigure(opts)) {
            g.failed++;
            return ORIGINAL(self, statePtr, texture);
        }

        // copy before rendering: the stock function cannot change the mirror, but keep it obvious
        std::vector<uint8_t> pixels;
        if (clientPixels)
            pixels = *clientPixels;

        const auto MAIN        = MON->m_cursorSwapchain;
        MON->m_cursorSwapchain = SC;
        SP<Aquamarine::IBuffer> out;
        try {
            out = ORIGINAL(self, statePtr, texture);
        } catch (...) {
            MON->m_cursorSwapchain = MAIN;
            throw;
        }
        const bool REPLACED    = MON->m_cursorSwapchain != SC; // the stock code recreated it (should not happen, see above)
        if (!REPLACED)
            MON->m_cursorSwapchain = MAIN;

        if (!out || REPLACED) {
            g.failed++;
            return out;
        }

        prune();
        if (g.entries.size() >= MAX_ENTRIES)
            g.entries.erase(std::ranges::min_element(g.entries, {}, &SEntry::lastUse));
        g.entries.emplace_back(SEntry{.key         = KEY,
                                      .frame       = image.pBuffer,
                                      .monitor     = MON,
                                      .swapchain   = SC,
                                      .buffer      = out,
                                      .lastUse     = ++g.clock,
                                      .pixels      = std::move(pixels),
                                      .lastUseTime = std::chrono::steady_clock::now()});
        if (clientPixels) {
            g.bypass--;
            g.bypassClient--;
            g.cStores++;
            std::erase(g.seenClient, KEY);
        } else
            g.stores++;
        return out;
    }
}

bool CursorPlane::init(std::string& err) {
    const auto ADDR = findFunction("renderHWCursorBuffer", "Pointer::CPointerManager::renderHWCursorBuffer(", err);
    if (!ADDR)
        return false;

    g.hook = HyprlandAPI::createFunctionHook(g_handle, ADDR, rc<void*>(&hkRender));
    if (!g.hook || !g.hook->hook()) {
        err = "could not hook CPointerManager::renderHWCursorBuffer";
        if (g.hook)
            HyprlandAPI::removeFunctionHook(g_handle, g.hook);
        g.hook = nullptr;
        return false;
    }
    return true;
}

void CursorPlane::onMonitorChanged() {
    // hotplug: drop buffers kept for monitors that are gone (and everything else stale)
    prune();
}

void CursorPlane::shutdown() {
    if (g.hook) {
        HyprlandAPI::removeFunctionHook(g_handle, g.hook);
        g.hook = nullptr;
    }
    // a kept buffer still on a plane stays alive through the plane's own reference
    g.entries.clear();
    g.seen.clear();
    g.seenClient.clear();
}

std::string CursorPlane::status(bool json) {
    size_t bytes = 0, clientEntries = 0;
    for (const auto& e : g.entries) {
        bytes += sc<size_t>(e.key.planeSize.x * e.key.planeSize.y * 4) + e.pixels.size();
        clientEntries += e.key.client;
    }
    const bool ON = g_config.cursorPlaneCache && g_config.cursorPlaneCache->value();
    if (json)
        return std::format(
            R"({{"hooked":{},"enabled":{},"entries":{},"bytes":{},"hits":{},"stores":{},"first_seen":{},"bypass":{},"failed":{},"client":{{"enabled":{},"entries":{},"hits":{},"stores":{},"first_seen":{},"stock":{},"off":{},"no_state":{},"not_shm":{},"partial_damage":{},"collisions":{}}}}})",
            !!g.hook, ON, g.entries.size(), bytes, g.hits, g.stores, g.firstSeen, g.bypass, g.failed, clientEnabled(), clientEntries, g.cHits, g.cStores, g.cFirstSeen, g.bypassClient, g.cOff,
            g.cNoState, g.cNotShm, g.cPartial, g.cCollisions);
    return std::format("cursor plane cache: {} {} entries={} ({} KiB) hits={} stores={} first_seen={} bypass={} (allocator {} / client surface {} / plane size {}) failed={}\n"
                       "  client surfaces: {} entries={} hits={} stores={} first_seen={} stock={} (off {} / no shm state {} / not shm {} / partial damage {} / collisions {})\n",
                       g.hook ? "hooked" : "not hooked", ON ? "on" : "off", g.entries.size(), bytes / 1024, g.hits, g.stores, g.firstSeen, g.bypass, g.bypassAlloc, g.bypassClient,
                       g.bypassPlane, g.failed, clientEnabled() ? "on" : "off", clientEntries, g.cHits, g.cStores, g.cFirstSeen, g.bypassClient, g.cOff, g.cNoState, g.cNotShm, g.cPartial,
                       g.cCollisions);
}
