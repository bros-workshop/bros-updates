-- arcade: config for a NESTED test Hyprland only (test/nested.sh starts it hidden). Never for the real session.
-- No exec/autostart, no Xwayland. The test output ARC1 is headless: 1920x1080 @ 1.5, like the laptop panel.
hl.monitor({ output = "WAYLAND-1", mode = "preferred", position = "0x0", scale = 1 })
hl.monitor({ output = "ARC1", mode = "1920x1080", position = "3000x0", scale = 1.5 })
hl.config({
    general = { gaps_in = 0, gaps_out = 0, border_size = 0 },
    decoration = { rounding = 0, blur = { enabled = false }, shadow = { enabled = false } },
    animations = { enabled = false },
    misc = { disable_hyprland_logo = true, force_default_wallpaper = 0, disable_splash_rendering = true },
    ecosystem = { no_update_news = true, no_donation_nag = true },
    xwayland = { enabled = false },
    input = { follow_mouse = 0 },
    cursor = { sync_gsettings_theme = false },
})
