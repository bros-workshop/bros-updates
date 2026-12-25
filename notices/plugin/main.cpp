#include <hyprland/src/Compositor.hpp>
#include <hyprland/src/config/ConfigManager.hpp>
#include <hyprland/src/desktop/state/FocusState.hpp>
#include <hyprland/src/desktop/state/WindowState.hpp>
#include <hyprland/src/desktop/view/window/Window.hpp>
#include <hyprland/src/ipc/s2/S2.hpp>
#include <unordered_map>
#include <hyprland/src/errorOverlay/Overlay.hpp>
#include <hyprland/src/event/EventBus.hpp>
#include <hyprland/src/helpers/MiscFunctions.hpp>
#include <hyprland/src/notification/Notification.hpp>
#include <hyprland/src/notification/NotificationOverlay.hpp>
#include <hyprland/src/plugins/PluginAPI.hpp>
#include <hyprland/src/render/Renderer.hpp>
#if __has_include(<hyprland/src/plugins/Halfpipe.hpp>)
#include <hyprland/src/plugins/Halfpipe.hpp> // call points; stock Hyprland gets a function hook instead
#endif

#include "safety.hpp"

#include <glib.h>
#include <hyprutils/string/VarList.hpp>
#include <wayland-server-core.h>

#include <algorithm>
#include <chrono>
#include <cstddef>
#include <cstdlib>
#include <cstring>
#include <format>
#include <list>
#include <memory>
#include <optional>
#include <string_view>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>
#include <vector>

#pragma GCC visibility push(hidden)

namespace {
    using Clock = std::chrono::steady_clock;
    using namespace std::chrono_literals;

    constexpr auto ACK_TIMEOUT = 650ms;
    constexpr auto RETRY_DELAY = 150ms;
    constexpr auto CONNECT_BACKOFF = 250ms;
    constexpr int MAX_PENDING = 16;
    constexpr size_t MAX_PACKET = 16 * 1024;
    constexpr std::string_view CONFIG_HEADER = "Your config has errors:\n";

    using Notice = Notification::CNotification;

    std::string_view severity(eIcons icon) {
        switch (icon) {
            case ICON_WARNING: return "warning";
            case ICON_ERROR: return "error";
            default: return "info";
        }
    }

    class Bridge;
    struct Attempt {
        Attempt(Bridge& owner, const SP<Notice>& notice, uint64_t generation, std::string packet) :
            owner(owner), notice(notice), generation(generation), packet(std::move(packet)) {}
        ~Attempt() { closeConnection(); }

        void closeConnection() {
            if (events)
                wl_event_source_remove(events);
            events = nullptr;
            if (fd >= 0)
                close(fd);
            fd = -1;
        }

        Bridge& owner;
        WP<Notice> notice;
        uint64_t generation;
        std::string packet;
        Clock::time_point deadline;
        Clock::time_point retryAt{};
        bool retried = false;
        wl_event_source* events = nullptr;
        int fd = -1;
    };

    class Bridge {
      public:
        bool start(HANDLE handle) {
            const char* runtime = std::getenv("XDG_RUNTIME_DIR");
            const char* instance = std::getenv("HYPRLAND_INSTANCE_SIGNATURE");
            if (!runtime || runtime[0] != '/' || !instance || !*instance || std::strchr(instance, '/'))
                return false;

            const auto path = std::format("{}/bros-notices-{}.sock", runtime, instance);
            if (path.size() >= sizeof(m_address.sun_path))
                return false;

            m_address.sun_family = AF_UNIX;
            std::memcpy(m_address.sun_path, path.c_str(), path.size() + 1);
            m_addressLength = static_cast<socklen_t>(offsetof(sockaddr_un, sun_path) + path.size() + 1);
            m_loop = g_pCompositor ? g_pCompositor->m_wlEventLoop : nullptr;
            if (!m_loop)
                return false;

            m_timer = wl_event_loop_add_timer(m_loop, &expire, this);
            if (!m_timer)
                return false;

            // Socket2 has no split-resize event. Send no window metadata.
            // The receiver coalesces these with move/open/close before taking a snapshot.
            auto watch = [this](PHLWINDOW w) {
                m_resizes[w.get()] = w->m_events.resize.listen([] {
                    if (const auto& socket = IPC::Socket2::sock())
                        socket->postEvent({.event = "brosresize", .data = ""});
                });
            };
            m_open = Event::bus()->m_events.window.open.listen(watch);
            m_close = Event::bus()->m_events.window.close.listen([this](PHLWINDOW w) { m_resizes.erase(w.get()); });
            for (const auto& w : Desktop::windowState()->windows())
                watch(w);

            m_renderPre = Event::bus()->m_events.render.pre.listen([this](PHLMONITOR monitor) {
                if (m_inert || !monitor || monitor != Desktop::focusState()->monitor())
                    return;
                try {
                    if (Clock::now() < m_fadeUntil) {
                        if (ErrorOverlay::overlay()->active())
                            g_pHyprRenderer->damageMonitor(monitor);
                        else
                            m_fadeUntil = {};
                    }
                    sweep();
                } catch (...) {
                    m_inert = true;
                    m_attempts.clear();
                    wl_event_source_timer_update(m_timer, 0);
                }
            });
            m_handle = handle;
            watchBanners();
            return true;
        }

