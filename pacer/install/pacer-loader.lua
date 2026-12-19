-- hypr-pacer loader: version allowlist + crash guard + hl.plugin.load + settings.
--
-- `make install` copies this file to ~/.local/lib/hypr-pacer/loader.lua. Use it from the
-- end of hyprland.lua (after the animations are defined):
--
--   local ok, pacer = pcall(dofile, os.getenv("HOME") .. "/.local/lib/hypr-pacer/loader.lua")
--   if ok then pacer.setup({ border_fps = 15 }) end
--
-- It runs on every config parse. Hyprland rebuilds its plugin list on each parse, so the
-- plugin stays loaded only if hl.plugin.load() is called every time.
--
-- Decisions (made once per Hyprland session, remembered in the marker file):
--   loaded     plugin loaded. PLUGIN_EXIT deletes the marker on a clean exit (exit
--              dispatcher, SIGTERM, plugin unload).
--   skipped    the marker still said "loaded <previous session>" and that session is not
--              running any more: it ended without unloading the plugin (crash, SIGKILL,
--              power loss). Skip the plugin for this one session.
--   untested   Hyprland's minor version is not in tested-minors (next to the .so).
--   missing    no .so installed (or rebuild.sh disabled it).
--   concurrent another running Hyprland owns the marker (e.g. a nested instance started
--              with this config): load, but leave the marker alone.
-- Without the plugin the border is static (borderangle off), or rotates with Hyprland's own
-- (expensive) loop if setup() got fallback = { speed = 80, bezier = "linear", style = "loop" }.
-- Any error inside setup() is caught and shown as a notification, never a config error.
--
-- Marker: $XDG_STATE_HOME/hypr-pacer/session (default ~/.local/state/hypr-pacer/session).
-- To load the plugin again right after a skip: delete the marker and reload the config.

local M = {}

local HOME = os.getenv("HOME") or ""

local function readLine(path)
    local f = io.open(path, "r")
    if not f then return nil end
    local line = f:read("l")
    f:close()
    return line
end

local function exists(path)
    local f = io.open(path, "rb")
    if f then f:close() end
    return f ~= nil
end

local function writeMarker(dir, path, text)
    local tmp = path .. ".tmp"
    local f = io.open(tmp, "w")
    if not f then
        os.execute("mkdir -p '" .. dir:gsub("'", "") .. "'")
        f = io.open(tmp, "w")
    end
    if not f then return false end
    f:write(text, "\n")
    f:close()
    return os.rename(tmp, path) ~= nil
end

-- "0.57.2" / "v0.57.2" -> "0.57"
local function minorOf(v)
    return v and v:match("^v?(%d+%.%d+)") or nil
end

local function minorListed(file, minor)
    local f = io.open(file, "r")
    if not f or not minor then
        if f then f:close() end
        return false
    end
    for raw in f:lines() do
        local line = raw:gsub("#.*", "")
        for tok in line:gmatch("[^%s,]+") do
            if tok == minor then
                f:close()
                return true
            end
        end
    end
    f:close()
    return false
end

-- Is a Hyprland instance with this signature running? ($XDG_RUNTIME_DIR/hypr/<sig>/hyprland.lock
-- holds its pid on the first line.)
local function instanceAlive(sig)
    local rt = os.getenv("XDG_RUNTIME_DIR")
    if not rt or not sig or sig:find("[/%.]") then return false end
    local pid = readLine(rt .. "/hypr/" .. sig .. "/hyprland.lock")
    if not pid or not pid:match("^%d+$") then return false end
    return readLine("/proc/" .. pid .. "/comm") == "Hyprland"
end

local function notify(text, color)
    pcall(hl.notification.create, { text = "[hypr-pacer] " .. text, duration = 10000, color = color or "rgb(ffbf33)" })
end

-- returns decision, firstParseOfSession
local function decide(o)
    local sig = os.getenv("HYPRLAND_INSTANCE_SIGNATURE")
    if not sig or sig == "" then return "missing", false end

    -- The BrOS fragment uses the desktop crash guard. A second remembered
    -- "skipped" decision here used to survive even an explicit bro unbail.
    -- Preserve file/version checks and leave standalone installations alone.
    if o.managed then
        if not exists(o.so) then return "missing", false end
        if not minorListed(o.prefix .. "/tested-minors", minorOf(hl.version())) then return "untested", false end
        return "loaded", false
    end
    local line = readLine(o.marker)
    local state, owner = nil, nil
    if line then state, owner = line:match("^(%S+) (%S+)$") end

    if owner == sig then
        return state, false -- already decided in this session (config reload)
    end

    local present = exists(o.so)
    local allowed = minorListed(o.prefix .. "/tested-minors", minorOf(hl.version()))

    if state == "loaded" and owner and instanceAlive(owner) then
        -- another running instance owns the marker; never touch it
        if present and allowed then return "concurrent", true end
        return present and "untested" or "missing", false
    end

    local decision
    if not present then
        decision = "missing"
    elseif not allowed then
        decision = "untested"
    elseif state == "loaded" and owner then
        decision = "skipped"
    else
        decision = "loaded"
    end

    writeMarker(o.stateDir, o.marker, decision .. " " .. sig)
    return decision, true
