#pragma once

#include "core/timer_manager.h"
#include "notification/notification.h"
#include "render/animation/animation_manager.h"
#include "render/scene/input_dispatcher.h"
#include "shell/notification/prism_timeline.h"
#include "system/icon_resolver.h"
#include "ui/signal.h"

#include <array>
#include <chrono>
#include <memory>
#include <optional>
#include <string>
#include <string_view>
#include <unordered_map>
#include <unordered_set>
#include <vector>

class ConfigService;
class CompositorPlatform;
class HttpClient;
class Input;
class InputArea;
class LayerSurface;
class NotificationManager;
class Node;
class ProgressBar;
class PrismGlassNode;
class TypesetTextNode;
class Label;
struct InputRect;
class RenderContext;
class WaylandConnection;
enum class NotificationEvent;
struct KeyboardEvent;
struct PointerEvent;
struct WaylandOutput;
struct wl_output;
struct wl_surface;

class NotificationToast {
public:
  enum class RevealDirection { FromLeft, FromRight, FromTop, FromBottom };

  NotificationToast();
  ~NotificationToast();

  NotificationToast(const NotificationToast&) = delete;
  NotificationToast& operator=(const NotificationToast&) = delete;

  void initialize(
      WaylandConnection& wayland, CompositorPlatform& platform, ConfigService* config,
      NotificationManager* notifications, RenderContext* renderContext, HttpClient* httpClient = nullptr
  );
  void onConfigReload();
  void onOutputChange();
  void hideDndSuppressed();
  void requestLayout();
  void requestRedraw();

  bool onPointerEvent(const PointerEvent& event);
  bool onKeyboardEvent(const KeyboardEvent& event);

  float horizontalInnerPad(float scale) const;

  // BrOS Prism toast (bros-prism-toast.patch).
  // Session-only motion tier override ("full" | "calm" | "still"); nullopt = the configured bros_motion.
  void setPrismTierOverride(std::optional<std::string> tier);
  // Test clock commands (inert unless NOCTALIA_PRISM_TESTCLOCK=1 at startup): "form <ms>", "dissolve <ms>",
  // "tap <x> <y>", "state", "live".
  std::string prismTestCommand(const std::string& args);

private:
  // Per-notification visual state (shared across all instances)
  struct PopupEntry {
    uint32_t notificationId = 0;
    std::string appName;
    std::string summary;
    std::string body;
    std::vector<std::string> actions;
    std::optional<std::string> icon;
    bool iconIsAppIcon = false;
    std::optional<NotificationImageData> imageData;
    Urgency urgency = Urgency::Normal;
    NotificationDndPolicy dndPolicy = NotificationDndPolicy::Respect;
    int displayDurationMs = 0; // -1 = persistent (no auto-dismiss)
    int32_t rawTimeoutMs = 0;  // raw DBus timeout; >0 means manager has an auto-expire timer we must coordinate with
    wl_output* targetOutput = nullptr;
    float remainingProgress = 1.0F;
    bool entryRevealed = false; // true once an entry reveal animation finished; rebuilds then skip it
    float y = -1.0F;            // stable top position while visible; negative = queued/off-screen
    float height = 0.0F;
    // Planned toast chrome (refreshEntryGeometry); buildCard must match these for placement vs paint.
    int toastBodyLines = 0;
    bool exiting = false;
    bool hovered = false; // pointer is currently over the card on some instance
    int hoverOwners = 0;
    std::uint64_t hoverResetToken = 0;
    bool hoverResetPending = false;
    bool replyInputFocused = false;
    Timer exitFallbackTimer;

    // --- Prism (all unused when the entry is not presented by Prism) ---
    bool prism = false;
    prism::Plan prismPlan;
    float prismDelayMs = 0.0F;     // stagger before formation starts (clock includes it)
    float prismT = 0.0F;           // formation clock, ms since admission; survives scene rebuilds
    float prismEndMs = 0.0F;       // clock value at which every track has landed
    bool prismFormed = false;
    float prismClockRate = 0.25F;  // sampled on admission; changing preferences cannot retime another card
    float prismSpeed = 1.0F;       // 3x once the pointer arrives during formation
    bool prismDissolving = false;
    prism::DissolveKind prismDissolveKind = prism::DissolveKind::Dismiss;
    float prismDissolveDur = 0.0F;
    float prismDissolveT = 0.0F;
    std::optional<CloseReason> prismCloseReason;
    std::vector<std::chrono::steady_clock::time_point> prismUpdates;
    float prismRestrikeT = -1.0F;  // replacement restrike clock (ms), < 0 = none
    std::array<float, 3> prismResolveT{-1.0F, -1.0F, -1.0F}; // quick re-resolve clocks for title/body/meta
    float prismFuse = -1.0F;
  };

  // Per-output instance (each has its own surface, scene, animations)
  struct Instance {
    wl_output* output = nullptr;

