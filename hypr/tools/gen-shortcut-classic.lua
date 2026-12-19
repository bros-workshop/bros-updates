-- Builds hypr/config/shortcut-classic.json: the frozen "classic" (edition 1) shortcut map. Never edit that file by
-- hand; change a bind file and regenerate.
--
-- REGENERATE (from the repository root, with plain Lua 5.4; no compositor, no HOME needed):
--
--     lua5.4 hypr/tools/gen-shortcut-classic.lua            writes hypr/config/shortcut-classic.json
--     lua5.4 hypr/tools/gen-shortcut-classic.lua --check    exits 1 if the file on disk is not what this prints
--
-- It also keeps hypr/config/shortcut-baselines.json: every binds.lua BrOS has shipped, as hashes and signatures
-- (never as text), so a hand-edited copy is compared with the file its owner started from (Spec C). Entries are
-- frozen history. A run adds the current hypr/config/binds.lua when its sha256 is not listed yet (an entry for an
-- unreleased edit may be deleted by hand); --check fails when it is missing. Add a shipped file from git with
--     git show 'REV:hypr/config/binds.lua' >FILE    (run git from bash: zsh reads "$rev:..." as a modifier)
--     lua5.4 hypr/tools/gen-shortcut-classic.lua [--releases "v2026.12.1,v2026.12.2"] --baseline NAME=FILE ...
--
-- What it does: loads the shipped bind files under a stub `hl` (hypr/tools/shortcut_stub.lua):
--   * hypr/config/binds.lua, the panic keys and the extra workspace keys of hypr/hyprbro.lua (up to 10 workspaces),
--   * every component's Hyprland fragment, in the loader's order (kickflip, fluid, topshelf, bouncer, zone,
--     peaceout, lingo): the .lua files directly, or the Lua text inside the install hook's heredoc.
-- Every shipped bind must name its action; the first bind of a slot fixes its classic chord, source file and
-- signature (the dispatcher name and arguments, or the normalized text of a Lua function).
--
-- It also works out the LEGACY IDS: the ids the format 1 registry gave each bind, which the format 1 -> 2 conversion
-- maps back to slots. The format 1 registry named a bind by its normalized keys and numbered a second bind of the
-- same keys " #2". The components differed in how they took a base key over:
--     kickflip, topshelf, lingo   swapped the base entry's action in place: no new entry, so no " #2" (topshelf
--                                 and lingo made one anyway, as " #2", when the base row was turned off:
--                                 recorded with needs_disabled)
--     bouncer, peaceout           called hl.unbind and hl.bind: the registry saw a second bind, " #2", and the
--                                 base row became stale (recorded as `stale`: it ran nothing)
--     fluid, zone                 only bind keys the base config has no entry for
-- (checked against the format 1 registry code; the condition each id needs is found by running every combination
-- of the seven components, so it is exact rather than guessed).

local G = {}

-- how each component's fragment took keys over in the format 1 registry
-- (topshelf and lingo fell back to unbind + bind, and so to a " #2" row, when the person had turned the base row off)
local OLD_MODE = { kickflip = "in_place", topshelf = "in_place_unless_disabled", lingo = "in_place_unless_disabled" }

-- loader order: order number from the install hook (bro_fragment N name), then file name
local COMPONENTS = {
    { name = "fluid",    order = 45, kind = "heredoc", file = "fluid/hooks/install" },
    { name = "kickflip", order = 50, kind = "file", file = "kickflip/lua/window-binds.lua", hook = "kickflip/hooks/install" },
    { name = "topshelf", order = 60, kind = "file", file = "topshelf/hyprland/topshelf.lua" },
    { name = "bouncer",  order = 60, kind = "file", file = "bouncer/hypr/60-bouncer.lua",
      subs = { ["@BRO@"] = "/stub/bin/bro", ["@BOUNCER@"] = "/stub/bin/bouncer" } },
    { name = "zone",     order = 62, kind = "heredoc", file = "zone/hooks/install" },
    { name = "peaceout", order = 63, kind = "heredoc", file = "peaceout/hooks/install" },
    { name = "lingo",    order = 70, kind = "file", file = "lingo/hypr/70-lingo.lua", subs = { ["@TERMCMD@"] = "kitty" } },
}
table.sort(COMPONENTS, function(a, b)
    if a.order ~= b.order then return a.order < b.order end
    return a.name < b.name
end)
-- the fragment file name the installer writes (core/lib/hooks.sh bro_fragment): <order>-<name>.lua
local function fragment_file(c) return string.format("%d-%s.lua", c.order, c.name) end

