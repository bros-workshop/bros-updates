-- dropin: NESTED test config for the greeter on X11 (Xwayland) with two outputs. Never for a real session.
hl.monitor({ output = "WAYLAND-1", mode = "preferred", position = "0x0", scale = 1 })
hl.monitor({ output = "GA", mode = "1920x1080", position = "4000x0", scale = 1 })
hl.monitor({ output = "GB", mode = "2560x1440", position = "5920x0", scale = 1 })
hl.config({
    general = { gaps_in = 0, gaps_out = 0, border_size = 0 },
    decoration = { rounding = 0, blur = { enabled = false }, shadow = { enabled = false } },
    animations = { enabled = false },
    cursor = { sync_gsettings_theme = false, no_hardware_cursors = true },
    misc = { disable_hyprland_logo = true, force_default_wallpaper = 0, disable_splash_rendering = true,
             background_color = "rgb(203040)" },
    ecosystem = { no_update_news = true, no_donation_nag = true },
    xwayland = { enabled = true, force_zero_scaling = true },
    input = { follow_mouse = 0 },
})
-- the greeter places each view on its screen itself (no WM under real SDDM/Xorg): let it
hl.window_rule({ name = "greeter-float", match = { class = "sddm-greeter.*" }, float = true })