    std::unique_ptr<LayerSurface> surface;
    // Declaration order matters: sceneRoot must be destroyed before `animations`,
    // because ~Node() calls cancelForOwner() on its AnimationManager.
    AnimationManager animations;
    std::unique_ptr<Node> sceneRoot;
    InputDispatcher inputDispatcher;
    bool pointerInside = false;
    bool rebuildRequested = false;
    float sceneRenderScale = 0.0F;

    // Per-entry visual nodes for this instance
    struct CardState {
      Node* cardNode = nullptr;
      Node* cardContent = nullptr;
      Node* cardForeground = nullptr;
      ProgressBar* progressBar = nullptr;
      Node* actionsRowNode = nullptr;
      Node* inlineReplyRowNode = nullptr;
      Input* inlineReplyInput = nullptr;
      // Real laid-out card height for this instance, measured at this surface's render
      // scale in buildCard(). The reveal clip uses this, not the shared entry.height,
      // which is measured once at whatever scale was current on arrival.
      float clipHeight = 0.0F;
      AnimationManager::Id countdownAnimId = 0;
      AnimationManager::Id entryAnimId = 0;
      AnimationManager::Id slideAnimId = 0;
      AnimationManager::Id exitAnimId = 0;
      bool replyMode = false;
      // Prism parts (null when not presented by Prism).
      PrismGlassNode* glass = nullptr;
      Node* closeButton = nullptr;
      Node* icon = nullptr;
      std::array<Label*, 3> labels{}; // title, body, meta
      std::array<TypesetTextNode*, 3> typeset{};
      std::array<float, 3> labelQ{};   // diagonal coordinate where each label's first line starts
      std::array<float, 3> labelInk{}; // first-line ink width (px) per label
      std::array<int, 3> labelLines{};
      float actionsQ = 0.0F;
      float closeQ = 0.0F;
      float wellQ = 0.0F;
      AnimationManager::Id prismAnimId = 0;
    };
    std::vector<CardState> cards;
    float lastPointerX = 0.0F;
    float lastPointerY = 0.0F;
    // Last regions sent (Prism skips unchanged re-sends).
    std::vector<int> lastPrismRegionKey;
  };

  void onNotificationEvent(const Notification& n, NotificationEvent event);
  void schedulePendingAdds();
  void flushPendingAdds();
  void addPopup(const Notification& n);
  void dismissPopup(std::size_t index);
  void requestClose(uint32_t notificationId, CloseReason reason);
  void removePopup(uint32_t notificationId);
  void finishRemoval(uint32_t notificationId);
  void finishExitingEntryIfOrphaned(uint32_t notificationId);
  void updateInputRegion(Instance& inst) const;
  void enterInlineReplyMode(uint32_t notificationId);
  void submitInlineReply(uint32_t notificationId, const std::string& replyText, wl_surface* sourceSurface);
  void syncKeyboardInteractivity(Instance& inst) const;
  static void clearInlineReplyFocus(Instance& inst);
  static bool isInlineReplyInputArea(const Instance& inst, const InputArea* area);
  static bool pointerHitsInlineReplyInput(const Instance& inst, const Node* hit);
  static bool inputAreaBelongsToCard(const Instance::CardState& card, const InputArea* area);

  void ensureSurfaces();
  void destroySurfaces();
  void prepareFrame(Instance& inst, bool needsUpdate, bool needsLayout);
  void buildScene(Instance& inst, uint32_t width, uint32_t height);
  InputArea* buildCard(
      Instance& outputInstance, const PopupEntry& entry, Node** outCardContent, Node** outCardForeground,
      ProgressBar** outProgress, Node** outActionsRow, Node** outInlineReplyRow, Input** outInlineReplyInput,
      Instance::CardState* prismParts = nullptr
  );
  void applyCardReveal(Instance::CardState& cs, float reveal, float y, float cardHeight) const;
  float cardReveal(const Instance::CardState& cs, float cardHeight) const;
  void addCardToInstance(Instance& inst, std::size_t entryIndex, bool fromSceneRebuild = false);
  void removeCardFromInstance(Instance& inst, std::size_t entryIndex);
  void syncEntryVisibility(std::size_t entryIndex);
  void dismissCardFromInstance(Instance& inst, std::size_t entryIndex);

