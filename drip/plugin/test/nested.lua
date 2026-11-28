-- hypr-drip: config for a NESTED test Hyprland only (`plugin/test/nested-test.sh` starts it with -c).
-- Never use this for the real session. Deliberately: no exec/autostart, no hl.env, no permissions,
-- no environment export, no Xwayland, no keybinds that spawn anything, no gsettings cursor sync.

-- The nested window (WAYLAND-1) is sized by the parent compositor's tiling, so the tests draw on
-- headless outputs created inside the nested instance instead (offscreen, exact size, capturable):
--   HDRIP  1920x1080 @ 1.5  (like the user's laptop panel eDP-1)
--   HDRIP2 1920x1080 @ 1    (like the DisplayLink monitors; used for the monitor tests)
hl.monitor({ output = "WAYLAND-1", mode = "preferred", position = "0x0", scale = 1 })
hl.monitor({ output = "HDRIP", mode = "1920x1080", position = "3000x0", scale = 1.5 })
hl.monitor({ output = "HDRIP2", mode = "1920x1080", position = "5000x0", scale = 1 })
-- HDRIP3 (pacing test): a fast output - frames are available 4x per 60 Hz refresh, like DisplayLink/evdi
hl.monitor({ output = "HDRIP3", mode = "1920x1080@240", position = "7000x0", scale = 1 })

local rainbow = { colors = { "rgb(ff4545)", "rgb(ffdf44)", "rgb(45da72)", "rgb(5185ff)", "rgb(b669ff)" }, angle = 45 }

hl.config({
    general = {
        gaps_in = 3,
        gaps_out = 8,
        border_size = 2,
        col = { active_border = rainbow, inactive_border = "rgba(595959aa)" },
    },
    -- close to the user's look (rounded squircles, translucency, blur, glow) so effects are judged in context
    decoration = {
        rounding = 14,
        rounding_power = 4,
        active_opacity = 0.85,
        inactive_opacity = 0.7,
        blur = { enabled = true, size = 5, passes = 2 },
        shadow = { enabled = true, range = 8 },
        glow = { enabled = true, range = 14, render_power = 2, color = rainbow, color_inactive = "rgba(00000000)" },
    },
    animations = { enabled = true },
    cursor = { sync_gsettings_theme = false },
    misc = { disable_hyprland_logo = true, force_default_wallpaper = 0, disable_splash_rendering = true, disable_watchdog_warning = true },
    ecosystem = { no_update_news = true, no_donation_nag = true },
    xwayland = { enabled = false },
    input = { follow_mouse = 0 },
    debug = { disable_logs = false, enable_stdout_logs = false },
})

-- every test workspace lives on the captured output, whatever the real pointer does over the nested window
for i = 1, 6 do hl.workspace_rule({ workspace = tostring(i), monitor = "HDRIP", default = (i == 1) }) end

-- drip test helpers: a floating window over content (liquid refraction), a silent spawn onto an invisible workspace
hl.window_rule({ name = "drip-float", match = { class = "^(dripFloat)$" }, float = true, size = { "monitor_w*0.55", "monitor_h*0.6" }, center = true })
hl.window_rule({ name = "drip-silent", match = { class = "^(dripSilent)$" }, workspace = "3 silent" })

-- test clients must not take over the screen by themselves (fullscreen is tested explicitly)
hl.window_rule({ name = "no-client-fullscreen", match = { class = ".*" }, suppress_event = "fullscreen maximize" })

-- the user's animations (~/.config/hypr/config/animations.lua): bouncy popin open, quick popin close
hl.curve("quick", { type = "bezier", points = { { 0.15, 0 }, { 0.1, 1 } } })
hl.curve("easy", { type = "spring", mass = 1, stiffness = 500, dampening = 35 })
hl.curve("pop", { type = "spring", mass = 1, stiffness = 320, dampening = 17 })
hl.animation({ leaf = "global", enabled = true, speed = 3, bezier = "quick" })
hl.animation({ leaf = "windows", enabled = true, speed = 3, spring = "easy", style = "slide" })
hl.animation({ leaf = "windowsIn", enabled = true, speed = 4, spring = "pop", style = "popin 70%" })
hl.animation({ leaf = "windowsOut", enabled = true, speed = 3, bezier = "quick", style = "popin 80%" })
hl.animation({ leaf = "workspaces", enabled = true, speed = 5, bezier = "quick", style = "slide" })

-- The documented user snippet: only touch plugin.drip.* once the plugin has registered them
-- (hl.plugin.load only queues the load; values exist after it ran and Hyprland re-evaluated the config).
if hl.get_config("plugin.drip.enabled") ~= nil then
    hl.config({
        plugin = {
            drip = {
                enabled = true,
                open = "stardust",
                close = "burn",
                exclude_class = "^(steam_app_.*|steam_proton|gamescope|.*\\.exe|hypr-search|dripExcluded)$",
                min_size = 100,
                max_concurrent = 4,
                neighbor_delay = 1.2,
                per_app = "dripPortal => open=portal ; dripLiquid => open=liquid close=scatter ; dripNone => none",
            },
        },
    })
end
