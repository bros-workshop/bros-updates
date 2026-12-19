-- Unit tests for carrying a hand-edited binds.lua over to shortcuts saved by name (Spec C), the shipped baselines
-- (hypr/config/shortcut-baselines.json) and the plan step the install hook uses (hypr/config/shortcut_migrate.lua).
-- Plain Lua: no compositor. Run through the test guard:
--     tools/testguard run bash core/test/run.sh shortcuts
-- (run.sh passes the repository and a private temp folder: lua5.4 t_shortcut_carry.lua <repo> <tmpdir>)
do -- test guard: docs/TEST-GUARD.md
    local sandbox = os.getenv("HYPRBRO_TEST_SANDBOX")
    if not sandbox or sandbox == "" then
        io.stderr:write("test guard: HYPRBRO_TEST_SANDBOX is not set; run this through tools/testguard run\n")
        os.exit(3)
    end
end

local REPO, TMP = arg[1], arg[2]
assert(REPO and TMP, "usage: t_shortcut_carry.lua <repo> <tmpdir>")
local M = dofile(REPO .. "/hypr/config/shortcut_migrate.lua")

local pass, fail = 0, 0
local function check(name, cond, extra)
    if cond then pass = pass + 1
    else fail = fail + 1 print("FAIL: " .. name .. (extra ~= nil and (" -- " .. tostring(extra)) or "")) end
end
local function eq(name, got, want) check(name, got == want, "got " .. tostring(got) .. ", wanted " .. tostring(want)) end
local function read(path) local f = assert(io.open(path, "rb")) local t = f:read("a") f:close() return t end
local function count(t) local n = 0 for _ in pairs(t) do n = n + 1 end return n end

local classic = assert(M.json_decode(read(REPO .. "/hypr/config/shortcut-classic.json")))
local baselines = assert(M.json_decode(read(REPO .. "/hypr/config/shortcut-baselines.json")))
local V120 = read(REPO .. "/hypr/test/fixtures/binds-v2026.12.0.lua")
local V121 = read(REPO .. "/hypr/test/fixtures/binds-v2026.12.1.lua")
local SHA120, SHA121 = M.sha256(V120), M.sha256(V121)

-- replace exactly one occurrence of `old` (plain text)
local function edit(text, old, new)
    local s, e = text:find(old, 1, true)
    assert(s, "fixture edit: not found: " .. old)
    assert(not text:find(old, e + 1, true), "fixture edit: not unique: " .. old)
    return text:sub(1, s - 1) .. new .. text:sub(e + 1)
end

---------------------------------------------------------------------------
-- sha256 and the baselines file
---------------------------------------------------------------------------
eq("sha256 empty", M.sha256(""), "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855")
eq("sha256 abc", M.sha256("abc"), "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")
eq("sha256 two blocks", M.sha256(string.rep("a", 1000)), "41edece42d63e8d9bf515a9ba6932e1c20cbc9f5a5d134645adb5db1b9737ea3")

check("baselines: the public 12.0 binds.lua is listed", M.find_baseline(baselines, SHA120) ~= nil)
eq("published 12.0 fixture", SHA120, "ec2826676e8d8b143eab2b2ff4774c8968df91d3008fd828edcc41a26ba09171")
eq("published 12.1 and 12.2 fixture", SHA121, "6a9acfb08e2bb3a7b5c1a48b6ac542fa66db7b9ce2fff46c8e1e92988f6949df")
check("baselines: 12.1 and 12.2 are listed", M.find_baseline(baselines, SHA121) ~= nil)
check("baselines: the separate 12.1 workbench version stays supported",
    M.find_baseline(baselines, "046e299ed7c05668618f14297faef498ac71bb36997825509d0e2356a8dfa014") ~= nil)
check("baselines: the current binds.lua is listed",
    M.find_baseline(baselines, M.sha256(read(REPO .. "/hypr/config/binds.lua"))) ~= nil)
