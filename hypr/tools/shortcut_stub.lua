-- A stand-in for Hyprland's `hl` table, for the shortcut tests and the classic-map generator
-- (hypr/tools/gen-shortcut-classic.lua, hypr/test/t_shortcut_registry.lua). Plain Lua: no compositor.
--
--   local Stub = dofile(".../hypr/tools/shortcut_stub.lua")
--   local hl = Stub.new()          -- also installs it as the global `hl`
--   hl.live        list of binds Hyprland would hold right now ({ keys, dispatcher, opts, removed })
--   hl.events      every raw bind and unbind, in order ({ kind = "bind" | "unbind", keys, dispatcher, opts })
--
-- Dispatchers (hl.dsp.*) are tables { stub = "window.move", args = { ... } }. The registry wraps hl.dsp.* when it
-- loads, so a test that wants dispatcher names must create the stub before loading the registry.

local Stub = {}

local function chord_key(keys)
    -- enough of the registry's normalizing to match the same chord written two ways
    local mods, key = {}, ""
    for part in tostring(keys):gmatch("[^+]+") do
        local p = part:gsub("^%s+", ""):gsub("%s+$", "")
        local u = p:upper()
        local alias = { SUPER = "SUPER", WIN = "SUPER", LOGO = "SUPER", MOD4 = "SUPER", META = "SUPER", CONTROL = "CONTROL",
            CTRL = "CONTROL", ALT = "ALT", MOD1 = "ALT", SHIFT = "SHIFT" }
        if alias[u] then mods[alias[u]] = true elseif p ~= "" then key = p end
    end
    local out = {}
    for _, m in ipairs({ "SUPER", "CONTROL", "ALT", "SHIFT" }) do if mods[m] then out[#out + 1] = m end end
    out[#out + 1] = key:lower()
    return table.concat(out, " + "):lower()
end

local DSP = {
    "exec_cmd", "layout", "focus", "submap", "dispatch",
    window = { "close", "float", "fullscreen", "move", "drag", "resize", "set_prop" },
    workspace = { "toggle_special" },
}

local function make_dsp()
    local dsp = {}
    local function add(ns, prefix, name)
        ns[name] = function(...) return { stub = prefix .. name, args = { ... } } end
    end
    for k, v in pairs(DSP) do
        if type(k) == "number" then
            add(dsp, "", v)
        else
            dsp[k] = {}
            for _, name in ipairs(v) do add(dsp[k], k .. ".", name) end
        end
    end
    return dsp
end

function Stub.new(opts)
    opts = opts or {}
    local hl = { dsp = make_dsp(), live = {}, events = {}, plugin = {}, notification = {} }

    hl.bind = function(keys, dispatcher, o)
        hl.events[#hl.events + 1] = { kind = "bind", keys = keys, dispatcher = dispatcher, opts = o }
        local kb = { keys = keys, dispatcher = dispatcher, opts = o, removed = false, mouse = false, submap = rawget(hl, "_submap") }
        function kb:remove()
            self.removed = true
            for i, b in ipairs(hl.live) do if b == self then table.remove(hl.live, i) break end end
        end
        function kb:set_enabled(on) self.enabled = on end
        hl.live[#hl.live + 1] = kb
        return kb
    end
    hl.unbind = function(keys)
        hl.events[#hl.events + 1] = { kind = "unbind", keys = keys }
        for i = #hl.live, 1, -1 do
            if chord_key(hl.live[i].keys) == chord_key(keys) and hl.live[i].submap == rawget(hl, "_submap") then
                hl.live[i].removed = true
                table.remove(hl.live, i)
            end
        end
    end
    hl.gesture = function() end
    hl.get_current_submap = function() return "" end
    hl.version = function() return "stub" end
    hl.get_config = function() return nil end
    hl.get_monitor = function() return nil end
    -- like Hyprland, runs the function at once; binds made meanwhile belong to the submap (kb.submap)
    hl.define_submap = function(name, fn)
        local previous = rawget(hl, "_submap")
        hl._submap = name
        local ok, err = pcall(fn)
        hl._submap = previous
        if not ok then error(err, 0) end
    end
    hl.dispatch = function() end
    hl.on = function() end
    hl.timer = function() return { set_enabled = function() end } end
    hl.notification.create = function() end
    -- everything else a config file may call (layer_rule, window_rule, config, exec_cmd, monitor ...) does nothing
    setmetatable(hl, { __index = function(_, k)
        if type(k) == "string" and k:sub(1, 2) ~= "__" then return function() end end
    end })

    if opts.install ~= false then _G.hl = hl end
    return hl
end

-- Globals the base config files expect (config/variables.lua sets these in a real session).
function Stub.set_globals()
    TERMINAL, FILE_MANAGER, EDITOR, CALCULATOR = "kitty", "dolphin", "gnome-text-editor --new-window", "gnome-calculator"
    BROWSER = "firefox"
    MONITOR1, MONITOR2, MONITOR3 = "", "", ""
    NUM_WPM = 3
end

-- How many Hyprland binds of this chord are live right now (in the given submap; nil = the global map; "any" = all).
function Stub.live_count(hl, keys, submap)
    local n = 0
    for _, b in ipairs(hl.live) do
        if chord_key(b.keys) == chord_key(keys) and (submap == "any" or b.submap == submap) then n = n + 1 end
    end
    return n
end

Stub.chord_key = chord_key
return Stub