        ~Bridge() {
            unwatchBanners();
            m_renderStage.reset();
            m_renderPre.reset();
            m_attempts.clear();
            if (m_timer)
                wl_event_source_remove(m_timer);
        }

      private:
        static Bridge* configBridge;

#ifdef HALFPIPE_CALL_POINTS
        void watchBanners() {
            if (Halfpipe::bannerQueued.claim(m_handle, &captureConfigBanner))
                configBridge = this;
        }

        void unwatchBanners() {
            Halfpipe::release(m_handle);
            configBridge = nullptr;
        }
#else
        using QueueCreate = void (*)(ErrorOverlay::COverlay*, std::string, const Config::CGradientValueData&);
        CFunctionHook* m_configHook = nullptr;

        void watchBanners() {
            for (const auto& function : HyprlandAPI::findFunctionsByName(m_handle, "queueCreate")) {
                if (!function.demangled.starts_with("ErrorOverlay::COverlay::queueCreate(") ||
                    !function.demangled.ends_with(", Config::CGradientValueData const&)"))
                    continue;
                m_configHook = HyprlandAPI::createFunctionHook(m_handle, function.address, reinterpret_cast<void*>(&queueConfigBanner));
                if (m_configHook && m_configHook->hook()) {
                    configBridge = this;
                } else if (m_configHook) {
                    HyprlandAPI::removeFunctionHook(m_handle, m_configHook);
                    m_configHook = nullptr;
                }
                break;
            }
        }

        void unwatchBanners() {
            if (m_configHook)
                HyprlandAPI::removeFunctionHook(m_handle, m_configHook);
            m_configHook = nullptr;
            configBridge = nullptr;
        }

        static void queueConfigBanner(ErrorOverlay::COverlay* overlay, std::string message, const Config::CGradientValueData& gradient) {
            const auto original = reinterpret_cast<QueueCreate>(configBridge->m_configHook->m_original);
            captureConfigBanner(message);
            original(overlay, std::move(message), gradient);
        }
#endif

#ifdef HALFPIPE_CALL_POINTS
        // Halfpipe's banner is one plain sentence. The errors themselves stay with the configuration manager.
        static bool isConfigBanner(const std::string& message) {
            return message == Halfpipe::SETTINGS_BANNER;
        }

        static bool showsErrors(const std::string&, const std::string&) {
            return true;
        }
#else
        static bool isConfigBanner(const std::string& message) {
            return message.starts_with(CONFIG_HEADER);
        }

        static bool showsErrors(const std::string& message, const std::string& errors) {
            // ConfigManager truncates the native banner after at most 15 lines.
            const auto shown = std::string_view(message).substr(CONFIG_HEADER.size());
            return errors.starts_with(shown.ends_with("\n... more") ? shown.substr(0, shown.size() - 9) : shown);
        }
#endif

        // Before the compositor shows any banner of its own.
        static void captureConfigBanner(const std::string& message) {
            auto& self = *configBridge;
            ++self.m_configGeneration;
            self.m_configPacket.reset();
            self.m_renderStage.reset();
            self.m_acceptedConfigGeneration = 0;
            self.m_fadeUntil = {};
            try {
                if (!self.m_inert && isConfigBanner(message)) {
                    const auto errors = Config::mgr()->getErrors();
                    if (!errors.empty() && showsErrors(message, errors)) {
                        // Match the normalization used by Hyprland's socket1 configerrors query.
                        const auto raw = Hyprutils::String::CVarList(errors, 0, '\n').join("\n");
                        self.m_configPacket = encode("hyprland-config", "error", raw);
                    }
                }
            } catch (...) {
                // Stock parser and emergency instructions still run if capture fails.
            }
        }

