-- Config for a NESTED test Hyprland only (lingo/test/nested_welcome.sh starts it with -c): the desktop the
-- welcome bug was seen on — 1920x1080 at scale 1.5 (1280x720 logical), tiling, window-open animations on.
-- No exec/autostart, no env export, no Xwayland, no gsettings sync. Shots are taken of the headless output HBRO.
hl.monitor({ output = "WAYLAND-1", mode = "preferred", position = "0x0", scale = 1 })
hl.monitor({ output = "HBRO", mode = "1920x1080", position = "3000x0", scale = 1.5 })
hl.config({
    general = { gaps_in = 5, gaps_out = 10, border_size = 2 },
    decoration = { rounding = 12, blur = { enabled = true, size = 5, passes = 3 } },
    animations = { enabled = true },
    misc = { disable_hyprland_logo = true, force_default_wallpaper = 0, disable_splash_rendering = true,
             background_color = "rgba(1a1030ff)" },
    ecosystem = { no_update_news = true, no_donation_nag = true },
    xwayland = { enabled = false },
    input = { follow_mouse = 0 },
    cursor = { sync_gsettings_theme = false, invisible = true },
    debug = { disable_logs = false },
})
-- like the base config's "suppress-maximize-events": kitty remembers `window-state: maximized` in its cache
hl.window_rule({ name = "lingo-no-maximize", match = { class = ".*" }, suppress_event = "maximize" })
hl.window_rule({ match = { class = "^lingo-w" }, opacity = "1.0 override" })
