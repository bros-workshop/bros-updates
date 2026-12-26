-- Unit tests for the shortcut registry (hypr/config/shortcuts.lua), its migration module
-- (hypr/config/shortcut_migrate.lua) and the classic-map generator (hypr/tools/gen-shortcut-classic.lua).
-- Plain Lua with a stub `hl` (hypr/tools/shortcut_stub.lua): no compositor, nothing outside the temp folder.
-- Run through the test guard:
--     tools/testguard run bash core/test/run.sh shortcuts
-- (run.sh passes the repository and a private temp folder: lua5.4 t_shortcut_registry.lua <repo> <tmpdir>)
do -- test guard: docs/TEST-GUARD.md
    local sandbox = os.getenv("HYPRBRO_TEST_SANDBOX")
    if not sandbox or sandbox == "" then
        io.stderr:write("test guard: HYPRBRO_TEST_SANDBOX is not set; run this through tools/testguard run\n")
        os.exit(3)
    end
end

local REPO, TMP = arg[1], arg[2]
assert(REPO and TMP, "usage: t_shortcut_registry.lua <repo> <tmpdir>")
package.path = REPO .. "/hypr/?.lua;" .. package.path

local Stub = dofile(REPO .. "/hypr/tools/shortcut_stub.lua")
local G = dofile(REPO .. "/hypr/tools/gen-shortcut-classic.lua")
local M = dofile(REPO .. "/hypr/config/shortcut_migrate.lua")

local pass, fail = 0, 0
local function check(name, cond, extra)
    if cond then pass = pass + 1
    else fail = fail + 1 print("FAIL: " .. name .. (extra ~= nil and (" -- " .. tostring(extra)) or "")) end
end
local function eq(name, got, want) check(name, got == want, "got " .. tostring(got) .. ", wanted " .. tostring(want)) end

local function sh(cmd) assert(os.execute(cmd)) end
local function write(path, text)
    sh("mkdir -p '" .. path:match("^(.*)/[^/]*$") .. "'")
    local f = assert(io.open(path, "wb"))
    f:write(text)
    f:close()
end
local function read(path)
    local f = io.open(path, "rb")
    if not f then return nil end
    local t = f:read("a")
    f:close()
    return t
end

-- ---------------------------------------------------------------------------------------------- helpers

local case_n = 0
local function new_dir()
    case_n = case_n + 1
    local dir = TMP .. "/case" .. case_n
    sh("mkdir -p '" .. dir .. "'")
    return dir
end

-- A fresh Lua-side world: stub hl, registry loaded, paths pointed into a private folder.
--   opts.overrides   text of shortcuts-overrides.lua (format 1 or 2)
--   opts.editions    editions document as Lua text of JSON (a fixture); default: the shipped file
--   opts.classic     path of a classic.json (default: the shipped one)
--   opts.write       true: let the registry write conflicts.json (default: act as --verify-config)
local function boot(opts)
    opts = opts or {}
    HyprShortcuts = nil
    local dir = new_dir()
    local paths = {
        overrides = dir .. "/shortcuts-overrides.lua", state = dir .. "/state", hypr_dir = dir .. "/hypr",
        config_dir = REPO .. "/hypr/config", verify = not opts.write,
    }
    if opts.overrides then write(paths.overrides, opts.overrides) end
    if opts.editions then
        paths.editions = dir .. "/editions.json"
        write(paths.editions, opts.editions)
    end
    if opts.classic then paths.classic = opts.classic end
    -- fragment files that say which components are installed (the registry only looks at their names)
    for _, f in ipairs(opts.fragments or {}) do write(dir .. "/hypr/hyprbro/" .. f, "") end
    HyprShortcutsPaths = paths
    local hl = Stub.new()
    Stub.set_globals()
    dofile(REPO .. "/hypr/config/shortcuts.lua")
    return HyprShortcuts, hl, dir
end

local function load_base() dofile(REPO .. "/hypr/config/binds.lua") end

local function component(name)
    for _, c in ipairs(G.COMPONENTS) do
        if c.name == name then
            assert(load(G.fragment_text(REPO, c), "@" .. REPO .. "/" .. c.file))()
            return
        end
    end
    error("no component " .. name)
end

local function live_on(hl, keys, submap) return Stub.live_count(hl, keys, submap) end

do
    local S, hl = boot()
    load_base()
    S.apply_added()
    local shifted = "SUPER + SHIFT + slash"
    eq("Shift also opens Shortcuts", live_on(hl, shifted), 1)
    S.disable("shortcuts.overlay")
    eq("turning off Shortcuts drops Shift too", live_on(hl, shifted), 0)
    S.reset("shortcuts.overlay")
    local own = M.json_decode(S.add_app(shifted, "my-app", "My app"))
    eq("a personal key replaces the optional Shift press", live_on(hl, shifted), 1)
    S.set("shortcuts.overlay", "ALT + slash")
    eq("the personal key survives a remap", live_on(hl, shifted), 1)
    S.remove_added(own.uid)
    eq("a remapped overlay has no shifted fallback", live_on(hl, shifted), 0)
    S.reset("shortcuts.overlay")
    eq("reset brings back Shift", live_on(hl, shifted), 1)
    for _, keys in ipairs({ "SUPER + equal", "SUPER + SHIFT + equal" }) do
        eq("the + key of a US keyboard zooms in with " .. keys, live_on(hl, keys), 1)
        S.set("zoom.in", "ALT + Z")
        eq("a remapped zoom leaves " .. keys, live_on(hl, keys), 0)
        S.reset("zoom.in")
    end
end

local function has_error(S, needle)
    for _, e in ipairs(S.load_errors) do if e:find(needle, 1, true) then return true end end
    return false
end

-- a loader-owned file: a chunk that has a given path, so debug.getinfo reports it as the caller
local function run_as(path, code)
    write(path, code)
    local chunk = assert(loadfile(path))
    return chunk()
end

