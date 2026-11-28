-- Config for a NESTED test Hyprland only (longboard/test/nested-lib.sh starts it with -c).
-- No exec/autostart, no env export, no Xwayland, no gsettings sync. Tests draw on the headless
-- output HBRO (1920x1080 @ 1) created inside the nested instance.
hl.monitor({ output = "WAYLAND-1", mode = "preferred", position = "0x0", scale = 1 })
hl.monitor({ output = "HBRO", mode = "1920x1080", position = "3000x0", scale = 1 })
hl.config({
    general = { gaps_in = 3, gaps_out = 8, border_size = 1, col = { active_border = "rgba(808080ff)", inactive_border = "rgba(404040ff)" } },
    decoration = { rounding = 0, blur = { enabled = false } },
    animations = { enabled = true },
    misc = { disable_hyprland_logo = true, force_default_wallpaper = 0, disable_splash_rendering = true, background_color = "rgba(202430ff)",
             disable_watchdog_warning = true },   -- a test compositor: no start-hyprland banner in the shots
    ecosystem = { no_update_news = true, no_donation_nag = true },
    xwayland = { enabled = false },
    input = { follow_mouse = 0 },
    cursor = { sync_gsettings_theme = false },
    debug = { disable_logs = false },
})
hl.window_rule({ name = "no-client-fullscreen", match = { class = "^(lbt.*)$" }, suppress_event = "fullscreen maximize" })
hl.window_rule({ name = "tests-on-hbro", match = { class = "^(lbt.*|steam_app_.*|bro.longboard.pick)$" }, monitor = "HBRO" })
-- core's reload channel: the loader makes Hyprland watch $HYPRBRO_STATE/reload/ (a glob require tracks the
-- directory) and bro_reload_commit rewrites reload/stamp in place = one reload. Same here for the sandbox.
local rdir = os.getenv("HYPRBRO_TEST_RELOAD_DIR")
if rdir then pcall(require, rdir .. "/*.hyprbro-watch") end
-- the fragments under test are loaded like core's loader would (HYPRBRO_TEST_FRAGMENTS = dir)
local dir = os.getenv("HYPRBRO_TEST_FRAGMENTS")
if dir then
    for _, f in ipairs({ "20-longboard.lua", "80-send.lua" }) do
        local fh = io.open(dir .. "/" .. f, "r")
        if fh then fh:close(); pcall(dofile, dir .. "/" .. f) end
    end
end
