-- bouncer: config for a NESTED test Hyprland only (test/nested.sh starts it with -c). Never for the real session.
-- No exec/autostart, no env export, no Xwayland, no keybinds that spawn anything.
-- Test outputs are headless (offscreen, exact size, capturable):
--   BNC1 1920x1080 @ 1.5 (like the laptop panel)     BNC2 1920x1080 @ 1 (like a DisplayLink monitor)
if os.getenv("BOUNCER_TEST_NO_WINDOW") == "1" then
    -- no window on the live desktop at all: nothing to look at, nothing to click (measurements)
    hl.monitor({ output = "WAYLAND-1", disabled = true })
else
    hl.monitor({ output = "WAYLAND-1", mode = "preferred", position = "0x0", scale = 1 })
end
hl.monitor({ output = "BNC1", mode = "1920x1080", position = "3000x0", scale = 1.5 })
hl.monitor({ output = "BNC2", mode = "1920x1080", position = "5000x0", scale = 1 })
hl.monitor({ output = "BNC3", mode = "1280x720", position = "7000x0", scale = 1 })

local rainbow = { colors = { "rgb(ff4545)", "rgb(ffdf44)", "rgb(45da72)", "rgb(5185ff)", "rgb(b669ff)" }, angle = 45 }
hl.config({
    general = { gaps_in = 3, gaps_out = 8, border_size = 2, col = { active_border = rainbow, inactive_border = "rgba(595959aa)" } },
    decoration = { rounding = 14, rounding_power = 4, active_opacity = 0.92, inactive_opacity = 0.8,
                   blur = { enabled = true, size = 5, passes = 2 }, shadow = { enabled = true, range = 8 } },
    animations = { enabled = true },
    misc = { disable_hyprland_logo = true, force_default_wallpaper = 0, disable_splash_rendering = true },
    ecosystem = { no_update_news = true, no_donation_nag = true },
    xwayland = { enabled = false },
    input = { follow_mouse = 0 },
    cursor = { sync_gsettings_theme = false },
    debug = { disable_logs = false },
})
hl.window_rule({ name = "no-client-fullscreen", match = { class = ".*" }, suppress_event = "fullscreen maximize" })
hl.curve("quick", { type = "bezier", points = { { 0.15, 0 }, { 0.1, 1 } } })
hl.animation({ leaf = "global", enabled = true, speed = 3, bezier = "quick" })
-- layers fade in like the user's config does: proves the overlay is not caught mid-fade at unlock
hl.animation({ leaf = "layers", enabled = true, speed = 4, bezier = "quick", style = "fade" })

-- The bits of hypr/60-bouncer.lua that matter for the lock itself (the real fragment is luac-checked by
-- `make check`; its bind/exec lines are left out here on purpose).
local restore = os.getenv("BOUNCER_TEST_RESTORE") ~= "0"
hl.config({ misc = { allow_session_lock_restore = restore } })
if os.getenv("BOUNCER_TEST_LAYER_RULE") ~= "0" then
    hl.layer_rule({ name = "hyprbro-bouncer", match = { namespace = "^hyprbro-bouncer$" }, no_anim = true })
end
-- scenario `fragment`: the real fragment as hooks/install writes it (placeholders filled by the scenario)
local frag = os.getenv("BOUNCER_TEST_FRAGMENT")
if frag and frag ~= "" then dofile(frag) end
