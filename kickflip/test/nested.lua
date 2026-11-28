-- kickflip: config for a NESTED test Hyprland only (test/nested-test.sh starts it with -c).
-- Never for the real session: no exec/autostart, no hl.env, no environment export, no Xwayland, no
-- gsettings/dconf sync (cursor.sync_gsettings_theme = false), no binds that spawn anything.
--
-- Tests draw on headless outputs created inside the nested instance (exact size/scale, capturable):
--   HKICK   1280x720  @ 1    (fast look-dev frames)
--   HKICK2  1920x1080 @ 1.5  (like the laptop panel eDP-1: fractional scale)
--   HKICK3  1280x720  @ 1, transform 1 (rotated)
-- The wayland output (the nested window on the live desktop) is disabled so it stays out of the way.
hl.monitor({ output = "WAYLAND-1", disabled = true })
hl.monitor({ output = "HKICK", mode = "1280x720@60", position = "0x0", scale = 1 })
hl.monitor({ output = "HKICK2", mode = "1920x1080@60", position = "1280x0", scale = 1.5 })
hl.monitor({ output = "HKICK3", mode = "1280x720@60", position = "2560x0", scale = 1, transform = 1 })
-- no refresh rate: renders as fast as asked, like DisplayLink/evdi outputs (pacing test)
hl.monitor({ output = "HKICK4", mode = "1280x720", position = "4000x0", scale = 1 })

local rainbow = {
    colors = { "rgb(ff4545)", "rgb(ff922b)", "rgb(ffdf44)", "rgb(45da72)", "rgb(38d9de)", "rgb(5185ff)", "rgb(b669ff)" },
    angle = 45,
}

hl.config({
    general = {
        gaps_in = 3,
        gaps_out = 8,
        border_size = 2,
        col = { active_border = rainbow, inactive_border = "rgba(798bb2ff)" },
    },
    -- the user's look: squircles, translucency + blur, glow, wobble, motion blur
    decoration = {
        rounding = 14,
        rounding_power = 4,
        active_opacity = 0.85,
        inactive_opacity = 0.7,
        dim_special = 0.3,
        blur = { enabled = true, size = 5, passes = 3, special = true },
        shadow = { enabled = true, range = 8 },
        glow = { enabled = true, range = 14, render_power = 2, color = rainbow, color_inactive = "rgba(00000000)" },
    },
    animations = { enabled = true },
    misc = { disable_hyprland_logo = true, force_default_wallpaper = 0, disable_splash_rendering = true, background_color = "rgba(0b0d12ff)" },
    cursor = { sync_gsettings_theme = false },
    ecosystem = { no_update_news = true, no_donation_nag = true },
    xwayland = { enabled = false },
    input = { follow_mouse = 0 },
    debug = { disable_logs = false },
})

-- test clients must not take over the screen by themselves (fullscreen is tested explicitly)
hl.window_rule({ name = "no-client-fullscreen", match = { class = "^(kf.*)$" }, suppress_event = "fullscreen maximize" })

-- the user's curves and workspace animation (config/animations.lua)
hl.curve("quick", { type = "bezier", points = { { 0.15, 0 }, { 0.1, 1 } } })
hl.curve("easy", { type = "spring", mass = 1, stiffness = 500, dampening = 35 })
hl.curve("pop", { type = "spring", mass = 1, stiffness = 320, dampening = 17 })
hl.animation({ leaf = "global", enabled = true, speed = 3, bezier = "quick" })
hl.animation({ leaf = "windows", enabled = true, speed = 3, spring = "easy", style = "slide" })
hl.animation({ leaf = "windowsIn", enabled = true, speed = 4, spring = "pop", style = "popin 70%" })
hl.animation({ leaf = "windowsOut", enabled = true, speed = 3, bezier = "quick", style = "popin 80%" })
hl.animation({ leaf = "workspaces", enabled = true, speed = 5, bezier = "quick", style = "slide" })
hl.animation({ leaf = "specialWorkspaceIn", enabled = true, speed = 2, bezier = "quick", style = "slide top" })
hl.animation({ leaf = "specialWorkspaceOut", enabled = true, speed = 2, bezier = "quick", style = "slide bottom" })

-- the user's gestures (config/inputs.lua)
hl.gesture({ fingers = 4, direction = "horizontal", action = "workspace" })
hl.gesture({ fingers = 3, direction = "up", action = "close" })
hl.gesture({ fingers = 3, direction = "down", action = "fullscreen" })
hl.gesture({ fingers = 3, direction = "horizontal", action = "workspace" })

-- KF_PERSIST: how many persistent workspaces HKICK gets (default 4; 3 for a ring of three panels)
for i = 1, tonumber(os.getenv("KF_PERSIST") or "4") or 4 do
    hl.workspace_rule({ workspace = tostring(i), monitor = "HKICK", persistent = true })
end

-- the plugin (path from the harness) + test settings, once the plugin registered its options
local so = os.getenv("KICKFLIP_SO")
if so and so ~= "" and not os.getenv("KF_BACKDROP_DECK") then hl.plugin.load(so) end
if hl.get_config("plugin.kickflip.enabled") ~= nil then
    hl.config({ plugin = { kickflip = { debug = 1 } } })
    local extra = os.getenv("KICKFLIP_EXTRA")
    if extra and extra ~= "" then
        local fn = load("return " .. extra)
        if fn then
            local ok, t = pcall(fn)
            if ok and type(t) == "table" then hl.config({ plugin = { kickflip = t } }) end
        end
    end
end

-- The emptyfaces regression reloads the real component fragment, then enables wrap.
if os.getenv("KF_EMPTY_FACES") == "1" then
    hl.monitor({ output = "HKICK", mode = "1920x1080@60", position = "0x0", scale = 1.5 })
    dofile(os.getenv("XDG_CONFIG_HOME") .. "/hypr/hyprbro/50-kickflip.lua")
    hl.config({ plugin = { kickflip = { wrap = true } } })
end

-- Use the production loader and its reload stamp for the LongBoard backdrop test.
local root = os.getenv("KF_BACKDROP_DECK")
if root and root ~= "" then
    dofile(root .. "/hypr/hyprbro.lua")
end
