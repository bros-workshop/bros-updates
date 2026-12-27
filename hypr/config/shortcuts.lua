-- Shortcut registry for the Shortcuts overlay (SUPER + /).
--
-- Loaded first by hyprland.lua. It wraps hl.bind, hl.unbind and hl.gesture so every
-- shortcut is recorded as the config loads, applies the user's saved changes
-- from shortcuts-overrides.lua, and exposes HyprShortcuts.* functions that the
-- overlay calls through `hyprctl repl` to read and edit shortcuts live.
--
-- Identifiers (see shortcut_migrate.lua and the shortcut-*.json files beside this one):
--   * Every shipped bind names its action in the options table: { action = "window.close" }, plus
--     { slot = "w" } for each further default key of the same action. A bind's id is its slot id:
--     "window.close" for the first key, "window.close#w" for the next. A saved change belongs to the
--     slot, never to the key, so it cannot end up on a different shortcut when a default key moves.
--   * A second hl.bind for a slot that is already registered REPLACES the first (that is how Bouncer's lock,
--     Top Shelf's panel, Kickflip's carry keys and Lingo's terminal take over a base key): one row, one live
--     bind, and a remap or "turn off" made in the overlay carries over to the new implementation.
--   * A bind with no action (your own local/*.lua line) keeps the old id: its normalized keys, with " #2" for a
--     second bind of the same keys.
--   * Default keys depend on the "edition" the profile follows (shortcut-editions.json). Edition 1 is the map
--     as first shipped (shortcut-classic.json lists it).
--
-- Shortcuts the user adds in the overlay (an app launcher, or an extra key for
-- an existing action) are saved under `added` and bound by S.apply_added()
-- once the rest of the config has loaded, so aliases can find their target.
-- The same step settles two shortcuts on one key (see S.resolve_collisions).
--
-- If anything in here fails, binds fall straight through to Hyprland unchanged.

local S = {}
HyprShortcuts = S

local HOME = os.getenv("HOME")
-- Tests point the registry at fixture files with HyprShortcutsPaths = { overrides =, editions =, classic =,
-- state =, hypr_dir =, verify = } set before this file runs. Real sessions never set it.
local P = rawget(_G, "HyprShortcutsPaths") or {}

-- Keep the real functions even if this file is loaded twice in one Lua state.
hl.__shortcuts_raw = hl.__shortcuts_raw or { bind = hl.bind, gesture = hl.gesture, unbind = hl.unbind,
    define_submap = hl.define_submap, dsp = {} }
local RAW = hl.__shortcuts_raw
-- (a raw table left by the registry of an older release, in a session that was updated without a restart, has no
-- `unbind`; hl.unbind is still Hyprland's own then)
if RAW.unbind == nil then RAW.unbind = hl.unbind end
if RAW.define_submap == nil then RAW.define_submap = hl.define_submap end

---------------------------------------------------------------------------
-- Safety net: from the first line on, tagged binds reach Hyprland without their tags, even if the rest of this
-- file fails to load. (Hyprland does not know the options `action`, `slot` and `since`.)
---------------------------------------------------------------------------

local TAG_KEYS = { action = true, slot = true, since = true }

local function copy(t)
    local out = {}
    if type(t) == "table" then for k, v in pairs(t) do out[k] = v end end
    return out
end

-- The options Hyprland understands: everything but our tags.
local function without_tags(opts)
    if type(opts) ~= "table" then return opts end
    local out = {}
    for k, v in pairs(opts) do if not TAG_KEYS[k] then out[k] = v end end
    return out
end

-- Even here, a second bind of the same slot replaces the first (Bouncer's lock replaces the base lock), so a
-- registry that failed to load never leaves two live binds for one action on one key.
local fallback_slots = {}
hl.bind = function(keys, dispatcher, opts)
    local kb = RAW.bind(keys, dispatcher, without_tags(opts))
    if type(opts) == "table" and type(opts.action) == "string" then
        local slot = opts.action .. (opts.slot and ("#" .. tostring(opts.slot)) or "")
        local old = fallback_slots[slot]
        if old and old ~= kb then pcall(function() old:remove() end) end
        fallback_slots[slot] = kb
    end
    return kb
end
-- Components check this before they unbind a key to take it over: a registry that replaces by slot (this one, and
-- the passthrough above) needs no unbind; an older registry, such as an adopted configuration's own, does.
S.replaces_slots = true

---------------------------------------------------------------------------
-- Files and modules
---------------------------------------------------------------------------

local function read_file(path)
    local f = io.open(path, "rb")
    if not f then return nil end
    local text = f:read("a")
    f:close()
    return text
end

local function file_exists(path)
    local f = io.open(path, "rb")
    if f then f:close() return true end
    return false
end

-- The folder this file lives in (config/). It also holds shortcut_migrate.lua and the two JSON files.
local function script_dir()
    local info = debug.getinfo(1, "S")
    local src = info and info.source
    if type(src) == "string" and src:sub(1, 1) == "@" then return src:sub(2):match("^(.*)/[^/]*$") end
end
local CONFIG_DIR = P.config_dir or script_dir() or (HOME .. "/.config/hypr/config")

-- shortcut_migrate.lua: Hyprland loads config modules as "config.<name>"; anything else (a test, a CLI, an
-- older loader that dofile()s this file) finds it by path next to this file.
local function load_migrate()
    local ok, m = pcall(require, "config.shortcut_migrate")
    if ok and type(m) == "table" and m.normalize then return m end
    local why = ok and "it returned no table" or tostring(m)
    for _, path in ipairs({ CONFIG_DIR .. "/shortcut_migrate.lua", HOME .. "/.config/hypr/config/shortcut_migrate.lua" }) do
        local chunk = loadfile(path)
        if chunk then
            local ran, mod = pcall(chunk)
            if ran and type(mod) == "table" and mod.normalize then return mod end
        end
    end
    error("shortcut_migrate.lua could not be loaded (" .. why .. ")", 0)
end
local M = load_migrate()

S.migrate = M
S.config_dir = CONFIG_DIR
S.overrides_path = P.overrides or (os.getenv("BROS_HOUSE") and CONFIG_DIR or HOME .. "/.config/hypr/config") .. "/shortcuts-overrides.lua"
S.editions_path = P.editions or (CONFIG_DIR .. "/shortcut-editions.json")
S.classic_path = P.classic or (CONFIG_DIR .. "/shortcut-classic.json")
-- Same as launchPrefix in binds.lua; added apps start through it.
S.launch_prefix = os.getenv("UWSM_WAIT_VARNAMES") and "uwsm app -- " or ""

S.binds = {}        -- ordered list of entries
S.by_id = {}        -- id (slot id, chord id or added uid, lowercase) -> entry
S.gestures = {}
S.load_errors = {}
S.skipped_added = {} -- saved added shortcuts that couldn't be applied this load
S.conflict_list = {} -- keys settled in favor of the person (written to conflicts.json)
S.chord_counts = {}  -- how many untagged binds each chord has had: the " #n" of their ids (shipped binds are not counted)
S.current_submap = nil -- the submap whose define_submap function is running, if any

local function load_error(msg) S.load_errors[#S.load_errors + 1] = msg end

---------------------------------------------------------------------------
-- Small helpers
---------------------------------------------------------------------------

local trim = M.trim
S.normalize = M.normalize

local function compare_key(id) return id:lower() end
local chord_key = M.chord_key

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
-- Editions and the legacy id table
---------------------------------------------------------------------------

local function load_json_file(path, what)
    local text = read_file(path)
    if not text then
        load_error("Could not read " .. what .. " (" .. path .. ").")
        return nil
    end
    local doc, err = M.json_decode(text)
    if not doc then
        load_error("Could not read " .. what .. ": " .. tostring(err))
        return nil
    end
    return doc
end

S.editions_doc = load_json_file(S.editions_path, "shortcut-editions.json")
    or { format = 1, editions = { { edition = 1, name = "classic", changes = {} } } }
S.classic_doc = load_json_file(S.classic_path, "shortcut-classic.json")
if not S.classic_doc then
    -- Without the table of legacy ids a format 1 file cannot be converted faithfully (see load_overrides).
    S.classic_missing = true
    S.classic_doc = { slots = {} }
end
S.legacy = M.legacy_index(S.classic_doc)
S.newest_edition = M.newest_edition(S.editions_doc)

-- Which components are installed: the loader's fragment index, else the fragment files themselves.
local function hypr_dir()
    return P.hypr_dir or os.getenv("HYPRBRO_HYPR") or CONFIG_DIR:match("^(.*)/config$") or (HOME .. "/.config/hypr")
end

local function state_dir()
    return P.state or os.getenv("HYPRBRO_STATE")
        or ((os.getenv("XDG_STATE_HOME") or (HOME .. "/.local/state")) .. "/hyprbro")
end

function S.installed_components()
    if S.installed_set then return S.installed_set end
    local set = {}
    local index = read_file(state_dir() .. "/fragments.list")
    if index then
        for name in index:gmatch("[^\n]+") do
            local comp = name:match("^%d+%-([%w_%-%.]+)%.lua$")
            if comp and file_exists(hypr_dir() .. "/hyprbro/" .. name) then set[comp] = true end
        end
    else
        for comp, file in pairs(S.classic_doc.components or {}) do
            if file_exists(hypr_dir() .. "/hyprbro/" .. file) then set[comp] = true end
        end
    end
    S.installed_set = set
    return set
end

---------------------------------------------------------------------------
-- Saved user changes (format 2; format 1 is converted in memory)
---------------------------------------------------------------------------

local function blank_overrides(edition)
    return { version = 2, edition = edition, actions = {}, chords = {}, added = {}, gestures = {}, history = {} }
end

local function load_overrides()
    local text = read_file(S.overrides_path)
    if not text then return blank_overrides(S.newest_edition) end -- a missing file means the newest edition
    S.profile_exists = true
    local data, lerr = M.load_person_file(text, "@" .. S.overrides_path)
    if not data then
        S.overrides_broken = true
        load_error("Could not read shortcuts-overrides.lua: " .. tostring(lerr))
        return blank_overrides(S.newest_edition)
    end
    if data.version == nil then
        -- Format 1: saved against keys. Convert in memory; the file stays as it is until the first save, which
        -- keeps a copy of it first.
        S.v1_text = text
        local ok, converted, notes
        if S.classic_missing then
            -- No legacy table: apply what is safe (changes to the person's own binds, keyed by their chord ids)
            -- and never write a lossy conversion over the file (save_overrides refuses).
            ok, converted = pcall(function()
                local out = blank_overrides(1)
                for id, ov in pairs(data.binds or {}) do if type(ov) == "table" then out.chords[id] = ov end end
                for _, item in ipairs(data.added or {}) do out.added[#out.added + 1] = item end
                out.gestures = data.gestures or {}
                return out
            end)
            S.convert_incomplete = true
            load_error("shortcut-classic.json is missing, so your saved shortcuts (format 1) cannot be matched to their "
                .. "shortcuts. Only changes to your own binds apply, and nothing is saved this session.")
        else
            ok, converted, notes = pcall(M.convert_v1, data, S.legacy, S.installed_components())
        end
        if not ok then
            -- A malformed file must not bring the registry down: keep it exactly as it is (a later save sets it
            -- aside instead of overwriting it) and apply nothing from it.
            S.overrides_broken, S.v1_text, S.convert_incomplete = true, nil, nil
            load_error("Could not convert shortcuts-overrides.lua (format 1): " .. tostring(converted)
                .. ". The file is untouched and nothing from it is applied.")
            return blank_overrides(S.newest_edition)
        end
        data = converted
        for _, note in ipairs(notes or {}) do load_error("Your old shortcuts file: " .. note .. ".") end
    elseif data.version ~= 2 then
        load_error("shortcuts-overrides.lua is format " .. tostring(data.version) .. ", which this release does not know; reading it as format 2.")
    end
    for _, k in ipairs({ "actions", "chords", "gestures", "added", "history" }) do
        if data[k] ~= nil and type(data[k]) ~= "table" then
            load_error("Ignored '" .. k .. "' in shortcuts-overrides.lua (not a table).")
            data[k] = nil
        end
        data[k] = data[k] or {}
    end
    -- `added` and `history` are lists; keep only their array part, in order.
    for _, k in ipairs({ "added", "history" }) do
        local list = {}
        for _, item in ipairs(data[k]) do list[#list + 1] = item end
        data[k] = list
    end
    data.version = 2
    if type(data.edition) ~= "number" then data.edition = 1 end
    return data
end
S.overrides = load_overrides()

-- The edition whose default map this profile follows. A file may say a newer edition than any that has changes
-- (an inert one); the defaults are the same, so we just never count past the newest.
S.edition = math.max(1, math.min(math.floor(S.overrides.edition), S.newest_edition))

local function save_failed(why) return false, why end

function S.save_overrides()
    if S.convert_incomplete then
        return save_failed("shortcut data (shortcut-classic.json) is missing, so this change applies for this session only")
    end
    local data = {}
    for k, v in pairs(S.overrides) do data[k] = v end
    data.version = 2
    local text = M.render_v2(data, "-- Shortcut changes made in the Shortcuts overlay (SUPER + /).\n"
        .. "-- Safe to edit or delete; deleting this file restores every original shortcut.\n")
    local stamp = os.date("%Y%m%d-%H%M%S")
    -- A file we couldn't read may hold hand edits: keep it instead of overwriting it.
    if S.overrides_broken then
        local keep = S.overrides_path .. ".broken-" .. stamp
        local moved, merr = os.rename(S.overrides_path, keep)
        if not moved then return save_failed("couldn't set aside the unreadable file: " .. tostring(merr)) end
        S.overrides_broken = false
        load_error("The unreadable shortcuts-overrides.lua was kept as " .. keep)
    end
    -- A format 1 file is kept byte for byte before the first format 2 write.
    if S.v1_text then
        local keep = S.overrides_path:gsub("%.lua$", "") .. ".v1-" .. stamp .. ".lua"
        local bf, berr = io.open(keep, "wb")
        if not bf then return save_failed("couldn't keep a copy of the old file: " .. tostring(berr)) end
        local bok, bwerr = bf:write(S.v1_text)
        local bclosed, bcerr = bf:close()
        if not bok or not bclosed then
            os.remove(keep)
            return save_failed("couldn't keep a copy of the old file: " .. tostring(bwerr or bcerr))
        end
        S.v1_kept = keep
        S.v1_text = nil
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
    S.profile_exists = true
    return true
end

local function saved_msg(ok_msg, saved, serr)
    if saved then return ok_msg end
    return ok_msg .. " for now, but couldn't save it: " .. tostring(serr)
end

---------------------------------------------------------------------------
-- Binding helpers
---------------------------------------------------------------------------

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

-- The Lua frame that really called hl.bind / hl.unbind: the first frame that is neither a C function (pcall,
-- xpcall ...) nor this file's own wrapper. A bind made through pcall(hl.bind, ...) or a helper still names its file.
local SELF_SOURCE = debug.getinfo(1, "S").source
local function caller_info()
    for level = 2, 80 do
        local info = debug.getinfo(level, "Sl")
        if not info then break end
        if info.what ~= "C" and info.source ~= SELF_SOURCE then return info end
    end
    return {}
end

-- Where a bind call came from. Local files are the person's own: anything under .../hypr/local/.
local function origin(info)
    local src = type(info.source) == "string" and info.source or ""
    return {
        file = src:sub(1, 1) == "@" and src:sub(2) or src,
        short = info.short_src or "?",
        line = info.currentline,
        from_local = src:find("/hypr/local/", 1, true) ~= nil,
    }
end

-- At the Studio cutover only, a local file may contain both monitor/input
-- settings and shortcut calls. Still load the file. Set aside just the old
-- calls, including unbind("all"), until the owner switches back. Reading the
-- archived source as data avoids executing a second copy of personal Lua.
local function baseline_folder()
    if S.edition < 2 then return nil end
    for _, h in ipairs(S.overrides.history) do
        if type(h) == "table" and h.reset_personal == true and type(h.kept) == "string" then return h.kept end
    end
    -- The overlay may be reset or replaced independently of this update.
    local json = read_file(state_dir() .. "/shortcuts/profile.json")
    local profile = json and M.json_decode(json)
    if type(profile) == "table" and type(profile.baseline_snapshot) == "string" then
        return profile.baseline_snapshot
    end
end
local baseline, local_sources = baseline_folder(), {}
local function archived_call(where)
    if not baseline or not where.from_local then return false end
    local path = where.file
    local name = path:match("/local/([^/]+%.lua)$")
    if not name then return false end
    local info = local_sources[path]
    if not info then
        local old = read_file(baseline:gsub("/$", "") .. "/local/" .. name)
        local now = old and read_file(path)
        info = { same = old ~= nil and old == now, disabled = {} }
        if old and now and old ~= now then
            -- An unrelated edit (or inserting a new bind) must not revive all
            -- the old ones. Match each unchanged source line only once.
            local counts = {}
            for line in (old .. "\n"):gmatch("([^\n]*)\n") do counts[line] = (counts[line] or 0) + 1 end
            local n = 0
            for line in (now .. "\n"):gmatch("([^\n]*)\n") do
                n = n + 1
                if (counts[line] or 0) > 0 then
                    info.disabled[n], counts[line] = true, counts[line] - 1
                end
            end
        end
        local_sources[path] = info
    end
    return info.same or info.disabled[where.line] == true
end

local function is_live(e) return e.kb ~= nil and not e.disabled and e.effective ~= "" end

local function find(id)
    return S.by_id[compare_key(id)]
end

local function release_flag(e) return (e.opts and e.opts.release) and "|release" or "" end

-- A shipped bind with an action. The first bind of a slot makes the entry; a later one replaces its action.
local function register_slot(keys, dispatcher, clean, tags, origin_info)
    local slot_id = tags.slot and (tags.action .. "#" .. tags.slot) or tags.action
    local entry = S.by_id[compare_key(slot_id)]
    if entry and entry.slot == slot_id then
        -- Replace by slot: the new bind takes over the old one's row, keeping the person's remap or off switch.
        if chord_key(keys) ~= chord_key(entry.classic) and not origin_info.from_local then
            load_error("Shortcut " .. slot_id .. " is bound on " .. S.normalize(keys) .. " here but on "
                .. S.normalize(entry.classic) .. " before; keeping the first keys.")
        end
        remove_kb(entry)
        entry.dispatcher, entry.opts = dispatcher, clean
        entry.is_function = type(dispatcher) == "function"
        entry.source, entry.line = origin_info.short, origin_info.line
        entry.dsp = dsp_info[dispatcher]
        entry.replaced_by = origin_info.short
        entry.unbound_by, entry.error = nil, nil
        if not entry.disabled and entry.effective ~= "" then
            local kb, err = do_bind(entry.effective, dispatcher, clean)
            entry.kb = kb
            if not kb then entry.error = err end
        end
        -- Extra keys made for this action now do what the new bind does.
        for _, extra in ipairs(S.binds) do
            if extra.added and extra.kind == "alias" and extra.alias_of == entry.id then
                remove_kb(extra)
                extra.dispatcher, extra.opts, extra.is_function = dispatcher, copy(clean), entry.is_function
                extra.dsp, extra.source, extra.line = entry.dsp, entry.source, entry.line
                if not extra.disabled then extra.kb = do_bind(extra.effective, dispatcher, clean) end
            end
        end
        return entry.kb
    end

    local default, derr, change = M.default_for(slot_id, keys, S.editions_doc, S.edition, tags.since)
    if derr then load_error("Default keys: " .. derr .. ".") end
    -- The panic keys are the way out of any broken state: no edition may ever move them.
    if slot_id:match("^safety%.") and default ~= keys then
        load_error("Default keys: an edition moved the safety key " .. slot_id .. "; keeping " .. S.normalize(keys) .. ".")
        default = keys
    end
    entry = {
        id = slot_id, slot = slot_id, action_id = tags.action, since = tags.since,
        classic = keys, original = keys, edition_default = default, change = change,
        effective = default or "",
        dispatcher = dispatcher, opts = clean,
        source = origin_info.short, line = origin_info.line, from_local = origin_info.from_local,
        file = origin_info.file,
        is_function = type(dispatcher) == "function",
        disabled = false,
        dsp = dsp_info[dispatcher],
    }
    local ov = S.overrides.actions[slot_id]
    if type(ov) ~= "table" then ov = nil end
    if ov and ov.disabled then
        entry.disabled = true
    elseif ov and type(ov.keys) == "string" then
        local kb, err = do_bind(ov.keys, dispatcher, clean)
        if kb then
            entry.kb, entry.effective = kb, ov.keys
        else
            entry.error = "Saved change '" .. ov.keys .. "' did not work (" .. err .. "); using the original."
        end
    end
    if not entry.kb and not entry.disabled and default then
        local kb, err = do_bind(default, dispatcher, clean)
        entry.kb = kb
        if not kb then entry.error = err end
    end
    S.binds[#S.binds + 1] = entry
    S.by_id[compare_key(slot_id)] = entry
    return entry.kb
end

-- A bind with no action: your own local/*.lua line (or a fragment we don't know). Its id is its keys.
local function register_chord(keys, dispatcher, clean, origin_info, submap)
    local ck = chord_key(keys)
    S.chord_counts[ck] = (S.chord_counts[ck] or 0) + 1
    local id = S.normalize(keys)
    if S.chord_counts[ck] > 1 then id = id .. " #" .. S.chord_counts[ck] end
    local entry = {
        id = id, original = keys, classic = keys, effective = keys,
        dispatcher = dispatcher, opts = clean,
        source = origin_info.short, line = origin_info.line, from_local = origin_info.from_local,
        file = origin_info.file, submap = submap,
        is_function = type(dispatcher) == "function", disabled = false,
        dsp = dsp_info[dispatcher],
    }
    local ov = S.overrides.chords[id]
    if type(ov) ~= "table" then ov = nil end
    if ov and ov.disabled then
        entry.disabled = true
    elseif ov and type(ov.keys) == "string" then
        local kb, err = do_bind(ov.keys, dispatcher, clean)
        if kb then
            entry.kb, entry.effective = kb, ov.keys
        else
            entry.error = "Saved change '" .. ov.keys .. "' did not work (" .. err .. "); using the original."
        end
    end
    if not entry.kb and not entry.disabled then
        local kb, err = do_bind(keys, dispatcher, clean)
        entry.kb = kb
        if not kb then entry.error = err end
    end
    S.binds[#S.binds + 1] = entry
    S.by_id[compare_key(id)] = entry
    return entry.kb
end

local function register(keys, dispatcher, opts, info)
    local tags = type(opts) == "table" and opts or {}
    local clean = without_tags(opts) or {}
    local where = origin(info)
    if archived_call(where) then return nil end
    -- A bind inside a submap is local to that submap (unless it says submap_universal).
    local submap = (S.current_submap and not tags.submap_universal) and S.current_submap or nil
    -- A bind from local/*.lua is the person's own, with or without tags: never a replacement of a shipped slot.
    -- Binds made inside a submap are chord binds too: a slot is one global key.
    if not where.from_local and not submap and type(tags.action) == "string" and tags.action ~= "" then
        return register_slot(keys, dispatcher, clean, tags, where)
    end
    return register_chord(keys, dispatcher, clean, where, submap)
end

hl.bind = function(keys, dispatcher, opts)
    local info = caller_info()
    local ok, kb = pcall(register, keys, dispatcher, opts, info)
    if ok then return kb end
    -- The registry must never stop a bind from existing.
    load_error("Could not record the shortcut " .. tostring(keys) .. ": " .. tostring(kb))
    return RAW.bind(keys, dispatcher, without_tags(opts))
end

---------------------------------------------------------------------------
-- hl.unbind wrapper
---------------------------------------------------------------------------

local function same_file(a, b)
    local ta, tb = read_file(a), read_file(b)
    return ta ~= nil and ta == tb
end

-- The newest history entry that recorded an edition change with a snapshot folder.
local function cutover_snapshot()
    local found
    for _, h in ipairs(S.overrides.history) do
        if type(h) == "table" and type(h.did) == "string" and h.did:match("^edition %d+ %-> %d+")
            and type(h.kept) == "string" then
            found = h.kept
        end
    end
    return found
end

-- A person's local file unbinds a key that used to belong to another action. If the file is exactly what they
-- had at the cutover, they wrote it against the old map, and what it did then is what it means now:
--   * the old owner held the key (the person had not remapped it away): the unbind is for the old owner, wherever
--     that action lives now ("old", entry);
--   * the old owner was somewhere else for this person: the unbind never touched anything, so it still touches
--     nothing ("none").
-- Returns nil when this rule does not apply (read the unbind against the current map).
local function old_owner_for(chord_lower, file)
    if baseline then return nil end
    local kept = cutover_snapshot()
    if not kept or not file then return nil end
    local name = file:match("([^/]+)$")
    if not name or not same_file(file, kept:gsub("/$", "") .. "/local/" .. name) then return nil end
    for _, e in ipairs(S.binds) do
        if e.slot and not e.since and chord_key(e.classic) == chord_lower then
            if e.edition_default and chord_key(e.edition_default) == chord_lower then return nil end
            local ov = S.overrides.actions[e.slot]
            local then_keys = (type(ov) == "table" and type(ov.keys) == "string") and ov.keys or e.classic
            if chord_key(then_keys) ~= chord_lower then return "none" end
            return "old", e
        end
    end
    return nil
end

hl.unbind = function(keys)
    local info = caller_info()
    local where = origin(info)
    if archived_call(where) then return nil end
    local ok, res = pcall(function()
        local by = where.short .. ":" .. tostring(where.line)
        if keys == "all" then
            -- everything goes: none of the rows is live any more
            if not where.from_local then load_error("shipped code unbinds everything (" .. by .. ")") end
            for _, e in ipairs(S.binds) do
                if e.kb then
                    remove_kb(e)
                    e.unbound_by = by
                end
            end
            return nil
        end
        local ck = chord_key(keys)
        if where.from_local then
            local verdict, old = old_owner_for(ck, where.file)
            if verdict == "old" then
                -- Read against the old map: the old owner goes, the chord's new owner stays.
                remove_kb(old)
                old.unbound_by = by
                return "kept"
            elseif verdict == "none" then
                return "kept"
            end
        end
        for _, e in ipairs(S.binds) do
            if e.kb and not e.disabled and e.effective ~= "" and chord_key(e.effective) == ck
                and e.submap == S.current_submap then
                if e.slot and not where.from_local then
                    load_error("shipped code unbinds tagged slot " .. e.slot .. " (" .. by
                        .. "); bind the same action again instead of calling hl.unbind.")
                end
                remove_kb(e)
                e.unbound_by = by
            end
        end
    end)
    if not ok then load_error("Could not record the unbind of " .. tostring(keys) .. ": " .. tostring(res)) end
    if ok and res == "kept" then return nil end
    if RAW.unbind then return RAW.unbind(keys) end
end

-- Binds made inside hl.define_submap(name, fn) belong to that submap: the same keys in two submaps (or one in a
-- submap and one global) are different binds.
if RAW.define_submap then
    hl.define_submap = function(name, fn, ...)
        if type(fn) ~= "function" then return RAW.define_submap(name, fn, ...) end
        return RAW.define_submap(name, function(...)
            local previous = S.current_submap
            S.current_submap = name
            local ok, err = pcall(fn, ...)
            S.current_submap = previous
            if not ok then error(err, 0) end
        end, ...)
    end
end

---------------------------------------------------------------------------
-- hl.gesture wrapper (gestures can't be removed at runtime; edits reload)
---------------------------------------------------------------------------

hl.gesture = function(spec)
    if archived_call(origin(caller_info())) then return end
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

-- Is the format 1 base row for these keys turned off in the current profile? (For ids that only existed then.)
local function base_row_disabled(id)
    for _, e in ipairs(S.binds) do
        if e.slot and chord_key(e.classic) == chord_key(id) then return e.disabled == true end
    end
    return false
end

-- The id the format 1 registry gave this shortcut (the overlay's saved notes are filed under it).
function S.legacy_id_of(e)
    if e.added then return nil end
    if e.slot then return S.normalize(e.classic) end
    local chord, n = M.split_old_id(e.id)
    return M.old_id_of_own(S.legacy, chord, n, S.installed_components(), base_row_disabled)
end

-- The key a shortcut has when nothing of the person's is applied (nil for a shortcut with no default key).
local function default_keys(e)
    if e.slot then return e.edition_default end
    return e.original
end

local function entry_out(e)
    local kb = e.kb
    local default = default_keys(e)
    local out = {
        id = e.id,
        original = e.original,
        effective = e.effective,
        normalized = S.normalize(e.effective),
        changed = S.normalize(e.effective) ~= S.normalize(default or ""),
        disabled = e.disabled,
        source = e.source,
        line = e.line,
        is_function = e.is_function,
        error = e.error,
        description = e.opts.description or e.opts.desc,
        repeating = e.opts.repeating or false,
        locked = e.opts.locked or false,
        mouse = kb and kb.mouse or false,
        live = kb ~= nil,
        edition = S.edition,
        edition_default = default,
        no_default = default == nil or nil, -- (the JSON has no way to say "null" for a missing key)
        unbound_by = e.unbound_by,
        replaced_by = e.replaced_by,
        displaced_by = e.displaced_by,
        submap = e.submap,
    }
    out.legacy_id = S.legacy_id_of(e)
    if e.slot then
        out.slot, out.action_id, out.since = e.slot, e.action_id, e.since
    end
    if e.added then
        out.added, out.uid, out.kind = true, e.uid, e.kind
        out.command, out.name, out.target = e.command, e.name, e.alias_of or e.target
    end
    if e.dsp then
        -- the dispatcher's own name ("exec_cmd", "window.move"): what the overlay describes a shortcut by
        out.action = e.dsp.name
        local args = {}
        for i, a in ipairs(e.dsp.args) do
            if type(a) == "userdata" or type(a) == "function" then args[i] = tostring(a) else args[i] = a end
        end
        out.args = args
    end
    if e.alias_of then
        local t = find(e.alias_of)
        out.target_original = t and t.original or nil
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
        conflicts = S.conflict_list,
        edition = S.edition,
        newest_edition = S.newest_edition,
        submap = hl.get_current_submap(),
        version = hl.version(),
    })
end

local function result(ok, msg, extra)
    local r = extra or {}
    r.ok, r.message = ok, msg
    return json(r)
end

-- Remember what to save for one shortcut: nothing when it is as shipped, its keys when remapped, "disabled" when off.
local function record_override(e)
    if e.added then
        -- Added shortcuts keep their keys in their own saved item. They have
        -- no config original to go back to, so "original" follows the keys.
        e.item.keys = e.effective
        e.item.disabled = e.disabled or nil
        e.original = e.effective
        return
    end
    local default = default_keys(e)
    local ov
    if e.disabled or e.effective == "" then
        -- (a shortcut with no default key that has no key either is just as shipped)
        if default ~= nil then ov = { disabled = true } end
    elseif default and chord_key(e.effective) == chord_key(default) then
        ov = nil
    else
        ov = { keys = e.effective }
    end
    if e.slot then S.overrides.actions[e.slot] = ov else S.overrides.chords[e.id] = ov end
end

-- A change made here or in the overlay answers for the keys: the shortcut is the person's again.
local function settle(e)
    e.unbound_by, e.displaced_by, e.fallback_used = nil, nil, nil
end

-- The same key with and without Shift, for shipped keys that need it on some keyboards: "?" sits on the "/" key, and
-- "+" on the "=" key of a US keyboard, where Super + Plus alone can never be typed. Keep these extra handles outside
-- the editable rows and yield to any real binding, including a personal one.
local twins = {
    { id = "shortcuts.overlay", shipped = "super + slash", keys = "SUPER + SHIFT + slash" },
    { id = "zoom.in", shipped = "super + plus", keys = "SUPER + equal" },
    { id = "zoom.in", shipped = "super + plus", keys = "SUPER + SHIFT + equal" },
}
local function sync_twins()
    for _, twin in ipairs(twins) do
        local e = find(twin.id)
        local wanted = e and is_live(e) and chord_key(e.effective) == twin.shipped
        for _, other in ipairs(wanted and S.binds or {}) do
            if not other.submap and is_live(other) and chord_key(other.effective) == chord_key(twin.keys) then
                wanted = false
                break
            end
        end
        if not wanted then
            remove_kb(twin)
        elseif not twin.kb then
            twin.kb = do_bind(twin.keys, e.dispatcher, e.opts)
        end
    end
end

local function save_bind_changes()
    sync_twins()
    return S.save_overrides()
end

-- Change one shortcut's keys. Applies immediately and is saved.
function S.set(id, new_keys)
    local e = find(id)
    if not e then return result(false, "That shortcut no longer exists. Try reopening the overlay.") end
    if e.submap then return result(false, "That shortcut lives inside the submap '" .. e.submap .. "', so its keys can't be changed here.") end
    local kb, err = do_bind(new_keys, e.dispatcher, e.opts)
    if not kb then return result(false, "Hyprland didn't accept '" .. new_keys .. "': " .. err) end
    remove_kb(e)
    e.kb, e.effective, e.disabled, e.error = kb, new_keys, false, nil
    settle(e)
    record_override(e)
    local saved, serr = save_bind_changes()
    return result(true, saved and "Saved" or ("Changed for now, but couldn't save: " .. tostring(serr)), { entry = entry_out(e) })
end

-- Change several at once (used for swaps and "family" edits). All or nothing. An empty key means "no key".
function S.set_many(list)
    local staged = {}
    for _, item in ipairs(list) do
        local e = find(item[1])
        if not e then return result(false, "A shortcut in this change no longer exists.") end
        if e.submap then return result(false, "A shortcut in this change lives inside a submap, so its keys can't be changed here.") end
        staged[#staged + 1] = { e = e, keys = item[2] }
    end
    -- Remove old binds first so swaps don't collide, then bind the new ones.
    local old = {}
    for _, s in ipairs(staged) do old[#old + 1] = { e = s.e, keys = s.e.effective, disabled = s.e.disabled }; remove_kb(s.e) end
    for i, s in ipairs(staged) do
        local kb, err
        if s.keys ~= "" then
            kb, err = do_bind(s.keys, s.e.dispatcher, s.e.opts)
            if not kb then
                -- roll back everything
                for j = 1, i - 1 do remove_kb(staged[j].e) end
                for _, o in ipairs(old) do
                    o.e.effective, o.e.disabled = o.keys, o.disabled
                    if not o.disabled and o.keys ~= "" then o.e.kb = do_bind(o.keys, o.e.dispatcher, o.e.opts) end
                end
                return result(false, "Hyprland didn't accept '" .. s.keys .. "': " .. err)
            end
        end
        s.e.kb, s.e.effective, s.e.disabled, s.e.error = kb, s.keys, false, nil
        settle(s.e)
    end
    for _, s in ipairs(staged) do record_override(s.e) end
    local saved, serr = save_bind_changes()
    return result(true, saved and "Saved" or ("Changed for now, but couldn't save: " .. tostring(serr)))
end

function S.disable(id)
    local e = find(id)
    if not e then return result(false, "That shortcut no longer exists.") end
    remove_kb(e)
    e.disabled = true
    settle(e)
    record_override(e)
    return result(true, saved_msg("Turned off", save_bind_changes()))
end

function S.enable(id)
    local e = find(id)
    if not e then return result(false, "That shortcut no longer exists.") end
    if not e.disabled then return result(true, "Already on") end
    if e.submap then return result(false, "That shortcut lives inside the submap '" .. e.submap .. "', so it can't be turned back on here.") end
    if e.effective == "" then
        -- turned off while it had no key: nothing to bind
        e.disabled = false
        record_override(e)
        return result(true, saved_msg("Turned back on", save_bind_changes()))
    end
    local kb, err = do_bind(e.effective, e.dispatcher, e.opts)
    if not kb then return result(false, err) end
    e.kb, e.disabled = kb, false
    settle(e)
    record_override(e)
    return result(true, saved_msg("Turned back on", save_bind_changes()))
end

-- Back to the shipped keys for the profile's edition (no key at all when the edition gives it none).
function S.reset(id)
    local e = find(id)
    if not e then return result(false, "That shortcut no longer exists.") end
    return S.set_many({ { id, default_keys(e) or "" } })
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
--   { uid = "add-<time>-<n>", kind = "alias", keys = "...", action = "<slot id>" }
-- (an extra key for one of your own local binds, which has no slot, still says `target = "<chord id>"`; format 1
-- files said that for every alias), plus `disabled = true` when turned off. The registry id of an added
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

-- The shortcut an extra key points at: a slot id, or (for your own binds, and for old files) a chord id.
local function alias_target(item)
    local t
    if type(item.action) == "string" then t = find(item.action) end
    if not t and type(item.target) == "string" then
        t = find(item.target)
        if not t then
            local r = M.resolve_old(S.legacy, item.target, S.installed_components())
            t = find(r.slot or r.id)
        end
    end
    return t
end

-- What an added item binds: { dispatcher, opts, dsp, is_function, source, line, alias_of } or nil, reason.
local function resolve(item)
    if item.kind == "app" then
        if type(item.command) ~= "string" or trim(item.command) == "" then return nil, "it has no command" end
        local full = S.launch_prefix .. trim(item.command)
        local d = hl.dsp.exec_cmd(full)
        if d == nil then return nil, "Hyprland couldn't make a launcher for it" end
        return {
            dispatcher = d, opts = {}, is_function = false,
            dsp = dsp_info[d] or { name = "exec_cmd", args = { full } },
        }
    elseif item.kind == "alias" then
        local t = alias_target(item)
        if not t then
            return nil, "the shortcut it's an extra key for (" .. tostring(item.action or item.target) .. ") no longer exists"
        end
        -- Same action, options and source line as the target, so the overlay
        -- describes it the same way and shows it on the same row.
        return {
            dispatcher = t.dispatcher, opts = copy(t.opts), is_function = t.is_function,
            dsp = t.dsp, source = t.source, line = t.line, alias_of = t.id,
        }
    end
    return nil, "unknown kind '" .. tostring(item.kind) .. "'"
end

local function register_added(item, r, kb)
    local e = {
        id = item.uid, uid = item.uid, added = true, item = item,
        kind = item.kind, command = item.command, name = item.name, alias_of = r.alias_of, target = r.alias_of,
        original = item.keys, classic = item.keys, effective = item.keys,
        dispatcher = r.dispatcher, opts = r.opts, dsp = r.dsp, is_function = r.is_function,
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
        or item.kind == "alias" and ("extra key for " .. tostring(item.action or item.target))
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

---------------------------------------------------------------------------
-- Two shortcuts on one key. Runs once, at the end of the load, after every bind and added shortcut exists.
--
-- Rank on a key (and press versus release):
--   3  the person's: a remap, an extra key, an added app, a bind from local/*.lua, a chord override
--   2  a shipped default (a slot on its edition's key, or on its fallback)
--   1  a bind with no action that is not the person's (an adopted config's own line)
-- The highest rank keeps the key (the last bound among equals); the others lose their Hyprland bind, so one press
-- runs one thing. A shipped default that loses to the person's choice is recorded as a conflict, and takes the
-- `fallback` key of the edition change that put it there when that key is free. Two shipped defaults on one key
-- can only come from a broken release: that is a load error, which the test suite turns into a failure.
---------------------------------------------------------------------------

local function rank(e)
    if e.added then return 3 end
    if e.slot then
        if e.fallback_used then return 2 end
        local def = e.edition_default
        if def == nil then return e.effective ~= "" and 3 or 2 end
        if e.effective ~= "" and chord_key(e.effective) ~= chord_key(def) then return 3 end
        return 2
    end
    if e.from_local then return 3 end
    if chord_key(e.effective) ~= chord_key(e.original) then return 3 end
    return 1
end

local function label_of(e)
    return (e.opts and (e.opts.description or e.opts.desc)) or e.name or e.slot or e.id
end

local function yours_of(e)
    local y = { slot = e.slot or e.id, label = label_of(e) }
    if e.added then
        y.kind = e.kind == "alias" and "alias" or "app"
    elseif e.slot then
        y.kind, y.from = "remap", e.edition_default
    elseif e.from_local then
        y.kind, y.file = "local", tostring(e.file or e.source) .. ":" .. tostring(e.line)
    else
        y.kind = "chord"
    end
    return y
end

-- Keys collide only within one submap (the global map is the submap of every bind outside define_submap) and
-- only press against press, release against release.
local function scope_key(e) return release_flag(e) .. (e.submap and ("|submap:" .. e.submap) or "") end

local function chord_is_free(chord, scope)
    local want = chord_key(chord) .. scope
    for _, e in ipairs(S.binds) do
        if is_live(e) and chord_key(e.effective) .. scope_key(e) == want then return false end
    end
    return true
end

local function is_panic(e) return e.slot ~= nil and e.slot:match("^safety%.") ~= nil end

function S.resolve_collisions()
    S.conflict_list = {}
    local groups, order = {}, {}
    for _, e in ipairs(S.binds) do
        if is_live(e) then
            local k = chord_key(e.effective) .. scope_key(e)
            if not groups[k] then groups[k] = {}; order[#order + 1] = k end
            table.insert(groups[k], e)
        end
    end
    local lost = {}
    for _, k in ipairs(order) do
        local list = groups[k]
        if #list > 1 then
            local win = list[1]
            for j = 2, #list do if rank(list[j]) >= rank(win) then win = list[j] end end
            -- the panic keys are the way out of anything: whoever else is on that key gives way
            local panic
            for _, e in ipairs(list) do if is_panic(e) then panic = e end end
            if panic then win = panic end
            for _, e in ipairs(list) do
                if e ~= win then
                    local re, rw = rank(e), rank(win)
                    local chord = S.normalize(e.effective)
                    if panic then
                        S.conflict_list[#S.conflict_list + 1] = {
                            chord = chord,
                            yours = { kind = "panic key", slot = panic.slot, label = label_of(panic) },
                            displaced = { slot = e.slot or e.id, label = label_of(e), default = default_keys(e) },
                            reason = "that key is the panic key",
                            kept = cutover_snapshot(),
                            fix = { "open Shortcuts (SUPER + ?)" },
                        }
                        remove_kb(e)
                        e.displaced_by = win.id
                        if e.slot then e.displaced, e.effective = true, "" end
                        goto continue
                    end
                    if re == rw and re <= 2 then
                        load_error("Two shipped shortcuts are on " .. chord .. ": " .. e.id .. " and " .. win.id
                            .. ". The later one keeps it.")
                    elseif re >= 2 or rw == 3 then
                        local rec = {
                            chord = chord,
                            yours = yours_of(win),
                            displaced = { slot = e.slot or e.id, label = label_of(e), default = default_keys(e) },
                            kept = cutover_snapshot(),
                            fix = { "open Shortcuts (SUPER + ?)" },
                        }
                        S.conflict_list[#S.conflict_list + 1] = rec
                        if re == 2 then lost[#lost + 1] = { e = e, rec = rec } end
                    end
                    remove_kb(e)
                    e.displaced_by = win.id
                    if re == 2 then e.displaced, e.effective = true, "" end
                end
                ::continue::
            end
        end
    end
    -- A displaced default may have a key of its own to fall back on.
    for _, l in ipairs(lost) do
        local e, rec = l.e, l.rec
        local fb = e.change and e.change.fallback
        if type(fb) == "string" and fb ~= "" and chord_is_free(fb, scope_key(e)) then
            local kb = do_bind(fb, e.dispatcher, e.opts)
            if kb then
                e.kb, e.effective, e.fallback_used = kb, fb, true
                rec.displaced.now = fb
            end
        end
    end
    table.sort(S.conflict_list, function(a, b)
        if a.chord ~= b.chord then return a.chord < b.chord end
        return tostring(a.displaced.slot) < tostring(b.displaced.slot)
    end)
end

-- How many live Hyprland binds the registry holds per key (and press or release). Never more than 1.
function S.live_report()
    local counts = {}
    for _, e in ipairs(S.binds) do
        if is_live(e) then
            local k = S.normalize(e.effective) .. (e.opts.release and " (release)" or "")
                .. (e.submap and (" [submap " .. e.submap .. "]") or "")
            counts[k] = (counts[k] or 0) + 1
        end
    end
    return counts
end

local function verify_mode()
    if P.verify ~= nil then return P.verify end
    local text = read_file("/proc/self/cmdline") or ""
    for arg in text:gmatch("[^\0]+") do if arg == "--verify-config" then return true end end
    return false
end

-- conflicts.json: what the overlay and the "Your shortcuts moved" notice read. Written only when it changed, and
-- never from `Hyprland --verify-config`.
function S.write_conflicts()
    if verify_mode() then return end
    local text = json({ edition = S.edition, conflicts = S.conflict_list }) .. "\n"
    local dir = state_dir() .. "/shortcuts"
    local path = dir .. "/conflicts.json"
    local old = read_file(path)
    if old == text then return end
    if old == nil and #S.conflict_list == 0 then return end
    os.execute("mkdir -p '" .. dir:gsub("'", "'\\''") .. "'")
    local tmp = path .. ".tmp"
    local f, err = io.open(tmp, "w")
    if not f then load_error("Could not write conflicts.json: " .. tostring(err)) return end
    local ok, werr = f:write(text)
    local closed, cerr = f:close()
    if not ok or not closed then
        os.remove(tmp)
        load_error("Could not write conflicts.json: " .. tostring(werr or cerr))
        return
    end
    local renamed, rerr = os.rename(tmp, path)
    if not renamed then
        os.remove(tmp)
        load_error("Could not write conflicts.json: " .. tostring(rerr))
    end
end

-- The "Your shortcuts moved" notice: after the first load on a new edition, `bro shortcuts notice` sends it once (it
-- reads the snapshot's pending-notice.json and marks it sent; core/lib/shortcut_migrate.py). Nothing is queued when
-- the edition had no changes, when the person went back, under --verify-config, or once it was sent.
function S.pending_notice()
    local kept = cutover_snapshot()
    if not kept then return nil end
    local text = read_file(kept:gsub("/$", "") .. "/pending-notice.json")
    if not text then return nil end
    local doc = M.json_decode(text)
    if type(doc) ~= "table" or doc.sent_at ~= nil or doc.edition ~= S.edition then return nil end
    if type(doc.changes) ~= "table" or #doc.changes == 0 then return nil end
    return kept
end

function S.notify_pending()
    if S.notice_queued or verify_mode() or not S.pending_notice() then return end
    S.notice_queued = true
    local bro = P.bro or ((HOME or "") .. "/.local/bin/bro")
    local cmd = "'" .. bro:gsub("'", "'\\''") .. "' shortcuts notice --wait 20"
    if P.exec then P.exec(cmd) return end
    -- the same two moments the notices receiver starts at (notices/hyprland/notices.lua); the command is idempotent
    hl.on("hyprland.start", function() hl.exec_cmd(cmd) end)
    hl.on("config.reloaded", function() hl.exec_cmd(cmd) end)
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
            load_error(message)
            if type(item) == "table" then
                S.skipped_added[#S.skipped_added + 1] = {
                    uid = item.uid, kind = item.kind, keys = item.keys, command = item.command,
                    name = item.name, target = item.action or item.target, reason = reason, message = message,
                }
            end
        end
    end
    local ok, err = pcall(function()
        S.resolve_collisions()
        sync_twins()
        S.write_conflicts()
    end)
    if not ok then load_error("Could not settle shortcuts on the same keys: " .. tostring(err)) end
    local nok, nerr = pcall(S.notify_pending)
    if not nok then load_error("Could not queue the shortcuts notice: " .. tostring(nerr)) end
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
    local saved, serr = save_bind_changes()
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
        local base = t
        if t.added and t.kind == "alias" then base = t.alias_of and find(t.alias_of) or nil end
        if not base then return result(false, "That shortcut no longer exists. Try reopening the overlay.") end
        if base.slot then
            return add_item({ kind = "alias", keys = keys, action = base.slot })
        end
        return add_item({ kind = "alias", keys = keys, target = base.id })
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
        local saved, serr = save_bind_changes()
        return result(true, saved and "Removed" or ("Removed for now, but couldn't save: " .. tostring(serr)), { uid = uid })
    end)
end

-- Every enabled shortcut currently on these keys: [{ id, effective, action, disabled, ... }].
function S.conflicts(keys)
    local want = compare_key(S.normalize(keys))
    local out = {}
    for _, e in ipairs(S.binds) do
        if not e.disabled and e.effective ~= "" and compare_key(S.normalize(e.effective)) == want then
            out[#out + 1] = {
                id = e.id, effective = e.effective, disabled = e.disabled,
                action = e.dsp and e.dsp.name or nil,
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
