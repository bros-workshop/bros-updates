-- The laptop's own screen and the lid, against a stand-in compositor (core/test/run.sh lid: lua5.4 t_lid.lua <repo>)
do -- test guard: docs/TEST-GUARD.md
    local sandbox = os.getenv("HYPRBRO_TEST_SANDBOX")
    if not sandbox or sandbox == "" then os.exit(3) end
end
local repo = assert(arg[1], "usage: t_lid.lua <repo>")
local note, real_open = nil, io.open
local getenv = os.getenv
os.getenv = function(name) return ({ XDG_RUNTIME_DIR = "/run/private", HYPRLAND_INSTANCE_SIGNATURE = "one" })[name] or getenv(name) end
io.open = function(path, mode)
    if path ~= "/run/private/hyprbro/lid" then return real_open(path, mode) end
    if mode == "r" and not note then return nil end
    if mode == "w" then note = "" end
    return { read = function() return note end, write = function(_, ...) note = note .. table.concat({ ... }) end, close = function() end }
end

local plugged, rules, events, timers, ran, lit
local function find(name) for i, m in ipairs(plugged) do if m.name == name then return m, i end end end
-- Rules land the way they do in Hyprland: fields join an earlier rule of the same name, and the latest match wins.
local function apply()
    for _, m in ipairs({ table.unpack(plugged) }) do
        local pick
        for _, r in ipairs(rules) do
            if r.output == m.name or r.output == "desc:" .. m.description then pick = r end
        end
        pick = pick or { mode = "preferred", scale = "auto", position = "auto" }
        local on = not pick.disabled
        m.scale, m.position, m.mode = pick.scale, pick.position, pick.mode
        if on ~= m.enabled then
            m.enabled = on
            events[on and "monitor.added" or "monitor.removed"](m)
        end
    end
end
local function start(personal)
    rules, events, timers, ran, lit = {}, {}, {}, {}, {}
    hl = {
        screens_return = true,
        monitor = function(rule)
            local at, kept = #rules + 1, {}
            for i, r in ipairs(rules) do if r.output == rule.output then kept = table.remove(rules, i) at = #rules + 1 break end end
            for k, v in pairs(rule) do kept[k] = v end
            table.insert(rules, at, kept)
        end,
        get_monitors = function(o)
            local out = {}
            for _, m in ipairs(plugged) do if m.enabled or o and o.all then out[#out + 1] = m end end
            return out
        end,
        on = function(name, fn) events[name] = fn end,
        timer = function(fn) timers[#timers + 1] = fn end,
        exec_cmd = function(cmd) ran[#ran + 1] = cmd end,
        dispatch = function(d) lit[d.monitor] = d.action end,
        dsp = { dpms = function(o) return o end },
        __shortcuts_raw = { bind = function(key, fn, o)
            assert(key == "switch:off:Lid Switch" and o.locked)
            hl.opened = fn
        end },
    }
    local finish = dofile(repo .. "/hypr/config/lid.lua").begin(hl)
    for _, rule in ipairs(personal or {}) do hl.monitor(rule) end
    finish()
    apply()
end
local function plug(name, description)
    local m = { name = name, description = description or name, enabled = true }
    plugged[#plugged + 1] = m
    apply()
    if m.enabled then events["monitor.added"](m) end
    apply()
end
local function unplug(name)
    local m, i = find(name)
    table.remove(plugged, i)
    m.enabled = false
    events["monitor.removed"](m)
    apply()
end
local function lid(shut) HyprBroLid(shut) apply() end
local function on() local s = {} for _, m in ipairs(plugged) do if m.enabled then s[#s + 1] = m.name end end return table.concat(s, " ") end
local function is(want, what) assert(on() == want, ("%s: %s, not %s"):format(what, on(), want)) end

local mine = {
    { output = "", mode = "preferred", position = "auto", scale = "auto" },
    { output = "desc:Lap Panel", mode = "1920x1200@120", position = "0x0", scale = 1.5 },
}
plugged = { { name = "eDP-1", description = "Lap Panel", enabled = true } }
start(mine)
lid(true) is("eDP-1", "the lid alone takes nothing")
plug("HEADLESS-1") is("eDP-1 HEADLESS-1", "a display nobody sees does not count")
unplug("HEADLESS-1")
plug("DP-3") is("DP-3", "docked with the lid shut")
assert(note == "one shut\n")
start(mine) is("DP-3", "settings read again")
lid(false) is("eDP-1 DP-3", "the lid opens")
local panel = find("eDP-1")
assert(panel.scale == 1.5 and panel.position == "0x0" and panel.mode == "1920x1200@120" and lit["eDP-1"] == "enable")
lid(true) unplug("DP-3") is("eDP-1", "undocked with the lid shut")
assert(panel.scale == 1.5)
plug("HDMI-A-1") plug("DP-3") is("HDMI-A-1 DP-3", "two others")
unplug("DP-3") is("HDMI-A-1", "one of two goes")
hl.monitor({ output = "eDP-1", disabled = false }) apply() apply()
is("HDMI-A-1", "a setting changed while the lid is shut")
hl.opened() apply() is("eDP-1 HDMI-A-1", "the laptop's own switch, without Zone")
-- A rule that did not land leaves no screen: the settings are read again.
lid(true) plugged = {} timers[#timers]()
assert(ran[1] == "hyprctl reload")
-- A screen the person switched off stays off, whatever the lid does.
note = nil
plugged = { { name = "eDP-1", description = "Lap Panel", enabled = true }, { name = "DP-3", description = "DP-3", enabled = true } }
start({ mine[1], { output = "eDP-1", disabled = true } }) is("DP-3", "switched off by the person")
lid(true) lid(false) is("DP-3", "and left off")
note = "another shut\n"
start(mine) is("eDP-1 DP-3", "a note from an earlier session")
-- A compositor that loses programs when a display comes and goes at once keeps every screen where it is.
plugged = { { name = "eDP-1", description = "Lap Panel", enabled = true } }
HyprBroLid = nil
local keep = { monitor = function() end }
hl = keep
dofile(repo .. "/hypr/config/lid.lua").begin(hl)()
assert(hl.monitor == keep.monitor and not HyprBroLid)
print("PASS the laptop's screen and the lid")
