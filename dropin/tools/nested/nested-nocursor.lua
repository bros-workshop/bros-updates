-- dropin: nested.lua with the cursor hidden once idle (keyframe comparisons: the pointer would sit on the word).
-- NESTED test Hyprland only (tools/nested/run.sh). Never for a real session.
-- No exec/autostart, no env export, no Xwayland, no keybinds. Tests draw on the headless output DROPIN.
hl.monitor({ output = "WAYLAND-1", mode = "preferred", position = "0x0", scale = 1 })
hl.monitor({ output = "DROPIN", mode = "1920x1080", position = "3000x0", scale = 1 })
hl.config({
    general = { gaps_in = 0, gaps_out = 0, border_size = 0 },
    decoration = { rounding = 0, blur = { enabled = false }, shadow = { enabled = false } },
    animations = { enabled = false },
    cursor = { sync_gsettings_theme = false, no_hardware_cursors = true, inactive_timeout = 1 },
    misc = { disable_hyprland_logo = true, force_default_wallpaper = 0, disable_splash_rendering = true,
             background_color = "rgb(203040)" },
    ecosystem = { no_update_news = true, no_donation_nag = true },
    xwayland = { enabled = false },
    input = { follow_mouse = 0 },
})
-- the greeter under test opens as a normal window: make it fill the test output
hl.window_rule({ name = "greeter-full", match = { class = ".*sddm.*" }, fullscreen = true })
