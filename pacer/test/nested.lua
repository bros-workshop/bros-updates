-- hypr-pacer nested test config. Only for `Hyprland -c` test instances started by
-- test/start-nested.sh; it never touches the live session or ~/.config/hypr.
-- It mirrors the user's border/glow/blur/opacity/animation look so costs are comparable.
--
-- env:
--   PACER_BUILTIN=1     enable the built-in borderangle loop (stock behavior)
--   PACER_SO=<path>     load the plugin at startup (otherwise use `nh plugin load`)
--   PACER_LOADER=<lua>  instead, go through install/pacer-loader.lua like the real config
--                       would (PACER_PREFIX = its install dir; start-nested.sh points
--                       XDG_STATE_HOME at PACER_STATE_HOME so the marker is a scratch file)

local function env(k, d)
    local v = os.getenv(k)
    if v == nil or v == "" then return d end
    return v
end

local rainbow = {
    colors = {
        "rgb(ff4545)", "rgb(ff922b)", "rgb(ffdf44)", "rgb(45da72)",
        "rgb(38d9de)", "rgb(5185ff)", "rgb(b669ff)",
    },
    angle = 45,
}
local gray = "rgba(798bb2ff)"

hl.monitor({ output = "WAYLAND-1", mode = "preferred", position = "auto", scale = 1 })
hl.window_rule({ match = { class = "^(pacer-test.*)$" }, suppress_event = "maximize fullscreen" })

hl.config({
    general = {
        gaps_in = 3,
        gaps_out = 8,
        border_size = 2,
        col = { active_border = rainbow, inactive_border = gray },
    },
    decoration = {
        rounding = 14,
        rounding_power = 4,
        glow = { enabled = true, range = 14, render_power = 2, color = rainbow, color_inactive = "rgba(00000000)" },
        active_opacity = 0.70,
        inactive_opacity = 0.50,
        fullscreen_opacity = 1,
        blur = { size = 5, passes = 4 },
    },
    misc = {
        disable_hyprland_logo = true,
        disable_splash_rendering = true,
        background_color = "rgb(1e2030)",
    },
    ecosystem = { no_update_news = true, no_donation_nag = true },
    xwayland = { enabled = false },
    cursor = { no_warps = true },
})

hl.curve("quick",  { type = "bezier", points = { {0.15, 0}, {0.1, 1} } })
hl.curve("linear", { type = "bezier", points = { {0, 0},    {1, 1}   } })
hl.curve("easy",   { type = "spring", mass = 1, stiffness = 500, dampening = 35 })

hl.animation({ leaf = "global",      enabled = true, speed = 3, bezier = "quick" })
hl.animation({ leaf = "windows",     enabled = true, speed = 3, spring = "easy", style = "slide" })
hl.animation({ leaf = "workspaces",  enabled = true, speed = 5, bezier = "quick", style = "slide" })
hl.animation({ leaf = "borderangle", enabled = env("PACER_BUILTIN", "0") == "1", speed = 80, bezier = "linear", style = "loop" })

if env("PACER_LOADER", "") ~= "" then
    local pacer = dofile(env("PACER_LOADER", ""))
    pacer.setup({
        prefix = env("PACER_PREFIX", nil),
        border_fps = tonumber(env("PACER_FPS", "15")),
        frame_cap = env("PACER_CAP", "0") == "1",
        frame_cap_monitors = env("PACER_CAP_MONITORS", "auto,WAYLAND-1"),
        fallback = env("PACER_FALLBACK", "0") == "1" and { speed = 80, bezier = "linear", style = "loop" } or nil,
    })
elseif env("PACER_SO", "") ~= "" then
    hl.plugin.load(env("PACER_SO", ""))
end

-- plugin values exist only after the plugin loaded (second parse)
if env("PACER_LOADER", "") == "" and hl.get_config("plugin.pacer.enabled") ~= nil then
    hl.config({
        plugin = {
            pacer = {
                border_fps = tonumber(env("PACER_FPS", "15")),
                frame_cap = env("PACER_CAP", "0") == "1",
                frame_cap_monitors = env("PACER_CAP_MONITORS", "auto,WAYLAND-1"),
            },
        },
    })
end
