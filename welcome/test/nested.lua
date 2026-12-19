-- Config for Welcome's NESTED test Hyprland only (test/nested-lib.sh starts it with -c). No autostart, no env
-- export, no Xwayland, no gsettings sync. The scene is the headless output WLC (@SIZE@ @ @SCALE@).
hl.monitor({ output = "WAYLAND-1", mode = "preferred", position = "0x0", scale = 1 })
hl.monitor({ output = "WLC", mode = "@SIZE@", position = "4000x0", scale = @SCALE@ })
hl.config({
    general = { gaps_in = 4, gaps_out = 10, border_size = 2,
                col = { active_border = { colors = { "rgba(ff4545ff)", "rgba(ffdf44ff)", "rgba(45da72ff)", "rgba(38d9deff)", "rgba(b669ffff)" }, angle = 45 },
                        inactive_border = "rgba(798bb2aa)" } },
    decoration = { rounding = 14, rounding_power = 4, active_opacity = 0.80, inactive_opacity = 0.60,
                   blur = { enabled = true, size = 5, passes = 3 } },
    animations = { enabled = true },
    misc = { disable_hyprland_logo = true, force_default_wallpaper = 0, disable_splash_rendering = true,
             background_color = "rgba(0b0d12ff)", disable_watchdog_warning = true },
    ecosystem = { no_update_news = true, no_donation_nag = true },
    xwayland = { enabled = false },
    input = { follow_mouse = 1 },
    cursor = { sync_gsettings_theme = false, no_hardware_cursors = true },
    debug = { disable_logs = false },
})
hl.layer_rule({ match = { namespace = "^(bro-welcome.*)$" }, blur = true, ignore_alpha = 0.02 })
hl.window_rule({ match = { class = "^(bro.welcome.*|wlt.*)$" }, monitor = "WLC" })
-- Welcome reserves the left column for its coach. Keep a 12 px gutter around the two real
-- toplevels so compositor opacity, frost, borders and window effects still apply independently.
local coach = "min(660,max(540,monitor_w*0.36))"
local pane = { "monitor_w-36-" .. coach, "monitor_h*0.425-6" }
hl.window_rule({ name = "bro-welcome-sample-a", match = { title = "^(bro-welcome-sample-a)$" }, float = true,
    size = pane, move = { coach .. "+24", "monitor_h*0.06" } })
hl.window_rule({ name = "bro-welcome-sample-b", match = { title = "^(bro-welcome-sample-b)$" }, float = true,
    size = pane, move = { coach .. "+24", "monitor_h*0.485+6" }, no_initial_focus = true })
-- Moves needs one unobstructed practice window above its instruction strip.
hl.window_rule({ name = "bro-welcome-sample-lesson", match = { title = "^(bro-welcome-sample-lesson)$" }, float = true,
    size = { "monitor_w-24", "monitor_h*0.54-36" }, move = { 12, "monitor_h*0.06" } })

-- stand-ins for the windows the moves open, with the base config's own rules (~/.config/hypr/config/windowrules.lua)
hl.window_rule({ match = { class = "^hypr-shortcuts$" }, float = true, center = true, size = { "min(monitor_w*0.86, 1240)", "monitor_h*0.84" } })
hl.window_rule({ match = { class = "^hypr-search$" }, float = true, pin = true, size = { 640, 56 }, move = { "monitor_w*0.5-320", "monitor_h*0.22" } })
hl.window_rule({ match = { class = "^(hyprbro-term|wlt-user)$" }, float = true, center = true, size = { "monitor_w*0.5", "monitor_h*0.5" } })
hl.window_rule({ match = { class = "^(hyprbro-bouncer-preview)$" }, float = true, center = true, size = { "monitor_w*0.6", "monitor_h*0.6" } })