end

local function setup(opts)
    opts = opts or {}
    local o = {}
    o.managed = opts.managed == true
    o.prefix   = opts.prefix or (HOME .. "/.local/lib/hypr-pacer")
    -- `current` (written by make install) names the per-build copy; see the Makefile
    local cur  = readLine(o.prefix .. "/current")
    if cur and not cur:match("^hypr%-pacer%-%x+%.so$") then cur = nil end
    o.so       = opts.so or (o.prefix .. "/" .. (cur or "hypr-pacer.so"))
    o.stateDir = (os.getenv("XDG_STATE_HOME") or (HOME .. "/.local/state")) .. "/hypr-pacer"
    o.marker   = o.stateDir .. "/session"

    local okDecide, decision, first = pcall(decide, o)
    if not okDecide then
        notify("loader error, plugin not loaded: " .. tostring(decision), "rgb(ff4d4d)")
        decision, first = "error", false
    end

    local load = decision == "loaded" or decision == "concurrent"

    if first then
        local marker = (HOME ~= "" and o.marker:sub(1, #HOME) == HOME) and ("~" .. o.marker:sub(#HOME + 1)) or o.marker
        if decision == "skipped" then
            notify("not loaded: the last session ended uncleanly (crash?). To load now: rm " .. marker .. " and reload")
        elseif decision == "untested" then
            notify("not loaded: Hyprland " .. tostring(hl.version()) .. " is not in tested-minors")
        end
    end

    -- the plugin only drives borders whose built-in angle animation is off
    if load or type(opts.fallback) ~= "table" then
        hl.animation({ leaf = "borderangle", enabled = false })
    else
        hl.animation({
            leaf = "borderangle", enabled = true,
            speed = opts.fallback.speed or 80, bezier = opts.fallback.bezier or "linear", style = opts.fallback.style or "loop",
        })
    end

    if not load then return decision end

    hl.plugin.load(o.so)

    -- plugin config values exist only once the plugin is loaded (Hyprland re-parses the
    -- config right after loading it); unknown keys would be config errors
    if hl.get_config("plugin.pacer.enabled") ~= nil then
        hl.config({
            plugin = {
                pacer = {
                    enabled            = opts.enabled ~= false,
                    border_fps         = opts.border_fps or 15,
                    border_period      = opts.border_period or 8.0,
                    frame_cap          = opts.frame_cap == true,
                    frame_cap_monitors = opts.frame_cap_monitors or "auto",
                    frame_cap_fps      = opts.frame_cap_fps or 0,
                    frame_cap_margin_us = opts.frame_cap_margin_us or 500,
                    glow_band          = opts.glow_band ~= false,
                },
            },
        })
        -- options newer builds added: set only when the loaded build knows them (a session still
        -- running an older build would report unknown keys as config errors)
        local newer = {
            tight_damage = opts.tight_damage ~= false, sync_to_frames = opts.sync_to_frames ~= false,
            sync_to_cursor = opts.sync_to_cursor ~= false, exact_damage = opts.exact_damage ~= false,
            cursor_plane_cache = opts.cursor_plane_cache ~= false, opaque_band = opts.opaque_band == true,
            cursor_plane_cache_client = opts.cursor_plane_cache_client ~= false,
            partial_preblur = opts.partial_preblur == true,
            opaque_fix = opts.opaque_fix == true,
            idle_pause_seconds = opts.idle_pause_seconds or 60,
            idle_pause_cursor = opts.idle_pause_cursor ~= false,
            covered_cull = opts.covered_cull == true,
            partial_preblur_max_pct = opts.partial_preblur_max_pct or 90,
            partial_preblur_extra_pct = opts.partial_preblur_extra_pct or 25,
        }
        for key, value in pairs(newer) do
            if hl.get_config("plugin.pacer." .. key) ~= nil then
                hl.config({ plugin = { pacer = { [key] = value } } })
            end
        end
    end

    return decision
end

function M.setup(opts)
    local ok, res = pcall(setup, opts)
    if not ok then
        notify("loader error: " .. tostring(res), "rgb(ff4d4d)")
        return "error"
    end
    return res
end

return M
