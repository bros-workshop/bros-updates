#pragma once

#include "world-sampler.hpp"
#include "world-interior.hpp"
#include <hyprland/src/desktop/view/Popup.hpp>
#include <hyprland/src/desktop/rule/windowRule/WindowRuleApplicator.hpp>
#include <hyprland/src/desktop/view/window/WindowBackend.hpp>
#include <hyprland/src/managers/SessionLockManager.hpp>
#include <hyprland/src/managers/eventLoop/EventLoopManager.hpp>
#include <hyprland/src/managers/input/InputManager.hpp>
#include <hyprland/src/managers/input/TextInput.hpp>
#include <hyprland/src/protocols/ContentType.hpp>
#include <hyprland/src/protocols/TextInputV3.hpp>
#include <hyprland/src/protocols/core/Compositor.hpp>
#include <hyprland/src/render/Context.hpp>
#include <hyprland/src/render/OpenGL.hpp>

#include <cctype>
#include <sstream>
#include <sys/socket.h>
#include <sys/un.h>

namespace bruddy {
using Clock = std::chrono::steady_clock;
using namespace std::chrono_literals;

// The worker's private datagram socket. The token is random and only the worker and the compositor know it.
inline int listener(const std::string& token) {
    if (token.size() != 32 || !std::ranges::all_of(token, [](unsigned char ch) { return std::isxdigit(ch); }))
        return -1;
    const int fd = socket(AF_UNIX, SOCK_DGRAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
    const auto name = "bruddy-world-" + token;
    sockaddr_un peer{};
    peer.sun_family = AF_UNIX;
    std::memcpy(peer.sun_path + 1, name.data(), name.size());
    if (fd >= 0 && !connect(fd, reinterpret_cast<const sockaddr*>(&peer), offsetof(sockaddr_un, sun_path) + 1 + name.size()))
        return fd;
    if (fd >= 0) close(fd);
    return -1;
}

class WorldView {
  public:
    // He is in the air over a turning cube and needs a spot on the page that is arriving. What settles after a second
    // on a page he already lives in is good enough to come down on.
    bool landing = false;

    void start() {
        timer = makeShared<CEventLoopTimer>(std::nullopt, [this](auto, void*) {
            const auto mon = Desktop::focusState()->monitor();
            if (fd >= 0 && mon && mon->m_dpmsStatus)
                mon->scheduleFrame();
        }, nullptr);
        g_pEventLoopManager->addTimer(timer);
        newText = PROTO::textInputV3->m_events.newTextInput.listen([this](const auto& input) {
            std::erase_if(textObjects, [](const auto& obj) { return !obj.input.lock(); });
            textObjects.push_back({input, input->m_events.onCommit.listen([this] {
                if (fd >= 0 && map.ready()) place();
            })});
        });
        // Only an interruption. No key identity, text or input state is retained.
        editing = Event::bus()->m_events.input.keyboard.key.listen([this](const auto&, Event::SCallbackInfo&) {
            lastKey = Clock::now();
            if (fd >= 0 && (shelf || strip.pending() || !places.empty() || Clock::now()<avoidHomes)) {
                avoidShelf = Clock::now()+5s;
                if (Clock::now()<avoidHomes || (home && (home->kind=="bar" || Clock::now()<movingUntil))) {
                    avoidHomes=Clock::now()+5s;
                    if (const auto mon=Desktop::focusState()->monitor(); mon && assigned) yield(mon,Clock::now());
                    settleAt=avoidHomes;
                    arm(5s);
                } else if (perched) place();
            }
        });
        pointer = Event::bus()->m_events.input.mouse.move.listen([this](const Vector2D&, Event::SCallbackInfo&) {
            if (fd >= 0 && menu)
                arm(16ms);
            else if (fd >= 0 && map.ready())
                place();
        });
    }

    void stop() {
        disable();
        newText.reset();
        pointer.reset();
        editing.reset();
        sourceCommit.reset();
        g_pEventLoopManager->removeTimer(timer);
        timer.reset();
        if (Render::GL::g_pHyprOpenGL) {
            Render::GL::g_pHyprOpenGL->makeEGLCurrent();
            sampler.close();
            strip.close();
            fineSelf.close();
            finePointer.close();
        }
    }

    std::string command(const std::string& command) {
        std::istringstream in(command);
        std::string verb, setting, token, extra;
        in >> verb >> setting;
        if (verb != "bruddyworld")
            return "invalid Little Bro command";
        if (setting == "bubble") {
            int x, y, w, h;
            if (!(in >> x >> y >> w >> h) || (in >> extra) || w < 0 || h < 0 ||
                w > 4096 || h > 4096 || (!w != !h))
                return "invalid bubble bounds";
            if (!w) {
                bubble.reset();
                return "ok";
            }
            if (fd < 0 || !owner.lock() || !map.ready() || revoked || repaintAt || menu)
                return "no active window";
            // Never store speech or publish its location. The worker owns
            // one visible bubble and clears this reservation when it closes.
            bubble = Footprint{x-box.x, y-box.y, x-box.x+w, y-box.y+h};
            return "ok";
        }
        // A monotonic counter lets the guest check quiescence without
        // attaching a tracer or logging any data about the focused app.
        if (setting == "scans")
            return std::to_string(scans);
        if (setting == "off") {
            disable();
            return "ok";
        }
        if (setting == "visit") {
            if (map.ready() && !dirty && Clock::now()>=avoidShelf && (home || visitHeights))
                place(visitHeights ? visitHeights : 1);
            return "ok";
        }
        int height = 0;
        if (!(in >> height >> token) || (in >> extra) ||
            (setting != "camp" && setting != "wander" && setting != "live") ||
            height < 48 || height > 96)
            return "invalid Little Bro world settings";
        disable();
        fd = listener(token);
        if (fd < 0) return "Little Bro world listener unavailable";
        size = height;
        visitHeights = setting == "camp" ? 0 : setting == "wander" ? 1.6 : 2.8;
        campDelay = setting == "camp" ? 2s : setting == "wander" ? 1000ms : 500ms;
        travelDelay = setting == "camp" ? 500ms : setting == "wander" ? 167ms : 84ms;
        arm(1ms);
        return "ok";
    }

    void disable() {
        if (fd >= 0)
            close(std::exchange(fd, -1));
        forget();
        if (timer) timer->updateTimeout(std::nullopt);
        menu = false;
        published.clear();
    }

    // Called only while a bubble is pending or visible. Reuse the map
    // already built for movement. No new sampling or window text.
    std::string speech(const PHLWINDOW& focus, const PHLMONITOR& mon) const {
        if (!g_pInputManager || menu || !speechInputClear(
                std::chrono::duration<double>(Clock::now()-lastKey).count(), g_pInputManager->hasHeldButtons()))
            return "{}";
        const auto mouse = g_pInputManager->getMouseCoordsInternal();
        auto result = std::format(R"({{"pointer":[{},{}])", mouse.x, mouse.y);
        if (focus) {
            const auto surface = focus->resource();
            if (!surface || sensitive(surface) || focus->m_ruleApplicator->noScreenShare().valueOrDefault() ||
                focus->popupMappedTreeSize() || !focus->presentation().visibleOnMonitor(mon))
                return "{}";
            const auto bounds = area(focus);
            auto* text = g_pInputManager->m_relay.getFocusedTextInput();
            if (text && text->isEnabled() && text->hasCursorRectangle()) {
                const auto caret = text->cursorBox();
                result += std::format(R"(,"caret":[{},{},{},{}])", bounds.x+caret.x, bounds.y+caret.y,
                                      caret.w, caret.h);
            }
            if (owner.lock() == focus && box == bounds && map.ready() && !dirty && !revoked && !repaintAt) {
                const auto now = seconds(Clock::now());
                result += R"(,"busy":")";
                for (int i = 0; i < columns*rows; ++i)
                    result += map.busy(i, now) ? '1' : '0';
                result += '"';
            }
        }
        return result + "}";
    }

    std::string context(const PHLWINDOW& window, const PHLMONITOR& mon) const {
        if (!eligible(window, mon))
            return "{}";
        const auto& app = window->metadata().appID();
        const auto& title = window->metadata().title();
        if (app.size() > 384 || title.size() > 3072)
            return "{}";
        return std::format(R"({{"class":"{}","title":"{}","contentType":"{}"}})",
                           escapeJSONStrings(app), escapeJSONStrings(title),
                           NContentType::toString(window->getContentType()));
    }

    void frame(const Event::SRenderStageEvent& event, unsigned (*windowId)(const PHLWINDOW&)) {
        // On Halfpipe a frame in which only a border turned has no last moment. The frame arm() asked for may be
        // one of those, and nobody would ask again, so look at its end instead.
        if (event.stage == RENDER_PRE)
            looked = false;
        const bool turned = event.stage == RENDER_POST && !looked;
        if (event.stage == RENDER_LAST_MOMENT)
            looked = true;
        else if (!turned)
            return;
        if ((!turned && (!event.context || event.context->get().m_renderingCapture)) ||
            event.monitor != Desktop::focusState()->monitor() ||
            (fd < 0 && !sampler.pending() && !strip.pending() && !fineSelf.pending() && !finePointer.pending()))
            return;
        const auto window = Desktop::focusState()->window();
        // Popups are occluders only. Never bind the parent or popup texture while mapped.
        const auto popup = window && window->popupMappedTreeSize();
        const auto source = popup ? nullptr : eligible(window, event.monitor);
        const bool wasMenu = menu;
        menu = popup && eligible(window, event.monitor, true);
        if (menu) {
            if (owner.lock()) forget();
            sendMenu(window, event.monitor, windowId(window));
        } else if (wasMenu)
            emit("featureless");
        const CBox next = source ? area(window) : CBox{};
        if ((source && (window != owner.lock() || next != box)) || (!source && owner.lock())) {
            forget();
            if (source) {
                owner = window;
                box = next;
                id = windowId(window);
                sourceCommit = source->m_events.commit.listen([this, weak = WP<CWLSurfaceResource>{source}] {
                    if (const auto current = weak.lock(); current && (!current->m_current.damage.empty() ||
                        !current->m_current.bufferDamage.empty() || current->m_current.updated.bits.viewport)) {
                        dirty = true;
                        yieldToDamage(current->m_current);
                        fineDirty = true;
                        arm(1ms);
                    }
                });
                dirty = true;
            }
            emit("featureless");
        }

        const auto now = Clock::now();
        if (repaintAt) {
            const auto deadline = *repaintAt+115ms;
            if (now >= deadline) revoke(event.monitor, now);
            else arm(deadline-now);
        }
        refine(source, now);
        if (strip.pending()) {
            Patch data{};
            if (strip.take(data, source && stripGeneration == generation && !dirty)) {
                const auto nextShelf = shelfBelow(data, box.w, box.h, size);
                if (nextShelf != shelf) {
                    shelf = nextShelf;
                    stableAt = now+1s;
                    if (shelf) arm(1s);
                    place();
                }
            }
            if (strip.pending()) arm(16ms);
        }
        if (shelf && stableAt != Clock::time_point{}) {
            if (now >= stableAt) {
                stableAt = {};
                place();
            } else arm(stableAt-now);
        }
        if (source && settleAt != Clock::time_point{}) {
            if (now >= settleAt) {
                settleAt = {};
                place();
            } else arm(settleAt-now);
        }
        if (sampler.pending()) {
            Sample data{};
            if (sampler.take(data, source && pendingGeneration == generation)) {
                // Eligibility has just been checked again, including the active input purpose.
                const Scene scene{box.w,box.h,double(size),{},{},workspace(window)};
                if (repaintAt) {
                    if (bubble && map.changed(*bubble, interior, data, scene))
                        hush(event.monitor);
                    if (assigned && map.changed(painted(now), interior, data, scene)) {
                        revoke(event.monitor, now);
                        arm(1ms);
                        return;
                    }
                    // Check any further repaint that arrived after submission.
                    // A stream of repaints cannot reset the deadline forever.
                    repaintAt = queuedAt;
                    queuedAt.reset();
                }
                map.update(data.cells, seconds(now));
                if (!dirty) margins = data.margins;
                interior=data.interior;
                revoked=false;
                if (now>=movingUntil) fallFrom.reset();
                auto next=homes(interior,scene);
                ground.observe(places,next,scene,seconds(now));
                if (landing && places.empty()) for (auto& h : next) h.ready=seconds(now);
                places=std::move(next);
                if (fallFrom && home && now<movingUntil) {
                    // A full repaint during the jump need not end it. Check
                    // the landing and the swept area against the new map.
                    const bool landed=std::ranges::any_of(places,[&](const auto& h) {
                        return h.supports(*home) && h.point.y==home->point.y;
                    });
                    if (!landed || routeTo(interior,scene,fallFrom,*home,true)!="drop")
                        yield(event.monitor,now);
                }
                place();
            }
            if (sampler.pending()) {
                arm(16ms);
                return;
            }
        }
        if (!source || !dirty || strip.pending())
            return;
        const auto interval = repaintAt || (home && now<movingUntil) ? 67ms : now < movingUntil ? travelDelay : campDelay;
        if (now < lastSample+interval) {
            arm(lastSample+interval-now);
            return;
        }
        const auto tex = source->m_current.texture;
        if (!tex || !tex->m_texID)
            return;
        dirty = false;
        lastSample = now;
        pendingGeneration = generation;
        if (sampler.submit(tex->m_texID, tex->m_type == Render::TEXTURE_EXTERNAL, {}, false, size*2.f/(3*box.w), box.h, box.w)) {
            ++scans;
            queuedAt.reset();
            // One extra, rate-limited readback on dirty frames only. Use the
            // ordinary camp cadence even during high-frequency travel.
            if (box.h >= 192 && box.w >= size*4 && box.w <= 2048 && now >= nextStrip) {
                stripGeneration = generation;
                nextStrip = now+campDelay;
                const auto span = float(192/box.h);
                strip.submit(tex->m_texID, tex->m_type == Render::TEXTURE_EXTERNAL, {0.f, 1-span, 1.f, span});
            }
            arm(16ms);
        } else if (repaintAt) {
            revoke(event.monitor,now);
        }
    }

  private:
    static bool workspace(const PHLWINDOW& window) {
        std::string app=window->metadata().appID();
        std::ranges::transform(app, app.begin(), [](unsigned char c) { return char(std::tolower(c)); });
        return app=="com.t3tools.t3code" || app=="t3code";
    }

    static CBox area(const PHLWINDOW& w) {
        using G = Desktop::View::IGeometric;
        const auto drawn = w->presentation().renderPresentation();
        const auto pos = w->position(G::GEOMETRIC_CURRENT) + drawn.workspaceOffset + drawn.floatingOffset;
        return {pos, w->size(G::GEOMETRIC_CURRENT)};
    }

    bool sensitive(const SP<CWLSurfaceResource>& source) const {
        auto* active = g_pInputManager->m_relay.getFocusedTextInput();
        bool matched = false;
        for (const auto& watch : textObjects) {
            const auto input = watch.input.lock();
            if (!input || input->client() != source->client() || !input->m_current.enabled.value)
                continue;
            matched = true;
            const auto content = input->m_current.contentType;
            if (content.purpose == ZWP_TEXT_INPUT_V3_CONTENT_PURPOSE_PASSWORD ||
                content.purpose == ZWP_TEXT_INPUT_V3_CONTENT_PURPOSE_PIN ||
                (content.hint & (ZWP_TEXT_INPUT_V3_CONTENT_HINT_HIDDEN_TEXT | ZWP_TEXT_INPUT_V3_CONTENT_HINT_SENSITIVE_DATA)))
                return true;
        }
        if (active && active->isEnabled())
            return !active->isV3() || !matched || active->focusedSurface() != source;
        return false;
    }

    SP<CWLSurfaceResource> eligible(const PHLWINDOW& w, const PHLMONITOR& mon, bool geometryOnly = false) const {
        if (fd < 0 || !mon || !mon->m_dpmsStatus || mon->isMirror() ||
            g_pSessionLockManager->isSessionLocked() || !w || w != Desktop::focusState()->window() ||
            !w->mapped() || w->isHidden() || (!geometryOnly && w->popupMappedTreeSize() != 0) ||
            w->backend().isX11() || w->m_ruleApplicator->noScreenShare().valueOrDefault() ||
            !w->presentation().visibleOnMonitor(mon))
            return nullptr;
        const auto b = area(w);
        const auto fullscreen = Fullscreen::controller()->getFullscreenModes(w).internal;
        // A tall tiled pane can have a quiet inside edge even when the
        // wallpaper seam itself is only ten pixels wide.
        const bool split = fullscreen == Fullscreen::FSMODE_NONE && b.w < mon->m_size.x*.8;
        if (fullscreen == Fullscreen::FSMODE_NONE &&
            (b.h < mon->m_size.y*.72 || (split && (w->isFloating() || b.w < size*3))))
            return nullptr;
        if (b.x < mon->m_position.x-1 || b.y < mon->m_position.y-1 ||
            b.x+b.w > mon->m_position.x+mon->m_size.x+1 || b.y+b.h > mon->m_position.y+mon->m_size.y+1)
            return nullptr;
        bool neighbor = false;
        for (const auto& other : Desktop::windowState()->windows()) {
            if (!other || other == w || !other->mapped() || other->isHidden() ||
                !other->presentation().visibleOnMonitor(mon))
                continue;
            const auto next = area(other);
            if (next.overlaps(b))
                return nullptr;
            if (split && !other->isFloating() && next.h >= mon->m_size.y*.72 &&
                std::abs(next.y-b.y) <= 24 && std::min(std::abs(next.x-b.x-b.w), std::abs(b.x-next.x-next.w)) <= 24)
                neighbor = true;
        }
        if (split && !neighbor)
            return nullptr;
        const auto source = w->resource();
        if (!source || source->hasVisibleSubsurface() || sensitive(source))
            return nullptr;
        if (const auto type = source->m_contentType.lock(); type &&
            (type->m_value == NContentType::CONTENT_TYPE_GAME ||
             (type->m_value == NContentType::CONTENT_TYPE_VIDEO && fullscreen == Fullscreen::FSMODE_FULLSCREEN)))
            return nullptr;
        const auto& s = source->m_current;
        if (!s.texture || s.transform != WL_OUTPUT_TRANSFORM_NORMAL ||
            s.texture->m_transform != HYPRUTILS_TRANSFORM_NORMAL || s.viewport.hasSource ||
            s.offset != Vector2D{} || std::abs(s.size.x-b.w) > 2 || std::abs(s.size.y-b.h) > 2)
            return nullptr;
        if (s.texture->m_type != Render::TEXTURE_RGBA && s.texture->m_type != Render::TEXTURE_RGBX &&
            s.texture->m_type != Render::TEXTURE_EXTERNAL)
            return nullptr;
        for (size_t i : {2, 3}) {
            for (const auto& ref : mon->m_layerSurfaceLayers[i]) {
                const auto layer = ref.lock();
                if (!layer || !layer->mapped() || layer->isHiddenByFullscreen(mon))
                    continue;
                if (layer->m_namespace.starts_with("hyprbro-zone") || layer->m_namespace.starts_with("hyprbro-saver") ||
                    (layer->m_ruleApplicator->noScreenShare().valueOrDefault() && layer->m_geometry.overlaps(b)))
                    return nullptr;
            }
        }
        auto holes = CRegion{CBox{0, 0, s.size.x, s.size.y}};
        holes.subtract(s.opaque);
        // The compositor releases synchronous Wayland buffers after uploading them.
        return (s.texture->m_opaque || (s.buffer && s.buffer->m_opaque) || holes.empty()) ? source : nullptr;
    }

    void sendMenu(const PHLWINDOW& window, const PHLMONITOR& mon, unsigned ownerId) {
        // Quantize gaze relative to the popup. Outside it, retain only the direction.
        std::string cue;
        const auto head = window->popupHead();
        head->breadthfirst([&](const auto& popup, void*) {
            if (popup == head || !popup->mapped())
                return;
            const auto p = popup->coordsGlobal();
            const auto s = popup->size();
            if (cue.empty()) {
                const auto delta = g_pInputManager->getMouseCoordsInternal() - p;
                cue = std::format("menu {} {} {} {}", mon->m_id, ownerId,
                    int(std::round(std::clamp(delta.x, -96., s.x+96)/24)),
                    int(std::round(std::clamp(delta.y, -96., s.y+96)/24)));
            }
            cue += std::format(" {} {} {} {}", int(std::floor(p.x)), int(std::floor(p.y)),
                               int(std::ceil(p.x+s.x)-std::floor(p.x)), int(std::ceil(p.y+s.y)-std::floor(p.y)));
        }, nullptr);
        emit(cue.empty() || cue.size() > 1024 ? "featureless" : cue);
    }

    void forget() {
        ++generation;
        owner.reset();
        sourceCommit.reset();
        map.clear();
        places.clear();
        interior.fill(0);
        home.reset();
        fallFrom.reset();
        ground={};
        avoidHomes={};
        trip=0;
        margins.reset();
        bubble.reset();
        revoked=false;
        repaintAt.reset();
        queuedAt.reset();
        leaning.reset();
        assigned.reset();
        shelf.reset();
        perched = false;
        nextStrip = stableAt = avoidShelf = {};
        dirty = false;
        lastSample = {};
        settleAt = {};
        fineDirty = false;
        nextFine = {};
        travelFrom.reset();
        movingUntil = {};
        fineValid = {};
        fineCells = {};
    }

    void refine(const SP<CWLSurfaceResource>& source, Clock::time_point now) {
        bool finished = false;
        const std::array<Sampler<true>*, 2> samplers{&fineSelf, &finePointer};
        for (size_t i = 0; i < samplers.size(); ++i) {
            auto& quality = *samplers[i];
            if (!quality.pending())
                continue;
            Patch next{};
            const bool same = source && finePending == generation;
            if (quality.take(next, same)) {
                if (fineValid[i] && fineAt[i] == pendingAt[i] && assigned) {
                    int changed = 0;
                    for (size_t n = 0; n < next.size(); ++n)
                        changed += std::abs(int(next[n])-int(fineCells[i][n])) >= 38;
                    if (changed > int(next.size()/6)) {
                        const auto changedAt = i == 0 ? *assigned : Point{fineAt[i].x+64, fineAt[i].y+64};
                        map.disturbed({box.w, box.h, double(size), {}, {}}, changedAt, seconds(now));
                        finished = true;
                    }
                }
                fineCells[i] = next;
                fineAt[i] = pendingAt[i];
                fineValid[i] = true;
            }
        }
        if (fineSelf.pending() || finePointer.pending())
            arm(16ms);
        if (finished)
            place();
        if (!source || !visitHeights || !assigned || !fineDirty || box.w < 128 || box.h < 128 ||
            now < nextFine || fineSelf.pending() || finePointer.pending() || !source->m_current.texture->m_texID)
            return;
        const auto cursor = g_pInputManager->getMouseCoordsInternal();
        const Point pointer{cursor.x-box.x, cursor.y-box.y};
        const bool nearby = std::hypot(pointer.x-assigned->x, pointer.y-assigned->y) <= 2.8*size;
        const std::array<Point, 2> centers{Point{assigned->x, assigned->y-.5*size}, pointer};
        const auto texture = source->m_current.texture;
        for (size_t i = 0; i < (nearby ? centers.size() : 1); ++i) {
            const auto center = centers[i];
            const auto x = std::clamp(std::round((center.x-64)/2)*2, 0., box.w-128);
            const auto y = std::clamp(std::round((center.y-64)/2)*2, 0., box.h-128);
            pendingAt[i] = {x, y};
            if (i && std::abs(x-pendingAt[0].x) < 32 && std::abs(y-pendingAt[0].y) < 32)
                continue;
            samplers[i]->submit(texture->m_texID, texture->m_type == Render::TEXTURE_EXTERNAL,
                                {float(x/box.w), float(y/box.h), float(128/box.w), float(128/box.h)});
        }
        fineDirty = false;
        finePending = generation;
        nextFine = now+(now < movingUntil ? 67ms : 250ms);
        arm(16ms);
    }

    Footprint painted(Clock::time_point now) const {
        const auto spot = assigned ? *assigned : *leaning;
        const auto from = travelFrom && now < movingUntil ? *travelFrom : spot;
        auto tile = Footprint::trip(from, spot, size);
        if (leaning) tile.bottom = spot.y+size*.56;
        return tile;
    }

    void hush(const PHLMONITOR& mon) {
        bubble.reset();
        // Consecutive bubbles at the same home must each be dismissible.
        notify(std::format("hush {} {}",mon->m_id,id));
    }

    void yieldToDamage(const SSurfaceState& state) {
        if (!assigned && !leaning && !margins && !bubble && !shelf)
            return;
        const auto mon = Desktop::focusState()->monitor();
        if (!mon)
            return;
        // Losing the keyboard repaints a window, a frame before its page turns away. He is not in the way there.
        if (const auto w = owner.lock(); w && w->m_workspace != mon->m_activeWorkspace && w->m_workspace != mon->m_activeSpecialWorkspace)
            return;
        auto damage = state.damage.copy();
        if (state.updated.bits.viewport || (!state.bufferDamage.empty() &&
            (state.bufferSize.x <= 0 || state.bufferSize.y <= 0))) {
            damage.add(0,0,box.w,box.h);
        } else if (!state.bufferDamage.empty()) {
            auto fromBuffer = state.bufferDamage.copy();
            fromBuffer.scale({box.w/state.bufferSize.x, box.h/state.bufferSize.y});
            damage.add(fromBuffer.expand(1));
        }
        const auto rects=damage.getRects();
        const auto touches=[&](const Footprint& area) {
            return std::ranges::any_of(rects,[&](const auto& r) {
                return area.touches(r.x1,r.y1,r.x2,r.y2);
            });
        };
        const auto now = Clock::now();
        const bool full = !state.updated.bits.viewport && state.bufferSize.x > 0 && state.bufferSize.y > 0 &&
            std::ranges::any_of(rects,[&](const auto& r) {
                return r.x1 <= 1 && r.y1 <= 1 && r.x2 >= box.w-1 && r.y2 >= box.h-1;
            });
        // Some clients mark the entire surface dirty even for an unrelated
        // cursor blink. Hold only a measured seat, never a speculative grip.
        if (full && assigned && !perched && !leaning && !revoked && map.ready()) {
            if (!repaintAt) {
                ++generation; // a pre-damage fence cannot clear this check
                repaintAt=now;
            } else if (sampler.pending() && pendingGeneration == generation && !queuedAt) {
                queuedAt=now;
            }
            return;
        }
        if (bubble && touches(*bubble)) hush(mon);
        if (margins) {
            // Invalidate only changed bands. Typing elsewhere leaves the grip intact.
            const double step = box.h/marginBands, width = size*2./3;
            const auto left = margins->begin(), right = left+marginBands;
            for (const auto& rect : rects) {
                const int first = std::clamp(int(rect.y1/step), 0, marginBands);
                const int end = std::clamp(int(std::ceil(rect.y2/step)), 0, marginBands);
                if (rect.x1 < width) std::fill(left+first, left+end, 255);
                if (rect.x2 > box.w-width) std::fill(right+first, right+end, 255);
            }
        }
        bool lostShelf=false;
        if (shelf && touches({shelf->x,shelf->y-size*1.42,box.w,shelf->y+shelf->height})) {
            lostShelf=perched;
            shelf.reset();
            avoidShelf = now+5s;
        }
        if ((!assigned && !leaning) || (!lostShelf && !touches(painted(now))))
            return;
        revoke(mon,now);
    }

    void revoke(const PHLMONITOR& mon, Clock::time_point now) {
        // Revoke in this commit, before a timer, pointer event or older
        // fence can offer the same place again. Only fresh data can reopen it.
        ++generation;
        revoked=true;
        dirty=true;
        places.clear();
        shelf.reset();
        margins.reset();
        settleAt={};
        fineValid={};
        yield(mon, now);
        movingUntil = now+900ms;
    }

    void yield(const PHLMONITOR& mon, Clock::time_point now) {
        const auto spot=assigned ? assigned : leaning;
        if (!spot) return;
        map.disturbed({box.w, box.h, double(size), {}, {}}, *spot, seconds(now));
        home.reset();
        fallFrom.reset();
        assigned.reset();
        leaning.reset();
        bubble.reset();
        repaintAt.reset();
        queuedAt.reset();
        perched=false;
        travelFrom.reset();
        emit(std::format("yield {} {}", mon->m_id, id));
    }

    void place(double visit = 0) {
        if (!map.ready() || revoked)
            return;
        const auto now = Clock::now();
        const auto mon = Desktop::focusState()->monitor();
        const auto window = owner.lock();
        const auto source = eligible(window, mon);
        if (!source || area(window) != box) {
            forget();
            emit("featureless");
            return;
        }
        const auto mouse = g_pInputManager->getMouseCoordsInternal();
        Scene scene{box.w, box.h, double(size), Point{mouse.x-box.x, mouse.y-box.y}, {}};
        scene.workspace = workspace(window);
        if (auto* text = g_pInputManager->m_relay.getFocusedTextInput(); text && text->isEnabled() && text->hasCursorRectangle()) {
            const auto caret = text->cursorBox();
            scene.caret = Point{caret.x+caret.w*.5, caret.y+caret.h*.5};
        }
        if (assigned) {
            const auto from = travelFrom && now < movingUntil ? *travelFrom : *assigned;
            const auto near = [&](const auto& point) {
                return point && point->x >= std::min(from.x, assigned->x)-size &&
                       point->x <= std::max(from.x, assigned->x)+size &&
                       point->y >= std::min(from.y,assigned->y)-size*1.5 &&
                       point->y <= std::max(from.y,assigned->y)+size*.45;
            };
            if (near(scene.pointer) || near(scene.caret) || (home && home->near(scene,from.x)))
                yield(mon, now);
        }
        if (repaintAt) return;
        perched = false;
        if (now<avoidHomes) {
            settleAt=avoidHomes;
            arm(avoidHomes-now);
            return;
        }
        if (!places.empty()) {
            auto next = chooseHome(places, scene, home, now < avoidShelf, visit ? ++trip : 0,
                                   seconds(now), &interior);
            if (next) {
                const auto p=next->point;
                if (home && home->point==p && home->kind==next->kind &&
                    home->left==next->left && home->right==next->right &&
                    home->gap==next->gap && assigned && !visit) {
                    home=next;
                    return;
                }
                // Keep the old contact until we have checked a way down.
                // A ride must be the single shift approved by chooseHome.
                const auto route=tripRoute(interior,scene,home,*next,visit!=0);
                fallFrom=route=="fall" ? home : std::nullopt;
                const double feature=route=="slide" ? home->wall : route=="climb_box" ? next->wall : next->gap;
                travelFrom=home && !next->riding && route!="hide" && route!="fold" ? assigned : std::nullopt;
                movingUntil=now+(visit ? 16s : fallFrom ? 1500ms : 1s);
                home=next;
                assigned=p;
                leaning.reset();
                emit(std::format("camp {} {} {:.2f} {:.2f} {} {:.2f} {:.2f} {} {:.2f}", mon->m_id,id,
                                 box.x+p.x,box.y+p.y,next->kind,box.x+next->left,box.x+next->right,route,box.x+feature));
                return;
            }
            if (visit && home) return;
            // Reconsider a newly settled run once, without another readback.
            double ready=0;
            for (const auto& h : places)
                if (h.ready>seconds(now) && (!ready || h.ready<ready)) ready=h.ready;
            if (ready) {
                settleAt=Clock::time_point(std::chrono::ceil<Clock::duration>(std::chrono::duration<double>(ready)));
                arm(settleAt-now);
                if (!assigned && !leaning) return;
            }
            // A measured column supersedes any speculative edge. If it
            // needs to settle, or a pointer blocks it, wait out of the way.
            if (std::ranges::all_of(places,[](const Home& h) { return h.kind=="column"; })) {
                if (assigned || leaning) yield(mon,now);
                else emit(std::format("busy {} {}", mon->m_id, id));
                return;
            }
        }
        if (home && assigned) yield(mon,now);
        home.reset();
        fallFrom.reset();
        double waitUntil = 0;
        if (const auto camp = map.place(scene, seconds(now), visit, &waitUntil)) {
            leaning.reset();
            if (!assigned || *assigned != camp->point) {
                if (assigned) {
                    travelFrom = camp->walkHere ? assigned : std::nullopt;
                    const auto distance = std::abs(assigned->x-camp->point.x);
                    const auto milliseconds = travelFrom ? int(450+distance*2560/size) : 900;
                    movingUntil = now+std::chrono::milliseconds(milliseconds);
                }
                fineDirty = true;
                if (visitHeights) arm(1ms);
            }
            assigned = camp->point;
            if (shelf && (shelf->near(scene.pointer, size*1.3) || shelf->near(scene.caret, size*1.3)))
                avoidShelf = now+5s;
            if (shelf && stableAt == Clock::time_point{} && now >= avoidShelf &&
                camp->point.x-size*.75 > shelf->x+shelf->width && camp->point.y > shelf->y &&
                camp->point.x-shelf->x-shelf->width < size*4) {
                perched = true;
                emit(std::format("camp {} {} {:.2f} {:.2f} ledge {:.2f} {:.2f} {:.2f} {:.2f}",
                                 mon->m_id, id, box.x+shelf->x+shelf->width-size,
                                 box.y+shelf->y, box.x+shelf->x, box.y+shelf->y, shelf->width, shelf->height));
                return;
            }
            emit(std::format("camp {} {} {:.2f} {:.2f} {}", mon->m_id, id,
                             box.x+camp->point.x, box.y+camp->point.y, camp->walkHere ? "walk" : "fold"));
        } else {
            assigned.reset();
            if (waitUntil && !leaning) {
                settleAt=Clock::time_point(std::chrono::ceil<Clock::duration>(std::chrono::duration<double>(waitUntil)));
                arm(settleAt-now);
                emit(std::format("busy {} {}", mon->m_id, id));
                return;
            }
            if (margins && Fullscreen::controller()->getFullscreenWindow(mon) != window) {
                const double left = box.x-mon->m_position.x, right = mon->m_size.x-left-box.w;
                leaning = sideSpot(*margins, scene, left <= 24, right <= 24, leaning);
            } else leaning.reset();
            if (leaning) {
                // Send a grip and a coarse gaze direction, never the pointer or samples.
                const double dx = scene.pointer->x-leaning->x, dy = leaning->y-scene.pointer->y;
                const double scale = 6/std::max(double(size), std::hypot(dx, dy));
                emit(std::format("lean {} {} {:.2f} {:.2f} {} {}", mon->m_id, id,
                    box.x+leaning->x, box.y+leaning->y, std::lround(dx*scale), std::lround(dy*scale)));
            } else
                emit(std::format("busy {} {}", mon->m_id, id));
            if (lastSample+1250ms > now) {
                settleAt = lastSample+1250ms;
                arm(settleAt-now);
            }
        }
    }

    bool notify(const std::string& data) {
        return fd>=0 && send(fd,data.data(),data.size(),MSG_DONTWAIT | MSG_NOSIGNAL)>=0;
    }

    void emit(const std::string& data) {
        if (data != published && notify(data))
            published = data;
    }

    void arm(Clock::duration delay) {
        if (timer && (!timer->armed() || timer->leftUs() > std::chrono::duration<double, std::micro>(delay).count())) {
            timer->updateTimeout(delay);
            g_pEventLoopManager->scheduleRecalc();
        }
    }

    static double seconds(Clock::time_point value) {
        return std::chrono::duration<double>(value.time_since_epoch()).count();
    }

    Interior interior{};
    std::vector<Home> places;
    std::optional<Home> home, fallFrom;
    Ground ground;
    Clock::time_point lastKey{}, avoidHomes{};
    unsigned trip=0;
    uint64_t scans=0;
    Sampler<> sampler;
    Sampler<true> fineSelf, finePointer, strip;
    std::optional<Shelf> shelf;
    unsigned stripGeneration = 0;
    bool perched = false;
    Clock::time_point stableAt{}, nextStrip{}, avoidShelf{};
    std::array<Patch, 2> fineCells{};
    std::array<Point, 2> fineAt{}, pendingAt{};
    std::array<bool, 2> fineValid{};
    unsigned finePending = 0;
    Clock::time_point nextFine{};
    WorldMap map;
    int fd = -1, size = 72;
    bool dirty = false, fineDirty = false, menu = false, looked = false;
    double visitHeights = 0;
    unsigned id = 0, generation = 0, pendingGeneration = 0;
    CBox box;
    PHLWINDOWREF owner;
    std::optional<Margins> margins;
    std::optional<Footprint> bubble;
    std::optional<Clock::time_point> repaintAt, queuedAt;
    bool revoked=false;
    std::optional<Point> assigned, travelFrom, leaning;
    CHyprSignalListener newText, pointer, editing, sourceCommit;
    struct TextWatch {
        WP<CTextInputV3> input;
        CHyprSignalListener commit;
    };
    std::vector<TextWatch> textObjects;
    SP<CEventLoopTimer> timer;
    Clock::time_point lastSample, movingUntil, settleAt;
    std::chrono::milliseconds campDelay{2000}, travelDelay{500};
    std::string published;
};
}