local function sorted_keys(t)
    local out = {}
    for k in pairs(t) do out[#out + 1] = k end
    table.sort(out)
    return out
end

-- an editions fixture: edition 2 with the given changes (a JSON text for the list)
local function editions_json(changes_json, extra)
    return '{"format":1,"editions":[{"edition":1,"name":"classic","changes":[]},'
        .. '{"edition":2,"name":"next","auto":true,' .. (extra or "") .. '"changes":' .. changes_json .. "}]}"
end

local function overrides_v2(edition, body)
    return "return {\n  version = 2,\n  edition = " .. edition .. ",\n" .. (body or "") .. "}\n"
end

-- ---------------------------------------------------------------------------------------------- 1. the shipped map

do
    local S, hl = boot({ overrides = overrides_v2(1) })
    load_base()
    HYPRBRO_NO_AUTORUN = true
    local p = dofile(REPO .. "/hypr/hyprbro.lua")
    -- the loader's own binds (panic keys, more workspaces), with a registry present so they are named
    local lp = p.paths({ home = "/nonexistent-home" })
    p.bind_keys(lp, hl)
    p.workspace_binds(hl, 3, 10)
    for _, c in ipairs(G.COMPONENTS) do component(c.name) end
    S.apply_added()

    local classic = M.json_decode(read(REPO .. "/hypr/config/shortcut-classic.json"))
    local want = {}
    for _, s in ipairs(classic.slots) do want[s.slot] = s end

    local untagged, seen = {}, {}
    for _, e in ipairs(S.binds) do
        if not e.slot then untagged[#untagged + 1] = e.id end
        seen[e.id] = true
        local s = want[e.id]
        if e.since then
            check("later action keeps no legacy ID or default " .. e.id, not s and not e.edition_default and not e.kb)
        else
            check("classic.json has the slot " .. e.id, s ~= nil)
        end
        if s then
            -- the chord literal in the bind file equals the classic table
            eq("classic chord of " .. e.id, S.normalize(e.classic), s.chord)
            eq("default of " .. e.id .. " at edition 1", S.normalize(e.effective), s.chord)
        end
    end
    eq("every shipped bind is tagged (untagged: " .. table.concat(untagged, ", ") .. ")", #untagged, 0)
    for slot in pairs(want) do check("classic.json slot is bound by a shipped file: " .. slot, seen[slot]) end
    eq("no load errors with every component installed", #S.load_errors, 0)
    for _, e in ipairs(S.load_errors) do print("  load error: " .. e) end
    for chord, n in pairs(S.live_report()) do check("one live bind on " .. chord, n == 1, n) end
    eq("no conflicts in the shipped map", #S.conflict_list, 0)

    -- tags never reach Hyprland
    local leaked = 0
    for _, ev in ipairs(hl.events) do
        if ev.kind == "bind" and type(ev.opts) == "table" and (ev.opts.action or ev.opts.slot or ev.opts.since) then
            leaked = leaked + 1
        end
    end
    eq("no action/slot/since option reaches hl.bind", leaked, 0)
    -- and the descriptions, locked and repeating flags do
    local carried = false
    for _, ev in ipairs(hl.events) do
        if ev.opts and ev.opts.dont_inhibit then carried = true end
    end
    check("dont_inhibit still reaches the panic keys", carried)
    local sf = S.by_id["safety.bail"]
    check("the panic key keeps dont_inhibit", sf and sf.opts.dont_inhibit == true)
    check("the panic key is on its classic chord", sf and S.normalize(sf.effective) == "SUPER + CONTROL + ALT + B")

    -- the classic table is exactly what the generator prints (never hand-edited)
    eq("shortcut-classic.json is what the generator prints", read(REPO .. "/hypr/config/shortcut-classic.json"), G.build(REPO))

    -- ids
    local settings = M.json_decode(read(REPO .. "/lingo/catalog/setting-index.json"))
    local keys = {}
    for area, a in pairs(settings.areas) do for k in pairs(a.keys or {}) do keys[area .. "." .. k] = true end end
    check("the setting index was read", next(keys) ~= nil)
    for _, s in ipairs(classic.slots) do
        check("action id is not a setting key: " .. s.action, not keys[s.action])
        check("slot id shape: " .. s.slot, s.slot:match("^[a-z0-9_]+[a-z0-9_.]*$") or s.slot:match("^[a-z0-9_.]+#[a-z0-9_]+$"))
        check("slot id has no space-hash: " .. s.slot, not s.slot:find(" #", 1, true))
        check("a slot id has at most one #: " .. s.slot, select(2, s.slot:gsub("#", "")) <= 1)
    end

    -- hooks: shipped fragments bind actions again instead of unbinding
    for _, c in ipairs(G.COMPONENTS) do
        -- an hl.unbind is allowed only behind the check for a registry that replaces by slot (adopted configs)
        local unguarded = 0
        for line in (G.fragment_text(REPO, c) .. "\n"):gmatch("(.-)\n") do
            if line:find("hl.unbind", 1, true) and not line:match("^%s*%-%-") and not line:find("replaces_slots", 1, true) then
                unguarded = unguarded + 1
            end
        end
        eq("every hl.unbind in the " .. c.name .. " fragment is guarded by replaces_slots", unguarded, 0)
    end
end

-- Editions: the shipping map is reversible and a blank future edition stays inert.
do
    local doc = M.json_decode(read(REPO .. "/hypr/config/shortcut-editions.json"))
    eq("two editions", #doc.editions, 2)
    eq("edition 1 has no changes", #doc.editions[1].changes, 0)
    eq("edition 2 names all moves and additions", #doc.editions[2].changes, 17)
    eq("edition 2 is the automatic one", doc.editions[2].auto, true)
    check("edition 1 is not automatic", not doc.editions[1].auto)
    eq("the newest edition with changes is 2", M.newest_edition(doc), 2)
    local S, hl = boot()
    load_base()
    for _, c in ipairs(G.COMPONENTS) do component(c.name) end
    dofile(REPO .. "/bigbro/hyprland/bigbro.lua")
    dofile(REPO .. "/pad/hyprland/pad.lua")
    dofile(REPO .. "/wordgrab/hyprland/wordgrab.lua")
    dofile(REPO .. "/speakeasy/hyprland/speakeasy.lua")
    S.apply_added()
    eq("edition 2 opens Pad", S.by_id["pad.open"].effective, "ALT + N")
    eq("classic leaves Alt+N free", (M.default_for("pad.open", "ALT + N", doc, 1, 2)), nil)
    eq("a profile with no file follows the newest edition", S.edition, 2)
    eq("no shipping key conflicts", #S.conflict_list, 0)
    eq("no shipping load errors", #S.load_errors, 0)
    for chord, n in pairs(S.live_report()) do eq("one live binding for " .. chord, n, 1) end
    for _, change in ipairs(doc.editions[2].changes) do
        local e = assert(S.by_id[change.slot])
        eq("actual default for " .. change.slot, e.edition_default, change.to)
        eq("only a key with a destination is active " .. change.slot, not not e.kb, change.to ~= nil)
    end
    local S2 = boot({ editions = editions_json("[]"), overrides = overrides_v2(2) })
    eq("a profile that says edition 2 (inert) uses the defaults of 1", S2.edition, 1)
end

-- the panic keys are never moved by an edition
do
    local doc = M.json_decode(read(REPO .. "/hypr/config/shortcut-editions.json"))
    for _, ed in ipairs(doc.editions) do
        for _, ch in ipairs(ed.changes) do check("edition " .. ed.edition .. " does not move a safety key: " .. ch.slot, not ch.slot:match("^safety%.")) end
    end
    local ed = editions_json('[{"slot":"safety.bail","from":"SUPER + CONTROL + ALT + B","to":"SUPER + ALT + B"}]')
    local S, hl = boot({ editions = ed, overrides = overrides_v2(2) })
    hl.__shortcuts_raw = hl.__shortcuts_raw or {}
    HYPRBRO_NO_AUTORUN = true
    local L = dofile(REPO .. "/hypr/hyprbro.lua")
    L.bind_keys(L.paths({ home = "/nonexistent-home" }), hl)
    eq("a registry refuses an edition that moves the panic key", S.by_id["safety.bail"].effective, "SUPER + CONTROL + ALT + B")
    check("... and says so", has_error(S, "moved the safety key safety.bail"))
end

-- ---------------------------------------------------------------------------------------------- 2. edition arithmetic

do
    local doc = M.json_decode(editions_json(
        '[{"slot":"apps.editor","from":"SUPER + T","to":"ALT + N"},'
        .. '{"slot":"hardware.open","to":"SUPER + SHIFT + H"},'
        .. '{"slot":"window.close#w","from":"SUPER + W","to":null},'
        .. '{"slot":"studio.open","from":"SUPER + X","to":"SUPER + S"}]'))
    eq("newest edition with changes", M.newest_edition(doc), 2)
    eq("edition 1 default", (M.default_for("apps.editor", "SUPER + T", doc, 1)), "SUPER + T")
    eq("edition 2 default", (M.default_for("apps.editor", "SUPER + T", doc, 2)), "ALT + N")
    eq("a retired key has no default", (M.default_for("window.close#w", "SUPER + W", doc, 2)), nil)
    eq("a new action has no default below its edition", (M.default_for("hardware.open", "SUPER + SHIFT + H", doc, 1, 2)), nil)
    eq("a new action has its key in its edition", (M.default_for("hardware.open", "SUPER + SHIFT + H", doc, 2, 2)), "SUPER + SHIFT + H")
    local got, err = M.default_for("studio.open", "SUPER + SHIFT + X", doc, 2)
    check("a change whose `from` is not where the slot is leaves the slot alone", got == "SUPER + SHIFT + X" and err ~= nil, err)
    check("a different spelling of `from` matches", (M.default_for("apps.editor", "super+t", doc, 2)) == "ALT + N")
end

-- JSON decoder and Lua writer
do
    local v = M.json_decode('{"a":[1,2,{"b":"x\\u00e9\\n"}],"c":null,"d":true,"e":-1.5e1}')
    eq("json array", v.a[2], 2)
    eq("json unicode and escapes", v.a[3].b, "x\u{e9}\n")
    eq("json null leaves the key out", v.c, nil)
    eq("json bool", v.d, true)
    eq("json number", v.e, -15.0)
    check("json error is reported", select(2, M.json_decode('{"a":')) ~= nil)
    check("json extra text is an error", select(2, M.json_decode('{} x')) ~= nil)
    local lit = M.lua_literal({ ["SUPER + T"] = { keys = "ALT + N" }, list = { 1, 2 }, ["end"] = true })
    local back = assert(load("return " .. lit, "=lit", "t", {}))()
    eq("lua literal round trip: nested", back["SUPER + T"].keys, "ALT + N")
    eq("lua literal round trip: list", back.list[2], 2)
    eq("lua literal round trip: reserved word key", back["end"], true)
end

-- ---------------------------------------------------------------------------------------------- 3. format 1 conversion

local classic_doc = M.json_decode(read(REPO .. "/hypr/config/shortcut-classic.json"))

do
    local function convert(binds, installed, added)
        return M.convert_v1({ binds = binds, added = added or {}, gestures = {} }, classic_doc, installed)
    end

    local out = convert({ ["SUPER + T"] = { keys = "SUPER + Y" }, ["SUPER + W"] = { disabled = true } }, {})
    eq("format 1 -> 2: a remap moves to its slot", out.actions["apps.editor"].keys, "SUPER + Y")
    eq("format 1 -> 2: Super+W is the second close key", out.actions["window.close#w"].disabled, true)
    eq("format 1 -> 2: version", out.version, 2)
    eq("format 1 -> 2: still edition 1", out.edition, 1)

    -- SUPER + L #2 with and without Bouncer
    out = convert({ ["SUPER + L #2"] = { keys = "SUPER + K" } }, { bouncer = true })
    eq("SUPER + L #2 with Bouncer is the lock", out.actions["session.lock"] and out.actions["session.lock"].keys, "SUPER + K")
    eq("... and is not kept as a chord", next(out.chords), nil)
    out = convert({ ["SUPER + L #2"] = { keys = "SUPER + K" } }, {})
    eq("SUPER + L #2 without Bouncer is somebody's own bind (the second one on those keys: now SUPER + L)", out.chords["SUPER + L"] and out.chords["SUPER + L"].keys, "SUPER + K")
    eq("... and touches no action", next(out.actions), nil)
    local notes
    out, notes = convert({ ["SUPER + L"] = { keys = "SUPER + J" } }, { bouncer = true })
    eq("SUPER + L with Bouncer was the stale base row: it maps to nothing", out.actions["session.lock"], nil)
    check("... and the notes say it had no effect", notes[1] and notes[1]:find("kept in the v1 backup, it had no effect", 1, true), notes[1])
    out = convert({ ["SUPER + L"] = { keys = "SUPER + J" }, ["SUPER + L #2"] = { keys = "SUPER + K" } }, { bouncer = true })
    eq("both lock rows: Bouncer's row is the lock", out.actions["session.lock"].keys, "SUPER + K")
    out = convert({ ["SUPER + L"] = { keys = "SUPER + J" } }, {})
    eq("SUPER + L without Bouncer", out.actions["session.lock"].keys, "SUPER + J")
    -- Peace Out
    out = convert({ ["SUPER + ALT + C #2"] = { disabled = true } }, { peaceout = true })
    eq("SUPER + ALT + C #2 with Peace Out is the power menu", out.actions["session.menu"].disabled, true)
    out = convert({ ["SUPER + ALT + C #2"] = { disabled = true } }, { bouncer = true })
    check("SUPER + ALT + C #2 without Peace Out is not (it is your own bind, now SUPER + ALT + C)", out.chords["SUPER + ALT + C"] ~= nil)
    -- component-only binds
    out = convert({ ["SUPER + ALT + Z"] = { keys = "SUPER + ALT + X" } }, { zone = true })
    eq("Zone's key with Zone installed", out.actions["zone.now"].keys, "SUPER + ALT + X")
    out = convert({ ["SUPER + ALT + Z"] = { keys = "SUPER + ALT + X" } }, {})
    check("Zone's key without Zone is somebody's own bind", out.chords["SUPER + ALT + Z"] ~= nil)
    -- unknown ids and case
    out = convert({ ["SUPER + ALT + I"] = { keys = "SUPER + ALT + B" } }, {})
    eq("an unknown id is kept as a chord override", out.chords["SUPER + ALT + I"].keys, "SUPER + ALT + B")
    out = convert({ ["Super + q"] = { disabled = true } }, {})
    eq("ids are compared case-insensitively", out.actions["window.close"] and out.actions["window.close"].disabled, true)
    -- the generated workspace keys and the second close key
    out = convert({ ["SUPER + ALT + code:13"] = { keys = "SUPER + ALT + F4" } }, {})
    eq("a workspace 4 key", out.actions["workspace.go.4"].keys, "SUPER + ALT + F4")

    -- aliases and the rest of the file
    out = convert({}, {}, {
        { uid = "add-1", kind = "alias", keys = "SUPER + K", target = "SUPER + Q" },
        { uid = "add-2", kind = "alias", keys = "SUPER + J", target = "SUPER + W" },
        { uid = "add-3", kind = "alias", keys = "SUPER + I", target = "SUPER + L #2" },
        { uid = "add-4", kind = "alias", keys = "SUPER + H", target = "SUPER + ALT + I" },
        { uid = "add-5", kind = "app", keys = "ALT + D", command = "dolphin", name = "Dolphin" },
    })
    eq("alias -> action (close)", out.added[1].action, "window.close")
    eq("alias target is dropped once resolved", out.added[1].target, nil)
    eq("alias to the second close key", out.added[2].action, "window.close#w")
    eq("alias to SUPER + L #2 without Bouncer is an alias of your own bind (now SUPER + L)", out.added[3].target, "SUPER + L")
    out = M.convert_v1({ added = { { uid = "add-3", kind = "alias", keys = "SUPER + I", target = "SUPER + L #2" } } }, classic_doc, { bouncer = true })
    eq("alias to SUPER + L #2 with Bouncer", out.added[1].action, "session.lock")
    eq("an alias to an unknown chord stays chord-keyed", convert({}, {}, { { uid = "x", kind = "alias", keys = "A", target = "SUPER + ALT + I" } }).added[1].target, "SUPER + ALT + I")
    eq("added apps are copied", out.added[1].uid, "add-3")
    out = M.convert_v1({ gestures = { ["gesture:3:up:"] = { disabled = true } } }, classic_doc, {})
    eq("gestures are copied", out.gestures["gesture:3:up:"].disabled, true)

    -- every legacy id of the table converts to its own slot (given the components its condition names)
    local bad = 0
    for _, s in ipairs(classic_doc.slots) do
        for _, l in ipairs(s.legacy_ids) do
            local binds = { [l.id] = { disabled = true } }
            if l.needs_disabled then binds[l.stale] = { disabled = true } end -- the row only existed with the base row off
            local o = M.convert_v1({ binds = binds }, classic_doc, l.when)
            if not (o.actions[s.slot] and o.actions[s.slot].disabled) then
                bad = bad + 1
                print("  legacy id " .. l.id .. " did not convert to " .. s.slot)
            end
        end
    end
    eq("every legacy id converts to its slot", bad, 0)

    -- the command line, in an empty environment
    local dir = new_dir()
    write(dir .. "/in.lua", 'return { binds = { ["SUPER + L #2"] = { keys = "SUPER + K" }, ["SUPER + T"] = { keys = "SUPER + Y" } }, '
        .. 'added = { { uid = "add-1", kind = "alias", keys = "SUPER + I", target = "SUPER + Q" } } }\n')
    local lua = arg[-1] or "lua5.4"
    local cmd = "'" .. lua .. "' '" .. REPO .. "/hypr/config/shortcut_migrate.lua' convert '" .. dir .. "/in.lua' '" .. dir
        .. "/out.lua' '" .. REPO .. "/hypr/config/shortcut-classic.json' 'bouncer,kickflip'"
    check("the command line converts", os.execute(cmd .. " >/dev/null"))
    local conv = M.load_person_file(read(dir .. "/out.lua") or "")
    check("the command line wrote format 2", conv and conv.version == 2)
    eq("command line: SUPER + L #2 is the lock", conv and conv.actions["session.lock"].keys, "SUPER + K")
    eq("command line: alias is resolved", conv and conv.added[1].action, "window.close")
    check("the command line refuses a file that is already format 2", not os.execute(cmd:gsub("/in.lua", "/out.lua") .. " 2>/dev/null"))
    -- the person's file gets no io and no os
    write(dir .. "/evil.lua", 'os.execute("touch ' .. dir .. '/pwned") return {}\n')
    check("the person's file runs with an empty environment", M.load_person_file(read(dir .. "/evil.lua")) == nil and read(dir .. "/pwned") == nil)
end

-- ---------------------------------------------------------------------------------------------- 4. the registry

-- format 1 files are read as they were meant
do
    local text = 'return {\n  binds = { ["SUPER + T"] = { keys = "SUPER + Y" } },\n  gestures = {},\n}\n'
    local S, hl, dir = boot({ overrides = text })
    load_base()
    S.apply_added()
    local e = S.by_id["apps.editor"]
    eq("format 1 remap is applied to the slot", e.effective, "SUPER + Y")
    eq("... and is live", live_on(hl, "SUPER + Y"), 1)
    eq("... and the old key is free", live_on(hl, "SUPER + T"), 0)
    eq("the format 1 file is untouched until a save", read(dir .. "/shortcuts-overrides.lua"), text)
    -- first save keeps a byte-for-byte copy, then writes format 2
    local res = S.set("apps.files", "SUPER + F2")
    check("the save worked", res:find('"ok":true', 1, true))
    local kept
    local h = io.popen("ls -1 '" .. dir .. "'")
    for name in h:lines() do if name:match("^shortcuts%-overrides%.v1%-.*%.lua$") then kept = dir .. "/" .. name end end
    h:close()
    check("a copy of the format 1 file is kept", kept ~= nil)
    eq("... byte for byte", kept and read(kept), text)
    local saved = M.load_person_file(read(dir .. "/shortcuts-overrides.lua"))
    eq("the saved file is format 2", saved and saved.version, 2)
    eq("... with the old remap under its slot", saved and saved.actions["apps.editor"].keys, "SUPER + Y")
    eq("... and the new one", saved and saved.actions["apps.files"].keys, "SUPER + F2")
    eq("... and no `binds` table", saved and saved.binds, nil)
end

-- a remap survives a default move
do
    local ed = editions_json('[{"slot":"apps.editor","from":"SUPER + T","to":"ALT + N"}]')
    local S, hl = boot({ editions = ed, overrides = overrides_v2(2, '  actions = { ["apps.editor"] = { keys = "SUPER + Y" } },\n') })
    load_base()
    eq("the profile is on edition 2", S.edition, 2)
    local e = S.by_id["apps.editor"]
    eq("a remap survives its default moving", e.effective, "SUPER + Y")
    eq("... and is the live key", live_on(hl, "SUPER + Y"), 1)
    eq("the default is the edition's", e.edition_default, "ALT + N")
    eq("nothing on the old default", live_on(hl, "SUPER + T"), 0)
    eq("nothing on the new default either (the person's key holds the action)", live_on(hl, "ALT + N"), 0)
    eq("no load errors", #S.load_errors, 0)

    -- no override: the new default; edition 1 profile: the old one
    local S2, hl2 = boot({ editions = ed, overrides = overrides_v2(2) })
    load_base()
    eq("an edition 2 profile uses the new default", S2.by_id["apps.editor"].effective, "ALT + N")
    eq("... live", live_on(hl2, "ALT + N"), 1)
    local S3 = boot({ editions = ed, overrides = overrides_v2(1) })
    load_base()
    eq("an edition 1 profile keeps the classic key", S3.by_id["apps.editor"].effective, "SUPER + T")
    local S4 = boot({ editions = ed })
    load_base()
    eq("a profile with no file follows the newest edition", S4.by_id["apps.editor"].effective, "ALT + N")

    -- record_override compares against the edition default
    S2.set("apps.editor", "ALT + N")
    check("setting a shortcut to its edition default records nothing", S2.overrides.actions["apps.editor"] == nil)
    S2.set("apps.editor", "SUPER + T")
    eq("setting it to the old key is an override now", S2.overrides.actions["apps.editor"] and S2.overrides.actions["apps.editor"].keys, "SUPER + T")
    local dump = M.json_decode(S2.dump())
    local row
    for _, b in ipairs(dump.binds) do if b.id == "apps.editor" then row = b end end
    eq("the dump says it is changed", row.changed, true)
    eq("the dump carries the edition default", row.edition_default, "ALT + N")
    S2.reset("apps.editor")
    eq("reset goes to the edition default", S2.by_id["apps.editor"].effective, "ALT + N")
    check("... and drops the override", S2.overrides.actions["apps.editor"] == nil)
    eq("... and the key is live", live_on(hl2, "ALT + N"), 1)
end

-- an override is never repurposed
do
    local ed = editions_json('[{"slot":"studio.open","from":"SUPER + SHIFT + X","to":"SUPER + T"},'
        .. '{"slot":"apps.editor","from":"SUPER + T","to":"ALT + N"}]')
    -- the person's format 1 file, converted by the migration, advanced to the edition that moves the keys
    local v1 = { binds = { ["SUPER + T"] = { keys = "SUPER + Y" } } }
    local conv = M.convert_v1(v1, classic_doc, {})
    conv.edition = 2
    local S, hl = boot({ editions = ed, overrides = M.render_v2(conv, "") })
    load_base()
    S.apply_added()
    eq("the override follows apps.editor", S.by_id["apps.editor"].effective, "SUPER + Y")
    eq("studio.open has its own default", S.by_id["studio.open"].effective, "SUPER + T")
    eq("one live bind on SUPER + T (Studio)", live_on(hl, "SUPER + T"), 1)
    eq("one live bind on SUPER + Y (the editor)", live_on(hl, "SUPER + Y"), 1)
    eq("no conflict", #S.conflict_list, 0)
    -- ... and a chord override can never apply to a tagged slot
    local S2 = boot({ editions = ed, overrides = overrides_v2(2, '  chords = { ["SUPER + T"] = { keys = "SUPER + Y" } },\n') })
    load_base()
    eq("a chord override does not touch a tagged slot", S2.by_id["studio.open"].effective, "SUPER + T")
    eq("... nor the editor", S2.by_id["apps.editor"].effective, "ALT + N")
    -- while the same file read as format 1 (not converted by hand) lands on the right slot
    local S3 = boot({ editions = ed, overrides = 'return { binds = { ["SUPER + T"] = { keys = "SUPER + Y" } } }\n' })
    load_base()
    eq("a format 1 file read by the registry follows the editor too", S3.by_id["apps.editor"].effective, "SUPER + Y")
    eq("... and Studio is on edition 1's key", S3.by_id["studio.open"].effective, "SUPER + SHIFT + X")
end

-- collisions
do
    local ed = editions_json('[{"slot":"studio.open","from":"SUPER + SHIFT + X","to":"SUPER + S","fallback":"SUPER + ALT + X","family":"studio"},'
        .. '{"slot":"scratchpad.toggle","from":"SUPER + S","to":"SUPER + ALT + D"}]')
    local alias = '  added = { { uid = "add-1", kind = "alias", keys = "SUPER + S", action = "window.close" } },\n'
    local S, hl, dir = boot({ editions = ed, overrides = overrides_v2(2, alias), write = true })
    load_base()
    S.apply_added()
    eq("a person's alias wins the key", live_on(hl, "SUPER + S"), 1)
    local winner
    for _, b in ipairs(hl.live) do if Stub.chord_key(b.keys) == "super + s" then winner = b end end
    check("... and it is the alias (close)", winner and winner.dispatcher == S.by_id["window.close"].dispatcher)
    local studio = S.by_id["studio.open"]
    eq("Studio takes its fallback key", studio.effective, "SUPER + ALT + X")
    eq("... and that key is live", live_on(hl, "SUPER + ALT + X"), 1)
    eq("exactly one conflict", #S.conflict_list, 1)
    local c = S.conflict_list[1]
    eq("the conflict names the key", c.chord, "SUPER + S")
    eq("... what the person has there", c.yours.kind, "alias")
    eq("... what was displaced", c.displaced.slot, "studio.open")
    eq("... its default", c.displaced.default, "SUPER + S")
    eq("... and where it went", c.displaced.now, "SUPER + ALT + X")
    for chord, n in pairs(S.live_report()) do check("at most one live bind on " .. chord, n <= 1, n) end
    local written = read(dir .. "/state/shortcuts/conflicts.json")
    check("conflicts.json was written", written ~= nil)
    local doc = written and M.json_decode(written)
    eq("conflicts.json holds the conflict", doc and #doc.conflicts, 1)
    eq("... and the edition", doc and doc.edition, 2)

    -- the same without a fallback: no key
    local ed2 = editions_json('[{"slot":"studio.open","from":"SUPER + SHIFT + X","to":"SUPER + S"},'
        .. '{"slot":"scratchpad.toggle","from":"SUPER + S","to":"SUPER + ALT + D"}]')
    local S2, hl2 = boot({ editions = ed2, overrides = overrides_v2(2, alias) })
    load_base()
    S2.apply_added()
    eq("without a fallback Studio has no key", S2.by_id["studio.open"].effective, "")
    check("... but is still listed", S2.by_id["studio.open"] ~= nil and not S2.by_id["studio.open"].kb)
    eq("one conflict, no new key", S2.conflict_list[1].displaced.now, nil)
    eq("... and still one", #S2.conflict_list, 1)
    check("the dump lists the keyless action", M.json_decode(S2.dump()).binds[1] ~= nil)
    local keyless
    for _, b in ipairs(M.json_decode(S2.dump()).binds) do if b.id == "studio.open" then keyless = b end end
    check("... with no key and not live", keyless and keyless.effective == "" and keyless.live == false)
    for chord, n in pairs(S2.live_report()) do check("(no fallback) at most one live bind on " .. chord, n <= 1, n) end

    -- a remap by the person ranks above a shipped default too
    local S3, hl3 = boot({ editions = ed2, overrides = overrides_v2(2, '  actions = { ["apps.files"] = { keys = "SUPER + S" } },\n') })
    load_base()
    S3.apply_added()
    eq("a remap wins a key a default moved to", S3.by_id["apps.files"].effective, "SUPER + S")
    eq("... Studio is displaced", S3.by_id["studio.open"].effective, "")
    eq("... with a remap-kind conflict", S3.conflict_list[1] and S3.conflict_list[1].yours.kind, "remap")

    -- no conflict file for a clean profile, and none under --verify-config
    local S4, _, dir4 = boot({ write = true })
    load_base()
    S4.apply_added()
    check("a clean profile writes no conflicts.json", read(dir4 .. "/state/shortcuts/conflicts.json") == nil)
    local S5, _, dir5 = boot({ editions = ed2, overrides = overrides_v2(2, alias) }) -- verify mode
    load_base()
    S5.apply_added()
    check("--verify-config writes nothing", read(dir5 .. "/state/shortcuts/conflicts.json") == nil)

    -- two shipped defaults on one key can only be a broken release
    local ed3 = editions_json('[{"slot":"studio.open","from":"SUPER + SHIFT + X","to":"SUPER + S"}]')
    local S6 = boot({ editions = ed3, overrides = overrides_v2(2) })
    load_base()
    S6.apply_added()
    check("two shipped defaults on one key is a load error", has_error(S6, "Two shipped shortcuts are on SUPER + S"))
end

-- Super+E was Files and is Speak Easy now. Whoever chose Super+E for Files keeps it.
do
    local function talk(overrides)
        local S, hl = boot({ overrides = overrides and overrides_v2(2, overrides) })
        load_base()
        hl.bind("SUPER + E", function() end, { action = "speakeasy.talk", since = 2, description = "Hold and talk to type" })
        S.apply_added()
        for chord, n in pairs(S.live_report()) do check("(Speak Easy) at most one live bind on " .. chord, n <= 1, n) end
        return S, hl
    end
    local S = talk()
    eq("Super+E talks", S.by_id["speakeasy.talk"].effective, "SUPER + E")
    eq("... Files is on Alt+E", S.by_id["apps.files"].effective, "ALT + E")
    eq("... and nothing gave way", #S.conflict_list, 0)
    S = talk('  actions = { ["apps.files"] = { keys = "SUPER + E" } },\n')
    eq("a chosen Super+E stays with Files", S.by_id["apps.files"].effective, "SUPER + E")
    eq("... Speak Easy takes Super+H", S.by_id["speakeasy.talk"].effective, "SUPER + H")
    eq("... and Shortcuts says where it went", S.conflict_list[1] and S.conflict_list[1].displaced.now, "SUPER + H")
    S = talk('  added = { { uid = "add-1", kind = "alias", keys = "ALT + E", action = "window.close" } },\n')
    eq("somebody's own Alt+E doesn't push Speak Easy off Super+E", S.by_id["speakeasy.talk"].effective, "SUPER + E")
    eq("... it takes the key from Files", S.by_id["apps.files"].effective, "")
end

-- changes written against another map are refused
do
    local ed = editions_json('[{"slot":"apps.editor","from":"SUPER + Q","to":"ALT + N"}]')
    local S = boot({ editions = ed, overrides = overrides_v2(2) })
    load_base()
    eq("a change with the wrong `from` leaves the slot alone", S.by_id["apps.editor"].effective, "SUPER + T")
    check("... and is a load error", has_error(S, "moves apps.editor"))
end

-- replace by slot
do
    local S, hl = boot()
    load_base()
    S.set("session.lock", "SUPER + K")
    eq("the base lock is remapped", live_on(hl, "SUPER + K"), 1)
    eq("... and nothing is on SUPER + L", live_on(hl, "SUPER + L"), 0)
    local before = #S.binds
    component("bouncer")
    S.apply_added()
    eq("replace by slot: still one row for the lock", #S.binds, before)
    local rows = 0
    for _, e in ipairs(S.binds) do if e.action_id == "session.lock" then rows = rows + 1 end end
    eq("replace by slot: one lock entry", rows, 1)
    local lock = S.by_id["session.lock"]
    eq("Bouncer's lock is on the remapped key", lock.effective, "SUPER + K")
    eq("exactly one live bind on SUPER + K", live_on(hl, "SUPER + K"), 1)
    eq("nothing live on SUPER + L", live_on(hl, "SUPER + L"), 0)
    local live
    for _, b in ipairs(hl.live) do if Stub.chord_key(b.keys) == "super + k" then live = b end end
    check("the live bind is Bouncer's dispatcher", live and live.dispatcher == lock.dispatcher
        and tostring(lock.dispatcher.args[1]):find(" lock", 1, true))
    eq("the entry knows who replaced it", lock.replaced_by ~= nil, true)
    eq("the remap is still the saved override", S.overrides.actions["session.lock"].keys, "SUPER + K")
    for chord, n in pairs(S.live_report()) do check("(lock) at most one live bind on " .. chord, n <= 1, n) end
    eq("no load errors", #S.load_errors, 0)

    -- a disabled lock stays disabled
    local S2, hl2 = boot({ overrides = overrides_v2(1, '  actions = { ["session.lock"] = { disabled = true } },\n') })
    load_base()
    component("bouncer")
    eq("a turned-off lock stays off with Bouncer", live_on(hl2, "SUPER + L"), 0)
    eq("... and is still disabled", S2.by_id["session.lock"].disabled, true)

    -- a format 1 file whose person remapped the (stale) base lock row: that remap is the lock's, Bouncer or not
    local v1 = 'return { binds = { ["SUPER + L"] = { keys = "SUPER + K" } } }\n'
    local S3, hl3 = boot({ overrides = v1 })
    load_base()
    eq("the format 1 remap of the base lock row is the lock's", S3.by_id["session.lock"].effective, "SUPER + K")
    component("bouncer")
    eq("... so Bouncer's lock lands on the remapped key", live_on(hl3, "SUPER + K"), 1)
    eq("... and SUPER + L is free", live_on(hl3, "SUPER + L"), 0)
end

-- the present-day lock bug: remapping the base lock row while Bouncer is installed
do
    -- Before this change the overlay showed the base lock row (stale) and a second row "SUPER + L #2"; remapping the
    -- visible base row moved the Noctalia lock to the new key while Bouncer's lock stayed on SUPER + L: one action,
    -- two keys, two different locks. Now Bouncer binds the same slot, so there is one entry.
    local S, hl = boot()
    load_base()
    component("bouncer")
    local locks = {}
    for _, e in ipairs(S.binds) do if e.action_id == "session.lock" then locks[#locks + 1] = e end end
    eq("with Bouncer installed there is one lock entry", #locks, 1)
    eq("... and no `SUPER + L #2` row", S.by_id["super + l #2"], nil)
    S.set("session.lock", "SUPER + K")
    eq("remapping it leaves one live lock", live_on(hl, "SUPER + K") + live_on(hl, "SUPER + L"), 1)
    eq("... on the remapped key", live_on(hl, "SUPER + K"), 1)
    local live
    for _, b in ipairs(hl.live) do if Stub.chord_key(b.keys) == "super + k" then live = b end end
    check("... and it is Bouncer's", live and tostring(live.dispatcher.args[1]):find("HYPRBRO_DESKTOP_NOTICE=1", 1, true))
    local noct = false
    for _, b in ipairs(hl.live) do
        if type(b.dispatcher) == "table" and tostring(b.dispatcher.args and b.dispatcher.args[1]):find("session lock", 1, true) then noct = true end
    end
    check("the Noctalia lock is gone", not noct)
end

-- extra keys follow a replacement
do
    local alias = '  added = { { uid = "add-1", kind = "alias", keys = "SUPER + ALT + K", action = "session.lock" } },\n'
    local S, hl = boot({ overrides = overrides_v2(1, alias) })
    load_base()
    S.apply_added()
    local a = S.by_id["add-1"]
    eq("the extra key starts as the base lock", a.dispatcher, S.by_id["session.lock"].dispatcher)
    component("bouncer") -- a replacement after the extra key exists
    eq("the extra key follows the replacement", a.dispatcher, S.by_id["session.lock"].dispatcher)
    eq("... and is rebound once", live_on(hl, "SUPER + ALT + K"), 1)
    local live
    for _, b in ipairs(hl.live) do if Stub.chord_key(b.keys) == "super + alt + k" then live = b end end
    check("... with Bouncer's dispatcher", live and live.dispatcher == S.by_id["session.lock"].dispatcher)
    eq("the lock still has one key of its own", live_on(hl, "SUPER + L"), 1)
end

-- own binds keep their chord ids, and chord overrides apply to them only
do
    local S, hl = boot({ overrides = overrides_v2(1, '  chords = { ["SUPER + ALT + I"] = { keys = "SUPER + ALT + B" } },\n') })
    load_base()
    local mine = run_as(TMP .. "/own/hypr/local/mine.lua", 'return hl.bind("SUPER + ALT + I", hl.dsp.exec_cmd("mine"))')
    local e = S.by_id["super + alt + i"]
    check("an untagged bind keeps its chord id", e ~= nil and e.id == "SUPER + ALT + I")
    eq("... and its chord override applies", e.effective, "SUPER + ALT + B")
    eq("... live on the remapped key", live_on(hl, "SUPER + ALT + B"), 1)
    run_as(TMP .. "/own/hypr/local/second.lua", 'hl.bind("SUPER + Q", hl.dsp.exec_cmd("mine too"))')
    check("your first untagged bind on a shipped key has the plain id (shipped binds are not counted)", S.by_id["super + q"] ~= nil)
    run_as(TMP .. "/own/hypr/local/third.lua", 'hl.bind("SUPER + Q", hl.dsp.exec_cmd("and again"))')
    check("... and the next one is #2", S.by_id["super + q #2"] ~= nil)
    check("untagged ids contain a space-hash only as a duplicate marker", not e.id:find(" #", 1, true))
    S.apply_added()
    -- a person's own bind on a shipped key replaces the default there (one press, one dispatch)
    eq("the person's bind wins SUPER + Q", live_on(hl, "SUPER + Q"), 1)
    eq("... Super+Q's default is displaced", S.by_id["window.close"].effective, "")
    local kinds = {}
    for _, c in ipairs(S.conflict_list) do kinds[#kinds + 1] = c.yours.kind end
    check("... and it is recorded as a local conflict", #S.conflict_list >= 1 and S.conflict_list[1].yours.kind == "local", table.concat(kinds, ","))
    check("... naming the file", S.conflict_list[1] and S.conflict_list[1].yours.file:find("/hypr/local/", 1, true))
end

-- adopted configs: untagged shipped-style binds lose to the tagged ones
do
    local S, hl = boot()
    hl.bind("SUPER + SHIFT + Left", hl.dsp.window.move({ monitor = "l" }))
    hl.bind("SUPER + SHIFT + Right", hl.dsp.window.move({ monitor = "r" }))
    hl.bind("SUPER + SHIFT + Right", function() end)
    load_base()
    component("kickflip")
    S.apply_added()
    eq("an adopted config's monitor-only key gives way to Kickflip's", live_on(hl, "SUPER + SHIFT + Left"), 1)
    eq("... both older binds on the other key too", live_on(hl, "SUPER + SHIFT + Right"), 1)
    check("... and it is Kickflip's", S.by_id["window.carry.left"].kb ~= nil)
    check("... with no load error", #S.load_errors == 0, S.load_errors[1])
end

-- hl.unbind
do
    local S, hl = boot()
    load_base()
    -- a shipped file (anything outside /hypr/local/)
    run_as(TMP .. "/fake/hypr/config/shipped.lua", 'hl.unbind("SUPER + Q")')
    check("a shipped file unbinding a tagged slot is a load error", has_error(S, "shipped code unbinds tagged slot window.close"))
    eq("... but the unbind still happens", live_on(hl, "SUPER + Q"), 0)

    local S2, hl2 = boot()
    load_base()
    run_as(TMP .. "/fake2/hypr/local/mine.lua", 'hl.unbind("SUPER + Q")')
    eq("a local file's unbind is honored", live_on(hl2, "SUPER + Q"), 0)
    eq("... with no load error", #S2.load_errors, 0)
    local e = S2.by_id["window.close"]
    check("... recorded on the entry", e.unbound_by and e.unbound_by:find("mine.lua", 1, true))
    check("... and not saved", S2.overrides.actions["window.close"] == nil)
    local dumped
    for _, b in ipairs(M.json_decode(S2.dump()).binds) do if b.id == "window.close" then dumped = b end end
    check("... the dump says not live, and by whom", dumped and dumped.live == false and dumped.unbound_by ~= nil)
    check("... and the raw unbind ran too", (function() for _, ev in ipairs(hl2.events) do if ev.kind == "unbind" then return true end end end)())

    -- unbind then bind (the usual way to replace a key)
    run_as(TMP .. "/fake2/hypr/local/mine2.lua", 'hl.unbind("SUPER + F") hl.bind("SUPER + F", hl.dsp.exec_cmd("mine"))')
    eq("unbind then bind: one live bind on the key", live_on(hl2, "SUPER + F"), 1)

    -- proof that the call level is right: a helper function in a local file, a shipped file called FROM a local one,
    -- and a local file called from outside any file (pcall from here)
    local S3, hl3 = boot()
    load_base()
    run_as(TMP .. "/fake3/hypr/local/helper.lua",
        'local function go() hl.unbind("ALT + E") end\nlocal function outer() go() end\nouter()')
    check("a local file unbinding through its own helpers is local", not has_error(S3, "shipped code unbinds"))
    eq("... and honored", live_on(hl3, "ALT + E"), 0)
    run_as(TMP .. "/fake3/hypr/config/shipped_helper.lua", 'return function(keys) hl.unbind(keys) end')
    local helper = dofile(TMP .. "/fake3/hypr/config/shipped_helper.lua")
    local ok = pcall(helper, "ALT + W") -- called from this (non-local) test file
    check("a shipped file called from a local one is still shipped", ok)
    write(TMP .. "/fake3/hypr/local/caller.lua", 'local helper = ...; helper("ALT + C")')
    assert(loadfile(TMP .. "/fake3/hypr/local/caller.lua"))(helper)
    check("the caller's file decides, not the caller's caller", has_error(S3, "shipped code unbinds tagged slot apps.calculator"))
    check("... (and the earlier one too)", has_error(S3, "shipped code unbinds tagged slot apps.wordcraft"))
    local flagged = 0
    for _, e in ipairs(S3.load_errors) do if e:find("apps.wordcraft", 1, true) then flagged = flagged + 1 end end
    eq("the unbind of ALT + W was flagged once", flagged, 1)
    -- a local file that is called by a shipped file is local
    local S4 = boot()
    load_base()
    write(TMP .. "/fake4/hypr/local/lib.lua", 'return function() hl.unbind("SUPER + V") end')
    local lib = dofile(TMP .. "/fake4/hypr/local/lib.lua")
    lib()
    check("a local file's function is local whoever calls it", not has_error(S4, "shipped code unbinds"))
end

-- a local file written against the old map: its unbind goes to the old owner
do
    local ed = editions_json('[{"slot":"scratchpad.toggle","from":"SUPER + S","to":"SUPER + ALT + D"},'
        .. '{"slot":"studio.open","from":"SUPER + SHIFT + X","to":"SUPER + S"}]')
    local dir = new_dir()
    local file = 'hl.unbind("SUPER + S")\n'
    write(dir .. "/hypr/local/no-scratchpad.lua", file)
    write(dir .. "/snapshot/local/no-scratchpad.lua", file)
    local hist = '  history = { { at = "2026-12-13", did = "edition 1 -> 2", kept = "' .. dir .. '/snapshot/" } },\n'
    local S, hl = boot({ editions = ed, overrides = overrides_v2(2, hist) })
    load_base()
    assert(loadfile(dir .. "/hypr/local/no-scratchpad.lua"))()
    eq("an old unbind goes to the old owner (the scratchpad)", live_on(hl, "SUPER + ALT + D"), 0)
    check("... which is recorded as unbound", S.by_id["scratchpad.toggle"].unbound_by ~= nil)
    eq("... and the new owner keeps the key", live_on(hl, "SUPER + S"), 1)
    eq("... which is Studio's", S.by_id["studio.open"].effective, "SUPER + S")

    -- edited after the cutover: read against the current map
    local S2, hl2 = boot({ editions = ed, overrides = overrides_v2(2, hist) })
    load_base()
    write(dir .. "/hypr/local/no-scratchpad.lua", file .. "-- edited later\n")
    assert(loadfile(dir .. "/hypr/local/no-scratchpad.lua"))()
    eq("an edited file's unbind is read against the current map", live_on(hl2, "SUPER + S"), 0)
    eq("... so the scratchpad stays where it moved", live_on(hl2, "SUPER + ALT + D"), 1)

    -- the person then binds that key themselves: their line wins, reported
    local S3, hl3 = boot({ editions = ed, overrides = overrides_v2(2, hist) })
    load_base()
    write(dir .. "/hypr/local/no-scratchpad.lua", file)
    write(dir .. "/hypr/local/own.lua", 'hl.bind("SUPER + S", hl.dsp.exec_cmd("mine"))\n')
    assert(loadfile(dir .. "/hypr/local/no-scratchpad.lua"))()
    assert(loadfile(dir .. "/hypr/local/own.lua"))()
    S3.apply_added()
    eq("the person's own bind wins the key", live_on(hl3, "SUPER + S"), 1)
    eq("... and Studio is displaced", S3.by_id["studio.open"].effective, "")
    eq("... with a local conflict", S3.conflict_list[1] and S3.conflict_list[1].yours.kind, "local")
end

-- since: an action that is new in an edition
do
    local ed = editions_json('[{"slot":"hardware.open","to":"SUPER + SHIFT + H"}]')
    local S, hl = boot({ editions = ed, overrides = overrides_v2(1) })
    hl.bind("SUPER + SHIFT + H", hl.dsp.exec_cmd("hardware"), { action = "hardware.open", since = 2 })
    local e = S.by_id["hardware.open"]
    check("an action new in edition 2 is listed on edition 1", e ~= nil)
    eq("... without a default key", e.edition_default, nil)
    eq("... and no live bind", live_on(hl, "SUPER + SHIFT + H"), 0)
    local row
    for _, b in ipairs(M.json_decode(S.dump()).binds) do if b.id == "hardware.open" then row = b end end
    check("... the dump says it has no default key", row and row.no_default == true and row.live == false and row.since == 2)
    S.set("hardware.open", "ALT + H")
    eq("... the person can give it a key", live_on(hl, "ALT + H"), 1)
    eq("... saved against the slot", S.overrides.actions["hardware.open"].keys, "ALT + H")
    S.reset("hardware.open")
    eq("reset goes back to no key", live_on(hl, "ALT + H"), 0)
    check("... and drops the override", S.overrides.actions["hardware.open"] == nil)
    local S2, hl2 = boot({ editions = ed, overrides = overrides_v2(2) })
    hl2.bind("SUPER + SHIFT + H", hl2.dsp.exec_cmd("hardware"), { action = "hardware.open", since = 2 })
    eq("on edition 2 it has its key", live_on(hl2, "SUPER + SHIFT + H"), 1)
    eq("... and no load error", #S2.load_errors, 0)
end

-- the registry and its dump (on the classic map, which has a second close key to work with)
do
    local S, hl = boot({ overrides = overrides_v2(1, "") })
    load_base()
    S.apply_added()
    local dump = M.json_decode(S.dump())
    eq("the dump has a bind per entry", #dump.binds, #S.binds)
    check("the dump carries the edition", dump.edition == 1)
    check("the dump carries conflicts", type(dump.conflicts) == "table")
    local close
    for _, b in ipairs(dump.binds) do if b.id == "window.close#w" then close = b end end
    check("a tagged entry's id is its slot", close ~= nil)
    eq("... its slot", close.slot, "window.close#w")
    eq("... its action id", close.action_id, "window.close")
    eq("... the dispatcher name stays under `action` for the overlay", close.action, "window.close")
    for _, b in ipairs(dump.binds) do if b.id == "apps.files" then eq("... (exec_cmd for a launcher)", b.action, "exec_cmd") end end
    eq("... the classic key under `original`", close.original, "SUPER + W")
    eq("... the edition default", close.edition_default, "SUPER + W")
    eq("... live", close.live, true)
    eq("... legacy chord id", close.legacy_id, "SUPER + W")
    for chord, n in pairs(S.live_report()) do check("live_report: one bind on " .. chord, n == 1) end
    -- the overlay's conflict query still works by chord
    local hits = M.json_decode(S.conflicts("super + q"))
    eq("conflicts(keys) finds the close key", hits[1] and hits[1].id, "window.close")
    -- set / disable / enable by slot id (which contains '#')
    check("set by a slot id with '#'", S.set("window.close#w", "SUPER + ALT + W"):find('"ok":true', 1, true))
    eq("... live", live_on(hl, "SUPER + ALT + W"), 1)
    S.disable("window.close#w")
    eq("disable: off", live_on(hl, "SUPER + ALT + W"), 0)
    eq("... saved against the slot", S.overrides.actions["window.close#w"].disabled, true)
    S.enable("window.close#w")
    eq("enable: back on", live_on(hl, "SUPER + ALT + W"), 1)
    S.reset("window.close#w")
    eq("reset: back to Super+W", live_on(hl, "SUPER + W"), 1)
    check("... with no override left", S.overrides.actions["window.close#w"] == nil)
    -- extra keys point at slots
    local r = M.json_decode(S.add_alias("window.close#w", "SUPER + ALT + Q"))
    check("add_alias on a slot", r.ok == true)
    eq("... is saved as an alias of the slot", S.overrides.added[1].action, "window.close#w")
    eq("... with no chord target", S.overrides.added[1].target, nil)
    local ar
    for _, b in ipairs(M.json_decode(S.dump()).binds) do if b.uid == r.uid then ar = b end end
    eq("... and the dump says which shortcut it is an extra key for", ar.target, "window.close#w")
    eq("... and that shortcut's classic keys", ar.target_original, "SUPER + W")
    -- an alias of an alias points at the original
    local r2 = M.json_decode(S.add_alias(r.uid, "SUPER + ALT + E"))
    eq("an extra key for an extra key points at the slot", S.overrides.added[2].action, "window.close#w")
    -- an alias of an own bind keeps a chord target
    run_as(TMP .. "/own2/hypr/local/a.lua", 'hl.bind("SUPER + ALT + I", hl.dsp.exec_cmd("mine"))')
    local r3 = M.json_decode(S.add_alias("SUPER + ALT + I", "SUPER + ALT + J"))
    eq("an extra key for your own bind keeps the chord target", S.overrides.added[3].target, "SUPER + ALT + I")
    S.remove_added(r.uid)
    S.remove_added(r2.uid)
    S.remove_added(r3.uid)
    eq("remove_added", #S.overrides.added, 0)
    -- a format 1 alias target resolves through the legacy table at apply time
    local S2, hl2 = boot({ overrides = overrides_v2(1, '  added = { { uid = "add-9", kind = "alias", keys = "SUPER + ALT + Q", target = "SUPER + W" } },\n') })
    load_base()
    S2.apply_added()
    check("a leftover chord target in a format 2 file still finds its slot", S2.by_id["add-9"] ~= nil and S2.by_id["add-9"].kb ~= nil)
    eq("... bound once", live_on(hl2, "SUPER + ALT + Q"), 1)
    -- an alias to something gone is skipped and reported
    local S3 = boot({ overrides = overrides_v2(1, '  added = { { uid = "add-8", kind = "alias", keys = "SUPER + ALT + Q", action = "no.such" } },\n') })
    load_base()
    S3.apply_added()
    check("an alias to a vanished action is skipped, with its reason", #S3.skipped_added == 1 and S3.skipped_added[1].reason:find("no.such", 1, true))
end

-- loading: require("config.shortcut_migrate"), or by path when require cannot find it
do
    local S = boot()
    eq("shortcut_migrate is required as config.shortcut_migrate", package.loaded["config.shortcut_migrate"] ~= nil, true)
    check("... and the registry uses it", S.migrate == package.loaded["config.shortcut_migrate"])
    local saved_path = package.path
    package.path = ""
    package.loaded["config.shortcut_migrate"] = nil
    local ok, S2 = pcall(boot)
    package.path = saved_path
    check("it loads by path when require cannot find it", ok and S2 and S2.migrate and S2.migrate.normalize)
end

-- a registry that cannot finish loading still lets binds through, without our tags
do
    HyprShortcuts = nil
    HyprShortcutsPaths = { overrides = TMP .. "/none.lua", config_dir = TMP .. "/nowhere", verify = true }
    local saved_path = package.path
    package.path = ""
    package.loaded["config.shortcut_migrate"] = nil
    local hl = Stub.new()
    local ok = pcall(dofile, REPO .. "/hypr/config/shortcuts.lua")
    package.path = saved_path
    -- (the config_dir fallback also fails, but HOME/.config/hypr/config does not exist in the sandbox)
    check("the passthrough already says it replaces by slot", HyprShortcuts and HyprShortcuts.replaces_slots == true)
    if not ok then
        hl.bind("SUPER + Q", hl.dsp.window.close(), { action = "window.close", description = "close" })
        local ev = hl.events[#hl.events]
        check("a failed registry still binds", ev and ev.keys == "SUPER + Q")
        check("... without the tags", ev and ev.opts and ev.opts.action == nil and ev.opts.description == "close")
    else
        print("NOTE: passthrough branch not reached")
    end
end

-- an unreadable overrides file
do
    local S, hl, dir = boot({ overrides = "this is ( not lua" })
    load_base()
    check("an unreadable file is reported", has_error(S, "Could not read shortcuts-overrides.lua"))
    eq("... and the defaults apply", live_on(hl, "SUPER + Q"), 1)
    S.set("apps.files", "SUPER + F2")
    local kept = false
    local h = io.popen("ls -1 '" .. dir .. "'")
    for name in h:lines() do if name:match("%.broken%-") then kept = true end end
    h:close()
    check("... and the broken file is set aside on the first save", kept)
end

-- the generator
do
    local text = G.build(REPO)
    check("the generator output decodes", M.json_decode(text) ~= nil)
    local doc = M.json_decode(text)
    check("generated_by says how to regenerate", doc.generated_by:find("lua5.4 hypr/tools/gen-shortcut-classic.lua", 1, true))
    -- legacy ids with their conditions
    local by = {}
    for _, s in ipairs(doc.slots) do by[s.slot] = s end
    local function legacy(slot)
        local out = {}
        for _, l in ipairs(by[slot].legacy_ids) do out[#out + 1] = l.id .. "@" .. table.concat(l.when, "+") end
        return table.concat(out, "; ")
    end
    eq("session.lock legacy ids", legacy("session.lock"), "SUPER + L@; SUPER + L #2@bouncer")
    eq("session.menu legacy ids", legacy("session.menu"), "SUPER + ALT + C@; SUPER + ALT + C #2@peaceout")
    eq("the terminal swapped in place; a #2 row only with the base row off", legacy("apps.terminal"), "SUPER + Return@; SUPER + Return #2@lingo")
    eq("quick controls: the same", legacy("quick_controls.open"), "SUPER + X@; SUPER + X #2@topshelf")
    eq("the stale base row is named", by["session.lock"].legacy_ids[2].stale, "SUPER + L")
    eq("a row that needs the base row off says so", by["apps.terminal"].legacy_ids[2].needs_disabled, true)
    eq("carry swapped in place: no #2", legacy("window.carry.left"), "SUPER + SHIFT + Left@")
    eq("Zone's key exists only with Zone", legacy("zone.now"), "SUPER + ALT + Z@zone")
    -- signatures
    eq("a dispatcher signature", by["window.close"].signature.dsp, "window.close")
    check("an exec_cmd signature keeps its command", by["capture.color_picker"].signature.args[1] == "hyprpicker -a -n")
    check("a named function's signature is its text", by["desktop.peek"].signature.fn:find("^function toggleDesktop%(%)") ~= nil)
    eq("a dispatcher with no arguments", by["scratchpad.toggle"].signature.dsp, "workspace.toggle_special")
    check("zoom is a function", by["zoom.in"].signature.fn == "function() zoomfunction(0.3) end", by["zoom.in"].signature.fn)
    check("a closure from carryWindow", by["window.carry_workspace.left"].signature.fn:find("^function%(%)") ~= nil)

    -- the generator refuses an untagged shipped bind, and shipped code that unbinds
    local function fake_repo()
        local dir = new_dir() .. "/repo"
        sh("mkdir -p '" .. dir .. "'")
        sh("cd '" .. REPO .. "' && cp -r --parents hypr/config hypr/tools hypr/hyprbro.lua kickflip/lua kickflip/hooks/install "
            .. "topshelf/hyprland bouncer/hypr lingo/hypr fluid/hooks/install zone/hooks/install peaceout/hooks/install '" .. dir .. "'")
        return dir
    end
    local fake = fake_repo()
    local binds = read(fake .. "/hypr/config/binds.lua")
    local stripped, n = binds:gsub('(hl%.dsp%.window%.close%(%)), { action = "window%.close" }%)', "%1)", 1)
    eq("(the fixture edit applied)", n, 1)
    write(fake .. "/hypr/config/binds.lua", stripped)
    local ok, err = pcall(G.build, fake)
    check("an untagged shipped bind stops the generator", not ok and tostring(err):find("has no action", 1, true), err)
    local fake2 = fake_repo()
    local frag = read(fake2 .. "/bouncer/hypr/60-bouncer.lua")
    write(fake2 .. "/bouncer/hypr/60-bouncer.lua", frag .. '\nhl.unbind("SUPER + L")\n')
    ok, err = pcall(G.build, fake2)
    check("a shipped fragment that unbinds stops the generator", not ok and tostring(err):find("calls hl.unbind", 1, true), err)
end


-- ================================================================================================ review fixes

-- 1. an adopted profile keeps its own, older registry: components must still unbind (no double dispatch)
do
    local S = boot()
    eq("the registry says it replaces by slot", S.replaces_slots, true)
    HyprShortcuts = nil
    local hl = Stub.new()
    Stub.set_globals()
    local fixture = REPO .. "/hypr/test/fixtures"
    dofile(fixture .. "/shortcuts-v2026.12.0.lua") -- the registry supplied in 12.0
    dofile(fixture .. "/binds-v2026.12.0.lua")
    eq("(the old registry does not replace by slot)", HyprShortcuts.replaces_slots, nil)
    local keys = { "SUPER + L", "SUPER + Return", "SUPER + X", "SUPER + ALT + C", "SUPER + SHIFT + Left",
        "SUPER + SHIFT + Right", "SUPER + CONTROL + SHIFT + Left", "SUPER + SHIFT + code:10" }
    local before = {}
    for _, k in ipairs(keys) do before[k] = live_on(hl, k) end
    for _, name in ipairs({ "kickflip", "topshelf", "bouncer", "peaceout", "lingo" }) do component(name) end
    for _, k in ipairs(keys) do
        eq("adopted profile: one live bind on " .. k .. " after the components (was " .. before[k] .. ")", live_on(hl, k), 1)
    end
    local base_had = 0
    for _, k in ipairs(keys) do if before[k] == 1 then base_had = base_had + 1 end end
    check("(the fixture really binds most of those keys, so this is not vacuous)", base_had >= 6, base_had)
end

-- 2. submaps
do
    local S, hl = boot()
    load_base()
    run_as(TMP .. "/sm/hypr/local/sub.lua", [[
hl.define_submap("resize", function()
    hl.bind("Escape", hl.dsp.submap("reset"))
    hl.bind("XF86AudioRaiseVolume", hl.dsp.exec_cmd("submap volume"))
end)
hl.define_submap("other", function() hl.bind("Escape", hl.dsp.submap("reset")) end)
]])
    S.apply_added()
    eq("two submaps each keep their Escape", live_on(hl, "Escape", "any"), 2)
    eq("... one in each", live_on(hl, "Escape", "resize") + live_on(hl, "Escape", "other"), 2)
    eq("a submap volume key and the global one are both live", live_on(hl, "XF86AudioRaiseVolume", "any"), 2)
    check("... the global audio.volume_up included", S.by_id["audio.volume_up"].kb ~= nil)
    eq("no conflicts between a submap and the global map", #S.conflict_list, 0)
    local report = S.live_report()
    for k, n in pairs(report) do check("live_report: at most one bind on " .. k, n <= 1) end
    local rows = 0
    for _, e in ipairs(S.binds) do if e.submap == "resize" then rows = rows + 1 end end
    eq("the registry knows which submap a row belongs to", rows, 2)
    local dumped
    for _, b in ipairs(M.json_decode(S.dump()).binds) do if b.submap == "other" then dumped = b end end
    check("... and the dump says so", dumped ~= nil)
    -- one in a submap and a submap_universal bind count as global
    run_as(TMP .. "/sm/hypr/local/universal.lua", [[
hl.define_submap("u", function() hl.bind("XF86AudioMute", hl.dsp.exec_cmd("universal mute"), { submap_universal = true }) end)
]])
    S.added_applied = nil
    S.apply_added()
    eq("a submap_universal bind collides with the global one", live_on(hl, "XF86AudioMute", "any"), 1)
    check("... and the person's wins", S.by_id["audio.mute"].kb == nil)
    -- a plain global unbind does not touch submap binds
    run_as(TMP .. "/sm/hypr/local/unbind.lua", 'hl.unbind("Escape")')
    eq("an unbind outside a submap leaves submap binds alone", live_on(hl, "Escape", "any"), 2)
end

-- 3. format 1: a take-over's stale base row, and the rows Lingo and Top Shelf made when the base row was off
do
    local function convert(binds, installed, added)
        return M.convert_v1({ binds = binds, added = added or {}, gestures = {} }, classic_doc, installed)
    end
    local out, notes = convert({ ["SUPER + ALT + C"] = { keys = "SUPER + ALT + P" }, ["SUPER + ALT + C #2"] = { keys = "SUPER + ALT + Q" } }, { peaceout = true })
    eq("Peace Out: the live row is the slot", out.actions["session.menu"].keys, "SUPER + ALT + Q")
    check("Peace Out: the stale base row is noted", notes[1] and notes[1]:find("it had no effect", 1, true), notes[1])
    out = convert({ ["SUPER + ALT + C"] = { keys = "SUPER + ALT + P" } }, {})
    eq("Peace Out not installed: the base row is the slot", out.actions["session.menu"].keys, "SUPER + ALT + P")
    -- Lingo / Top Shelf
    out = convert({ ["SUPER + Return"] = { keys = "SUPER + T2" } }, { lingo = true })
    eq("Lingo, base row on: the base row is the slot (swapped in place)", out.actions["apps.terminal"].keys, "SUPER + T2")
    out = convert({ ["SUPER + Return #2"] = { keys = "SUPER + T2" } }, { lingo = true })
    eq("Lingo, base row on: a #2 row is your own bind", out.chords["SUPER + Return"] and out.chords["SUPER + Return"].keys, "SUPER + T2")
    eq("... and touches no action", next(out.actions), nil)
    out, notes = convert({ ["SUPER + Return"] = { disabled = true }, ["SUPER + Return #2"] = { keys = "SUPER + T2" } }, { lingo = true })
    eq("Lingo, base row off: the #2 row is the terminal", out.actions["apps.terminal"] and out.actions["apps.terminal"].keys, "SUPER + T2")
    eq("... and the stale base row is dropped", next(out.chords), nil)
    check("... with a note", notes[1] and notes[1]:find("it had no effect", 1, true))
    out = convert({ ["SUPER + X"] = { disabled = true }, ["SUPER + X #2"] = { disabled = true } }, { topshelf = true })
    eq("Top Shelf, base row off: the #2 row is the shelf", out.actions["quick_controls.open"] and out.actions["quick_controls.open"].disabled, true)
    out = convert({ ["SUPER + Return"] = { disabled = true } }, {})
    eq("Lingo not installed: the base row is the terminal, off", out.actions["apps.terminal"].disabled, true)
end

-- 4. a person's own binds were numbered after the shipped ones
do
    local function convert(binds, installed, added)
        return M.convert_v1({ binds = binds, added = added or {}, gestures = {} }, classic_doc, installed)
    end
    local out = convert({ ["SUPER + L #3"] = { keys = "SUPER + K" }, ["SUPER + L #4"] = { disabled = true } }, { bouncer = true })
    eq("with Bouncer, the person's lock bind (#3) is now plain SUPER + L", out.chords["SUPER + L"] and out.chords["SUPER + L"].keys, "SUPER + K")
    eq("... the next one is SUPER + L #2", out.chords["SUPER + L #2"] and out.chords["SUPER + L #2"].disabled, true)
    eq("... and the lock itself is untouched", out.actions["session.lock"], nil)
    out = convert({}, { bouncer = true }, { { uid = "a", kind = "alias", keys = "SUPER + J", target = "SUPER + L #3" },
        { uid = "b", kind = "alias", keys = "SUPER + I", target = "SUPER + L #2" } })
    eq("an alias of the person's bind follows its new id", out.added[1].target, "SUPER + L")
    eq("an alias of Bouncer's row is an alias of the lock", out.added[2].action, "session.lock")
    out = convert({ ["SUPER + Return #3"] = { keys = "SUPER + T3" }, ["SUPER + Return"] = { disabled = true },
        ["SUPER + Return #2"] = { keys = "SUPER + T2" } }, { lingo = true })
    eq("Lingo's #2 row (base off) is the terminal", out.actions["apps.terminal"].keys, "SUPER + T2")
    eq("... and #3 is the person's own Super+Return", out.chords["SUPER + Return"] and out.chords["SUPER + Return"].keys, "SUPER + T3")

    -- the registry numbers untagged binds only, and can say what the old id was (for saved notes)
    local v1 = 'return { binds = { ["SUPER + L #3"] = { keys = "SUPER + K" }, ["SUPER + Return"] = { disabled = true },'
        .. ' ["SUPER + Return #2"] = { keys = "SUPER + T2" } },\n added = { { uid = "add-1", kind = "alias", keys = "SUPER + ALT + K", target = "SUPER + L #3" } } }\n'
    local S, hl = boot({ overrides = v1, fragments = { "60-bouncer.lua", "70-lingo.lua" } })
    load_base()
    component("bouncer")
    component("lingo")
    run_as(TMP .. "/own3/hypr/local/lock.lua", 'hl.bind("SUPER + L", hl.dsp.exec_cmd("my lock"))\nhl.bind("SUPER + Return", hl.dsp.exec_cmd("my term"))')
    S.apply_added()
    local mine = S.by_id["super + l"]
    check("your own lock bind is plain SUPER + L (shipped binds are not counted)", mine ~= nil and mine.from_local)
    eq("... and its saved change landed on it", mine and mine.effective, "SUPER + K")
    eq("Bouncer's lock stays on SUPER + L", S.by_id["session.lock"].effective, "SUPER + L")
    local alias = S.by_id["add-1"]
    check("the extra key for your bind points at your bind", alias and alias.dispatcher == mine.dispatcher)
    eq("Lingo's terminal got the #2 row's change", S.by_id["apps.terminal"].effective, "SUPER + T2")
    eq("... and your own Super+Return stays where you put it", S.by_id["super + return"].effective, "SUPER + Return")
    local legacy
    for _, b in ipairs(M.json_decode(S.dump()).binds) do if b.id == "SUPER + L" then legacy = b.legacy_id end end
    eq("the dump names the old id, for notes", legacy, "SUPER + L #3")
end

-- 5. tags on a bind from local/*.lua are ignored
do
    local S, hl = boot()
    load_base()
    local close = S.by_id["window.close"].dispatcher
    run_as(TMP .. "/tag1/hypr/local/a.lua", 'hl.bind("SUPER + K", hl.dsp.exec_cmd("firefox"), { action = "window.close" })')
    eq("a tagged local bind does not replace the shipped slot", S.by_id["window.close"].dispatcher, close)
    eq("... Super+Q still closes", live_on(hl, "SUPER + Q"), 1)
    check("... and the person's bind is their own", S.by_id["super + k"] ~= nil and S.by_id["super + k"].slot == nil)
    eq("... live", live_on(hl, "SUPER + K"), 1)

    local S2, hl2 = boot()
    load_base()
    local wordcraft = S2.by_id["apps.wordcraft"].dispatcher
    run_as(TMP .. "/tag2/hypr/local/b.lua", 'hl.unbind("ALT + W")\nhl.bind("SUPER + Y", hl.dsp.exec_cmd("mine"), { action = "apps.wordcraft" })')
    eq("the wordcraft stays unbound on W", live_on(hl2, "ALT + W"), 0)
    eq("... and keeps its dispatcher", S2.by_id["apps.wordcraft"].dispatcher, wordcraft)
    eq("... the person's Y is live", live_on(hl2, "SUPER + Y"), 1)
    check("... and it is not the wordcraft", S2.by_id["super + y"] ~= nil and S2.by_id["super + y"].slot == nil)
    eq("... and the wordcraft has no live bind", S2.by_id["apps.wordcraft"].kb, nil)
end

-- 6. caller detection through pcall and helpers
do
    local S, hl = boot()
    load_base()
    run_as(TMP .. "/pc/hypr/local/p.lua", [[
local function mine(keys) return hl.bind(keys, hl.dsp.exec_cmd("mine")) end
pcall(hl.bind, "SUPER + K", hl.dsp.exec_cmd("viapcall"))
mine("SUPER + J")
pcall(hl.unbind, "SUPER + Q")
]])
    check("pcall(hl.bind) from a local file is a local bind", S.by_id["super + k"] and S.by_id["super + k"].from_local)
    check("a helper in a local file binds as local", S.by_id["super + j"] and S.by_id["super + j"].from_local)
    check("pcall(hl.unbind) from a local file is honored", not has_error(S, "shipped code unbinds"))
    eq("... Super+Q is unbound", live_on(hl, "SUPER + Q"), 0)
    -- and pcall from a shipped file is still shipped
    run_as(TMP .. "/pc2/hypr/config/shipped.lua", 'pcall(hl.unbind, "ALT + E")')
    check("pcall(hl.unbind) from a shipped file is still flagged", has_error(S, "shipped code unbinds tagged slot apps.files"))
end

-- 7. the byte-identical unbind rule needs the old owner to have held the key
do
    local ed = editions_json('[{"slot":"scratchpad.toggle","from":"SUPER + S","to":"SUPER + ALT + D"},'
        .. '{"slot":"studio.open","from":"SUPER + SHIFT + X","to":"SUPER + S"}]')
    local dir = new_dir()
    local file = 'hl.unbind("SUPER + S")\n'
    write(dir .. "/hypr/local/no-scratchpad.lua", file)
    write(dir .. "/snapshot/local/no-scratchpad.lua", file)
    local body = '  actions = { ["scratchpad.toggle"] = { keys = "SUPER + ALT + P" } },\n'
        .. '  history = { { at = "2026-12-13", did = "edition 1 -> 2", kept = "' .. dir .. '/snapshot/" } },\n'
    local S, hl = boot({ editions = ed, overrides = overrides_v2(2, body) })
    load_base()
    assert(loadfile(dir .. "/hypr/local/no-scratchpad.lua"))()
    eq("the person had moved the scratchpad off Super+S: the old unbind never touched anything", live_on(hl, "SUPER + S"), 1)
    eq("... Studio keeps its key", S.by_id["studio.open"].effective, "SUPER + S")
    eq("... the remapped scratchpad is untouched", live_on(hl, "SUPER + ALT + P"), 1)
    eq("... and nothing is marked unbound", S.by_id["scratchpad.toggle"].unbound_by, nil)
    check("... no load error", #S.load_errors == 0, S.load_errors[1])
end

-- 8. a malformed format 1 file
do
    local bad = 'return { binds = 5, added = {} }\n'
    local S, hl, dir = boot({ overrides = bad })
    load_base()
    check("a malformed format 1 file does not bring the registry down", S ~= nil and S.by_id["apps.editor"] ~= nil)
    check("... it is a load error", has_error(S, "Could not convert shortcuts-overrides.lua"))
    eq("... nothing from it is applied", live_on(hl, "SUPER + T"), 1)
    eq("... the file is untouched", read(dir .. "/shortcuts-overrides.lua"), bad)
    S.set("apps.files", "SUPER + F2")
    local kept
    local h = io.popen("ls -1 '" .. dir .. "'")
    for name in h:lines() do if name:match("%.broken%-") then kept = dir .. "/" .. name end end
    h:close()
    check("a later save sets it aside instead of overwriting it", kept ~= nil and read(kept) == bad)
    -- the conversion's notes reach the overlay as load errors
    local v1 = 'return { binds = { ["SUPER + L"] = { keys = "SUPER + J" }, ["SUPER + ALT + I"] = { keys = "SUPER + ALT + B" } } }\n'
    local S2 = boot({ overrides = v1, fragments = { "60-bouncer.lua" } })
    check("the stale row's note is a load error", has_error(S2, "it had no effect"))
    check("an unresolved id's note is a load error", has_error(S2, "SUPER + ALT + I"))
end

-- 9. saving after a format 1 load
do
    local v1 = 'return { binds = { ["SUPER + T"] = { keys = "SUPER + Y" } }, my_notes = { a = 1 }, gestures = {} }\n'
    local S, hl, dir = boot({ overrides = v1 })
    load_base()
    S.set("apps.files", "SUPER + F2")
    local saved = M.load_person_file(read(dir .. "/shortcuts-overrides.lua"))
    eq("unknown top-level keys survive the conversion and the save", saved and saved.my_notes and saved.my_notes.a, 1)
    local S2, _, dir2 = boot({ overrides = overrides_v2(1, '  extra_thing = "keep me",\n') })
    load_base()
    S2.set("apps.files", "SUPER + F2")
    local saved2 = M.load_person_file(read(dir2 .. "/shortcuts-overrides.lua"))
    eq("... and survive a save of a format 2 file", saved2 and saved2.extra_thing, "keep me")

    -- no legacy table: do not convert, never write a lossy file
    local v1b = 'return { binds = { ["SUPER + T"] = { keys = "SUPER + Y" }, ["SUPER + ALT + I"] = { keys = "SUPER + ALT + B" } } }\n'
    local S3, hl3, dir3 = boot({ overrides = v1b, classic = TMP .. "/no-such-classic.json" })
    load_base()
    run_as(TMP .. "/inc/hypr/local/i.lua", 'hl.bind("SUPER + ALT + I", hl.dsp.exec_cmd("mine"))')
    eq("without the legacy table the session is marked incomplete", S3.convert_incomplete, true)
    eq("... nothing is guessed for shipped shortcuts", S3.by_id["apps.editor"].effective, "SUPER + T")
    eq("... changes to the person's own binds still apply", S3.by_id["super + alt + i"].effective, "SUPER + ALT + B")
    local res = S3.set("apps.files", "SUPER + F2")
    check("... a save is refused with a clear message", res:find("this session only", 1, true) ~= nil, res)
    eq("... the change itself works for this session", live_on(hl3, "SUPER + F2"), 1)
    eq("... the file is as it was", read(dir3 .. "/shortcuts-overrides.lua"), v1b)
    local h = io.popen("ls -1 '" .. dir3 .. "'")
    local files = {}
    for name in h:lines() do files[#files + 1] = name end
    h:close()
    check("... and no backup or conversion was written", #files == 1, table.concat(files, ","))
    -- the installer copies the data files before the Lua files
    local hook = read(REPO .. "/core/hooks/install")
    local jpos = hook:find('"$src"/config/*.json', 1, true)
    local lpos = hook:find('"$src"/config/*.lua', 1, true)
    check("core/hooks/install copies config/*.json before config/*.lua", jpos and lpos and jpos < lpos)
end

-- 10. the panic keys are never displaced
do
    local S, hl = boot({ overrides = overrides_v2(1,
        '  actions = { ["apps.files"] = { keys = "SUPER + CONTROL + ALT + SHIFT + B" } },\n'
        .. '  added = { { uid = "add-1", kind = "alias", keys = "SUPER + CONTROL + ALT + B", action = "window.close" } },\n') })
    load_base()
    HYPRBRO_NO_AUTORUN = true
    local L = dofile(REPO .. "/hypr/hyprbro.lua")
    L.bind_keys(L.paths({ home = "/nonexistent-home" }), hl)
    run_as(TMP .. "/panic/hypr/local/b.lua", 'hl.bind("SUPER + CONTROL + ALT + B", hl.dsp.exec_cmd("mine"))')
    S.apply_added()
    check("Bail stays live", S.by_id["safety.bail"].kb ~= nil)
    check("Unbail stays live", S.by_id["safety.unbail"].kb ~= nil)
    eq("one live bind on the Bail key", live_on(hl, "SUPER + CONTROL + ALT + B"), 1)
    eq("one live bind on the Unbail key", live_on(hl, "SUPER + CONTROL + ALT + SHIFT + B"), 1)
    check("the person's binds on those keys are the ones displaced", S.by_id["add-1"].kb == nil and S.by_id["super + control + alt + b"].kb == nil
        and S.by_id["apps.files"].kb == nil)
    local reasons = 0
    for _, c in ipairs(S.conflict_list) do if c.reason == "that key is the panic key" then reasons = reasons + 1 end end
    eq("each displacement is a conflict that says why", reasons, 3)
    eq("... naming the panic key", S.conflict_list[1].yours.kind, "panic key")
end

-- 11. hl.unbind("all") from a local file
do
    local S, hl = boot()
    load_base()
    local originally_live = 0
    for _, e in ipairs(S.binds) do if e.kb then originally_live = originally_live + 1 end end
    eq("five retired defaults have no key to unbind", originally_live, #S.binds - 5)
    run_as(TMP .. "/all/hypr/local/none.lua", 'hl.unbind("all")')
    local live, marked = 0, 0
    for _, e in ipairs(S.binds) do
        if e.kb ~= nil then live = live + 1 end
        if e.unbound_by then marked = marked + 1 end
    end
    eq("unbind all: no row keeps a live bind", live, 0)
    eq("... every previously live row says who unbound it", marked, originally_live)
    check("... the file and line are named", S.binds[1].unbound_by:find("none.lua:1", 1, true) ~= nil, S.binds[1].unbound_by)
    local report = S.live_report()
    check("... and the live report is empty", next(report) == nil)
    check("... with no load error", #S.load_errors == 0)
end

-- The "Your shortcuts moved" notice: queued once after the load on the new edition, never under --verify-config,
-- never after going back, never twice.
do
    local snap = new_dir() .. "/snap"
    sh("mkdir -p '" .. snap .. "'")
    local pending = '{"edition": 2, "changes": [{"slot": "window.close#w", "from": "SUPER + W", "to": null}], "sent_at": null}'
    write(snap .. "/pending-notice.json", pending)
    local ov = 'return { version = 2, edition = 2, actions = {}, history = { { at = "x", did = "edition 1 -> 2", kept = "'
        .. snap .. '/" } } }\n'
    local ed = editions_json('[{"slot": "window.close#w", "from": "SUPER + W", "to": null}]')
    local function run_case(overrides, verify)
        local S = boot({ overrides = overrides, editions = ed, write = not verify })
        local cmds = {}
        HyprShortcutsPaths.exec = function(c) cmds[#cmds + 1] = c end
        HyprShortcutsPaths.bro = "/stub/bin/bro"
        load_base()
        S.apply_added()
        S.apply_added()
        return cmds
    end
    local c = run_case(ov, false)
    eq("notice: queued once", #c, 1)
    check("notice: runs bro shortcuts notice", c[1] and c[1]:find("'/stub/bin/bro' shortcuts notice", 1, true), c[1])
    eq("notice: not under --verify-config", #run_case(ov, true), 0)
    eq("notice: not after going back (edition 1)", #run_case((ov:gsub("edition = 2,", "edition = 1,")), false), 0)
    write(snap .. "/pending-notice.json", (pending:gsub('"sent_at": null', '"sent_at": "2026-12-15T00:00:00Z"')))
    eq("notice: not once it was sent", #run_case(ov, false), 0)
end

-- SUPER + 1..3: the display named in MONITORn, else the nth from the left, else desktop n
do
    boot({})
    load_base()
    local plugged, went = {}, nil
    hl.get_monitors = function() return { table.unpack(plugged) } end
    hl.get_monitor = function(name) for _, m in ipairs(plugged) do if m.name == name then return m end end end
    hl.dispatch = function(d) went = d.args[1].monitor or d.args[1].workspace end
    local function press(n)
        for _, b in ipairs(hl.live) do
            if b.keys:lower():gsub("%s", "") == "super+code:" .. (9 + n) then went = nil b.dispatcher() return went end
        end
    end
    plugged = { { name = "eDP-1", x = 0, y = 0 } }
    eq("one display: SUPER + 1 is desktop 1", press(1), "m~1")
    eq("one display: SUPER + 2 is desktop 2", press(2), "m~2")
    plugged = { { name = "eDP-1", x = 1920, y = 1080 }, { name = "DP-2", x = 3840, y = 0 }, { name = "DP-1", x = 0, y = 0 } }
    eq("three displays count from the left", press(1) .. press(2) .. press(3), "DP-1eDP-1DP-2")
    table.remove(plugged)
    plugged[1].x, plugged[2].x = 0, 0
    eq("one above the other counts from the top", press(1) .. press(2) .. press(3), "DP-2eDP-1m~3")
    MONITOR1 = "eDP-1"
    MONITOR2 = "HDMI-A-1"
    eq("a named display wins, and one that is unplugged is its desktop", press(1) .. press(2), "eDP-1m~2")
    MONITOR1, MONITOR2 = "", ""
end

print(string.format("shortcut registry: %d passed, %d failed", pass, fail))
os.exit(fail == 0 and 0 or 1)