  PopupEntry* findEntry(uint32_t notificationId);
  Instance::CardState* findCardState(Instance& inst, uint32_t notificationId);
  void beginPopupHover(uint32_t notificationId, const ProgressBar* progressBar = nullptr);
  void endPopupHover(uint32_t notificationId, int totalDuration, const ProgressBar* progressBar = nullptr);
  void resetPopupHover(uint32_t notificationId, int totalDuration, bool resumeTimer);
  void resetInstanceHover(Instance& inst, bool resumeTimers);
  void pauseTimeout(uint32_t notificationId, const ProgressBar* progressBar = nullptr);
  void resumeTimeout(uint32_t notificationId, int totalDuration);
  void pauseCountdowns(uint32_t notificationId);
  void resumeCountdowns(uint32_t notificationId);
  bool revealQueuedEntries();
  void enforceMaxVisible();
  void collapseStack();
  void reflowNewestOnEdge();
  void evictOverlappingEntries(std::size_t anchorIndex);
  bool hasPlacement(const PopupEntry& entry) const;
  bool canKeepPlacement(const PopupEntry& entry, std::optional<uint32_t> ignoreNotificationId = std::nullopt) const;
  bool fitsOnSurface(const PopupEntry& entry, float surfaceHeight) const;
  std::string notificationPosition() const;
  std::string_view notificationLayer() const;
  std::vector<std::string> notificationMonitors() const;
  bool shouldRenderOnOutput(const WaylandOutput& output) const;
  bool entryTargetsOutput(const PopupEntry& entry, wl_output* output) const;
  bool entriesShareStack(const PopupEntry& lhs, const PopupEntry& rhs) const;
  bool isBottomStacking() const;
  RevealDirection revealDirection() const;
  bool isNewestOnEdge() const;
  void refreshEntryGeometry(PopupEntry& entry) const;
  float layoutBottomForSurfaceHeight(float surfaceHeight) const;
  float maxPlacementBottom(wl_output* output) const;
  float entryOffsetFromPlacementBottom(const PopupEntry& entry) const;
  // Resting surface Y for one instance's card, packed from the stacking edge using this
  // instance's real per-card heights (CardState::clipHeight). Inter-card gaps are taken
  // from the shared placement skeleton, so hover spacing and dismiss gaps are preserved,
  // but heights are per-monitor real values so cards never overlap or leave height-mismatch gaps.
  float cardSurfaceY(const Instance& inst, std::size_t entryIndex) const;
  void alignBottomStackToPlacementBottom(wl_output* output);
  std::optional<float> findPlacementY(
      float candidateHeight, wl_output* targetOutput, std::optional<uint32_t> ignoreNotificationId = std::nullopt
  ) const;
  uint32_t surfaceHeightForOutput(wl_output* output) const;
  // Configured render scale of a notification output, for pre-surface sizing.
  float notificationScale() const;
  std::string resolveNotificationIconPath(const PopupEntry& entry);

  // --- Prism (notification_toast_prism.cpp) ---
  bool prismActive() const;
  prism::Tier prismTier() const;
  float prismBleed(float scale) const;
  float prismTopPad(float scale) const;
  void prismOnAdmit(PopupEntry& entry);
  void prismFinishCard(Instance& inst, Instance::CardState& cs, const PopupEntry& entry, Node* cardRoot, Node* foreground,
                       Node* iconSlot, float cardW, float cardH);
  void prismAttach(Instance& inst, std::size_t entryIndex);
  void prismStartDriver(Instance& inst, std::size_t entryIndex);
  void prismApply(Instance& inst, Instance::CardState& cs, PopupEntry& entry);
  void prismApplyAll(uint32_t notificationId);
  void prismBeginDissolve(Instance& inst, std::size_t entryIndex);
  void prismOnUpdated(PopupEntry& entry, bool titleChanged, bool bodyChanged, bool metaChanged);
  void prismPointerEnter(uint32_t notificationId);
  void prismSetFuse(uint32_t notificationId, float remaining);
  bool prismActionLive(uint32_t notificationId) const;
  float prismExitDurationMs(const PopupEntry& entry) const;
  bool prismAppendRegions(Instance& inst, std::vector<InputRect>& input, std::vector<InputRect>& blur) const;

  std::optional<prism::Tier> m_prismTierOverride;
  std::chrono::steady_clock::time_point m_prismLastAdmit{};
  float m_prismLastStartMs = -1e9F; // on the shared admission timeline
  std::chrono::steady_clock::time_point m_prismEpoch = std::chrono::steady_clock::now();
  float m_prismLastFanMs = -1e9F;
  bool m_prismTestClock = false;
  float m_prismTestFormT = -1.0F;
  float m_prismTestDissolveT = -1.0F;

  WaylandConnection* m_wayland = nullptr;
  CompositorPlatform* m_platform = nullptr;
  ConfigService* m_config = nullptr;
  Signal<>::ScopedConnection m_appIconColorizeConn;
  NotificationManager* m_notifications = nullptr;
  RenderContext* m_renderContext = nullptr;
  HttpClient* m_httpClient = nullptr;

  std::vector<PopupEntry> m_entries;
  std::vector<Notification> m_pendingAdds;
  bool m_pendingAddsScheduled = false;
  std::vector<std::unique_ptr<Instance>> m_instances;
  int m_callbackToken = -1;
  IconResolver m_iconResolver;
  std::unordered_map<std::string, std::string> m_remoteIconCache;
  std::unordered_set<std::string> m_pendingRemoteIconDownloads;
  std::unordered_set<std::string> m_failedRemoteIconDownloads;
  std::string m_lastPosition;
  std::string m_lastLayer;
  std::vector<std::string> m_lastMonitorSelectors;
  bool m_followFocusedOutput = false;
  wl_output* m_focusedOutput = nullptr;
};