local REGEN = "lua5.4 hypr/tools/gen-shortcut-classic.lua"

local function read_file(path)
    local f = assert(io.open(path, "rb"))
    local t = f:read("a")
    f:close()
    return t
end

---------------------------------------------------------------------------
-- Getting the Lua text of each fragment
---------------------------------------------------------------------------

-- The text a bro_fragment heredoc writes: from the line after `bro_fragment N name <<WORD` to the line WORD.
local function heredoc_text(root, c)
    local text = read_file(root .. "/" .. c.file)
    local lines, collecting, word, out = {}, false, nil, {}
    for line in (text .. "\n"):gmatch("(.-)\n") do lines[#lines + 1] = line end
    for _, line in ipairs(lines) do
        if collecting then
            if line == word then collecting = false break end
            out[#out + 1] = line
        else
            local w = line:match("^%s*bro_fragment%s+%d+%s+" .. c.name .. "%s+<<%-?%s*(%w+)%s*$")
            if w then collecting, word = true, w end
        end
    end
    assert(#out > 0 and not collecting, c.file .. ": no complete `bro_fragment ... " .. c.name .. " <<` block found")
    local body = table.concat(out, "\n")
    -- the shell expands these in an unquoted heredoc
    body = body:gsub("%$lib", "/stub/lib/" .. c.name):gsub("%$HYPRBRO_ROOT", "/stub/root"):gsub("\\%$", "$")
    local left = body:match("%$[%a_{(]")
    if left then error(c.file .. ": the fragment uses a shell expansion this generator does not know (" .. left .. ")", 0) end
    return body
end

local function fragment_text(root, c)
    if c.kind == "heredoc" then return heredoc_text(root, c) end
    local text = read_file(root .. "/" .. c.file)
    if c.hook then
        -- Kickflip's hook writes the bind file into its fragment verbatim; make sure it still does
        assert(read_file(root .. "/" .. c.hook):find('$(cat "$here/lua/window-binds.lua")', 1, true),
            c.hook .. " no longer embeds lua/window-binds.lua")
    end
    for from, to in pairs(c.subs or {}) do
        text = text:gsub(from, function() return to end)
    end
    return text
end

---------------------------------------------------------------------------
-- Running the shipped files under the stub
---------------------------------------------------------------------------

-- Environment the shipped files see: nothing from the real machine.
local FIXED_ENV = { HOME = "/nonexistent-home" }

local function run_chunk(chunk, name)
    local ok, err = pcall(chunk)
    if not ok then error(name .. ": " .. tostring(err), 0) end
end

-- Returns events: a list of { component, source, kind = "bind"|"unbind", keys, dispatcher, opts }.
local function record(root, M)
    local Stub = dofile(root .. "/hypr/tools/shortcut_stub.lua")
    local hl = Stub.new()
    Stub.set_globals()
    local real_getenv = os.getenv
    os.getenv = function(k) return FIXED_ENV[k] end
    -- shipped fragments call hl.unbind only when no registry replaces by slot; this stands in for the new one
    HyprShortcuts = { replaces_slots = true }
    local tagged_events = {}
    local current = { name = "base", source = "hypr/config/binds.lua" }
    local raw_bind, raw_unbind = hl.bind, hl.unbind
    hl.bind = function(keys, dispatcher, opts)
        tagged_events[#tagged_events + 1] = { component = current.name, source = current.source, kind = "bind",
            keys = keys, dispatcher = dispatcher, opts = opts or {} }
        return raw_bind(keys, dispatcher, opts)
    end
    hl.unbind = function(keys)
        tagged_events[#tagged_events + 1] = { component = current.name, source = current.source, kind = "unbind", keys = keys }
        return raw_unbind(keys)
    end

    local ok, err = pcall(function()
        -- base config
        current = { name = "base", source = "hypr/config/binds.lua" }
        run_chunk(assert(loadfile(root .. "/hypr/config/binds.lua")), "binds.lua")

        -- the loader: panic keys, then the keys it adds for more than three workspaces
        current = { name = "base", source = "hypr/hyprbro.lua" }
        HYPRBRO_NO_AUTORUN = true
        local L = dofile(root .. "/hypr/hyprbro.lua")
        local p = L.paths({ home = FIXED_ENV.HOME })
        hl.__shortcuts_raw = {} -- the loader names the actions only when a registry is present
        L.bind_keys(p, hl)
        L.workspace_binds(hl, 3, 10)
        hl.__shortcuts_raw = nil

        -- components, in the loader's order
        for _, c in ipairs(COMPONENTS) do
            current = { name = c.name, source = c.file }
            local text = fragment_text(root, c)
            local chunk = assert(load(text, "@" .. root .. "/" .. c.file, "t"))
            run_chunk(chunk, c.file)
        end
    end)
    os.getenv = real_getenv
    HyprShortcuts = nil
    HYPRBRO_NO_AUTORUN = nil
    if not ok then error(err, 0) end
    return tagged_events
end

---------------------------------------------------------------------------
-- Signatures
---------------------------------------------------------------------------

-- One recipe for what a bind does, shared with the carrying of a hand-edited binds.lua: shortcut_migrate.lua's
-- M.signature (the dispatcher name and arguments, or the whitespace-collapsed text of a Lua function).
local SIGNATURE_M
local function signature(dispatcher) return SIGNATURE_M.signature(dispatcher) end

---------------------------------------------------------------------------
-- Legacy ids: replay the format 1 registry's naming for one set of installed components
---------------------------------------------------------------------------

local function legacy_ids_for(events, installed, M)
    local by_id, dups, ids = {}, {}, {}
    local function skip(c) return c ~= "base" and not installed[c] end
    for _, ev in ipairs(events) do
        if ev.kind == "bind" and not skip(ev.component) then
            local chord = M.normalize(ev.keys)
            local lower = chord:lower()
            local slot = ev.slot_id
            if OLD_MODE[ev.component] and by_id[lower] then
                -- the format 1 loaders swapped the existing entry's action: no new entry
            else
                local id = chord
                if by_id[lower] then
                    dups[lower] = (dups[lower] or 1) + 1
                    id = chord .. " #" .. dups[lower]
                end
                by_id[lower] = true
                ids[slot] = ids[slot] or {}
                ids[slot][#ids[slot] + 1] = id
            end
        end
    end
    return ids
end

---------------------------------------------------------------------------
-- JSON out (small, ordered, one slot per block)
---------------------------------------------------------------------------

local function jstr(s)
    return '"' .. s:gsub('[%c"\\]', function(c)
        local map = { ['"'] = '\\"', ["\\"] = "\\\\", ["\n"] = "\\n", ["\r"] = "\\r", ["\t"] = "\\t" }
        return map[c] or string.format("\\u%04x", c:byte())
    end) .. '"'
end

-- Compact JSON with sorted keys, for nested values.
local function jcompact(v)
    local t = type(v)
    if t == "string" then return jstr(v)
    elseif t == "boolean" then return tostring(v)
    elseif t == "number" then
        if math.type(v) == "integer" then return string.format("%d", v) end
        return string.format("%.14g", v)
    elseif t == "table" then
        local n = #v
        local parts = {}
        if n > 0 or next(v) == nil then
            for i = 1, n do parts[i] = jcompact(v[i]) end
            return "[" .. table.concat(parts, ", ") .. "]"
        end
        local keys = {}
        for k in pairs(v) do keys[#keys + 1] = k end
        table.sort(keys)
        for _, k in ipairs(keys) do parts[#parts + 1] = jstr(k) .. ": " .. jcompact(v[k]) end
        return "{" .. table.concat(parts, ", ") .. "}"
    end
    error("cannot write " .. t)
end

---------------------------------------------------------------------------
-- The build
---------------------------------------------------------------------------

-- Returns the text of shortcut-classic.json.
function G.build(root)
    local M = dofile(root .. "/hypr/config/shortcut_migrate.lua")
    SIGNATURE_M = M
    -- A new action may reuse an old chord. It never owned that key in format 1,
    -- so it must not participate in the slot list or legacy duplicate numbering.
    local events = {}
    for _, ev in ipairs(record(root, M)) do
        if ev.kind ~= "bind" or not ev.opts.since or ev.opts.since <= 1 then
            events[#events + 1] = ev
        end
    end

    -- slots in order of first bind
    local slots, by_slot = {}, {}
    for _, ev in ipairs(events) do
        if ev.kind == "unbind" then
            error(ev.source .. ": shipped code calls hl.unbind(" .. tostring(ev.keys) .. "); bind the action again instead")
        end
        local action = ev.opts.action
        if type(action) ~= "string" or action == "" then
            error(ev.source .. ": a shipped bind on " .. tostring(ev.keys) .. " has no action")
        end
        ev.slot_id = ev.opts.slot and (action .. "#" .. ev.opts.slot) or action
        local chord = M.normalize(ev.keys)
        local s = by_slot[ev.slot_id]
        if not s then
            s = { slot = ev.slot_id, action = action, chord = chord, component = ev.component, source = ev.source,
                  signature = signature(ev.dispatcher), replaced_by = {} }
            by_slot[ev.slot_id] = s
            slots[#slots + 1] = s
        else
            if M.chord_key(chord) ~= M.chord_key(s.chord) then
                error(ev.source .. ": " .. ev.slot_id .. " is bound on " .. chord .. " but " .. s.source .. " binds it on " .. s.chord)
            end
            if ev.component ~= s.component then
                local seen = false
                for _, c in ipairs(s.replaced_by) do if c == ev.component then seen = true end end
                if not seen then s.replaced_by[#s.replaced_by + 1] = ev.component end
            end
        end
    end

    -- legacy ids: run every combination of the components
    local n = #COMPONENTS
    local produced = {} -- slot -> id -> { masks }
    for mask = 0, (1 << n) - 1 do
        local installed = {}
        for i, c in ipairs(COMPONENTS) do if mask & (1 << (i - 1)) ~= 0 then installed[c.name] = true end end
        for slot, list in pairs(legacy_ids_for(events, installed, M)) do
            produced[slot] = produced[slot] or {}
            for _, id in ipairs(list) do
                produced[slot][id] = produced[slot][id] or {}
                table.insert(produced[slot][id], mask)
            end
        end
    end
    for _, s in ipairs(slots) do
        s.legacy_ids = {}
        local ids = {}
        for id in pairs(produced[s.slot] or {}) do ids[#ids + 1] = id end
        table.sort(ids)
        for _, id in ipairs(ids) do
            local masks = produced[s.slot][id]
            local need = (1 << n) - 1
            for _, m in ipairs(masks) do need = need & m end
            -- exact: produced in every combination that has the `need` components, and in no other
            local expect = 1 << (n - (function() local c = 0 for i = 0, n - 1 do if need & (1 << i) ~= 0 then c = c + 1 end end return c end)())
            if #masks ~= expect then
                error("legacy id '" .. id .. "' of " .. s.slot .. " does not depend on a fixed set of components")
            end
            local when = {}
            for i, c in ipairs(COMPONENTS) do if need & (1 << (i - 1)) ~= 0 then when[#when + 1] = c.name end end
            table.sort(when)
            s.legacy_ids[#s.legacy_ids + 1] = { id = id, when = when }
        end
        -- a " #2" row made by a take-over leaves the base row stale
        local have = {}
        for _, l in ipairs(s.legacy_ids) do have[l.id] = true end
        for _, l in ipairs(s.legacy_ids) do
            local base = l.id:match("^(.*) #%d+$")
            if base and have[base] then l.stale = base end
        end
        -- Lingo and Top Shelf: a " #2" row that existed only when the base row had been turned off
        for _, comp in ipairs(s.replaced_by) do
            if OLD_MODE[comp] == "in_place_unless_disabled" then
                local id = s.chord .. " #2"
                assert(not have[id], "legacy id " .. id .. " is taken")
                s.legacy_ids[#s.legacy_ids + 1] = { id = id, when = { comp }, stale = s.chord, needs_disabled = true }
            end
        end
        table.sort(s.legacy_ids, function(a, b)
            if #a.when ~= #b.when then return #a.when < #b.when end
            return a.id < b.id
        end)
    end

    -- write
    local out = {}
    local function line(s) out[#out + 1] = s end
    line("{")
    line('  "format": 1,')
    line('  "edition": 1,')
    line('  "name": "classic",')
    line('  "generated_by": ' .. jstr("Generated file; do not edit. Regenerate from the repository root with: " .. REGEN)
        .. ",")
    local comps = {}
    for _, c in ipairs(COMPONENTS) do comps[#comps + 1] = '    ' .. jstr(c.name) .. ": " .. jstr(fragment_file(c)) end
    table.sort(comps)
    line('  "components": {')
    line(table.concat(comps, ",\n"))
    line("  },")
    line('  "slots": [')
    for i, s in ipairs(slots) do
        local legacy = {}
        for _, l in ipairs(s.legacy_ids) do
            legacy[#legacy + 1] = { id = l.id, when = l.when, stale = l.stale, needs_disabled = l.needs_disabled }
        end
        local lines = {
            '"slot": ' .. jstr(s.slot),
            '"action": ' .. jstr(s.action),
            '"chord": ' .. jstr(s.chord),
            '"component": ' .. jstr(s.component),
            '"source": ' .. jstr(s.source),
        }
        if #s.replaced_by > 0 then lines[#lines + 1] = '"replaced_by": ' .. jcompact(s.replaced_by) end
        lines[#lines + 1] = '"legacy_ids": ' .. jcompact(legacy)
        lines[#lines + 1] = '"signature": ' .. jcompact(s.signature)
        line("    {")
        for j, l in ipairs(lines) do line("      " .. l .. (j < #lines and "," or "")) end
        line("    }" .. (i < #slots and "," or ""))
    end
    line("  ]")
    line("}")
    return table.concat(out, "\n") .. "\n"
end

G.COMPONENTS = COMPONENTS
G.fragment_text = fragment_text
G.heredoc_text = heredoc_text

---------------------------------------------------------------------------
-- Command line
---------------------------------------------------------------------------

---------------------------------------------------------------------------
-- Baselines (shortcut-baselines.json)
---------------------------------------------------------------------------

local BASELINES_NOTE = "Every binds.lua BrOS has shipped, as sha256 values and bind signatures (never text). A hand-edited "
    .. "binds.lua is compared with the one its owner started from (the install manifest records its sha256). Frozen "
    .. "history: add entries, never change one. Maintained by hypr/tools/gen-shortcut-classic.lua."

local function read_baselines(path)
    local f = io.open(path, "rb")
    if not f then return { format = 1, baselines = {} } end
    local text = f:read("a")
    f:close()
    local M = dofile((path:match("^(.*)/hypr/config/[^/]*$") or ".") .. "/hypr/config/shortcut_migrate.lua")
    local doc = assert(M.json_decode(text), path .. " is not JSON")
    doc.baselines = doc.baselines or {}
    return doc
end

function G.render_baselines(doc)
    local out = { "{", '  "format": 1,', '  "note": ' .. jstr(BASELINES_NOTE) .. ",", '  "baselines": [' }
    for i, b in ipairs(doc.baselines) do
        out[#out + 1] = "    {"
        out[#out + 1] = '      "name": ' .. jstr(b.name) .. ","
        out[#out + 1] = '      "releases": ' .. jcompact(b.releases or {}) .. ","
        out[#out + 1] = '      "sha256": ' .. jstr(b.sha256) .. ","
        out[#out + 1] = '      "binds": ['
        for j, x in ipairs(b.binds) do
            out[#out + 1] = "        " .. jcompact({ chord = x.chord, slot = x.slot, sig = x.sig }) .. (j < #b.binds and "," or "")
        end
        out[#out + 1] = "      ],"
        out[#out + 1] = '      "lines": ['
        for j, h in ipairs(b.lines) do out[#out + 1] = "        " .. jstr(h) .. (j < #b.lines and "," or "") end
        out[#out + 1] = "      ]"
        out[#out + 1] = "    }" .. (i < #doc.baselines and "," or "")
    end
    out[#out + 1] = "  ]"
    out[#out + 1] = "}"
    return table.concat(out, "\n") .. "\n"
end

-- The entry for one binds.lua text, checked against the classic map.
function G.baseline(root, name, text, releases, classic_text)
    local M = dofile(root .. "/hypr/config/shortcut_migrate.lua")
    local classic = assert(M.json_decode(classic_text), "shortcut-classic.json is not JSON")
    local entry = M.baseline_from_text(text, name, classic)
    entry.releases = releases or {}
    return entry
end

local function add_or_keep(doc, entry)
    for _, b in ipairs(doc.baselines) do
        if b.sha256 == entry.sha256 then return false end
    end
    doc.baselines[#doc.baselines + 1] = entry
    return true
end

---------------------------------------------------------------------------
-- Command line
---------------------------------------------------------------------------

local function main(argv)
    local root, check, dest, adds, releases = nil, false, nil, {}, nil
    local i = 1
    while i <= #argv do
        if argv[i] == "--check" then check = true
        elseif argv[i] == "--root" then i = i + 1 root = argv[i]
        elseif argv[i] == "--baseline" then i = i + 1 adds[#adds + 1] = { spec = argv[i], releases = releases }
        elseif argv[i] == "--releases" then
            i = i + 1
            releases = {}
            for r in tostring(argv[i]):gmatch("[^,]+") do releases[#releases + 1] = r end
        else dest = argv[i] end
        i = i + 1
    end
    if not root then
        local script = arg[0]
        root = script:match("^(.*)/hypr/tools/[^/]*$") or (script:match("^hypr/tools/[^/]*$") and ".") or "."
    end
    dest = dest or (root .. "/hypr/config/shortcut-classic.json")
    local bdest = root .. "/hypr/config/shortcut-baselines.json"
    local text = G.build(root)
    local bdoc = read_baselines(bdest)
    local before = G.render_baselines(bdoc)
    local current = G.baseline(root, nil, read_file(root .. "/hypr/config/binds.lua"), {}, text)
    current.name = "binds.lua " .. current.sha256:sub(1, 12)
    if check then
        local f = io.open(dest, "rb")
        local have = f and f:read("a") or nil
        if f then f:close() end
        local bad = 0
        if have == text then print("shortcut-classic.json is up to date")
        else io.stderr:write("shortcut-classic.json is out of date; regenerate with: " .. REGEN .. "\n") bad = 1 end
        local listed
        for _, b in ipairs(bdoc.baselines) do if b.sha256 == current.sha256 then listed = b end end
        if not listed then
            io.stderr:write("shortcut-baselines.json does not list the current binds.lua; regenerate with: " .. REGEN .. "\n")
            bad = 1
        else
            local M = dofile(root .. "/hypr/config/shortcut_migrate.lua")
            if M.json_encode(listed.binds) ~= M.json_encode(current.binds) or M.json_encode(listed.lines) ~= M.json_encode(current.lines) then
                io.stderr:write("shortcut-baselines.json's entry for the current binds.lua does not match it\n")
                bad = 1
            else
                print("shortcut-baselines.json lists the current binds.lua")
            end
        end
        return bad
    end
    for _, add in ipairs(adds) do
        local name, file = add.spec:match("^([^=]+)=(.+)$")
        assert(name, "--baseline wants NAME=FILE")
        local entry = G.baseline(root, name, read_file(file), add.releases, text)
        if not add_or_keep(bdoc, entry) then print("already listed: " .. name .. " (" .. entry.sha256 .. ")") end
    end
    add_or_keep(bdoc, current)
    local f = assert(io.open(dest, "wb"))
    f:write(text)
    f:close()
    print("wrote " .. dest)
    local after = G.render_baselines(bdoc)
    if after ~= before then
        local bf = assert(io.open(bdest, "wb"))
        bf:write(after)
        bf:close()
        print("wrote " .. bdest)
    end
    return 0
end

if arg and type(arg[0]) == "string" and arg[0]:match("gen%-shortcut%-classic%.lua$") then
    os.exit(main(arg))
end

return G
