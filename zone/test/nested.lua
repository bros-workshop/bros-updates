-- zone/peaceout: config for a NESTED test Hyprland only (test/lib-nested.sh starts it with -c). Never for the
-- real session. No exec/autostart, no env export, no Xwayland. Test outputs are headless (exact size,
-- capturable): ZN1 1920x1080 @ 1.5 (like the laptop panel), ZN2 1280x720 @ 1 (a second monitor).
hl.monitor({ output = "WAYLAND-1", mode = "preferred", position = "0x0", scale = 1 })
hl.monitor({ output = "ZN1", mode = "1920x1080", position = "3000x0", scale = 1.5 })
hl.monitor({ output = "ZN2", mode = "1280x720", position = "5000x0", scale = 1 })

local rainbow = { colors = { "rgb(ff4545)", "rgb(ffdf44)", "rgb(45da72)", "rgb(5185ff)", "rgb(b669ff)" }, angle = 45 }
hl.config({
    general = { gaps_in = 3, gaps_out = 8, border_size = 2, col = { active_border = rainbow, inactive_border = "rgba(595959aa)" } },
    decoration = { rounding = 14, rounding_power = 4, active_opacity = 0.92, inactive_opacity = 0.8,
                   blur = { enabled = true, size = 5, passes = 2 }, shadow = { enabled = true, range = 8 } },
    animations = { enabled = true },
    misc = { disable_hyprland_logo = true, force_default_wallpaper = 0, disable_splash_rendering = true,
             allow_session_lock_restore = true },
    ecosystem = { no_update_news = true, no_donation_nag = true },
    xwayland = { enabled = false },
    input = { follow_mouse = 0 },
    cursor = { sync_gsettings_theme = false },
    debug = { disable_logs = false },
})
hl.window_rule({ name = "no-client-fullscreen", match = { class = ".*" }, suppress_event = "fullscreen maximize" })
hl.window_rule({ name = "zone-test-inhibitor", match = { class = "^zone-inhibitor$" }, idle_inhibit = "always" })
hl.curve("quick", { type = "bezier", points = { { 0.15, 0 }, { 0.1, 1 } } })
hl.animation({ leaf = "global", enabled = true, speed = 3, bezier = "quick" })
hl.animation({ leaf = "layers", enabled = true, speed = 4, bezier = "quick", style = "fade" })

-- What the real fragments set (zone/hooks + peaceout/hooks write them; binds/execs left out here):
if os.getenv("ZONE_TEST_FRAGMENT") ~= "0" then
    local frag = os.getenv("ZONE_TEST_FRAGMENT_FILE")
    if frag and frag ~= "" then dofile(frag) end
end
