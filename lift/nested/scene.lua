-- lift nested scene: only for `Hyprland -c` test instances started by lift (lib/lift/nested.py).
-- The instance has NO window on the parent session: its own Wayland output (WAYLAND-1) is disabled and
-- everything renders on a headless output LIFT-1 that lift creates after start-up.
-- Look: the deck fragment LongBoard generates (LIFT_DECK_LUA), so the scene matches what HyprBro ships.
local function env(k, d)
    local v = os.getenv(k)
    if v == nil or v == "" then return d end
    return v
end

hl.monitor({ output = "WAYLAND-1", disabled = true })
hl.monitor({ output = "LIFT-1", mode = env("LIFT_MODE", "1920x1080@60"), position = "0x0", scale = tonumber(env("LIFT_SCALE", "1.5")) })

hl.config({
    cursor = { sync_gsettings_theme = false, no_warps = true, inactive_timeout = 0 },
    misc = { disable_hyprland_logo = true, disable_splash_rendering = true, background_color = "rgb(1e2030)",
             disable_autoreload = true },
    ecosystem = { no_update_news = true, no_donation_nag = true },
    xwayland = { enabled = false },
})

-- scene windows (lift-helper load): the redraw load tiles; "lift-glass" floats over it, so live blur
-- has something changing behind it; "lift-fx" are the open/close loop windows.
hl.window_rule({ match = { class = "^(lift-glass)$" }, float = true, center = true, size = { "monitor_w*0.55", "monitor_h*0.55" } })
hl.window_rule({ match = { class = "^(lift-fx)$" }, float = true, center = true, size = { "monitor_w*0.4", "monitor_h*0.4" } })

local deck = env("LIFT_DECK_LUA", "")
if deck ~= "" then
    local ok, err = pcall(dofile, deck)
    if not ok then print("lift scene: deck fragment failed: " .. tostring(err)) end
end

for _, k in ipairs({ "LIFT_PACER_SO", "LIFT_DRIP_SO", "LIFT_KICKFLIP_SO" }) do
    local p = env(k, "")
    if p ~= "" then hl.plugin.load(p) end
end
if hl.get_config("plugin.pacer.enabled") ~= nil then
    -- the shipped defaults (pacer/hooks/install writes the same from the deck)
    hl.config({ plugin = { pacer = { border_fps = tonumber(env("LIFT_BORDER_FPS", "15")), frame_cap = false } } })
end
