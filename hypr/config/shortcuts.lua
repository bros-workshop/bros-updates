-- Shortcut registry for the Shortcuts overlay (SUPER + /).
--
-- Loaded first by hyprland.lua. It wraps hl.bind and hl.gesture so every
-- shortcut is recorded as the config loads, applies the user's saved changes
-- from shortcuts-overrides.lua, and exposes HyprShortcuts.* functions that the
-- overlay calls through `hyprctl repl` to read and edit shortcuts live.
--
-- Shortcuts the user adds in the overlay (an app launcher, or an extra key for
-- an existing action) are saved under `added` and bound by S.apply_added()
-- once the rest of the config has loaded, so aliases can find their target.
--
-- If anything in here fails, binds fall straight through to Hyprland unchanged.

local S = {}
HyprShortcuts = S

local HOME = os.getenv("HOME")
S.overrides_path = HOME .. "/.config/hypr/config/shortcuts-overrides.lua"
-- Same as launchPrefix in binds.lua; added apps start through it.
S.launch_prefix = os.getenv("UWSM_WAIT_VARNAMES") and "uwsm app -- " or ""

-- Keep the real functions even if this file is loaded twice in one Lua state.
hl.__shortcuts_raw = hl.__shortcuts_raw or { bind = hl.bind, gesture = hl.gesture, dsp = {} }
local RAW = hl.__shortcuts_raw

S.binds = {}        -- ordered list of entries
S.by_id = {}        -- id -> entry
S.gestures = {}
S.load_errors = {}
S.skipped_added = {} -- saved added shortcuts that couldn't be applied this load

---------------------------------------------------------------------------
-- Small helpers
---------------------------------------------------------------------------

local MOD_ORDER = { "SUPER", "CONTROL", "ALT", "SHIFT" }
local MOD_ALIAS = {
    SUPER = "SUPER", WIN = "SUPER", LOGO = "SUPER", MOD4 = "SUPER", META = "SUPER",
    CONTROL = "CONTROL", CTRL = "CONTROL",
    ALT = "ALT", MOD1 = "ALT",
    SHIFT = "SHIFT",
}

local function trim(s) return (s:gsub("^%s+", ""):gsub("%s+$", "")) end

