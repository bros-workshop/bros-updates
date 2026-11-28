-- Unit tests for hypr/hyprbro.lua with a stub `hl` and a fake /proc. Run: lua5.5 test_loader.lua <repo> <tmpdir>
local REPO, TMP = arg[1], arg[2]
assert(REPO and TMP, "usage: test_loader.lua <repo> <tmpdir>")
HYPRBRO_NO_AUTORUN = true
local L = dofile(REPO .. "/hypr/hyprbro.lua")

-- Hyprland's require: an absolute path with a glob loads every match (pcall each; a failure becomes an
-- empty table and a config error), no match = error "... wildcard ...". Everything else: plain Lua.
local plain_require = require
POPENS = 0
local real_popen = io.popen
io.popen = function(...) POPENS = POPENS + 1 return real_popen(...) end
require = function(name)
    if type(name) == "string" and name:sub(1, 1) == "/" and name:find("*", 1, true) then
        local dir, pat = name:match("^(.*)/([^/]*)$")
        local suffix = pat:match("^%*(.*)$") or ""
        local files = {}
        local h = real_popen("ls -1 -- '" .. dir .. "' 2>/dev/null")
        for f in h:lines() do if f:sub(-#suffix) == suffix then files[#files + 1] = f end end
        h:close()
        table.sort(files)
        if #files == 0 then error("module '" .. name .. "' not found: wildcard matched nothing") end
        local res = {}
        for i, f in ipairs(files) do
            local ok, v = pcall(dofile, dir .. "/" .. f)
            if ok then res[i] = (v == nil) and true or v else res[i] = {} end
        end
        return res
    end
    return plain_require(name)
end

local pass, fail = 0, 0
local function check(name, cond, extra)
    if cond then pass = pass + 1 else fail = fail + 1 print("FAIL: " .. name .. (extra and (" — " .. tostring(extra)) or "")) end
end
local function sh(cmd) assert(os.execute(cmd)) end
local function write(path, s)
    sh("mkdir -p '" .. path:match("^(.*)/[^/]*$") .. "'")
    local f = assert(io.open(path, "wb")) f:write(s) f:close()
end
local function read(path) local f = io.open(path, "rb") if not f then return nil end local s = f:read("a") f:close() return s end
local function exists(path) local f = io.open(path, "rb") if f then f:close() return true end return false end

local BOOT = "11111111-2222-3333-4444-555555555555"
local function statline(pid, start)
    local f = { "S" }
    for i = 1, 18 do f[#f + 1] = "0" end
    f[#f + 1] = tostring(start)
    return pid .. " (Hyprland) " .. table.concat(f, " ") .. "\n"
end

-- fresh world: returns opts for L.run
local n = 0
local function world(spec)
    n = n + 1
    local root = TMP .. "/w" .. n
    sh("rm -rf '" .. root .. "' && mkdir -p '" .. root .. "'")
    local proc = root .. "/proc"
    write(proc .. "/sys/kernel/random/boot_id", BOOT .. "\n")
    write(proc .. "/self/stat", statline(spec.pid or 500, spec.start or 9000))
    write(proc .. "/self/cmdline", "Hyprland\0" .. (spec.safe and "--safe-mode\0" or "") .. (spec.verify and "--verify-config\0" or ""))
    for pid, start in pairs(spec.alive or {}) do write(proc .. "/" .. pid .. "/stat", statline(pid, start)) end
    local cfg = root .. "/hypr"
    sh("mkdir -p '" .. cfg .. "/hyprbro' '" .. cfg .. "/local'")
    for name, body in pairs(spec.fragments or {}) do write(cfg .. "/hyprbro/" .. name, body) end
    for name, body in pairs(spec["local"] or {}) do write(cfg .. "/local/" .. name, body) end
    local state = root .. "/state"
    sh("mkdir -p '" .. state .. "'")
    if spec.sessions then write(state .. "/sessions", table.concat(spec.sessions, "\n") .. "\n") end
    if spec.armed then write(state .. "/armed", table.concat(spec.armed, "\n") .. "\n") end
    if spec.bailed then write(state .. "/bailed", "by=user\nreason=test\n") end
    local rt = root .. "/run"
    for sig, lock in pairs(spec.runtime or {}) do
        sh("mkdir -p '" .. rt .. "/hypr/" .. sig .. "'")
        if lock then write(rt .. "/hypr/" .. sig .. "/hyprland.lock", lock .. "\nwayland-1\n") end
    end
    sh("mkdir -p '" .. rt .. "'")
    for pid in pairs(spec.crashreports or {}) do write(root .. "/cache/hyprland/hyprlandCrashReport" .. pid .. ".txt", "boom") end
    return { home = root, cfgdir = cfg, state = state, config = root .. "/cfg", proc = proc, runtime = rt,
             cache = root .. "/cache", now = spec.now or 100000, window = 600 }
end

local function stub()
    local h = { calls = {}, loaded = {}, binds = {}, configs = {}, notes = {}, timers = {}, dispatched = {} }
    h.plugin = { load = function(p) h.loaded[#h.loaded + 1] = p end }
    h.bind = function(keys, fn, opts) h.binds[keys] = fn end
    h.config = function(t) h.configs[#h.configs + 1] = t end
    h.get_config = function(k)
        if k:match("^decoration") then return 1 end
        return nil
    end
    h.animation = function() end
    h.notification = { create = function(t) h.notes[#h.notes + 1] = t.text end }
    h.timer = function(fn, o) h.timers[#h.timers + 1] = fn return {} end
    h.dsp = { exec_cmd = function(c) return { exec = c } end }
    h.dispatch = function(d) h.dispatched[#h.dispatched + 1] = d.exec end
    h.fire = function() for _, t in ipairs(h.timers) do t() end h.timers = {} end
    _G.hl = h -- fragments use the global, like in Hyprland
    return h
end

local function sess(pid, start, epoch, sig, decision)
    return table.concat({ BOOT, pid, start, epoch, sig or ("sig" .. pid), decision or "ok" }, " ")
end

-- 1. fragments in order; broken ones are skipped and recorded; plugins pass through
do
    local o = world { fragments = {
        ["10-alpha.lua"] = "ORDER = (ORDER or '') .. 'a'; hl.plugin.load('/lib/alpha.so')",
        ["20-bravo.lua"] = "error('bravo exploded')",
        ["30-charlie.lua"] = "this is not lua (",
        ["40-delta.lua"] = "ORDER = (ORDER or '') .. 'd'",
        ["5-early.lua"] = "ORDER = (ORDER or '') .. 'e'",
        ["README.md"] = "not a fragment",
    }, ["local"] = { ["10-mine.lua"] = "ORDER = (ORDER or '') .. 'L'", ["20-broken.lua"] = "error('mine')" } }
    ORDER = nil
    local h = stub()
    _G.hl = h
    local st = L.run(o, h)
    check("fragment order (numeric) + local last", ORDER == "eadL", ORDER)
    check("errors counted", st.errors == 3, st.errors)
    check("plugin passed through", h.loaded[1] == "/lib/alpha.so")
    check("plugin attributed to comp", st.plugins[1] and st.plugins[1].comp == "alpha", st.plugins[1] and st.plugins[1].comp)
    check("bravo error text kept", st.fragments[3] and (st.fragments[3].error or ""):find("bravo exploded"), st.fragments[3] and st.fragments[3].error)
    check("syntax error recorded", st.fragments[4] and st.fragments[4].ok == false)
    check("status json written", (read(o.state .. "/loader.json") or ""):find('"errors":3'))
    check("panic key bound", h.binds[L.BAIL_KEYS] ~= nil and h.binds[L.UNBAIL_KEYS] ~= nil)
    check("first session recorded ok", (read(o.state .. "/sessions") or ""):find(" ok\n$"))
    h.fire()
    check("one error notification", #h.notes == 1 and h.notes[1]:find("failed"), h.notes[1])
    -- reload: same process, no new session line, no second notification
    local h2 = stub()
    L.run(o, h2)
    local _, lines = (read(o.state .. "/sessions") or ""):gsub("\n", "")
    check("reload adds no session line", lines == 1, lines)
    h2.fire()
    check("reload: no repeat notification", #h2.notes == 0, h2.notes[1])
end

-- 2. bailed: no fragments, local still loads, plain look, plugins from local refused
do
    local o = world { bailed = true, fragments = { ["10-alpha.lua"] = "RAN_FRAGMENT = true" },
                      ["local"] = { ["a.lua"] = "RAN_LOCAL = true; hl.plugin.load('/x.so')" } }
    RAN_FRAGMENT, RAN_LOCAL = nil, nil
    local h = stub()
    local st = L.run(o, h)
    check("bailed: fragments skipped", RAN_FRAGMENT == nil)
    check("bailed: local loads", RAN_LOCAL == true)
    check("bailed: plugin refused", #h.loaded == 0 and st.plugins[1] and st.plugins[1].why == "bailed")
    check("bailed: plain look applied", #st.plain >= 5, #st.plain)
    h.fire()
    check("bailed: notification", h.notes[1] and h.notes[1]:find("Bailed"), h.notes[1])
end

-- 3. last session crashed (lock left behind, pid gone) -> benched, plugins refused, also after reload
do
    local o = world { sessions = { sess(400, 8000, 99000, "sigA") }, runtime = { sigA = "400" },
                      fragments = { ["10-alpha.lua"] = "hl.plugin.load('/a.so'); RAN = true" } }
    RAN = nil
    local h = stub()
    local st = L.run(o, h)
    check("bench: decision", st.benched == true and st.guard.decision == "bench", st.guard.decision)
    check("bench: fragment still runs", RAN == true)
    check("bench: plugin refused", #h.loaded == 0)
    h.fire()
    check("bench: notification", h.notes[1] and h.notes[1]:find("sitting this session out"), h.notes[1])
    local h2 = stub()
    local st2 = L.run(o, h2)
    check("bench survives reload", st2.benched == true and #h2.loaded == 0)
    check("not bailed by one crash", not exists(o.state .. "/bailed"))
end

-- 4. previous session ended cleanly (runtime dir there, lock gone) -> ok
do
    local o = world { sessions = { sess(400, 8000, 99000, "sigA") }, runtime = { sigA = false },
                      fragments = { ["10-alpha.lua"] = "hl.plugin.load('/a.so')" } }
    local h = stub()
    local st = L.run(o, h)
    check("clean: decision ok", st.guard.decision == "ok", st.guard.decision)
    check("clean: plugin loaded", h.loaded[1] == "/a.so")
end

-- 5. two unclean ends within the window -> auto-bail (sticky file)
do
    local o = world { sessions = { sess(300, 7000, 99500, "sigA"), sess(400, 8000, 99800, "sigB") },
                      runtime = { sigA = "300", sigB = "400" }, fragments = { ["10-alpha.lua"] = "RAN5 = true" } }
    RAN5 = nil
    local h = stub()
    local st = L.run(o, h)
    check("crash loop: bailed", st.bailed == true and st.guard.decision == "bail", st.guard.decision)
    check("crash loop: bailed file by=auto", (read(o.state .. "/bailed") or ""):find("by=auto"))
    check("crash loop: fragments skipped", RAN5 == nil)
end

-- 6. an old crash outside the window + a recent one -> bench only
do
    local o = world { sessions = { sess(300, 7000, 1000, "sigA"), sess(400, 8000, 99800, "sigB") },
                      runtime = { sigA = "300", sigB = "400" } }
    local st = L.run(o, stub())
    check("window: old crash ignored for bail", st.guard.decision == "bench", st.guard.decision)
end

-- 6b. a clean session between two crashes breaks the streak: bench, not bail
do
    local o = world { sessions = { sess(200, 6000, 99400, "sigA"), sess(300, 7000, 99500, "sigB"), sess(400, 8000, 99800, "sigC") },
                      runtime = { sigA = "200", sigB = false, sigC = "400" } }
    local st = L.run(o, stub())
    check("streak: clean in between -> bench only", st.guard.decision == "bench", st.guard.decision)
end

-- 7. a still-running instance (e.g. a nested test Hyprland) is not a crash
do
    local o = world { sessions = { sess(400, 8000, 99800, "sigA") }, runtime = { sigA = "400" }, alive = { [400] = 8000 } }
    local st = L.run(o, stub())
    check("alive: not judged", st.guard.decision == "ok", st.guard.decision)
end

-- 8. safe mode (start-hyprland restarted us after a crash) -> bench even without a session record
do
    local o = world { safe = true }
    local st = L.run(o, stub())
    check("safe mode: bench", st.guard.decision == "bench", st.guard.decision)
end

-- 9. a HyprBro plugin sentinel left behind by a dead process -> unclean (other boot too)
do
    local o = world { armed = { "otherboot 77 123 99900 /lib/hyprbro/drip/hypr-drip-abc.so" } }
    local st = L.run(o, stub())
    check("sentinel: bench", st.guard.decision == "bench", st.guard.decision)
    check("sentinel: dead line dropped", not exists(o.state .. "/armed"))
end

-- 10. previous boot, no evidence -> unknown -> ok;  previous boot + crash report -> bench
do
    local o = world { sessions = { "oldboot 400 8000 99000 sigA ok" } }
    check("other boot, no evidence: ok", L.run(o, stub()).guard.decision == "ok")
    local o2 = world { sessions = { "oldboot 400 8000 99000 sigA ok" }, crashreports = { [400] = true } }
    check("other boot + crash report: bench", L.run(o2, stub()).guard.decision == "bench")
end

-- 11. guard off (nested tests) and verify mode write nothing
do
    local o = world { sessions = { sess(400, 8000, 99800, "sigA") }, runtime = { sigA = "400" } }
    o.guard = "off"
    check("guard off: ok", L.run(o, stub()).guard.decision == "ok")
    local o2 = world { verify = true }
    L.run(o2, stub())
    check("verify mode: no state written", not exists(o2.state .. "/sessions") and not exists(o2.state .. "/loader.json"))
end

-- 12. the panic key: marker written in-process, shader cleared, bro bail dispatched; second press = note
do
    local o = world {}
    local h = stub()
    L.run(o, h)
    h.binds[L.BAIL_KEYS]()
    check("key: bailed file", (read(o.state .. "/bailed") or ""):find("by=key"))
    check("key: shader cleared", h.configs[#h.configs] and h.configs[#h.configs].decoration and h.configs[#h.configs].decoration.screen_shader == "")
    check("key: bro bail dispatched", h.dispatched[1] and h.dispatched[1]:find("bail %-%-from%-key"), h.dispatched[1])
    h.binds[L.BAIL_KEYS]()
    check("key again: already bailed note", h.notes[#h.notes] and h.notes[#h.notes]:find("Already bailed"))
end

-- 13. loader never raises even with a hostile hl (no plugin table, no timer, no bind)
do
    local o = world { fragments = { ["10-a.lua"] = "hl.plugin.load('/a.so')" } }
    local ok, st = pcall(L.run, o, { get_config = function() return nil end, config = function() end })
    check("hostile hl: no raise", ok, st)
end

-- 14. Pin: untested Hyprland -> plugins refused (fragments still run), one plain-words note
do
    local o = world { fragments = { ["10-a.lua"] = "hl.plugin.load('/a.so'); RAN14 = true" } }
    write(o.state .. "/pin/allow", "0.57\n")
    RAN14 = nil
    local h = stub()
    h.version = function() return "0.58.0" end
    local st = L.run(o, h)
    check("pin: plugin refused on 0.58", #h.loaded == 0 and st.plugins[1].why == "pin: untested Hyprland")
    check("pin: fragment still ran", RAN14 == true)
    h.fire()
    check("pin: note mentions version", h.notes[1] and h.notes[1]:find("0.58.0") and h.notes[1]:find("0.57"), h.notes[1])
    local h2 = stub()
    h2.version = function() return "0.57.9" end
    local o2 = world { fragments = { ["10-a.lua"] = "hl.plugin.load('/a.so')" } }
    write(o2.state .. "/pin/allow", "0.57\n")
    L.run(o2, h2)
    check("pin: 0.57.x allowed", h2.loaded[1] == "/a.so")
    check("minor_allowed exact patch", L.minor_allowed("0.58.1", "0.57 0.58.1") and not L.minor_allowed("0.58.2", "0.57 0.58.1"))
end

-- 15. pacman-hook notice shown once at the next login, then moved aside
do
    local o = world {}
    write(o.state .. "/pin/notice", "Hyprland 0.57.3 arrived; plugins rebuilt.\n")
    local h = stub()
    L.run(o, h)
    h.fire()
    check("notice shown", h.notes[1] and h.notes[1]:find("plugins rebuilt"), h.notes[1])
    check("notice moved aside", not exists(o.state .. "/pin/notice") and exists(o.state .. "/pin/notice.shown"))
end

-- 16. HyprBro.load_plugin / plugin_path: current build, builds record for the running commit
do
    local o = world { fragments = { ["40-drip.lua"] = "R16a, R16b = HyprBro.load_plugin('drip')" } }
    o.lib = o.home .. "/lib"
    write(o.lib .. "/drip/current", "hypr-drip-new.so\n")
    write(o.lib .. "/drip/hypr-drip-new.so", "x")
    write(o.lib .. "/drip/hypr-drip-old.so", "x")
    local h = stub()
    _G.HyprBro = L
    L.run(o, h)
    check("load_plugin: current", h.loaded[1] == o.lib .. "/drip/hypr-drip-new.so", h.loaded[1])
    -- after an upgrade: current was built for commit B, the session still runs A -> the A build
    local A, B = string.rep("a", 40), string.rep("b", 40)
    write(o.lib .. "/drip/builds", "hypr-drip-old.so\t" .. A .. "\thypr\nhypr-drip-new.so\t" .. B .. "\thypr\n")
    local real_getenv = os.getenv
    os.getenv = function(k) if k == "HYPRLAND_INSTANCE_SIGNATURE" then return nil end return real_getenv(k) end
    local path = L.plugin_path(L.paths(o), "drip")
    check("plugin_path: no signature -> current", path == o.lib .. "/drip/hypr-drip-new.so", path)
    os.getenv = function(k) if k == "HYPRLAND_INSTANCE_SIGNATURE" then return A .. "_1_2" end return real_getenv(k) end
    local p2 = L.plugin_path(L.paths(o), "drip")
    os.getenv = function(k) if k == "HYPRLAND_INSTANCE_SIGNATURE" then return string.rep("c", 40) .. "_1_2" end return real_getenv(k) end
    local p3, why3 = L.plugin_path(L.paths(o), "drip")
    os.getenv = real_getenv
    check("plugin_path: running commit A -> old build", p2 == o.lib .. "/drip/hypr-drip-old.so", p2)
    check("plugin_path: unknown commit -> refuse with reason", p3 == nil and why3 and why3:find("log out"), why3)
    local o4 = world { fragments = { ["40-x.lua"] = "R16a, R16b = HyprBro.load_plugin('nothere')" } }
    o4.lib = o4.home .. "/lib"
    R16a, R16b = nil, nil
    local st4 = L.run(o4, stub())
    check("load_plugin: missing build -> nil + reason, recorded", R16a == nil and R16b and st4.plugins[1].loaded == false, R16b)
end

-- 17. fragment index: listed + present files load (numeric order), unlisted ones don't, gone ones are skipped;
--     a parse with the index and a local/ dir spawns no process
do
    local o = world { fragments = { ["10-a.lua"] = "IDX = (IDX or '') .. 'a'", ["20-b.lua"] = "IDX = (IDX or '') .. 'b'",
                                    ["30-new.lua"] = "IDX = (IDX or '') .. 'N'" },
                      ["local"] = { ["x.lua"] = "IDX = (IDX or '') .. 'L'" } }
    write(o.state .. "/fragments.list", "20-b.lua\n10-a.lua\n15-gone.lua\nnot-a-fragment.txt\n")
    IDX = nil
    POPENS = 0
    local st = L.run(o, stub())
    check("index: listed fragments in order, unlisted skipped, local last", IDX == "abL", IDX)
    check("index: listing recorded", st.listing == "index", st.listing)
    check("index + wildcard local: no process spawned during the parse", POPENS == 0, POPENS)
    local o2 = world { fragments = { ["10-a.lua"] = "IDX2 = true" } }
    IDX2 = nil
    local st2 = L.run(o2, stub())
    check("no index: falls back to ls", IDX2 == true and st2.listing == "ls", st2.listing)
end

print(string.format("loader: %d passed, %d failed", pass, fail))
os.exit(fail == 0 and 0 or 1)