        void dismissConfigBanner(const Event::SRenderStageEvent& event) {
            if (m_acceptedConfigGeneration == 0 || m_acceptedConfigGeneration != m_configGeneration ||
                event.stage != RENDER_LAST_MOMENT || event.monitor != Desktop::focusState()->monitor())
                return;

            // Stock createQueued resets queuedDestroy, so wait until the compositor has drawn the
            // accepted banner before requesting its fade. Unrelated and emergency banners invalidate it.
            m_acceptedConfigGeneration = 0;
            m_renderStage.reset();
            ErrorOverlay::overlay()->destroy();
            m_fadeUntil = Clock::now() + 1s;
            g_pHyprRenderer->damageMonitor(event.monitor);
        }

        static std::optional<std::string> encode(std::string_view source, std::string_view level, const std::string& raw) {
            if (raw.size() > MAX_PACKET || !g_utf8_validate_len(raw.data(), raw.size(), nullptr))
                return std::nullopt;
            auto packet = std::format(R"({{"source":"{}","severity":"{}","raw":"{}"}})", source, level, escapeJSONStrings(raw));
            if (packet.size() > MAX_PACKET)
                return std::nullopt;
            return packet;
        }

        static int expire(void* data) {
            auto& self = *static_cast<Bridge*>(data);
            const auto now = Clock::now();
            for (auto& attempt : self.m_attempts) {
                if (attempt.retryAt != Clock::time_point{} && attempt.retryAt <= now) {
                    attempt.retryAt = {};
                    const auto notice = attempt.notice.lock();
                    const bool stillRelevant = attempt.generation != 0 ? attempt.generation == self.m_configGeneration :
                        notice && !notice->gone();
                    if (!stillRelevant || !self.publish(attempt)) {
                        attempt.closeConnection();
                        attempt.packet.clear();
                    }
                } else if (attempt.fd >= 0 && attempt.deadline <= now) {
                    attempt.closeConnection();
                    attempt.packet.clear();
                }
            }
            self.armTimeout();
            return 0;
        }

        void armTimeout() {
            Clock::time_point earliest = Clock::time_point::max();
            for (const auto& attempt : m_attempts) {
                if (attempt.retryAt != Clock::time_point{})
                    earliest = std::min(earliest, attempt.retryAt);
                else if (attempt.fd >= 0)
                    earliest = std::min(earliest, attempt.deadline);
            }
            const auto timeout = earliest == Clock::time_point::max() ? 0 :
                std::max(1, static_cast<int>(std::chrono::ceil<std::chrono::milliseconds>(earliest - Clock::now()).count()));
            wl_event_source_timer_update(m_timer, timeout);
        }

        static int receive(int fd, uint32_t events, void* data) {
            auto& attempt = *static_cast<Attempt*>(data);
            if (!(events & (WL_EVENT_READABLE | WL_EVENT_HANGUP | WL_EVENT_ERROR)))
                return 0;

            char reply[5];
            const auto size = recv(fd, reply, sizeof(reply), MSG_DONTWAIT | MSG_TRUNC);
            if (size < 0 && (errno == EAGAIN || errno == EINTR) && !(events & (WL_EVENT_HANGUP | WL_EVENT_ERROR)))
                return 0;
            attempt.closeConnection();
            if (size == 5 && std::memcmp(reply, "retry", 5) == 0 && !attempt.retried) {
                attempt.retried = true;
                attempt.retryAt = Clock::now() + RETRY_DELAY;
            } else {
                attempt.packet.clear();
            }
            attempt.owner.armTimeout();
            if (size == 2 && std::memcmp(reply, "ok", 2) == 0) {
                try {
                    if (attempt.generation != 0) {
                        if (attempt.generation == attempt.owner.m_configGeneration) {
                            auto& owner = attempt.owner;
                            owner.m_acceptedConfigGeneration = attempt.generation;
                            owner.m_renderStage = Event::bus()->m_events.render.stage.listen(
                                [&owner](const Event::SRenderStageEvent& event) { owner.dismissConfigBanner(event); });
                            if (const auto monitor = Desktop::focusState()->monitor())
                                g_pHyprRenderer->damageMonitor(monitor);
                        }
                    } else if (const auto notice = attempt.notice.lock()) {
                        Notification::overlay()->dismissNotification(notice);
                    }
                } catch (...) {
                    // Keep the native overlay as fallback if the compositor cannot dismiss it.
                }
            }
            return 0;
        }