do
    local slots = {}
    for _, s in ipairs(classic.slots) do slots[s.slot] = true end
    local editions = assert(M.json_decode(read(REPO .. "/hypr/config/shortcut-editions.json")))
    for _, edition in ipairs(editions.editions) do
        for _, change in ipairs(edition.changes) do
            if change.from == nil and change.to then slots[change.slot] = true end
        end
    end
    local bad
    for _, b in ipairs(baselines.baselines) do
        for _, x in ipairs(b.binds) do if not slots[x.slot] then bad = b.name .. ": " .. tostring(x.slot) end end
    end
    check("baselines: each slot is classic or explicitly introduced by an edition", bad == nil, bad)
    -- recomputing an entry from the fixture gives the frozen one (signatures are the shared recipe)
    local again = M.baseline_from_text(V120, "12.0", classic)
    local frozen = M.find_baseline(baselines, SHA120)
    eq("baselines: 12.0 binds recompute identically", M.json_encode(again.binds), M.json_encode(frozen.binds))
    eq("baselines: 12.0 lines recompute identically", M.json_encode(again.lines), M.json_encode(frozen.lines))
end
-- the carried file's header means what binds.lua means: every line of it is in the shipped file
do
    local shipped = read(REPO .. "/hypr/config/binds.lua")
    for line in M.CARRY_HEADER_LOCALS:gmatch("[^\n]+") do
        check("header line is in the shipped binds.lua: " .. line, shipped:find(line, 1, true) ~= nil)
    end
end

