-- Window rules wiki https://wiki.hypr.land/Configuring/Basics/Window-Rules/

-- Generic floating position
hl.window_rule({ match = { float = true }, persistent_size = true })

-- Picture-in-Picture
hl.window_rule({
    match             = { title = "^([Pp]icture[-\\s]?[Ii]n[-\\s]?[Pp]icture)(.*)$" },
    float             = true,
    keep_aspect_ratio = true,
    size              = { "max(monitor_w, monitor_h)*0.25", "min(monitor_w, monitor_h)*0.25" },
    pin               = true,
})

-- Gaming
local steamGames = "^steam_app.*$"
local gamingWorkspace = "name:gaming"

hl.window_rule({ match = { content = "game" }, workspace = gamingWorkspace })
hl.window_rule({ match = { xdg_tag = "^(.*game.*)$" }, workspace = gamingWorkspace, fullscreen_state = 2, content = "game", sync_fullscreen = true })
hl.window_rule({ match = { class = "^(steam_app.*|gamescope)$" }, workspace = gamingWorkspace })
hl.window_rule({ match = { class = "^(steam)$", title = "^(Friends List)$" }, float = true })
hl.window_rule({ match = { class = "^(steam)$", title = "^(Launching\\.{3})$" }, float = true, center = true, workspace = gamingWorkspace })
-- XWayland floats dialogs, transient children and fixed-size utility
-- windows before it evaluates these rules. Keep their requested size.
hl.window_rule({ match = { class = steamGames, float = true }, center = true })
for _, match in ipairs({
    { class = "^gamescope$" },
    { class = steamGames, float = false, modal = false },
}) do
    match.title = "^(.+)$"
    match.initial_title = "negative:^(.*\\\\home\\\\.*)$"
    hl.window_rule({
        match            = match,
        content          = "game",
        decorate         = false,
        fullscreen_state = 2,
        sync_fullscreen  = true,
    })
end
-- A launcher that advertises itself as a normal window needs an explicit
-- match. The game's own title omits "Launcher".
hl.window_rule({
    match            = { class = "^steam_app_(72850|489830)$", initial_title = "^Skyrim( Special Edition)? Launcher$" },
    float            = true,
    center           = true,
    fullscreen_state = 0,
})
hl.window_rule({
    match = {
        class         = steamGames,
        initial_title = "^$",
    },
    center           = true,
    float            = true,
    fullscreen       = false,
    fullscreen_state = 0,
    workspace        = gamingWorkspace,
})

-- Apps
hl.window_rule({ match = { class = "^(.*\\.exe)$", float = true }, monitor = PRIMARY_MONITOR, center = true, fullscreen_state = 0 })
hl.window_rule({ match = { class = "^(.*[Ll]auncher.*)$" }, float = true, monitor = PRIMARY_MONITOR })
hl.window_rule({ match = { class = "^(vesktop|discord)$" }, monitor = PRIMARY_MONITOR })
hl.window_rule({ match = { class = "^(.*alculat.*|.*kcalc)$" }, float = true, size = { "max(monitor_w, monitor_h)*0.17", "min(monitor_w, monitor_h)*0.43" } })
hl.window_rule({ match = { class = "^(org\\.kde\\.keditfiletype)$" }, float = true })
hl.window_rule({ match = { class = "^(org\\.kde\\.ark)$" }, size = { "max(monitor_w, monitor_h)*0.40", "min(monitor_w, monitor_h)*0.40" } })
hl.window_rule({ match = { class = "^(.*swash)$", title = "^(Swash)$" }, min_size = { "max(monitor_w, monitor_h)*0.35", "min(monitor_w, monitor_h)*0.35" }, float = true })
hl.window_rule({ match = { class = "^(dev\\.)?(noctalia\\.Noctalia(\\.Settings)?)$" }, float = true, size = { "monitor_w*0.70", "monitor_h*0.70" } })
hl.window_rule({
    match = {
        class = "^(org\\.kde\\.dolphin)$",
        title = "negative:^(Moving.*|Create New.*|Extract.*|Compress.*|Copying.*|Progress.*|Configure.*|Properties.*|Choose\\sApplication.*)$",
    },
    float = true,
    size = { "max(monitor_w, monitor_h)*0.50", "min(monitor_w, monitor_h)*0.55" },
    move = {
        "max(20, min(cursor_x - (window_w*0.50), monitor_w - window_w + 20))", -- X axis clamping
        "max(20, min(cursor_y - 50, monitor_h - window_h + 20))" -- Y axis clamping
    },
})