        bool publish(Attempt& attempt) const {
            const auto& packet = attempt.packet;
            attempt.fd = socket(AF_UNIX, SOCK_SEQPACKET | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
            if (attempt.fd < 0)
                return false;
            if (connect(attempt.fd, reinterpret_cast<const sockaddr*>(&m_address), m_addressLength) < 0)
                return false;

            ucred peer{};
            auto length = static_cast<socklen_t>(sizeof(peer));
            if (getsockopt(attempt.fd, SOL_SOCKET, SO_PEERCRED, &peer, &length) < 0 || peer.uid != geteuid())
                return false;

            attempt.events = wl_event_loop_add_fd(m_loop, attempt.fd, WL_EVENT_READABLE, &receive, &attempt);
            if (!attempt.events)
                return false;
            if (send(attempt.fd, packet.data(), packet.size(), MSG_DONTWAIT | MSG_NOSIGNAL) != static_cast<ssize_t>(packet.size()))
                return false;

            attempt.deadline = Clock::now() + ACK_TIMEOUT;
            return true;
        }

        bool sendPacket(const SP<Notice>& notice, uint64_t generation, const std::string& packet) {
            auto& attempt = m_attempts.emplace_back(*this, notice, generation, packet);
            if (!publish(attempt)) {
                m_attempts.pop_back();
                m_connectAfter = Clock::now() + CONNECT_BACKOFF;
                return false;
            }
            armTimeout();
            return true;
        }

        void sweep() {
            if (Clock::now() < m_connectAfter)
                return;

            m_attempts.remove_if([](const Attempt& attempt) {
                return attempt.generation == 0 ? attempt.notice.expired() : attempt.fd < 0 && attempt.retryAt == Clock::time_point{};
            });
            auto pending = std::ranges::count_if(m_attempts, [](const Attempt& attempt) {
                return attempt.fd >= 0 || attempt.retryAt != Clock::time_point{};
            });
            if (pending >= MAX_PENDING)
                return;

            if (m_configPacket) {
                if (!sendPacket({}, m_configGeneration, *m_configPacket))
                    return;
                m_configPacket.reset();
                if (++pending >= MAX_PENDING)
                    return;
            }

            auto& overlay = Notification::overlay();
            if (!overlay->hasAny())
                return;

            for (const auto& notice : overlay->getNotifications()) {
                if (notice->gone() || std::ranges::any_of(m_attempts, [&](const Attempt& attempt) { return attempt.notice.lock() == notice; }))
                    continue;

                if (auto packet = encode("hyprland", severity(notice->icon()), notice->text())) {
                    if (!sendPacket(notice, 0, *packet) || ++pending >= MAX_PENDING)
                        break;
                }
            }
        }

        sockaddr_un m_address{};
        socklen_t m_addressLength = 0;
        wl_event_loop* m_loop = nullptr;
        wl_event_source* m_timer = nullptr;
        std::unordered_map<const void*, CHyprSignalListener> m_resizes;
        CHyprSignalListener m_open, m_close;
        CHyprSignalListener m_renderPre;
        CHyprSignalListener m_renderStage;
        std::list<Attempt> m_attempts;
        Clock::time_point m_connectAfter{};
        HANDLE m_handle = nullptr;
        uint64_t m_configGeneration = 0;
        uint64_t m_acceptedConfigGeneration = 0;
        std::optional<std::string> m_configPacket;
        Clock::time_point m_fadeUntil{};
        bool m_inert = false;
    };

    Bridge* Bridge::configBridge = nullptr;
    std::unique_ptr<Bridge> bridge;
}

#pragma GCC visibility pop

APICALL EXPORT std::string PLUGIN_API_VERSION() {
    return HYPRLAND_API_VERSION;
}

APICALL EXPORT PLUGIN_DESCRIPTION_INFO PLUGIN_INIT(HANDLE handle) {
    const PLUGIN_DESCRIPTION_INFO info{"hypr-notices", "BrOS compositor notification bridge", "HyprBro", "0.1.0"};
    if (std::string_view(__hyprland_api_get_hash()) != __hyprland_api_get_client_hash())
        return info;

    try {
        std::string why;
        if (hbsafety::versionAllowed(HyprlandAPI::getHyprlandVersion(handle).tag, why)) {
            auto candidate = std::make_unique<Bridge>();
            if (candidate->start(handle))
                bridge = std::move(candidate);
        }
    } catch (...) {
        // Leave Hyprland's native overlay untouched if setup fails.
    }
    return info;
}

APICALL EXPORT void PLUGIN_EXIT() {
    bridge.reset();
}
