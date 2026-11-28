-- Config for a NESTED test Hyprland only (lingo/test/nested.sh starts it with -c). No exec/autostart, no env
-- export, no Xwayland, no gsettings sync. Shots are taken of the headless output HBRO (1920x1080 @ 1).
hl.monitor({ output = "WAYLAND-1", mode = "preferred", position = "0x0", scale = 1 })
hl.monitor({ output = "HBRO", mode = "1920x1080", position = "3000x0", scale = 1 })
hl.config({
    general = { gaps_in = 3, gaps_out = 8, border_size = 2 },
    decoration = { rounding = 14, blur = { enabled = true, size = 5, passes = 4 } },
    animations = { enabled = false },
    misc = { disable_hyprland_logo = true, force_default_wallpaper = 0, disable_splash_rendering = true,
             background_color = "rgba(0b0d12ff)" },
    ecosystem = { no_update_news = true, no_donation_nag = true },
    xwayland = { enabled = false },
    input = { follow_mouse = 0 },
    cursor = { sync_gsettings_theme = false, invisible = true },
    debug = { disable_logs = false },
})
-- like the base config's "suppress-maximize-events" (hypr/config/windowrules.lua): kitty remembers
-- `window-state: maximized` in its cache and asks for it on every new window; the desktop ignores that
hl.window_rule({ name = "lingo-no-maximize", match = { class = ".*" }, suppress_event = "maximize" })
-- the "desktop": a borderless kitty showing the deck wallpaper, under everything
hl.window_rule({ name = "lingo-wall", match = { class = "^lingowall$" }, float = true, monitor = "HBRO",
                 size = { 1920, 1080 }, move = { 0, 0 }, border_size = 0, rounding = 0, no_blur = true,
                 opacity = "1.0 override", no_shadow = true, no_focus = true })
-- the HyprBro terminal as a hero window over it
hl.window_rule({ name = "lingo-term", match = { class = "^hyprbro-term$" }, float = true, monitor = "HBRO",
                 size = { 1560, 900 }, move = { 180, 90 } })
-- the welcome at three sizes: the whole screen, a tiled half, a tiny float (each opens its own HyprBro terminal)
hl.window_rule({ name = "lingo-wfull", match = { class = "^lingo-wfull$" }, float = true, monitor = "HBRO",
                 size = { 1920, 1080 }, move = { 0, 0 }, rounding = 0, opacity = "1.0 override" })
hl.window_rule({ name = "lingo-whalf", match = { class = "^lingo-whalf$" }, float = true, monitor = "HBRO",
                 size = { 952, 1064 }, move = { 8, 8 }, opacity = "1.0 override" })
hl.window_rule({ name = "lingo-wtiny", match = { class = "^lingo-wtiny$" }, float = true, monitor = "HBRO",
                 size = { 520, 230 }, move = { 700, 420 }, opacity = "1.0 override" })
hl.window_rule({ name = "lingo-normal", match = { class = "^lingonormal$" }, float = true, monitor = "HBRO",
                 size = { 1560, 900 }, move = { 180, 90 } })
-- the component fragments under test, loaded the way core's loader does (HYPRBRO_TEST_FRAGMENTS = dir)
local dir = os.getenv("HYPRBRO_TEST_FRAGMENTS")
if dir then
    for _, f in ipairs({ "20-longboard.lua", "70-lingo.lua" }) do
        local fh = io.open(dir .. "/" .. f, "r")
        if fh then fh:close(); pcall(dofile, dir .. "/" .. f) end
    end
end
