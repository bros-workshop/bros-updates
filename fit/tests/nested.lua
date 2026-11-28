-- fit: config for a NESTED test Hyprland only (tests/nested.sh). Never for the real session.
-- No exec/autostart, no env export, no Xwayland. Draws on a headless output FIT (1920x1080 @ 1.5,
-- like the laptop panel) so screenshots are exact and the pointer of the real session is never used.
hl.monitor({ output = "WAYLAND-1", mode = "preferred", position = "0x0", scale = 1 })
hl.monitor({ output = "FIT", mode = "1920x1080", position = "3000x0", scale = 1.5 })

local rainbow = { colors = { "rgb(ff4545)", "rgb(ffdf44)", "rgb(45da72)", "rgb(5185ff)", "rgb(b669ff)" }, angle = 45 }
hl.config({
    general = { gaps_in = 6, gaps_out = 14, border_size = 2, resize_on_border = true,
                col = { active_border = rainbow, inactive_border = "rgba(595959aa)" } },
    decoration = { rounding = 14, rounding_power = 4, active_opacity = 0.94, inactive_opacity = 0.88,
                   blur = { enabled = true, size = 5, passes = 3 }, shadow = { enabled = true, range = 10 } },
    cursor = { sync_gsettings_theme = false, no_hardware_cursors = 1 },
    animations = { enabled = false },
    misc = { disable_hyprland_logo = true, force_default_wallpaper = 0, disable_splash_rendering = true,
             background_color = "rgb(1a1430)" },
    ecosystem = { no_update_news = true, no_donation_nag = true },
    xwayland = { enabled = false },
    input = { follow_mouse = 0 },
})
hl.window_rule({ name = "no-client-fullscreen", match = { class = ".*" }, suppress_event = "fullscreen maximize" })
-- every test client opens on the headless output, wherever the nested cursor happens to be
hl.window_rule({ name = "on-fit", match = { class = ".*" }, monitor = "FIT" })
