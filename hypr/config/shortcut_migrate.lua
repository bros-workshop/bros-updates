-- Shortcut identifiers, default-map editions and the format 1 -> 2 conversion of shortcuts-overrides.lua.
--
-- Pure Lua: no `hl`, and nothing here touches the disk except the command line entry point at the bottom. That
-- keeps it usable in three places with one implementation:
--   * the registry (config/shortcuts.lua) requires it as "config.shortcut_migrate" inside Hyprland;
--   * the install hook runs it under plain `lua` (see "Command line" below);
--   * the unit tests load it under `lua5.4` (hypr/test/t_shortcut_registry.lua).
--
-- Command line (the person's overrides file is read in an EMPTY environment: no io, no os, nothing to run; a
-- hand-edited binds.lua runs under a stub `hl` with no io, no os.execute and an instruction limit):
--   lua5.4 shortcut_migrate.lua convert IN OUT CLASSIC_JSON COMPONENTS_CSV
--     IN              a format 1 shortcuts-overrides.lua
--     OUT             where the format 2 file is written
--     CLASSIC_JSON    shortcut-classic.json (the legacy id table)
--     COMPONENTS_CSV  installed components, e.g. "bouncer,kickflip" ("" for none)
--   lua5.4 shortcut_migrate.lua carry-binds THEIRS BASELINES_JSON START_SHA256 OUT_JSON
--     what a person changed in their binds.lua against the shipped file they started from (Spec C)
--   lua5.4 shortcut_migrate.lua carried-file CARRY_JSON ORIGINAL_PATH OUT     local/carried-from-binds.lua's text
--   lua5.4 shortcut_migrate.lua plan key=value...      the person's next overrides file (see cli_plan)
--   lua5.4 shortcut_migrate.lua dump OVERRIDES CLASSIC_JSON COMPONENTS_CSV   their file as JSON (format 1 converted)
-- core/lib/shortcut_migrate.py (the install hook's `upgrade` and `bro shortcuts`) is the only caller of these.
--
-- See DESIGN-1 (identifiers and migration) for what the ids and editions mean.

local M = {}

---------------------------------------------------------------------------
-- Chords
---------------------------------------------------------------------------

local MOD_ORDER = { "SUPER", "CONTROL", "ALT", "SHIFT" }
local MOD_ALIAS = {
    SUPER = "SUPER", WIN = "SUPER", LOGO = "SUPER", MOD4 = "SUPER", META = "SUPER",
    CONTROL = "CONTROL", CTRL = "CONTROL",
    ALT = "ALT", MOD1 = "ALT",
    SHIFT = "SHIFT",
}

local function trim(s) return (s:gsub("^%s+", ""):gsub("%s+$", "")) end
M.trim = trim

-- "super + q" -> "SUPER + Q"; modifiers in a fixed order so combos compare equal.
function M.normalize(keys)
    local mods, key = {}, nil
    for part in tostring(keys):gmatch("[^+]+") do
        local p = trim(part)
        local m = MOD_ALIAS[p:upper()]
        if m then mods[m] = true elseif p ~= "" then key = p end
    end
    key = key or ""
    if #key == 1 then key = key:upper() end
    local out = {}
    for _, m in ipairs(MOD_ORDER) do if mods[m] then out[#out + 1] = m end end
    out[#out + 1] = key
    return table.concat(out, " + ")
end

-- The form two chords are compared in (case-insensitive: Hyprland treats "Q" and "q" alike).
function M.chord_key(keys) return M.normalize(keys):lower() end

---------------------------------------------------------------------------
-- JSON (decode only; the files we read are shortcut-classic.json and shortcut-editions.json)
---------------------------------------------------------------------------

-- Returns the decoded value, or nil and a message. JSON null becomes nil, so an object key set to null is
-- simply absent ("from": null reads the same as no "from"). A null inside an array is an error.
function M.json_decode(text)
    local pos = 1
    local fail

    local function err(msg) fail = fail or (msg .. " at character " .. pos); error(fail, 0) end
    local function skip() pos = text:find("[^ \t\r\n]", pos) or (#text + 1) end

    local value

    local function str()
        pos = pos + 1 -- opening quote
        local out = {}
        while true do
            local c = text:sub(pos, pos)
            if c == "" then err("unterminated string") end
            if c == '"' then pos = pos + 1 return table.concat(out) end
            if c == "\\" then
                local e = text:sub(pos + 1, pos + 1)
                local simple = { ['"'] = '"', ["\\"] = "\\", ["/"] = "/", b = "\b", f = "\f", n = "\n", r = "\r", t = "\t" }
                if simple[e] then
                    out[#out + 1] = simple[e]
                    pos = pos + 2
                elseif e == "u" then
                    local hex = text:match("^%x%x%x%x", pos + 2)
                    if not hex then err("bad \\u escape") end
                    local cp = tonumber(hex, 16)
                    pos = pos + 6
                    -- a surrogate pair is one character
                    if cp >= 0xD800 and cp <= 0xDBFF then
                        local low = text:match("^\\u(%x%x%x%x)", pos)
                        if low then
                            cp = 0x10000 + (cp - 0xD800) * 0x400 + (tonumber(low, 16) - 0xDC00)
                            pos = pos + 6
                        end
                    end
                    out[#out + 1] = utf8.char(cp)
                else
                    err("bad escape")
                end
            else
                out[#out + 1] = c
                pos = pos + 1
            end
        end
    end

    function value()
        skip()
        local c = text:sub(pos, pos)
        if c == "{" then
            pos = pos + 1
            local obj = {}
            skip()
            if text:sub(pos, pos) == "}" then pos = pos + 1 return obj end
            while true do
                skip()
                if text:sub(pos, pos) ~= '"' then err("expected a string key") end
                local k = str()
                skip()
                if text:sub(pos, pos) ~= ":" then err("expected ':'") end
                pos = pos + 1
                obj[k] = value() -- a null value leaves the key absent
                skip()
                local d = text:sub(pos, pos)
                pos = pos + 1
                if d == "}" then return obj end
                if d ~= "," then pos = pos - 1 err("expected ',' or '}'") end
            end
        elseif c == "[" then
            pos = pos + 1
            local arr, n = {}, 0
            skip()
            if text:sub(pos, pos) == "]" then pos = pos + 1 return arr end
            while true do
                local v = value()
                if v == nil then err("null inside an array is not supported") end
                n = n + 1
                arr[n] = v
                skip()
                local d = text:sub(pos, pos)
                pos = pos + 1
                if d == "]" then return arr end
                if d ~= "," then pos = pos - 1 err("expected ',' or ']'") end
            end
        elseif c == '"' then
            return str()
        elseif text:sub(pos, pos + 3) == "true" then pos = pos + 4 return true
        elseif text:sub(pos, pos + 4) == "false" then pos = pos + 5 return false
        elseif text:sub(pos, pos + 3) == "null" then pos = pos + 4 return nil
        else
            local num = text:match("^-?%d+%.?%d*[eE]?[+-]?%d*", pos)
            if not num or num == "" then err("unexpected character") end
            pos = pos + #num
            return tonumber(num)
        end
    end

    local ok, result = pcall(function()
        local v = value()
        skip()
        if pos <= #text then err("extra text after the value") end
        return v
    end)
    if ok then return result end
    return nil, tostring(result)
end

---------------------------------------------------------------------------
-- Lua literals (how shortcuts-overrides.lua is written)
---------------------------------------------------------------------------

local RESERVED = {}
for w in ([[and break do else elseif end false for function goto if in local nil not or repeat return then true
    until while]]):gmatch("%a+") do RESERVED[w] = true end

local function sort_keys(t)
    local keys = {}
    for k in pairs(t) do keys[#keys + 1] = k end
    table.sort(keys, function(a, b)
        if type(a) == type(b) and (type(a) == "number" or type(a) == "string") then return a < b end
        return tostring(a) < tostring(b)
    end)
    return keys
end

local function is_sequence(t)
    local n = #t
    if n == 0 then return false end
    for k in pairs(t) do
        if type(k) ~= "number" or k < 1 or k > n or k % 1 ~= 0 then return false end
    end
    return true
end

function M.lua_literal(v, indent)
    indent = indent or ""
    local t = type(v)
    if t == "string" then return string.format("%q", v)
    elseif t == "boolean" then return tostring(v)
    elseif t == "number" then
        if math.type(v) == "integer" then return string.format("%d", v) end
        return string.format("%.14g", v)
    elseif t == "table" then
        local inner = indent .. "    "
        local lines = {}
        if is_sequence(v) then
            for i = 1, #v do lines[#lines + 1] = inner .. M.lua_literal(v[i], inner) .. "," end
        else
            for _, k in ipairs(sort_keys(v)) do
                local name
                if type(k) == "string" and k:match("^[%a_][%w_]*$") and not RESERVED[k] then
                    name = k
                else
                    name = "[" .. M.lua_literal(k) .. "]"
                end
                lines[#lines + 1] = inner .. name .. " = " .. M.lua_literal(v[k], inner) .. ","
            end
        end
        if #lines == 0 then return "{}" end
        return "{\n" .. table.concat(lines, "\n") .. "\n" .. indent .. "}"
    end
    return "nil"
end

-- The text of a whole overrides file: header comment, then `return { ... }` with the well-known fields first.
local TOP_ORDER = { "version", "edition", "actions", "chords", "added", "gestures", "history" }
local OMIT_WHEN_EMPTY = { chords = true, added = true, gestures = true, history = true }

function M.render_v2(data, header)
    local seen, lines = {}, {}
    local function emit(k)
        local v = data[k]
        seen[k] = true
        if v == nil then return end
        if type(v) == "table" and next(v) == nil and OMIT_WHEN_EMPTY[k] then return end
        local name = (type(k) == "string" and k:match("^[%a_][%w_]*$") and not RESERVED[k]) and k
            or ("[" .. M.lua_literal(k) .. "]")
        lines[#lines + 1] = "    " .. name .. " = " .. M.lua_literal(v, "    ") .. ","
    end
    for _, k in ipairs(TOP_ORDER) do emit(k) end
    for _, k in ipairs(sort_keys(data)) do if not seen[k] then emit(k) end end
    return (header or "") .. "return {\n" .. table.concat(lines, "\n") .. "\n}\n"
end

-- Read the person's file text without giving it io, os or anything else to call. Returns the table, or nil, message.
function M.load_person_file(text, name)
    local chunk, lerr = load(text, name or "=shortcuts-overrides", "t", {})
    if not chunk then return nil, tostring(lerr) end
    local ok, data = pcall(chunk)
    if not ok then return nil, tostring(data) end
    if type(data) ~= "table" then return nil, "the file does not return a table" end
    return data
end

---------------------------------------------------------------------------
-- Editions
---------------------------------------------------------------------------

-- The editions document (shortcut-editions.json): { format = 1, editions = { { edition, name, auto, changes } } }.
local function sorted_editions(doc)
    local list = {}
    for _, e in ipairs(type(doc) == "table" and doc.editions or {}) do
        if type(e) == "table" and math.type(e.edition) == "integer" then list[#list + 1] = e end
    end
    table.sort(list, function(a, b) return a.edition < b.edition end)
    return list
end
M.sorted_editions = sorted_editions

-- The newest edition a profile can be on: the newest one with changes in it (an edition with an empty change
-- list is inert), and 1 when none has any.
function M.newest_edition(doc)
    local newest = 1
    for _, e in ipairs(sorted_editions(doc)) do
        if type(e.changes) == "table" and #e.changes > 0 and e.edition > newest then newest = e.edition end
    end
    return newest
end

-- The chord a slot has by default in `edition`.
--   classic  the chord written at the bind site: the edition-1 chord, or, for a bind with `since`, the chord it has
--            in that edition (a bind with since = N has no default below N, but it is still listed).
-- Returns chord (nil = no default key), err, change. `change` is the last edition change applied to this slot (it
-- carries the `fallback`). When a change's `from` does not match where the slot is, err says so and the slot is left
-- where it was (never moved by a change that was written against a different map).
function M.default_for(slot, classic, doc, edition, since)
    since = since or 1
    edition = edition or 1
    if edition < since then return nil end
    -- A partial update can leave a registry with newer bind sites than its
    -- edition file. A new action must never take the old owner's key then.
    if since > 1 then
        local declared = false
        for _, ed in ipairs(sorted_editions(doc)) do
            if ed.edition == since then
                for _, ch in ipairs(type(ed.changes) == "table" and ed.changes or {}) do
                    if ch.slot == slot and ch.from == nil and ch.to then declared = true end
                end
            end
        end
        if not declared then return nil end
    end
    local cur, last = classic, nil
    for _, ed in ipairs(sorted_editions(doc)) do
        if ed.edition > 1 and ed.edition <= edition and ed.edition >= since then
            for _, ch in ipairs(type(ed.changes) == "table" and ed.changes or {}) do
                if ch.slot == slot then
                    if ch.from == nil and ed.edition == since then
                        -- the bind's first key: the bind site already says it
                        if ch.to ~= nil and cur ~= nil and M.chord_key(ch.to) ~= M.chord_key(cur) then
                            return cur, "edition " .. ed.edition .. " gives " .. slot .. " its first key " .. ch.to
                                .. ", but the bind says " .. cur, last
                        end
                        last = ch
                    else
                        local want = ch.from ~= nil and M.chord_key(ch.from) or nil
                        local have = cur ~= nil and M.chord_key(cur) or nil
                        if want ~= have then
                            return cur, "edition " .. ed.edition .. " moves " .. slot .. " from " .. tostring(ch.from)
                                .. " but it is on " .. tostring(cur), last
                        end
                        cur, last = ch.to, ch
                    end
                end
            end
        end
    end
    return cur, nil, last
end

---------------------------------------------------------------------------
-- Legacy ids (format 1) -> slots
---------------------------------------------------------------------------

-- Index of shortcut-classic.json's legacy_ids:
--   idx.ids[lowercase id]     -> list of { slot, id, when = {component = true}, n, stale, needs_disabled }
--   idx.chords[lowercase key] -> the same entries, by the keys of their id (" #2" removed)
--   idx.slots[slot]           -> the same entries, by slot
-- `stale` names the id of the base row that a take-over made stale (it ran nothing). `needs_disabled` marks a row
-- that only existed when the person had turned the base row off (Lingo's and Top Shelf's old fallback).
local function split_old_id(id)
    local chord, n = tostring(id):match("^(.-) #(%d+)$")
    if chord then return chord, tonumber(n) end
    return tostring(id), 1
end
M.split_old_id = split_old_id

function M.legacy_index(classic)
    local idx = { ids = {}, chords = {}, slots = {} }
    if type(classic) ~= "table" then return idx end
    for _, s in ipairs(classic.slots or {}) do
        for _, l in ipairs(s.legacy_ids or {}) do
            local when, n = {}, 0
            for _, c in ipairs(l.when or {}) do when[c] = true n = n + 1 end
            local entry = { slot = s.slot, id = l.id, when = when, n = n, stale = l.stale, needs_disabled = l.needs_disabled }
            local key = tostring(l.id):lower()
            idx.ids[key] = idx.ids[key] or {}
            table.insert(idx.ids[key], entry)
            local ck = (split_old_id(l.id)):lower()
            idx.chords[ck] = idx.chords[ck] or {}
            table.insert(idx.chords[ck], entry)
            idx.slots[s.slot] = idx.slots[s.slot] or {}
            table.insert(idx.slots[s.slot], entry)
        end
    end
    return idx
end

-- installed may be a set ({bouncer = true}) or a list ({"bouncer"}).
local function as_set(installed)
    local set = {}
    for k, v in pairs(installed or {}) do
        if type(k) == "number" then set[v] = true elseif v then set[k] = true end
    end
    return set
end
M.as_set = as_set

-- Did this legacy id exist in the format 1 registry, given the installed components (and, for the rows that only
-- existed when a base row was off, `disabled_of(id)`)?
local function applies(entry, set, disabled_of)
    for comp in pairs(entry.when) do if not set[comp] then return false end end
    if entry.needs_disabled and not disabled_of(entry.stale) then return false end
    return true
end

-- How many shipped binds the format 1 registry had on these keys.
local function shipped_count(idx, chord, set, disabled_of)
    local k = 0
    for _, e in ipairs(idx.chords[chord:lower()] or {}) do if applies(e, set, disabled_of) then k = k + 1 end end
    return k
end

-- What a format 1 id meant. Returns
--   { kind = "slot",  slot }   a shipped shortcut (the most specific condition wins)
--   { kind = "stale", slot }   a shipped shortcut's base row that a component's take-over had made stale: it ran
--                              nothing, so a change saved against it had no effect
--   { kind = "own",   id }     the person's own bind, under the id the registry now gives it. The old registry
--                              numbered a person's bind after every shipped bind on its keys (" #3" with Bouncer);
--                              the new one numbers untagged binds only.
-- `disabled_of(id)` says whether a format 1 id was turned off in the file.
function M.resolve_old(idx, id, installed, disabled_of)
    local set = as_set(installed)
    disabled_of = disabled_of or function() return false end
    local chord, n = split_old_id(id)
    local k = shipped_count(idx, chord, set, disabled_of)
    if n > k then
        local own = n - k
        return { kind = "own", id = own == 1 and chord or (chord .. " #" .. own) }
    end
    local best
    for _, e in ipairs(idx.ids[tostring(id):lower()] or {}) do
        if applies(e, set, disabled_of) and (not best or e.n > best.n) then best = e end
    end
    if not best then return { kind = "own", id = tostring(id) } end
    for _, e in ipairs(idx.slots[best.slot] or {}) do
        if e.stale and e.stale:lower() == tostring(id):lower() and applies(e, set, disabled_of) then
            return { kind = "stale", slot = best.slot }
        end
    end
    return { kind = "slot", slot = best.slot }
end

-- The slot a legacy id meant (a stale base row still names its slot), or nil for the person's own binds.
function M.resolve_legacy(idx, id, installed, disabled_of)
    local r = M.resolve_old(idx, id, installed, disabled_of)
    return r.slot
end

-- The id the format 1 registry gave a person's own bind that the registry now calls `chord` (n_new = 1) or
-- `chord #n_new`. (Used to find notes saved under the old id.)
function M.old_id_of_own(idx, chord, n_new, installed, disabled_of)
    local k = shipped_count(idx, chord, as_set(installed), disabled_of or function() return false end)
    local n = n_new + k
    return n == 1 and chord or (chord .. " #" .. n)
end

local function deep_copy(v)
    if type(v) ~= "table" then return v end
    local out = {}
    for k, x in pairs(v) do out[k] = deep_copy(x) end
    return out
end
M.deep_copy = deep_copy

-- Format 1 -> format 2. Changes the format only, never the meaning.
--   data        the format 1 table ({ binds = { [chord id] = { keys | disabled } }, gestures, added })
--   legacy      the decoded shortcut-classic.json, or the result of legacy_index()
--   installed   components that were installed when the file was written
-- Returns the format 2 table (edition = 1) and a list of notes: what could not be resolved, what was renumbered, and
-- what had no effect (kept only in the format 1 backup).
function M.convert_v1(data, legacy, installed)
    local idx = (legacy and legacy.slots and legacy.ids == nil) and M.legacy_index(legacy) or (legacy or M.legacy_index(nil))
    local out = { version = 2, edition = 1, actions = {}, chords = {}, added = {}, gestures = {}, history = {} }
    local notes = {}
    data = data or {}

    local lower_binds = {}
    for id, ov in pairs(data.binds or {}) do lower_binds[tostring(id):lower()] = ov end
    local function disabled_of(id)
        local ov = lower_binds[tostring(id):lower()]
        return type(ov) == "table" and ov.disabled == true
    end

    local ids = {}
    for id in pairs(data.binds or {}) do ids[#ids + 1] = id end
    table.sort(ids)
    for _, id in ipairs(ids) do
        local ov = data.binds[id]
        if type(ov) == "table" then
            local r = M.resolve_old(idx, id, installed, disabled_of)
            if r.kind == "slot" then
                out.actions[r.slot] = deep_copy(ov)
            elseif r.kind == "stale" then
                notes[#notes + 1] = id .. ": kept in the v1 backup, it had no effect (a take-over had replaced that row)"
            else
                out.chords[r.id] = deep_copy(ov)
                if r.id ~= id then
                    notes[#notes + 1] = "kept " .. id .. " as an override of your own bind, now called " .. r.id
                else
                    notes[#notes + 1] = "kept " .. id .. " as a chord override (no shipped shortcut had that id)"
                end
            end
        end
    end

    out.gestures = deep_copy(data.gestures or {})

    for _, item in ipairs(data.added or {}) do
        local copy = deep_copy(item)
        if type(copy) == "table" and copy.kind == "alias" and copy.action == nil and type(copy.target) == "string" then
            local r = M.resolve_old(idx, copy.target, installed, disabled_of)
            if r.slot then
                copy.action, copy.target = r.slot, nil
            else
                if r.id ~= copy.target then copy.target = r.id end
                notes[#notes + 1] = "kept the extra key " .. tostring(copy.keys) .. " pointing at your own bind " .. copy.target
            end
        end
        out.added[#out.added + 1] = copy
    end

    -- anything else a person (or a newer release) put at the top of the file is theirs to keep
    for k, v in pairs(data) do
        if out[k] == nil and k ~= "binds" then out[k] = deep_copy(v) end
    end
    return out, notes
end

---------------------------------------------------------------------------
-- JSON out (compact, keys sorted; what the command line writes and how two signatures are compared)
---------------------------------------------------------------------------

local function jstr(s)
    return '"' .. tostring(s):gsub('[%c"\\]', function(c)
        local map = { ['"'] = '\\"', ["\\"] = "\\\\", ["\n"] = "\\n", ["\r"] = "\\r", ["\t"] = "\\t" }
        return map[c] or string.format("\\u%04x", c:byte())
    end) .. '"'
end

-- An empty table is written as [] (it cannot be told apart from an empty object in Lua).
function M.json_encode(v)
    local t = type(v)
    if t == "nil" then return "null"
    elseif t == "string" then return jstr(v)
    elseif t == "boolean" then return tostring(v)
    elseif t == "number" then
        if math.type(v) == "integer" then return string.format("%d", v) end
        return string.format("%.14g", v)
    elseif t == "table" then
        local n = #v
        local parts = {}
        if n > 0 or next(v) == nil then
            for i = 1, n do parts[i] = M.json_encode(v[i]) end
            return "[" .. table.concat(parts, ", ") .. "]"
        end
        local keys = {}
        for k in pairs(v) do keys[#keys + 1] = tostring(k) end
        table.sort(keys)
        for _, k in ipairs(keys) do
            local x = v[k]
            if x == nil then x = v[tonumber(k)] end
            parts[#parts + 1] = jstr(k) .. ": " .. M.json_encode(x)
        end
        return "{" .. table.concat(parts, ", ") .. "}"
    end
    return jstr(tostring(v))
end

---------------------------------------------------------------------------
-- SHA-256 (the baselines and the known lines of shipped binds.lua files are recorded as hashes)
---------------------------------------------------------------------------

do
    local K = {
        0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
        0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
        0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
        0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
        0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
        0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
        0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
        0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
    }
    local MASK = 0xffffffff
    local function rotr(x, n) return ((x >> n) | (x << (32 - n))) & MASK end
    function M.sha256(msg)
        local len = #msg
        msg = msg .. "\128" .. string.rep("\0", (55 - len) % 64) .. string.pack(">I8", len * 8)
        local h0, h1, h2, h3 = 0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a
        local h4, h5, h6, h7 = 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19
        local w = {}
        for chunk = 1, #msg, 64 do
            for i = 0, 15 do w[i] = string.unpack(">I4", msg, chunk + i * 4) end
            for i = 16, 63 do
                local a, b = w[i - 15], w[i - 2]
                local s0 = rotr(a, 7) ~ rotr(a, 18) ~ (a >> 3)
                local s1 = rotr(b, 17) ~ rotr(b, 19) ~ (b >> 10)
                w[i] = (w[i - 16] + s0 + w[i - 7] + s1) & MASK
            end
            local a, b, c, d, e, f, g, h = h0, h1, h2, h3, h4, h5, h6, h7
            for i = 0, 63 do
                local S1 = rotr(e, 6) ~ rotr(e, 11) ~ rotr(e, 25)
                local ch = (e & f) ~ (~e & g)
                local t1 = (h + S1 + ch + K[i + 1] + w[i]) & MASK
                local S0 = rotr(a, 2) ~ rotr(a, 13) ~ rotr(a, 22)
                local maj = (a & b) ~ (a & c) ~ (b & c)
                local t2 = (S0 + maj) & MASK
                h, g, f, e, d, c, b, a = g, f, e, (d + t1) & MASK, c, b, a, (t1 + t2) & MASK
            end
            h0, h1, h2, h3 = (h0 + a) & MASK, (h1 + b) & MASK, (h2 + c) & MASK, (h3 + d) & MASK
            h4, h5, h6, h7 = (h4 + e) & MASK, (h5 + f) & MASK, (h6 + g) & MASK, (h7 + h) & MASK
        end
        return string.format("%08x%08x%08x%08x%08x%08x%08x%08x", h0, h1, h2, h3, h4, h5, h6, h7)
    end
end

---------------------------------------------------------------------------
-- Reading Lua source: comments, strings and statement ends (enough of a lexer for bind files)
---------------------------------------------------------------------------

-- Returns two copies of `text`, the same length and with the same line breaks:
--   nocomment  comments blanked (strings kept)        -> which lines hold code, and their normalized text
--   masked     comments and string contents blanked   -> where a call's parentheses close
function M.lex_masks(text)
    local nc, mk = {}, {}
    local i, n = 1, #text
    local function blank(s) return (s:gsub("[^\n]", " ")) end
    local function put(a, b) nc[#nc + 1] = a mk[#mk + 1] = b end
    while i <= n do
        local c = text:sub(i, i)
        if c == "-" and text:sub(i + 1, i + 1) == "-" then
            local eq = text:match("^%[(=*)%[", i + 2)
            local stop
            if eq then
                local _, e = text:find("]" .. eq .. "]", i + 4 + #eq, true)
                stop = e or n
            else
                stop = (text:find("\n", i, true) or (n + 1)) - 1
            end
            local s = blank(text:sub(i, stop))
            put(s, s)
            i = stop + 1
        elseif c == "[" and text:match("^%[=*%[", i) then
            local eq = text:match("^%[(=*)%[", i)
            local open = 2 + #eq
            local _, e = text:find("]" .. eq .. "]", i + open, true)
            local stop = e or n
            local body = text:sub(i, stop)
            put(body, body:sub(1, open) .. blank(body:sub(open + 1, #body - open)) .. body:sub(#body - open + 1))
            i = stop + 1
        elseif c == '"' or c == "'" then
            local j = i + 1
            while j <= n do
                local d = text:sub(j, j)
                if d == "\\" then j = j + 2
                elseif d == c or d == "\n" then break
                else j = j + 1 end
            end
            local stop = math.min(j, n)
            local body = text:sub(i, stop)
            put(body, c .. blank(body:sub(2, #body - 1)) .. (#body > 1 and body:sub(-1) or ""))
            i = stop + 1
        else
            put(c, c)
            i = i + 1
        end
    end
    return table.concat(nc), table.concat(mk)
end

local function split_lines(text)
    local lines = {}
    for line in (text .. "\n"):gmatch("(.-)\n") do lines[#lines + 1] = line end
    if text:sub(-1) == "\n" then lines[#lines] = nil end
    return lines
end
M.split_lines = split_lines

-- How a line is compared with the lines of a shipped file: comments gone, whitespace collapsed.
function M.normalize_line(code)
    return (code:gsub("%s+", " "):gsub("^ ", ""):gsub(" $", ""))
end

-- The code lines of a file: { [line number] = normalized text } (lines that hold only comments or blanks are left out).
function M.code_lines(text)
    local nocomment = M.lex_masks(text)
    local out = {}
    for i, line in ipairs(split_lines(nocomment)) do
        local norm = M.normalize_line(line)
        if norm ~= "" then out[i] = norm end
    end
    return out
end

-- Sorted sha256 values of a file's normalized code lines.
function M.line_hashes(text)
    local seen, list = {}, {}
    for _, norm in pairs(M.code_lines(text)) do
        local h = M.sha256(norm)
        if not seen[h] then seen[h] = true list[#list + 1] = h end
    end
    table.sort(list)
    return list
end

-- The extent of the call `hl.bind(...)` that starts on line `line`: returns first, last line (or nil when the line
-- does not start such a call in plain form).
local function call_extent(masked_lines, line)
    local text = masked_lines[line]
    if not text then return nil end
    local s = text:find("hl%.bind%s*%(")
    if not s then return nil end
    local depth, started = 0, false
    for l = line, #masked_lines do
        local t = masked_lines[l]
        local from = (l == line) and s or 1
        for k = from, #t do
            local ch = t:sub(k, k)
            if ch == "(" then depth = depth + 1 started = true
            elseif ch == ")" then
                depth = depth - 1
                if started and depth == 0 then return line, l end
            end
        end
    end
    return nil
end

---------------------------------------------------------------------------
-- Signatures: what a bind does, independent of its key. ONE recipe, used by the classic-map generator
-- (hypr/tools/gen-shortcut-classic.lua), the shipped baselines (shortcut-baselines.json) and the carrying of a
-- hand-edited binds.lua.
--   hl.dsp.* dispatcher   { dsp = "window.move", args = { ... } }
--   a Lua function        { fn = "<the function's text as written, whitespace collapsed>" }
---------------------------------------------------------------------------

local function plain(v)
    if type(v) == "table" then
        local out = {}
        for k, x in pairs(v) do out[k] = plain(x) end
        return out
    elseif type(v) == "function" or type(v) == "userdata" then
        return (tostring(v):gsub("0x%x+", ""))
    end
    return v
end
M.plain = plain

-- The text of a Lua function as written, whitespace collapsed (a one-line function is cut out of its line).
-- `lines_of(source)` returns the lines of a chunk's source ("@path" names); by default the file is read from disk.
function M.function_text(f, lines_of)
    local info = debug.getinfo(f, "S")
    local lines
    if lines_of then lines = lines_of(info.source) end
    if not lines then
        local src = info.source:sub(1, 1) == "@" and info.source:sub(2) or nil
        assert(src, "a bind function with no source file")
        local fh = assert(io.open(src, "rb"))
        lines = split_lines(fh:read("a"))
        fh:close()
    end
    local first, last = info.linedefined, info.lastlinedefined
    assert(lines[first] and lines[last], "cannot find the function text at line " .. tostring(first))
    local text
    if first == last then
        text = lines[first]:match("function.*end")
    else
        local parts = { lines[first]:match("function.*$") }
        for i = first + 1, last - 1 do parts[#parts + 1] = lines[i] end
        parts[#parts + 1] = lines[last]:match("^%s*(end)")
        text = table.concat(parts, " ")
    end
    assert(text, "cannot cut the function text out of " .. tostring(info.source) .. ":" .. first)
    return (text:gsub("%s+", " "):gsub("^ ", ""):gsub(" $", ""))
end

function M.signature(dispatcher, lines_of)
    if type(dispatcher) == "table" and rawget(dispatcher, "stub") then
        return { dsp = rawget(dispatcher, "stub"), args = plain(rawget(dispatcher, "args")) }
    elseif type(dispatcher) == "function" then
        return { fn = M.function_text(dispatcher, lines_of) }
    end
    error("a bind whose dispatcher is neither a dispatcher nor a function")
end

function M.signature_key(sig) return M.json_encode(sig) end

---------------------------------------------------------------------------
-- Running a bind file without a compositor and without letting it do anything
---------------------------------------------------------------------------

-- What every evaluation sees, so a signature never depends on the machine it was computed on. The same values the
-- generator gives the shipped files (hypr/tools/shortcut_stub.lua set_globals, HOME = /nonexistent-home).
M.EVAL_GLOBALS = {
    TERMINAL = "kitty", FILE_MANAGER = "dolphin", EDITOR = "gnome-text-editor --new-window",
    CALCULATOR = "gnome-calculator", BROWSER = "firefox", MONITOR1 = "", MONITOR2 = "", MONITOR3 = "",
    PRIMARY_MONITOR = "", NUM_WPM = 3,
}
M.EVAL_ENV = { HOME = "/nonexistent-home" }
M.EVAL_LIMIT = 2000000 -- instructions (a bind file runs in well under 100000)

-- A dispatcher namespace that accepts any name: hl.dsp.window.pin({...}) -> { stub = "window.pin", args = {...} }.
local function dsp_ns(prefix)
    return setmetatable({}, {
        __index = function(_, k)
            if type(k) ~= "string" then return nil end
            return dsp_ns(prefix and (prefix .. "." .. k) or k)
        end,
        __call = function(_, ...) return { stub = prefix, args = { ... } } end,
    })
end

local function copy_lib(lib)
    local out = {}
    for k, v in pairs(lib) do out[k] = v end
    return out
end

-- Evaluate a bind file's text. Returns
--   { binds = { { keys, chord, sig, sigkey, dispatcher_kind, line, first, last, repeats, submap, tags } },
--     unbinds = { { keys, line } }, error = nil | message }
-- `first`..`last` is the statement's extent when the bind is a plain `hl.bind(...)` call on its own line(s);
-- `repeats` > 1 when one line made several binds (a loop).
-- strict: reading a global that is not defined is an error (used to check a line runs on its own).
function M.eval_binds(text, name, strict)
    name = name or "binds.lua"
    local source = "@" .. name
    local lines = split_lines(text)
    local _, masked = M.lex_masks(text)
    local masked_lines = split_lines(masked)
    local function lines_of(src) if src == source then return lines end end
    local out = { binds = {}, unbinds = {} }
    local per_line = {}
    local submap

    local function where()
        for level = 3, 60 do
            local info = debug.getinfo(level, "Sl")
            if not info then break end
            if info.source == source then return info.currentline end
        end
        return nil
    end

    local hl = { dsp = dsp_ns(nil), plugin = {}, notification = { create = function() end } }
    hl.bind = function(keys, dispatcher, opts)
        local line = where()
        local ok, sig = pcall(M.signature, dispatcher, lines_of)
        local b = {
            keys = tostring(keys), chord = M.normalize(keys), line = line, submap = submap,
            dispatcher_kind = type(dispatcher) == "function" and "function" or "dispatch",
            tags = type(opts) == "table" and { action = opts.action, slot = opts.slot, since = opts.since } or {},
        }
        if ok then b.sig = sig b.sigkey = M.signature_key(sig)
        else b.sig_error = tostring(sig) end
        if line then
            per_line[line] = (per_line[line] or 0) + 1
            b.first, b.last = call_extent(masked_lines, line)
        end
        out.binds[#out.binds + 1] = b
        return { remove = function() end }
    end
    hl.unbind = function(keys) out.unbinds[#out.unbinds + 1] = { keys = tostring(keys), line = where() } end
    hl.gesture = function() end
    hl.get_monitor = function() return nil end
    hl.get_current_submap = function() return "" end
    hl.dispatch = function() end
    hl.define_submap = function(nm, fn)
        local previous = submap
        submap = nm
        local ok, err = pcall(fn)
        submap = previous
        if not ok then error(err, 0) end
    end
    setmetatable(hl, { __index = function(_, k)
        if type(k) == "string" and k:sub(1, 2) ~= "__" then return function() end end
    end })

    local env = {
        hl = hl, string = copy_lib(string), table = copy_lib(table), math = copy_lib(math), utf8 = copy_lib(utf8),
        os = { getenv = function(k) return M.EVAL_ENV[k] end, time = os.time, date = os.date, clock = os.clock },
        pairs = pairs, ipairs = ipairs, next = next, select = select, tostring = tostring, tonumber = tonumber,
        type = type, error = error, pcall = pcall, xpcall = xpcall, assert = assert, print = function() end,
        setmetatable = setmetatable, rawget = rawget, rawset = rawset, rawequal = rawequal, rawlen = rawlen,
        unpack = table.unpack,
    }
    for k, v in pairs(M.EVAL_GLOBALS) do env[k] = v end
    env._G = env
    if strict then
        setmetatable(env, { __index = function(_, k) error("global '" .. tostring(k) .. "' is not defined", 2) end })
    end

    local chunk, lerr = load(text, source, "t", env)
    if not chunk then out.error = tostring(lerr) return out end
    local count = 0
    debug.sethook(function()
        count = count + 1000
        if count > M.EVAL_LIMIT then error("the file took too long to run (stopped after " .. M.EVAL_LIMIT .. " steps)", 0) end
    end, "", 1000)
    local ok, err = pcall(chunk)
    debug.sethook()
    if not ok then out.error = tostring(err) end
    for _, b in ipairs(out.binds) do b.repeats = b.line and per_line[b.line] or 1 end
    return out
end

---------------------------------------------------------------------------
-- Shipped binds.lua files (baselines) and carrying a hand-edited copy over
---------------------------------------------------------------------------

-- The base slots by their classic chord (only binds.lua's own: what a baseline bind can be).
local function base_slots_by_chord(classic)
    local by = {}
    for _, s in ipairs(type(classic) == "table" and classic.slots or {}) do
        if s.component == "base" and s.source == "hypr/config/binds.lua" then by[M.chord_key(s.chord)] = s.slot end
    end
    return by
end

-- One baseline entry for shortcut-baselines.json, from the text of a shipped binds.lua.
function M.baseline_from_text(text, name, classic)
    local r = M.eval_binds(text, "binds.lua")
    if r.error then error((name or "baseline") .. ": " .. r.error, 0) end
    local by_chord = base_slots_by_chord(classic)
    local binds = {}
    for _, b in ipairs(r.binds) do
        if not b.sig then error((name or "baseline") .. ": " .. tostring(b.sig_error), 0) end
        local slot = b.tags.action and (b.tags.slot and (b.tags.action .. "#" .. b.tags.slot) or b.tags.action)
            or by_chord[M.chord_key(b.chord)]
        if not slot then error((name or "baseline") .. ": no classic slot for the bind on " .. b.chord, 0) end
        -- A later edition can reuse a chord after its first owner moves.
        local introduced = b.tags.action and type(b.tags.since) == "number" and b.tags.since > 1
        if not introduced and by_chord[M.chord_key(b.chord)] ~= slot then
            error((name or "baseline") .. ": " .. b.chord .. " is " .. tostring(by_chord[M.chord_key(b.chord)])
                .. " in the classic map but tagged " .. slot, 0)
        end
        binds[#binds + 1] = { chord = b.chord, slot = slot, sig = b.sig }
    end
    return { name = name, sha256 = M.sha256(text), binds = binds, lines = M.line_hashes(text) }
end

-- The locals binds.lua defines, for the header of local/carried-from-binds.lua: copied from the shipped file (a test
-- checks every line is still in it) so a carried line means what it meant in binds.lua.
M.CARRY_HEADER_LOCALS = [[
local mainMod = "SUPER"
local noctCall = "noctalia msg "
local launchPrefix = (os.getenv("UWSM_WAIT_VARNAMES") or (os.getenv("DESKTOP_SESSION") or ""):find("uwsm")) and "uwsm app -- " or ""
local HOME = os.getenv("BROS_HOUSE") or os.getenv("HOME")
local function digitCode(d)
    return "code:" .. (d == 0 and 19 or (9 + d))
end
]]

local function find_baseline(doc, sha)
    for _, b in ipairs(type(doc) == "table" and doc.baselines or {}) do
        if b.sha256 == sha then return b end
    end
    return nil
end
M.find_baseline = find_baseline

-- Does this statement, on its own after the header, make exactly the bind it made in their file?
local function stands_alone(statement, b)
    local r = M.eval_binds(M.CARRY_HEADER_LOCALS .. statement .. "\n", "carried.lua", true)
    if r.error then return false, r.error end
    if #r.binds ~= 1 then return false, "it makes " .. #r.binds .. " binds on its own" end
    local c = r.binds[1]
    if M.chord_key(c.chord) ~= M.chord_key(b.chord) then
        return false, "outside your binds.lua it would be " .. c.chord .. " instead of " .. b.chord
    end
    if c.sigkey ~= b.sigkey then return false, "outside your binds.lua it would do something else" end
    return true
end

local function short_why(msg)
    msg = tostring(msg):gsub("^[^:]*:%d+: ", "")
    local name = msg:match("global '([%w_]+)'") or msg:match("field '([%w_]+)'") or msg:match("local '([%w_]+)'")
    if name then return "uses `" .. name .. "`, which only your binds.lua defines" end
    return msg
end

-- What a person changed in their binds.lua, against the shipped file they started from.
--   their_text   their file
--   baselines    the decoded shortcut-baselines.json
--   start_sha    sha256 of the shipped file they started from (the install manifest's record)
-- Returns { baseline, unchanged, changed = {{slot, from, to, line}}, removed = {{slot, chord}},
--           replaced = {{slot, chord, line}}, carried = {{line, text, chord}}, left = {{line, text, why}}, error }
-- Never drops a line silently: everything that is neither unchanged, nor turned into an override, nor carried, is in
-- `left` with the reason.
function M.carry_binds(their_text, baselines, start_sha)
    local rep = { unchanged = 0, changed = {}, removed = {}, replaced = {}, carried = {}, left = {}, error = nil }
    local base = find_baseline(baselines, start_sha)
    if not base then
        rep.error = "BrOS does not know which version of binds.lua this file started from"
        rep.left[1] = { line = 0, text = "(the whole file)", why = rep.error }
        return rep
    end
    rep.baseline = base.name
    local r = M.eval_binds(their_text, "binds.lua")
    if r.error then
        rep.error = "the file stops with an error: " .. r.error
        rep.left[1] = { line = 0, text = "(the whole file)", why = rep.error }
        return rep
    end
    local lines = split_lines(their_text)

    -- pair their binds with the baseline's, by signature; same key first, then in order
    local want = {} -- sigkey -> list of baseline binds (with .used)
    for i, b in ipairs(base.binds) do
        local k = M.signature_key(b.sig)
        want[k] = want[k] or {}
        table.insert(want[k], { i = i, b = b })
    end
    local theirs = r.binds
    local match = {} -- their index -> baseline entry
    for ti, t in ipairs(theirs) do
        for _, w in ipairs(want[t.sigkey or ""] or {}) do
            if not w.used and M.chord_key(w.b.chord) == M.chord_key(t.chord) then
                w.used, match[ti] = true, w
                break
            end
        end
    end
    for ti, t in ipairs(theirs) do
        if not match[ti] then
            for _, w in ipairs(want[t.sigkey or ""] or {}) do
                if not w.used then w.used, match[ti] = true, w break end
            end
        end
    end

    local covered = {} -- lines that belong to a bind statement of theirs
    for _, t in ipairs(theirs) do
        if t.first then for l = t.first, t.last do covered[l] = true end
        elseif t.line then covered[t.line] = true end
    end

    -- baseline binds with no partner: removed, unless a bind of theirs now sits on that key (replaced)
    local unmatched_their_on = {}
    for ti, t in ipairs(theirs) do
        if not match[ti] then
            local k = M.chord_key(t.chord) .. "|" .. tostring(t.submap)
            unmatched_their_on[k] = unmatched_their_on[k] or {}
            table.insert(unmatched_their_on[k], ti)
        end
    end
    local replaced_by = {} -- their index -> baseline bind it replaced
    for _, list in pairs(want) do
        for _, w in ipairs(list) do
            if not w.used then
                local on = unmatched_their_on[M.chord_key(w.b.chord) .. "|nil"]
                if on and #on > 0 then
                    local ti = table.remove(on, 1)
                    replaced_by[ti] = w.b
                else
                    rep.removed[#rep.removed + 1] = { slot = w.b.slot, chord = w.b.chord, i = w.i }
                end
            end
        end
    end
    table.sort(rep.removed, function(a, b) return a.i < b.i end)
    for _, x in ipairs(rep.removed) do x.i = nil end

    for ti, t in ipairs(theirs) do
        local w = match[ti]
        if w then
            if M.chord_key(w.b.chord) == M.chord_key(t.chord) then
                rep.unchanged = rep.unchanged + 1
            else
                rep.changed[#rep.changed + 1] = { slot = w.b.slot, from = w.b.chord, to = t.chord, line = t.line }
            end
        else
            local statement = t.first and table.concat({ table.unpack(lines, t.first, t.last) }, "\n") or nil
            local display = statement or (t.line and lines[t.line]) or ("a bind on " .. t.chord)
            local why
            if t.submap then
                why = "it is part of a submap"
            elseif t.dispatcher_kind == "function" then
                why = "it runs a Lua function of yours"
            elseif not statement then
                why = "it is not a plain hl.bind(...) line"
            elseif (t.repeats or 1) > 1 then
                why = "it is made by a loop"
            else
                local ok, err = stands_alone(statement, t)
                if not ok then why = short_why(err) end
            end
            local rb = replaced_by[ti]
            if why then
                if rb then why = why .. "; the shipped " .. rb.slot .. " is back on " .. rb.chord end
                rep.left[#rep.left + 1] = { line = t.line or 0, text = display, why = why }
            else
                rep.carried[#rep.carried + 1] = { line = t.line, text = statement, chord = t.chord }
                if rb then rep.replaced[#rep.replaced + 1] = { slot = rb.slot, chord = rb.chord, line = t.line } end
            end
        end
    end

    -- lines that are not binds and not lines of any shipped binds.lua
    local known = {}
    for _, b in ipairs(baselines.baselines or {}) do for _, h in ipairs(b.lines or {}) do known[h] = true end end
    local code = M.code_lines(their_text)
    local nums = {}
    for n in pairs(code) do nums[#nums + 1] = n end
    table.sort(nums)
    for _, n in ipairs(nums) do
        if not covered[n] and not known[M.sha256(code[n])] then
            rep.left[#rep.left + 1] = { line = n, text = lines[n], why = "not a shortcut; BrOS cannot carry it over" }
        end
    end
    for _, u in ipairs(r.unbinds) do
        if u.line and covered[u.line] == nil and known[M.sha256(code[u.line] or "")] then
            -- a shipped line that unbinds (none ship today): still listed, never dropped
            rep.left[#rep.left + 1] = { line = u.line, text = lines[u.line], why = "an unbind BrOS cannot carry over" }
        end
    end
    table.sort(rep.left, function(a, b) return (a.line or 0) < (b.line or 0) end)
    return rep
end

-- The text of local/carried-from-binds.lua.
function M.carried_file_text(carried, original)
    local out = {
        "-- Carried over from your edited binds.lua when BrOS moved to shortcuts saved by name.",
        "-- Your whole original is kept at: " .. tostring(original),
        "-- These lines are yours: edit or delete them like any file in local/.",
        "",
    }
    out[#out + 1] = (M.CARRY_HEADER_LOCALS:gsub("\n$", ""))
    out[#out + 1] = ""
    for _, c in ipairs(carried) do
        out[#out + 1] = "-- from binds.lua line " .. tostring(c.line)
        out[#out + 1] = c.text
    end
    return table.concat(out, "\n") .. "\n"
end

---------------------------------------------------------------------------
-- Planning the person's new file (the install hook's upgrade; `bro shortcuts old|new`)
---------------------------------------------------------------------------

-- Merge a carry report's changed and removed lists into a format 2 table. A change the person already saved for the
-- same slot wins (listed in `kept_yours`).
function M.merge_carry(data, carry)
    local merged, kept_yours = {}, {}
    data.actions = data.actions or {}
    local function put(slot, value, what)
        local have = data.actions[slot]
        if have ~= nil then
            local same = type(have) == "table" and have.keys == value.keys and have.disabled == value.disabled
            if not same then kept_yours[#kept_yours + 1] = { slot = slot, yours = deep_copy(have), from_binds = what } end
            return
        end
        data.actions[slot] = value
        merged[#merged + 1] = { slot = slot, set = deep_copy(value) }
    end
    for _, c in ipairs(type(carry) == "table" and carry.changed or {}) do put(c.slot, { keys = c.to }, "moved to " .. c.to) end
    for _, c in ipairs(type(carry) == "table" and carry.removed or {}) do put(c.slot, { disabled = true }, "deleted") end
    return merged, kept_yours
end

M.OVERRIDES_HEADER = "-- Shortcut changes made in the Shortcuts overlay (SUPER + /).\n"
    .. "-- Safe to edit or delete; deleting this file restores every original shortcut.\n"

-- Read the person's overrides text as format 2 (converting format 1 in memory). Returns data, info or nil, error.
function M.read_overrides(text, classic, installed)
    local info = { format = 2, notes = {} }
    if text == nil then
        info.format = 0
        return { version = 2, actions = {}, chords = {}, added = {}, gestures = {}, history = {} }, info
    end
    local data, err = M.load_person_file(text)
    if not data then return nil, err end
    if data.version == nil then
        info.format = 1
        local ok, out, notes = pcall(M.convert_v1, data, classic, installed)
        if not ok then return nil, "cannot convert format 1: " .. tostring(out) end
        data, info.notes = out, notes
    elseif data.version ~= 2 then
        return nil, "format " .. tostring(data.version) .. " is newer than this release knows"
    end
    for _, k in ipairs({ "actions", "chords", "added", "gestures", "history" }) do
        if type(data[k]) ~= "table" then data[k] = {} end
    end
    if type(data.edition) ~= "number" then data.edition = nil end
    return data, info
end

---------------------------------------------------------------------------
-- Command line
---------------------------------------------------------------------------

local function read_all(path)
    local f, e = io.open(path, "rb")
    if not f then return nil, e end
    local t = f:read("a")
    f:close()
    return t
end

local function write_all(path, text)
    local f, e = io.open(path, "wb")
    if not f then return nil, e end
    local ok, werr = f:write(text)
    local closed, cerr = f:close()
    if not ok or not closed then return nil, werr or cerr end
    return true
end

local function read_json(path, what)
    local text, e = read_all(path)
    if not text then return nil, "cannot read " .. what .. ": " .. tostring(e) end
    local doc, je = M.json_decode(text)
    if doc == nil then return nil, "cannot read " .. what .. ": " .. tostring(je) end
    return doc
end

local function components_set(csv)
    local installed = {}
    for c in tostring(csv or ""):gmatch("[^,%s]+") do installed[c] = true end
    return installed
end

local USAGE = [[
usage: shortcut_migrate.lua convert IN OUT CLASSIC_JSON COMPONENTS_CSV
       shortcut_migrate.lua carry-binds THEIRS BASELINES_JSON START_SHA256 OUT_JSON
       shortcut_migrate.lua plan key=value...   (overrides= classic= components= carry= edition= history= out= report=)
       shortcut_migrate.lua dump OVERRIDES CLASSIC_JSON COMPONENTS_CSV
       shortcut_migrate.lua sha256 FILE
]]

local function fail(code, msg) io.stderr:write(msg .. "\n") return code end

-- plan: the person's next shortcuts-overrides.lua. Reads (never writes) their file; writes `out` and `report`.
--   overrides=PATH   their file (absent: a new file)       classic=PATH     shortcut-classic.json
--   components=CSV   installed components                  carry=PATH       a carry-binds report (optional)
--   edition=N        the edition the file says afterwards   history=PATH     JSON list of history entries to append
--   out=PATH         the new file                           report=PATH      what was done, as JSON
local function cli_plan(argv)
    local a = {}
    for i = 2, #argv do
        local k, v = argv[i]:match("^([%w_]+)=(.*)$")
        if not k then return fail(2, "plan: bad argument " .. argv[i]) end
        a[k] = v
    end
    if not a.classic or not a.out or not a.report then return fail(2, USAGE) end
    local classic, ce = read_json(a.classic, "the classic table")
    if not classic then return fail(1, ce) end
    local text
    if a.overrides and a.overrides ~= "" then text = read_all(a.overrides) end
    local data, info = M.read_overrides(text, classic, components_set(a.components))
    if not data then return fail(4, "your shortcuts-overrides.lua cannot be read: " .. tostring(info)) end
    local report = { format_from = info.format, notes = info.notes, edition_from = data.edition }
    if a.carry and a.carry ~= "" then
        local carry, e = read_json(a.carry, "the carry report")
        if not carry then return fail(1, e) end
        report.merged, report.kept_yours = M.merge_carry(data, carry)
    end
    if a.edition and a.edition ~= "" then data.edition = math.tointeger(tonumber(a.edition)) end
    if data.edition == nil then data.edition = 1 end
    if a.history and a.history ~= "" then
        local h, e = read_json(a.history, "the history entries")
        if not h then return fail(1, e) end
        for _, entry in ipairs(h) do table.insert(data.history, entry) end
    end
    report.edition_to = data.edition
    data.version = 2
    local header = M.OVERRIDES_HEADER
    if info.format == 1 then
        header = header .. "-- Converted from format 1 (shortcuts were saved against their keys; now against what they do).\n"
    end
    local ok, werr = write_all(a.out, M.render_v2(data, header))
    if not ok then return fail(1, "cannot write " .. a.out .. ": " .. tostring(werr)) end
    ok, werr = write_all(a.report, M.json_encode(report) .. "\n")
    if not ok then return fail(1, "cannot write " .. a.report .. ": " .. tostring(werr)) end
    return 0
end

local function cli(argv)
    local cmd = argv[1]
    if cmd == "convert" and #argv >= 5 then
        local text, e1 = read_all(argv[2])
        if not text then return fail(1, "cannot read " .. tostring(e1)) end
        local data, e2 = M.load_person_file(text)
        if not data then return fail(1, "cannot read the overrides file: " .. tostring(e2)) end
        if data.version ~= nil then return fail(3, "already format " .. tostring(data.version) .. "; nothing converted") end
        local classic, e3 = read_json(argv[4], "the classic table")
        if not classic then return fail(1, e3) end
        local out, notes = M.convert_v1(data, classic, components_set(argv[5]))
        local header = M.OVERRIDES_HEADER
            .. "-- Converted from format 1 (shortcuts were saved against their keys; now against what they do).\n"
        local ok, e5 = write_all(argv[3], M.render_v2(out, header))
        if not ok then return fail(1, "cannot write " .. tostring(e5)) end
        for _, n in ipairs(notes) do io.stdout:write(n .. "\n") end
        return 0
    elseif cmd == "carry-binds" and #argv >= 5 then
        local text, e1 = read_all(argv[2])
        if not text then return fail(1, "cannot read " .. tostring(e1)) end
        local baselines, e2 = read_json(argv[3], "the shipped baselines")
        if not baselines then return fail(1, e2) end
        local rep = M.carry_binds(text, baselines, argv[4])
        local ok, e3 = write_all(argv[5], M.json_encode(rep) .. "\n")
        if not ok then return fail(1, "cannot write " .. tostring(e3)) end
        return 0
    elseif cmd == "carried-file" and #argv >= 4 then
        -- carried-file CARRY_JSON ORIGINAL_PATH OUT: the text of local/carried-from-binds.lua
        local carry, e1 = read_json(argv[2], "the carry report")
        if not carry then return fail(1, e1) end
        local ok, e2 = write_all(argv[4], M.carried_file_text(carry.carried or {}, argv[3]))
        if not ok then return fail(1, "cannot write " .. tostring(e2)) end
        return 0
    elseif cmd == "plan" then
        return cli_plan(argv)
    elseif cmd == "dump" and #argv >= 4 then
        local text = read_all(argv[2])
        local classic, ce = read_json(argv[3], "the classic table")
        if not classic then return fail(1, ce) end
        local data, info = M.read_overrides(text, classic, components_set(argv[4]))
        if not data then
            io.stdout:write(M.json_encode({ error = tostring(info) }) .. "\n")
            return 4
        end
        local added = {}
        for _, item in ipairs(data.added) do
            if type(item) == "table" then
                added[#added + 1] = { kind = item.kind, keys = item.keys, name = item.name, action = item.action,
                    command = item.command }
            end
        end
        io.stdout:write(M.json_encode({ format = info.format, edition = data.edition, actions = data.actions,
            chords = data.chords, added = added, history = data.history, notes = info.notes }) .. "\n")
        return 0
    elseif cmd == "sha256" and #argv >= 2 then
        local text, e = read_all(argv[2])
        if not text then return fail(1, "cannot read " .. tostring(e)) end
        io.stdout:write(M.sha256(text) .. "\n")
        return 0
    end
    return fail(2, USAGE)
end

if arg and type(arg[0]) == "string" and arg[0]:match("shortcut_migrate%.lua$") then
    os.exit(cli(arg))
end

return M