-- Opacity Overrides
local terminals = "^(ghostty|[Kk]onsole|Alacritty|gnome-terminal|xfce[0-9]?-terminal)$"

hl.window_rule({ match = { class = "^(zen)$" }, opacity = "1.0 override" })
hl.window_rule({ match = { class = terminals }, opacity = "1.0 override" }) -- Override opacity in favor of terminal settings for opacity. If your terminal doesn't support transparency, you can remove this rule.
hl.window_rule({ match = { class = "^(mpv|org.kde.haruna|.*plex.*|org\\.kde\\.gwenview|.*vlc.*)$" }, opacity = "1.0 override" })

-- Float Utility Windows
local floatApps = {
    { class = "^(kvantummanager|qt[56]ct|nwg-look)$" },
    { class = "^(org.pulseaudio.pavucontrol|blueman-manager|nm-applet|nm-connection-editor)$" },
    { title = "^(Winetricks.*|Protontricks.*)$" },
}
for _, m in ipairs(floatApps) do hl.window_rule({ match = m, float = true }) end

-- Float Common Modals
local modalMatches = {
    { title = "^(Open|Authentication Required|BrOS administrator access|Add Folder to Workspace|Choose Files|Save As|Confirm to replace files|File Operation Progress)$" },
    { initial_title = "^(Open File)$" },
    { class = "^([Xx]dg-desktop-portal-gtk)$" },
    { title = "^(File Upload|Choose wallpaper|Library)(.*)$" },
    { class = "^(.*dialog.*)$" },
    { title = "^(.*dialog.*)$" },
    { class = "^(hyprland-share-picker)$"},
}
for _, m in ipairs(modalMatches) do hl.window_rule({ match = m, float = true }) end

-- Ignore maximize requests from all apps. You'll probably like this.
hl.window_rule({
    name  = "suppress-maximize-events",
    match = { class = ".*" },
    suppress_event = "maximize",
})

-- Fix some dragging issues with XWayland
hl.window_rule({
    name  = "fix-xwayland-drags",
    match = {
        class      = "^$",
        title      = "^$",
        xwayland   = true,
        float      = true,
        fullscreen = false,
        pin        = false,
    },
    no_focus = true,
})

-- Noctalia layer rule
hl.layer_rule({
  name = "noctalia",
  match = {
    namespace = "^noctalia-(bar-.+|notification|dock|panel|attached-panel|osd|window-switcher)$",
  },
  no_anim = true,
  ignore_alpha = 0.5,
  blur = true,
  blur_popups = true,
})
-- The low battery edges stay under the bar, notifications and panels, and pulse without an entrance of their own.
hl.layer_rule({ name = "low-battery-edges", match = { namespace = "^bros-low-battery$" }, order = 1, no_anim = true })
-- The bar blurs only the wallpaper + plasma (precomputed blur) instead of live-blurring everything
-- under it on every frame. Nothing but the background sits under the bar, so it looks the same
-- (only the faint tint the focused window's rainbow border cast on its bottom edge is gone);
-- saves ~30% of every plasma frame. Added 2026-11-24 with the user's OK.
hl.layer_rule({ name = "noctalia-bar-xray", match = { namespace = "^noctalia-bar-.+$" }, xray = true })
hl.window_rule({ match = { class = "^hypr-window-picker$" }, float = true, center = true })
hl.window_rule({ match = { class = "^hypr-shortcuts$" }, float = true, center = true, opacity = "1.0 override", size = { "min(monitor_w*0.86, 1240)", "monitor_h*0.84" }, animation = "popin 90%", dim_around = true, stay_focused = false })
-- Quick search bar (SUPER + G, scripts/search.py): a capsule near the top that grows into an answer card.
hl.window_rule({ match = { class = "^hypr-search$" }, float = true, pin = true, size = { 640, 56 }, move = { "monitor_w*0.5-320", "monitor_h*0.22" }, rounding = 28, rounding_power = 2, opacity = "1.0 override", stay_focused = true })
-- Video player from the search bar (scripts/player.py): opens right on top of the thumbnail you picked
-- (same spot as the bar's big thumbnail), then grows to a big window by itself.
hl.window_rule({ match = { class = "^hypr-player$" }, float = true, size = { 464, 261 }, move = { "monitor_w*0.5-232", "monitor_h*0.22+71" }, rounding = 22, rounding_power = 4, opacity = "1.0 override" })