---------------------------------------------------------------------------
-- an unchanged file: nothing to do, and absent newer keys never count as deletions
---------------------------------------------------------------------------
do
    local r = M.carry_binds(V120, baselines, SHA120)
    eq("unchanged 12.0: no error", r.error, nil)
    eq("unchanged 12.0: all unchanged", r.unchanged, 100)
    eq("unchanged 12.0: nothing changed", #r.changed, 0)
    eq("unchanged 12.0: nothing removed (no Sys_Req row in 12.0 is not a deletion)", #r.removed, 0)
    eq("unchanged 12.0: nothing carried", #r.carried, 0)
    eq("unchanged 12.0: nothing left", #r.left, 0)
    -- the public 12.0 file compared with the 12.1 map would have looked edited: the matching baseline matters
    local wrong = M.carry_binds(V120, baselines, SHA121)
    check("12.0 against the 12.1 baseline differs (why the manifest's start sha is used)",
        #wrong.removed > 0 or #wrong.left > 0)
    local r121 = M.carry_binds(V121, baselines, SHA121)
    eq("unchanged 12.1: all unchanged", r121.unchanged, 102)
    eq("unchanged 12.1: nothing left", #r121.left + #r121.removed + #r121.changed + #r121.carried, 0)
end

---------------------------------------------------------------------------
-- the four cases the manager named, together in one edited copy of the 12.0 file
---------------------------------------------------------------------------
local FOUR = V120
FOUR = edit(FOUR, 'hl.bind(mainMod .. " + T",          hl.dsp.exec_cmd(launchPrefix .. EDITOR))',
    'hl.bind(mainMod .. " + Y",          hl.dsp.exec_cmd(launchPrefix .. EDITOR))')          -- changed chord
FOUR = edit(FOUR, 'hl.bind(mainMod .. " + W",          hl.dsp.window.close())\n', '')       -- removed bind
FOUR = FOUR .. '\nhl.bind(mainMod .. " + B", hl.dsp.exec_cmd(launchPrefix .. "firefox"))\n'  -- added launcher
FOUR = edit(FOUR, 'local mainMod = "SUPER"\n',
    'local mainMod = "SUPER"\n-- my gaps\nhl.config({ general = { gaps_in = 2 } })\n')         -- a non-bind line
do
    local r = M.carry_binds(FOUR, baselines, SHA120)
    eq("four: no error", r.error, nil)
    eq("four: baseline named", r.baseline, "12.0")
    eq("four: one changed", #r.changed, 1)
    eq("four: editor slot", r.changed[1] and r.changed[1].slot, "apps.editor")
    eq("four: editor to SUPER + Y", r.changed[1] and r.changed[1].to, "SUPER + Y")
    eq("four: editor from SUPER + T", r.changed[1] and r.changed[1].from, "SUPER + T")
    eq("four: one removed", #r.removed, 1)
    eq("four: SUPER + W close removed", r.removed[1] and r.removed[1].slot, "window.close#w")
    eq("four: one carried", #r.carried, 1)
    check("four: the launcher line carried verbatim",
        r.carried[1] and r.carried[1].text == 'hl.bind(mainMod .. " + B", hl.dsp.exec_cmd(launchPrefix .. "firefox"))')
    eq("four: one left", #r.left, 1)
    check("four: the hl.config line is left for you", r.left[1] and r.left[1].text:find("hl.config", 1, true) ~= nil,
        r.left[1] and r.left[1].text)
    eq("four: its line number", r.left[1] and r.left[1].line, 6)
    eq("four: the rest unchanged", r.unchanged, 98)

    -- the carried file runs on its own and makes exactly that bind
    local text = M.carried_file_text(r.carried, "~/.local/state/hyprbro/shortcuts/x/config/binds.lua")
    local again = M.eval_binds(text, "carried-from-binds.lua")
    eq("carried file: no error", again.error, nil)
    eq("carried file: one bind", #again.binds, 1)
    eq("carried file: on SUPER + B", again.binds[1] and again.binds[1].chord, "SUPER + B")
    check("carried file: says where the original is", text:find("x/config/binds.lua", 1, true) ~= nil)

    -- merged into the overrides: the person's own saved change for a slot wins and is listed
    local data = { version = 2, edition = 1, actions = { ["apps.editor"] = { keys = "SUPER + E" } } }
    local merged, kept = M.merge_carry(data, r)
    eq("merge: the removed slot is turned off", data.actions["window.close#w"] and data.actions["window.close#w"].disabled, true)
    eq("merge: the saved editor key wins", data.actions["apps.editor"].keys, "SUPER + E")
    eq("merge: one merged", #merged, 1)
    eq("merge: one kept yours", #kept, 1)
    eq("merge: kept yours names the slot", kept[1] and kept[1].slot, "apps.editor")
    local data2 = { actions = {} }
    M.merge_carry(data2, r)
    eq("merge: without a saved change the editor moves", data2.actions["apps.editor"].keys, "SUPER + Y")
end

---------------------------------------------------------------------------
-- a changed mainMod: every bind that used it moves, and the line itself is left for you
---------------------------------------------------------------------------
do
    local alt = edit(V120, 'local mainMod = "SUPER"', 'local mainMod = "ALT"')
    local r = M.carry_binds(alt, baselines, SHA120)
    check("mainMod: many changed", #r.changed > 50, #r.changed)
    eq("mainMod: nothing removed", #r.removed, 0)
    eq("mainMod: the line is left", #r.left, 1)
    check("mainMod: left line text", r.left[1] and r.left[1].text:find('"ALT"', 1, true) ~= nil)
end

---------------------------------------------------------------------------
-- a function bind changed: left for you, with its reason; the shipped one is back on that key
---------------------------------------------------------------------------
do
    local fnc = edit(V120, 'local target = active and active.name == "desktop" and "previous" or "name:desktop"',
        'local target = "name:desktop"')
    local r = M.carry_binds(fnc, baselines, SHA120)
    eq("function: nothing removed (the key is not deleted)", #r.removed, 0)
    eq("function: nothing carried", #r.carried, 0)
    local why_fn, why_line
    for _, l in ipairs(r.left) do
        if l.why:find("Lua function", 1, true) then why_fn = l end
        if l.why:find("not a shortcut", 1, true) then why_line = l end
    end
    check("function: the bind is left with its reason", why_fn ~= nil and why_fn.why:find("desktop.peek", 1, true) ~= nil,
        why_fn and why_fn.why)
    check("function: the edited body line is left too", why_line ~= nil and why_line.text:find("name:desktop", 1, true) ~= nil)
end

---------------------------------------------------------------------------
-- an added line that uses a name only binds.lua defines; a loop; a duplicate signature moved
---------------------------------------------------------------------------
do
    local own = V121 .. '\nlocal myTerm = "foot"\nhl.bind(mainMod .. " + ALT + T", hl.dsp.exec_cmd(myTerm))\n'
        .. 'for i = 1, 2 do hl.bind(mainMod .. " + F" .. i, hl.dsp.exec_cmd("echo " .. i)) end\n'
    own = edit(own, 'hl.bind("Print", hl.dsp.exec_cmd(copyRegionShot))', 'hl.bind("F12", hl.dsp.exec_cmd(copyRegionShot))')
    local r = M.carry_binds(own, baselines, SHA121)
    eq("own: nothing carried", #r.carried, 0)
    eq("own: one changed (Print -> F12, its two siblings stay)", #r.changed, 1)
    eq("own: the region shot slot moved", r.changed[1] and r.changed[1].slot, "capture.region_to_clipboard")
    local reasons = {}
    for _, l in ipairs(r.left) do reasons[#reasons + 1] = l.why end
    local all = table.concat(reasons, " | ")
    check("own: the helper name is the reason", all:find("`myTerm`", 1, true) ~= nil, all)
    check("own: the loop is the reason", all:find("loop", 1, true) ~= nil, all)
    check("own: the local line is listed", all:find("not a shortcut", 1, true) ~= nil, all)
end

---------------------------------------------------------------------------
-- files BrOS cannot run, or cannot place: nothing carried, the whole file left
---------------------------------------------------------------------------
do
    local broken = V120 .. "\nthis is not lua\n"
    local r = M.carry_binds(broken, baselines, SHA120)
    check("error: reported", r.error ~= nil)
    eq("error: whole file left", #r.left, 1)
    eq("error: nothing carried", #r.carried + #r.changed + #r.removed, 0)

    local sneaky = V120 .. '\nio.open("/tmp/x", "w")\n'
    local r2 = M.carry_binds(sneaky, baselines, SHA120)
    check("sandbox: no io", r2.error ~= nil and r2.error:find("io", 1, true) ~= nil, r2.error)
    local exec = V120 .. '\nos.execute("true")\n'
    check("sandbox: no os.execute", M.carry_binds(exec, baselines, SHA120).error ~= nil)
    local forever = V120 .. "\nwhile true do end\n"
    local r3 = M.carry_binds(forever, baselines, SHA120)
    check("sandbox: a time limit", r3.error ~= nil and r3.error:find("too long", 1, true) ~= nil, r3.error)

    local r4 = M.carry_binds(FOUR, baselines, string.rep("0", 64))
    check("unknown start: reported", r4.error ~= nil)
    eq("unknown start: whole file left", #r4.left, 1)
end

---------------------------------------------------------------------------
-- comments and strings: a commented-out bind is not a bind, a string with "--" is not a comment
---------------------------------------------------------------------------
do
    local nc, mk = M.lex_masks('a("--x") -- c\n--[[ b\nc ]] d [[e\nf]] g')
    eq("lex: line comment blanked, string kept", nc:sub(1, 13), 'a("--x")     ')
    eq("lex: lengths kept", #nc, #mk)
    check("lex: block comment blanked", not nc:find("b", 1, true))
    check("lex: long string kept in nocomment", nc:find("[[e", 1, true) ~= nil)
    local commented = edit(V120, 'hl.bind(mainMod .. " + W",          hl.dsp.window.close())',
        '-- hl.bind(mainMod .. " + W",          hl.dsp.window.close())')
    local r = M.carry_binds(commented, baselines, SHA120)
    eq("commented out: removed", #r.removed, 1)
    eq("commented out: nothing left", #r.left, 0)
end

---------------------------------------------------------------------------
-- plan: format 1 conversion, a merge and an edition, in one file written by the same renderer
---------------------------------------------------------------------------
do
    local v1 = 'return { binds = { ["SUPER + T"] = { keys = "SUPER + U" } }, added = {} }\n'
    local data, info = M.read_overrides(v1, classic, {})
    eq("read: format 1 seen", info.format, 1)
    eq("read: converted by slot", data.actions["apps.editor"] and data.actions["apps.editor"].keys, "SUPER + U")
    local d2, i2 = M.read_overrides(nil, classic, {})
    eq("read: no file is format 0", i2.format, 0)
    check("read: no file gives an empty table", d2 and count(d2.actions) == 0)
    local d3, e3 = M.read_overrides("return 5", classic, {})
    check("read: a broken file is an error", d3 == nil and e3 ~= nil)
    local d4, e4 = M.read_overrides("return { version = 3 }", classic, {})
    check("read: a newer format is refused, never rewritten", d4 == nil and tostring(e4):find("newer", 1, true) ~= nil)
end

print(string.format("t_shortcut_carry: %d ok, %d FAIL", pass, fail))
os.exit(fail == 0 and 0 or 1)
