-- Top Shelf test bed: config for a NESTED Hyprland only (test/testbed.sh starts it with -c, inside a
-- private D-Bus session and a throwaway HOME). Never use this for the real session.
-- No exec/autostart, no env export, no Xwayland, no keybinds that spawn anything.
--
-- The nested window (WAYLAND-1) is tiled by the parent compositor, so captures come from headless outputs
-- created inside the nested instance (exact size and scale, offscreen):
--   TS-1  1920x1080 @ 1.5  (like the laptop panel eDP-1)
--   TS-2  1920x1080 @ 1    (like the DisplayLink monitors) - only when testbed.sh is asked for it
hl.monitor({ output = "WAYLAND-1", mode = "preferred", position = "0x0", scale = 1 })
hl.monitor({ output = "TS-1", mode = "1920x1080@60", position = "4000x0", scale = 1.5 })
hl.monitor({ output = "TS-2", mode = "1920x1080@60", position = "6000x0", scale = 1 })

local rainbow = {
    colors = { "rgb(ff4545)", "rgb(ff922b)", "rgb(ffdf44)", "rgb(45da72)", "rgb(38d9de)", "rgb(5185ff)", "rgb(b669ff)" },
    angle = 45,
}

hl.config({
    general = {
        gaps_in = 3, gaps_out = 8, border_size = 2,
        col = { active_border = rainbow, inactive_border = "rgba(798bb2ff)" },
    },
    -- the live look (decorations.lua): squircles, translucency, blur 5x4, rainbow glow
    decoration = {
        rounding = 14, rounding_power = 4,
        active_opacity = 0.70, inactive_opacity = 0.50, fullscreen_opacity = 1,
        blur = { enabled = true, size = 5, passes = 4 },
        glow = { enabled = true, range = 14, render_power = 2, color = rainbow, color_inactive = "rgba(00000000)" },
        shadow = { enabled = true, range = 8 },
    },
    animations = { enabled = true },
    misc = { disable_hyprland_logo = true, disable_splash_rendering = true, force_default_wallpaper = 0,
             background_color = "rgb(1e2030)" },
    ecosystem = { no_update_news = true, no_donation_nag = true },
    xwayland = { enabled = false },
    cursor = { no_warps = true, sync_gsettings_theme = false },
    input = { follow_mouse = 0 },
    debug = { disable_logs = false },
})

-- Same Noctalia layer rules as the live windowrules.lua (blur + ignore_alpha, xray bar) ...
hl.layer_rule({
    name = "noctalia",
    match = { namespace = "^noctalia-(bar-.+|notification|dock|panel|attached-panel|osd|window-switcher)$" },
    no_anim = true, ignore_alpha = 0.5, blur = true, blur_popups = true,
})
hl.layer_rule({ name = "noctalia-bar-xray", match = { namespace = "^noctalia-bar-.+$" }, xray = true })
-- ... plus the rule Top Shelf ships for its island layer (hyprland/60-topshelf.lua does the same live).
hl.layer_rule({
    name = "topshelf-island",
    match = { namespace = "^noctalia-plugin:hyprbro/topshelf:.+$" },
    no_anim = true, ignore_alpha = 0.3, blur = true, xray = true,
})

-- test clients must not take over the screen by themselves (fullscreen is tested explicitly)
hl.window_rule({ name = "no-client-fullscreen", match = { class = ".*" }, suppress_event = "fullscreen maximize" })

hl.curve("quick", { type = "bezier", points = { { 0.15, 0 }, { 0.1, 1 } } })
hl.animation({ leaf = "global", enabled = true, speed = 3, bezier = "quick" })
hl.animation({ leaf = "borderangle", enabled = false })