-- "super + q" -> "SUPER + Q"; modifiers in a fixed order so combos compare equal.
function S.normalize(keys)
    local mods, key = {}, nil
    for part in tostring(keys):gmatch("[^+]+") do
        local p = trim(part)
        local m = MOD_ALIAS[p:upper()]
        if m then mods[m] = true elseif p ~= "" then key = p end
    end
    -- "Plus" is a key name; a literal trailing "+" would have been eaten above.
    key = key or ""
    if #key == 1 then key = key:upper() end
    local out = {}
    for _, m in ipairs(MOD_ORDER) do if mods[m] then out[#out + 1] = m end end
    out[#out + 1] = key
    return table.concat(out, " + ")
end

local function compare_key(id) return id:lower() end

local function json(v, seen)
    local t = type(v)
    if t == "nil" then return "null"
    elseif t == "boolean" then return tostring(v)
    elseif t == "number" then
        if v ~= v or v == math.huge or v == -math.huge then return "null" end
        return (math.type and math.type(v) == "integer") and string.format("%d", v) or string.format("%.14g", v)
    elseif t == "string" then
        return '"' .. v:gsub('[%c"\\]', function(c)
            local map = { ['"'] = '\\"', ["\\"] = "\\\\", ["\n"] = "\\n", ["\r"] = "\\r", ["\t"] = "\\t" }
            return map[c] or string.format("\\u%04x", c:byte())
        end) .. '"'
    elseif t == "table" then
        seen = seen or {}
        if seen[v] then return "null" end
        seen[v] = true
        local n = #v
        local is_array = n > 0 or next(v) == nil
        if is_array then
            for k in pairs(v) do
                if type(k) ~= "number" or k < 1 or k > n or k % 1 ~= 0 then is_array = false break end
            end
        end
        local parts = {}
        if is_array then
            for i = 1, n do parts[#parts + 1] = json(v[i], seen) end
            seen[v] = nil
            return "[" .. table.concat(parts, ",") .. "]"
        end
        local keys = {}
        for k in pairs(v) do keys[#keys + 1] = k end
        table.sort(keys, function(a, b) return tostring(a) < tostring(b) end)
        for _, k in ipairs(keys) do
            parts[#parts + 1] = json(tostring(k)) .. ":" .. json(v[k], seen)
        end
        seen[v] = nil
        return "{" .. table.concat(parts, ",") .. "}"
    else
        return json(tostring(v))
    end
end
S.json = json

---------------------------------------------------------------------------
-- Remember what each dispatcher does (hl.dsp.* returns opaque userdata)
---------------------------------------------------------------------------

local dsp_info = setmetatable({}, { __mode = "k" })

local function wrap_namespace(ns, path, raw_store)
    if type(ns) ~= "table" then return end
    for name, fn in pairs(ns) do
        local full = path == "" and name or (path .. "." .. name)
        if type(fn) == "function" then
            local raw = raw_store[full] or fn
            raw_store[full] = raw
            ns[name] = function(...)
                local d = raw(...)
                if d ~= nil then dsp_info[d] = { name = full, args = { ... } } end
                return d
            end
        elseif type(fn) == "table" then
            wrap_namespace(fn, full, raw_store)
        end
    end
end
pcall(wrap_namespace, hl.dsp, "", RAW.dsp)

---------------------------------------------------------------------------
-- Saved user changes
---------------------------------------------------------------------------

local function load_overrides()
    local chunk, lerr = loadfile(S.overrides_path)
    if not chunk then
        local f = io.open(S.overrides_path, "r")
        if f then
            f:close()
            S.overrides_broken = true
            S.load_errors[#S.load_errors + 1] = "Could not read shortcuts-overrides.lua: " .. tostring(lerr)
        end
        return { binds = {}, gestures = {}, added = {} }
    end
    local ok, data = pcall(chunk)
    if not ok or type(data) ~= "table" then
        S.overrides_broken = true
        S.load_errors[#S.load_errors + 1] = "Could not read shortcuts-overrides.lua: " .. tostring(data)
        return { binds = {}, gestures = {}, added = {} }
    end
    for _, k in ipairs({ "binds", "gestures", "added" }) do
        if data[k] ~= nil and type(data[k]) ~= "table" then
            S.load_errors[#S.load_errors + 1] = "Ignored '" .. k .. "' in shortcuts-overrides.lua (not a table)."
            data[k] = nil
        end
        data[k] = data[k] or {}
    end
    -- `added` is a list; keep only its array part, in order.
    local list = {}
    for _, item in ipairs(data.added) do list[#list + 1] = item end
    data.added = list
    return data
end
S.overrides = load_overrides()

local function lua_literal(v, indent)
    indent = indent or ""
    local t = type(v)
    if t == "string" then return string.format("%q", v)
    elseif t == "number" or t == "boolean" then return tostring(v)
    elseif t == "table" then
        local keys = {}
        for k in pairs(v) do keys[#keys + 1] = k end
        table.sort(keys, function(a, b) return tostring(a) < tostring(b) end)
        local inner = indent .. "    "
        local lines = {}
        for _, k in ipairs(keys) do
            lines[#lines + 1] = inner .. "[" .. lua_literal(k) .. "] = " .. lua_literal(v[k], inner) .. ","
        end
        if #lines == 0 then return "{}" end
        return "{\n" .. table.concat(lines, "\n") .. "\n" .. indent .. "}"
    end
    return "nil"
end

function S.save_overrides()
    local data = {}
    for k, v in pairs(S.overrides) do data[k] = v end
    if type(data.added) == "table" and #data.added == 0 then data.added = nil end
    local text = "-- Shortcut changes made in the Shortcuts overlay (SUPER + /).\n"
        .. "-- Safe to edit or delete; deleting this file restores every original shortcut.\n"
        .. "return " .. lua_literal(data) .. "\n"
    -- A file we couldn't read may hold hand edits: keep it instead of overwriting it.
    if S.overrides_broken then
        local keep = S.overrides_path .. ".broken-" .. os.date("%Y%m%d-%H%M%S")
        local moved, merr = os.rename(S.overrides_path, keep)
        if not moved then return false, "couldn't set aside the unreadable file: " .. tostring(merr) end
        S.overrides_broken = false
        S.load_errors[#S.load_errors + 1] = "The unreadable shortcuts-overrides.lua was kept as " .. keep
    end
    -- Write a temporary file, then swap it in, so a crash never leaves half a file.
    local tmp = S.overrides_path .. ".tmp"
    local f, err = io.open(tmp, "w")
    if not f then return false, err end
    local ok, werr = f:write(text)
    local closed, cerr = f:close()
    if not ok or not closed then
        os.remove(tmp)
        return false, werr or cerr
    end
    local renamed, rerr = os.rename(tmp, S.overrides_path)
    if not renamed then
        os.remove(tmp)
        return false, rerr
    end
    return true
end

local function saved_msg(ok_msg, saved, serr)
    if saved then return ok_msg end
    return ok_msg .. " for now, but couldn't save it: " .. tostring(serr)
end

---------------------------------------------------------------------------
-- hl.bind wrapper
---------------------------------------------------------------------------

local function copy(t)
    local out = {}
    if type(t) == "table" then for k, v in pairs(t) do out[k] = v end end
    return out
end

local function do_bind(keys, dispatcher, opts)
    local ok, kb = pcall(RAW.bind, keys, dispatcher, opts and copy(opts) or nil)
    if ok and kb then return kb end
    if ok then return nil, "Hyprland doesn't recognize that key" end
    return nil, tostring(kb)
end

local function remove_kb(entry)
    if entry.kb then pcall(function() entry.kb:remove() end) end
    entry.kb = nil
end

hl.bind = function(keys, dispatcher, opts)
    local id = S.normalize(keys)
    local info = debug.getinfo(2, "Sl") or {}
    local entry = S.by_id[compare_key(id)]
    if entry then
        -- Same combo bound twice: Hyprland would run both. Record it separately
        -- as the 2nd, 3rd... bind of this combo, so ids don't shift when other lines move.
        S.dup_counts = S.dup_counts or {}
        local n = (S.dup_counts[compare_key(id)] or 1) + 1
        S.dup_counts[compare_key(id)] = n
        id = id .. " #" .. n
    end
    entry = {
        id = id,
        original = keys,
        effective = keys,
        dispatcher = dispatcher,
        opts = copy(opts),
        source = info.short_src,
        line = info.currentline,
        is_function = type(dispatcher) == "function",
        disabled = false,
    }
    local info_d = dsp_info[dispatcher]
    if info_d then entry.action = info_d end

    local ov = S.overrides.binds[id]
    if type(ov) ~= "table" then ov = nil end
    if ov and ov.disabled then
        entry.disabled = true
    elseif ov and type(ov.keys) == "string" then
        local kb, err = do_bind(ov.keys, dispatcher, opts)
        if kb then
            entry.kb, entry.effective = kb, ov.keys
        else
            entry.error = "Saved change '" .. ov.keys .. "' did not work (" .. err .. "); using the original."
        end
    end
    if not entry.kb and not entry.disabled then
        local kb, err = do_bind(keys, dispatcher, opts)
        entry.kb = kb
        if not kb then entry.error = err end
    end

    S.binds[#S.binds + 1] = entry
    S.by_id[compare_key(id)] = entry
    return entry.kb
end

---------------------------------------------------------------------------
-- hl.gesture wrapper (gestures can't be removed at runtime; edits reload)
---------------------------------------------------------------------------

hl.gesture = function(spec)
    spec = copy(spec)
    local id = "gesture:" .. tostring(spec.fingers) .. ":" .. tostring(spec.direction) .. ":" .. tostring(spec.mods or "")
    local info = debug.getinfo(2, "Sl") or {}
    local g = {
        id = id,
        fingers = spec.fingers,
        direction = spec.direction,
        mods = spec.mods,
        action = type(spec.action) == "string" and spec.action or "lua function",
        source = info.short_src,
        line = info.currentline,
        original = { fingers = spec.fingers, direction = spec.direction },
        disabled = false,
    }
    local ov = S.overrides.gestures[id]
    if type(ov) ~= "table" then ov = nil end
    if ov and ov.disabled then
        g.disabled = true
    else
        if ov then
            spec.fingers = ov.fingers or spec.fingers
            spec.direction = ov.direction or spec.direction
            g.fingers, g.direction = spec.fingers, spec.direction
        end
        local ok, err = pcall(RAW.gesture, spec)
        if not ok then g.error = tostring(err) end
    end
    S.gestures[#S.gestures + 1] = g
    return nil
end

---------------------------------------------------------------------------
-- API used by the overlay (via `hyprctl repl`)
---------------------------------------------------------------------------

local function entry_out(e)
    local kb = e.kb
    local out = {
        id = e.id,
        original = e.original,
        effective = e.effective,
        normalized = S.normalize(e.effective),
        changed = S.normalize(e.effective) ~= S.normalize(e.original),
        disabled = e.disabled,
        source = e.source,
        line = e.line,
        is_function = e.is_function,
        error = e.error,
        description = e.opts.description or e.opts.desc,
        repeating = e.opts.repeating or false,
        locked = e.opts.locked or false,
        mouse = kb and kb.mouse or false,
    }
    if e.added then
        out.added, out.uid, out.kind = true, e.uid, e.kind
        out.command, out.name, out.target = e.command, e.name, e.target
    end
    if e.action then
        out.action = e.action.name
        local args = {}
        for i, a in ipairs(e.action.args) do
            if type(a) == "userdata" or type(a) == "function" then args[i] = tostring(a) else args[i] = a end
        end
        out.args = args
    end
    return out
end

function S.dump()
    local binds, gestures = {}, {}
    for _, e in ipairs(S.binds) do binds[#binds + 1] = entry_out(e) end
    for _, g in ipairs(S.gestures) do
        gestures[#gestures + 1] = {
            id = g.id, fingers = g.fingers, direction = g.direction, mods = g.mods,
            action = g.action, source = g.source, line = g.line, disabled = g.disabled,
            original = g.original, error = g.error,
            changed = g.original.fingers ~= g.fingers or g.original.direction ~= g.direction,
        }
    end
    return json({
        binds = binds,
        gestures = gestures,
        errors = S.load_errors,
        skipped_added = S.skipped_added,
        submap = hl.get_current_submap(),
        version = hl.version(),
    })
end

local function result(ok, msg, extra)
    local r = extra or {}
    r.ok, r.message = ok, msg
    return json(r)
end

local function find(id)
    return S.by_id[compare_key(id)]
end

local function record_override(e)
    if e.added then
        -- Added shortcuts keep their keys in their own saved item. They have
        -- no config original to go back to, so "original" follows the keys.
        e.item.keys = e.effective
        e.item.disabled = e.disabled or nil
        e.original = e.effective
        return
    end
    if e.disabled then
        S.overrides.binds[e.id] = { disabled = true }
    elseif S.normalize(e.effective) ~= S.normalize(e.original) then
        S.overrides.binds[e.id] = { keys = e.effective }
    else
        S.overrides.binds[e.id] = nil
    end
end

-- Change one shortcut's keys. Applies immediately and is saved.
function S.set(id, new_keys)
    local e = find(id)
    if not e then return result(false, "That shortcut no longer exists. Try reopening the overlay.") end
    local kb, err = do_bind(new_keys, e.dispatcher, e.opts)
    if not kb then return result(false, "Hyprland didn't accept '" .. new_keys .. "': " .. err) end
    remove_kb(e)
    e.kb, e.effective, e.disabled, e.error = kb, new_keys, false, nil
    record_override(e)
    local saved, serr = S.save_overrides()
    return result(true, saved and "Saved" or ("Changed for now, but couldn't save: " .. tostring(serr)), { entry = entry_out(e) })
end

-- Change several at once (used for swaps and "family" edits). All or nothing.
function S.set_many(list)
    local staged = {}
    for _, item in ipairs(list) do
        local e = find(item[1])
        if not e then return result(false, "A shortcut in this change no longer exists.") end
        staged[#staged + 1] = { e = e, keys = item[2] }
    end
    -- Remove old binds first so swaps don't collide, then bind the new ones.
    local old = {}
    for _, s in ipairs(staged) do old[#old + 1] = { e = s.e, keys = s.e.effective, disabled = s.e.disabled }; remove_kb(s.e) end
    for i, s in ipairs(staged) do
        local kb, err = do_bind(s.keys, s.e.dispatcher, s.e.opts)
        if not kb then
            -- roll back everything
            for j = 1, i - 1 do remove_kb(staged[j].e) end
            for _, o in ipairs(old) do
                o.e.effective, o.e.disabled = o.keys, o.disabled
                if not o.disabled then o.e.kb = do_bind(o.keys, o.e.dispatcher, o.e.opts) end
            end
            return result(false, "Hyprland didn't accept '" .. s.keys .. "': " .. err)
        end
        s.e.kb, s.e.effective, s.e.disabled, s.e.error = kb, s.keys, false, nil
    end
    for _, s in ipairs(staged) do record_override(s.e) end
    local saved, serr = S.save_overrides()
    return result(true, saved and "Saved" or ("Changed for now, but couldn't save: " .. tostring(serr)))
end

function S.disable(id)
    local e = find(id)
    if not e then return result(false, "That shortcut no longer exists.") end
    remove_kb(e)
    e.disabled = true
    record_override(e)
    return result(true, saved_msg("Turned off", S.save_overrides()))
end

function S.enable(id)
    local e = find(id)
    if not e then return result(false, "That shortcut no longer exists.") end
    if not e.disabled then return result(true, "Already on") end
    local kb, err = do_bind(e.effective, e.dispatcher, e.opts)
    if not kb then return result(false, err) end
    e.kb, e.disabled = kb, false
    record_override(e)
    return result(true, saved_msg("Turned back on", S.save_overrides()))
end

function S.reset(id)
    local e = find(id)
    if not e then return result(false, "That shortcut no longer exists.") end
    return S.set_many({ { id, e.original } })
end

-- Gestures need a config reload to change; the overlay triggers it.
function S.set_gesture(id, fingers, direction, disabled)
    local g
    for _, x in ipairs(S.gestures) do if x.id == id then g = x end end
    if not g then return result(false, "That gesture no longer exists.") end
    if disabled then
        S.overrides.gestures[id] = { disabled = true }
    elseif fingers == g.original.fingers and direction == g.original.direction then
        S.overrides.gestures[id] = nil
    else
        S.overrides.gestures[id] = { fingers = fingers, direction = direction }
    end
    -- Gesture changes only take effect through a reload, which re-reads the file.
    local saved, serr = S.save_overrides()
    if not saved then return result(false, "Couldn't save the gesture change: " .. tostring(serr)) end
    return result(true, "Saved; reloading")
end

---------------------------------------------------------------------------
-- Added shortcuts. Saved as a list under overrides.added:
--   { uid = "add-<time>-<n>", kind = "app",   keys = "...", command = "...", name = "..." }
--   { uid = "add-<time>-<n>", kind = "alias", keys = "...", target = "<registry id>" }
-- plus `disabled = true` when turned off. The registry id of an added
-- shortcut is its uid, so it stays the same when its keys change.
---------------------------------------------------------------------------

local uid_counter = 0

local function saved_item(uid)
    local want = compare_key(tostring(uid))
    for i, item in ipairs(S.overrides.added) do
        if type(item) == "table" and type(item.uid) == "string" and compare_key(item.uid) == want then return item, i end
    end
end

local function new_uid()
    while true do
        uid_counter = uid_counter + 1
        local uid = "add-" .. os.time() .. "-" .. uid_counter
        if not find(uid) and not saved_item(uid) then return uid end
    end
end

-- What an added item binds: { dispatcher, opts, action, is_function, source, line } or nil, reason.
local function resolve(item)
    if item.kind == "app" then
        if type(item.command) ~= "string" or trim(item.command) == "" then return nil, "it has no command" end
        local full = S.launch_prefix .. trim(item.command)
        local d = hl.dsp.exec_cmd(full)
        if d == nil then return nil, "Hyprland couldn't make a launcher for it" end
        return {
            dispatcher = d, opts = {}, is_function = false,
            action = dsp_info[d] or { name = "exec_cmd", args = { full } },
        }
    elseif item.kind == "alias" then
        local t = type(item.target) == "string" and find(item.target) or nil
        if not t then return nil, "the shortcut it's an extra key for (" .. tostring(item.target) .. ") no longer exists" end
        -- Same action, options and source line as the target, so the overlay
        -- describes it the same way and shows it on the same row.
        return {
            dispatcher = t.dispatcher, opts = copy(t.opts), is_function = t.is_function,
            action = t.action, source = t.source, line = t.line,
        }
    end
    return nil, "unknown kind '" .. tostring(item.kind) .. "'"
end

local function register_added(item, r, kb)
    local e = {
        id = item.uid, uid = item.uid, added = true, item = item,
        kind = item.kind, command = item.command, name = item.name, target = item.target,
        original = item.keys, effective = item.keys,
        dispatcher = r.dispatcher, opts = r.opts, action = r.action, is_function = r.is_function,
        source = r.source, line = r.line,
        disabled = item.disabled == true, kb = kb,
    }
    S.binds[#S.binds + 1] = e
    S.by_id[compare_key(e.id)] = e
    return e
end

local function describe_item(item)
    if type(item) ~= "table" then return "(unreadable entry)" end
    local what = item.kind == "app" and ("opens " .. tostring(item.name or item.command))
        or item.kind == "alias" and ("extra key for " .. tostring(item.target))
        or tostring(item.kind)
    return "'" .. tostring(item.keys) .. "' (" .. what .. ")"
end

-- Bind one saved item during config load. Returns the entry, or nil, reason.
local function apply_item(item)
    if type(item) ~= "table" then return nil, "it isn't a table" end
    local existing = type(item.uid) == "string" and find(item.uid) or nil
    if existing and existing.item == item then return existing end -- already bound
    if type(item.uid) ~= "string" or item.uid == "" or existing then item.uid = new_uid() end
    if type(item.keys) ~= "string" or trim(item.keys) == "" then return nil, "it has no keys" end
    local r, why = resolve(item)
    if not r then return nil, why end
    local kb, err
    if item.disabled ~= true then kb, err = do_bind(item.keys, r.dispatcher, r.opts) end
    local e = register_added(item, r, kb)
    if err then e.error = "Added shortcut " .. describe_item(item) .. " did not work (" .. err .. ")." end
    return e
end

-- Bind every saved added shortcut. Runs once per config load, after the rest
-- of the config, so aliases can find the shortcut they point at.
function S.apply_added()
    if S.added_applied then return result(true, "Already applied") end
    S.added_applied = true
    local applied = 0
    for _, item in ipairs(S.overrides.added) do
        local ok, e, why = pcall(apply_item, item)
        if ok and e then
            applied = applied + 1
        else
            local reason = tostring(ok and why or e)
            local message = "Skipped added shortcut " .. describe_item(item) .. ": " .. reason .. "."
            S.load_errors[#S.load_errors + 1] = message
            if type(item) == "table" then
                S.skipped_added[#S.skipped_added + 1] = {
                    uid = item.uid, kind = item.kind, keys = item.keys, command = item.command,
                    name = item.name, target = item.target, reason = reason, message = message,
                }
            end
        end
    end
    return result(true, "Applied " .. applied .. " added shortcut(s)", { applied = applied, skipped = #S.skipped_added })
end

-- Never let an API call raise into `hyprctl repl`; report it as a failure.
local function guarded(fn, ...)
    local ok, out = pcall(fn, ...)
    if ok then return out end
    return result(false, "Something went wrong: " .. tostring(out))
end

local function add_item(item)
    item.uid = new_uid()
    local r, why = resolve(item)
    if not r then return result(false, "Couldn't add it: " .. why .. ".") end
    local kb, err = do_bind(item.keys, r.dispatcher, r.opts)
    if not kb then return result(false, "Hyprland didn't accept '" .. item.keys .. "': " .. err) end
    local e = register_added(item, r, kb)
    S.overrides.added[#S.overrides.added + 1] = item
    local saved, serr = S.save_overrides()
    return result(true, saved and "Added" or ("Added for now, but couldn't save: " .. tostring(serr)),
        { uid = e.uid, id = e.id, entry = entry_out(e) })
end

local function check_keys(keys)
    if type(keys) ~= "string" or trim(keys) == "" or S.normalize(keys):match(" %+ $") then
        return false
    end
    return true
end

-- New shortcut that opens an app (run through S.launch_prefix).
function S.add_app(keys, command, name)
    return guarded(function()
        if not check_keys(keys) then return result(false, "Choose the keys for the new shortcut first.") end
        if type(command) ~= "string" or trim(command) == "" then return result(false, "Choose an app or command to open.") end
        if name ~= nil then name = trim(tostring(name)) end
        if name == "" then name = nil end
        return add_item({ kind = "app", keys = keys, command = trim(command), name = name })
    end)
end

-- Extra key for an existing shortcut: same action, different keys.
function S.add_alias(target_id, keys)
    return guarded(function()
        if not check_keys(keys) then return result(false, "Choose the keys for the new shortcut first.") end
        local t = type(target_id) == "string" and find(target_id) or nil
        if not t then return result(false, "That shortcut no longer exists. Try reopening the overlay.") end
        if t.added and t.kind == "app" then
            -- Copy the launcher rather than point at it, so removing one keeps the other.
            return add_item({ kind = "app", keys = keys, command = t.command, name = t.name })
        end
        -- An extra key for an extra key points at the original shortcut.
        local target = (t.added and t.kind == "alias") and t.target or t.id
        return add_item({ kind = "alias", keys = keys, target = target })
    end)
end

-- Remove an added shortcut (by its uid, which is also its registry id).
function S.remove_added(uid)
    return guarded(function()
        if type(uid) ~= "string" or uid == "" then return result(false, "Which shortcut? No id was given.") end
        local e = find(uid)
        if e and not e.added then
            return result(false, "That shortcut comes from your config, so it can't be removed here. Turn it off instead.")
        end
        local found = false
        if e then
            remove_kb(e)
            S.by_id[compare_key(e.id)] = nil
            for i = #S.binds, 1, -1 do if S.binds[i] == e then table.remove(S.binds, i) end end
            for i = #S.overrides.added, 1, -1 do
                if S.overrides.added[i] == e.item then table.remove(S.overrides.added, i) end
            end
            found = true
        end
        -- Also drop saved items that weren't applied (e.g. an alias whose target is gone).
        while true do
            local _, i = saved_item(uid)
            if not i then break end
            table.remove(S.overrides.added, i)
            found = true
        end
        for i = #S.skipped_added, 1, -1 do
            local sk = S.skipped_added[i]
            if compare_key(tostring(sk.uid)) == compare_key(uid) then
                table.remove(S.skipped_added, i)
                for j = #S.load_errors, 1, -1 do
                    if S.load_errors[j] == sk.message then table.remove(S.load_errors, j) end
                end
            end
        end
        if not found then return result(false, "That added shortcut no longer exists.") end
        local saved, serr = S.save_overrides()
        return result(true, saved and "Removed" or ("Removed for now, but couldn't save: " .. tostring(serr)), { uid = uid })
    end)
end

-- Every enabled shortcut currently on these keys: [{ id, effective, action, disabled, ... }].
function S.conflicts(keys)
    local want = compare_key(S.normalize(keys))
    local out = {}
    for _, e in ipairs(S.binds) do
        if not e.disabled and compare_key(S.normalize(e.effective)) == want then
            out[#out + 1] = {
                id = e.id, effective = e.effective, disabled = e.disabled,
                action = e.action and e.action.name or nil,
                is_function = e.is_function, added = e.added or false,
                description = e.opts.description or e.opts.desc or e.name,
            }
        end
    end
    return json(out)
end

---------------------------------------------------------------------------
-- Key capture: while the overlay records a new shortcut, switch to an empty
-- submap so pressing e.g. SUPER + Q reaches the overlay instead of closing it.
-- A watchdog always switches back, even if the overlay crashes.
---------------------------------------------------------------------------

-- Hyprland only registers a submap that has at least one bind; F35 doesn't
-- exist on real keyboards, so this placeholder never gets in the way.
hl.define_submap("shortcut-capture", function()
    RAW.bind("F35", hl.dsp.submap("reset"))
end)

-- Nobody can be mid-recording while the config loads; never start out paused.
pcall(function()
    if hl.get_current_submap() == "shortcut-capture" then hl.dispatch(hl.dsp.submap("reset")) end
end)

function S.capture_begin(seconds)
    if S.capture_timer then pcall(function() S.capture_timer:set_enabled(false) end) end
    local r = hl.dispatch(hl.dsp.submap("shortcut-capture"))
    if type(r) == "table" and r.ok == false then
        return result(false, "Couldn't pause shortcuts: " .. tostring(r.error))
    end
    S.capture_timer = hl.timer(function()
        if hl.get_current_submap() == "shortcut-capture" then hl.dispatch(hl.dsp.submap("reset")) end
    end, { timeout = math.floor((seconds or 20) * 1000), type = "oneshot" })
    return result(true, "capturing")
end

function S.capture_end()
    if hl.get_current_submap() == "shortcut-capture" then hl.dispatch(hl.dsp.submap("reset")) end
    return result(true, "done")
end

---------------------------------------------------------------------------
-- Bind added shortcuts once the whole config has run. "config.reloaded"
-- fires right after every config file has loaded; "hyprland.start" covers
-- the first launch. hyprland.lua may also call HyprShortcuts.apply_added()
-- as its last line. Whichever comes first does the work; the rest no-op.
---------------------------------------------------------------------------

for _, event in ipairs({ "config.reloaded", "hyprland.start" }) do
    pcall(hl.on, event, function() pcall(S.apply_added) end)
end

return S
