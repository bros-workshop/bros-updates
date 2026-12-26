-- hyprbro.lua — HyprBro's one Hyprland loader (owned by core). hyprland.lua ends with:
--
--     require("hyprbro")
--
-- Every config parse (login and every reload) it:
--   1. crash guard (first parse of a Hyprland process only): looks at how the previous Hyprland sessions
--      ended. Compositor crash evidence benches effects for a session, or just Little Bro when identified.
--      Two unclean ends within 10 minutes -> come up bailed (sticky until `bro unbail`).
--   2. binds the panic key: SUPER+CTRL+ALT+B = bail, SUPER+CTRL+ALT+SHIFT+B = unbail (always, even bailed).
--   3. unless bailed: pcall-loads every fragment ~/.config/hypr/hyprbro/<order>-<comp>.lua in order.
--      hl.plugin.load is wrapped while fragments run, so a benched/bailed session never dlopens a plugin.
--   4. pcall-loads the user's overlay ~/.config/hypr/local/*.lua (also while bailed; it's your config).
--   5. bailed: forces a plain look (no screen shader, glow, blur, wobble, motion blur; opaque windows).
--   6. writes $HYPRBRO_STATE/loader.json (what loaded, what failed, why) for `bro doctor`.
-- Hyprland auto-reloads when a file in local/ changes, or when bro touches $HYPRBRO_STATE/reload/stamp
-- (once per batch of fragment changes). Session start + monitor hotplug run `bro spot --quiet`.
-- It never raises: anything that goes wrong becomes an entry in loader.json and one notification.
--
-- Clean-exit evidence (no plugin needed): Hyprland deletes $XDG_RUNTIME_DIR/hypr/<sig>/hyprland.lock on
-- every clean exit (exit dispatcher, SIGTERM); a crash or SIGKILL leaves it. /run/user is a tmpfs, so a
-- persistent session log ($HYPRBRO_STATE/sessions) and Hyprland crash reports establish crashes. Sentinels
-- ($HYPRBRO_STATE/armed) identify peers only. The `--safe-mode` flag (start-hyprland
-- restarts a crashed Hyprland in safe mode) also counts. Unknown = treated as clean.
--
-- Env knobs: HYPRBRO_STATE, HYPRBRO_CONFIG, HYPRBRO_HYPR (config dir), HYPRBRO_GUARD=off (no crash
-- guard, for nested test instances), HYPRBRO_CRASH_WINDOW (seconds, default 600), HYPRBRO_NO_AUTORUN.

local M = { VERSION = "1" }

-- ----------------------------------------------------------------------------------------------- helpers
local function getenv(k)
    local v = os.getenv(k)
    if v == nil or v == "" then return nil end
    return v
end

local function abs(p) return p and p:sub(1, 1) == "/" and p or nil end

local function readfile(p)
    local f = io.open(p, "rb")
    if not f then return nil end
    local s = f:read("a")
    f:close()
    return s
end

local function exists(p)
    local f = io.open(p, "rb")
    if f then f:close() return true end
    return false
end

local function isdir(p) return exists(p .. "/.") end

local function trim(s) return ((s or ""):gsub("^%s+", ""):gsub("%s+$", "")) end

local function shq(s) return "'" .. tostring(s):gsub("'", "'\\''") .. "'" end

local function mkdirs(dir)
    if isdir(dir) then return true end
    os.execute("mkdir -p " .. shq(dir) .. " 2>/dev/null")
    return isdir(dir)
end

local function write_atomic(p, s)
    local tmp = p .. ".tmp-" .. tostring(M._pid or "lua")
    local f = io.open(tmp, "wb")
    if not f then return false end
    f:write(s)
    f:close()
    local ok = os.rename(tmp, p)
    if not ok then os.remove(tmp) end
    return ok and true or false
end

local function words(s)
    local t = {}
    for w in (s or ""):gmatch("%S+") do t[#t + 1] = w end
    return t
end

local function parse_kv(s)
    local t = {}
    for line in (s or ""):gmatch("[^\n]+") do
        local k, v = line:match("^([%w_%.%-]+)=(.*)$")
        if k then t[k] = v end
    end
    return t
end

local function json(v)
    local t = type(v)
    if t == "nil" then return "null"
    elseif t == "boolean" then return tostring(v)
    elseif t == "number" then
        if v ~= v or v == math.huge or v == -math.huge then return "null" end
        if math.type(v) == "integer" then return string.format("%d", v) end
        return string.format("%.4f", v)
    elseif t == "string" then
        return '"' .. v:gsub('[%c"\\]', function(c)
            local map = { ['"'] = '\\"', ["\\"] = "\\\\", ["\n"] = "\\n", ["\r"] = "\\r", ["\t"] = "\\t" }
            return map[c] or string.format("\\u%04x", c:byte())
        end) .. '"'
    elseif t == "table" then
        local parts = {}
        if #v > 0 or next(v) == nil then
            if v.__object then return "{}" end
            for i = 1, #v do parts[#parts + 1] = json(v[i]) end
            return "[" .. table.concat(parts, ",") .. "]"
        end
        local keys = {}
        for k in pairs(v) do if k ~= "__object" then keys[#keys + 1] = tostring(k) end end
        table.sort(keys)
        for _, k in ipairs(keys) do parts[#parts + 1] = json(k) .. ":" .. json(v[k]) end
        return "{" .. table.concat(parts, ",") .. "}"
    end
    return json(tostring(v))
end
M.json = json

-- /proc/<pid>/stat -> starttime (field 22); comm may contain spaces/parens, so split after the last ')'
local function stat_starttime(text)
    if not text then return nil end
    local rest = text:match("^.*%)%s+(.*)$")
    if not rest then return nil end
    return words(rest)[20]
end

local function clock_ms()
    return math.floor(os.clock() * 1000000 + 0.5) / 1000
end

-- "0.57.2" against "0.57 0.58.1": "0.57" allows every 0.57.x, "0.58.1" exactly that release
function M.minor_allowed(version, allow)
    local a, b, c = tostring(version):match("^%s*[vV]?(%d+)%.(%d+)%.?(%d*)")
    if not a then return false end
    for e in allow:gmatch("[^%s,]+") do
        local ea, eb, ec = e:match("^[vV]?(%d+)%.(%d+)%.?(%d*)")
        if ea == a and eb == b and (ec == "" or ec == c) then return true end
    end
    return false
end

-- ----------------------------------------------------------------------------------------------- paths
-- opts (tests): home, cfgdir, state, config, proc, runtime, cache, now, window, guard ("off")
function M.paths(opts)
    opts = opts or {}
    local home = opts.home or getenv("HOME") or ""
    local xdg_config = abs(getenv("XDG_CONFIG_HOME")) or (home .. "/.config")
    local xdg_state = abs(getenv("XDG_STATE_HOME")) or (home .. "/.local/state")
    local xdg_cache = abs(getenv("XDG_CACHE_HOME")) or (home .. "/.cache")
    local here = nil
    local info = debug and debug.getinfo and debug.getinfo(1, "S")
    if info and type(info.source) == "string" and info.source:sub(1, 1) == "@" then
        here = info.source:sub(2):match("^(.*)/[^/]*$")
    end
    local p = {
        home = home,
        cfgdir = opts.cfgdir or abs(getenv("HYPRBRO_HYPR")) or here or (xdg_config .. "/hypr"),
        state = opts.state or abs(getenv("HYPRBRO_STATE")) or (xdg_state .. "/hyprbro"),
        config = opts.config or abs(getenv("HYPRBRO_CONFIG")) or (xdg_config .. "/hyprbro"),
        proc = opts.proc or "/proc",
        runtime = opts.runtime or abs(getenv("XDG_RUNTIME_DIR")),
        cache = opts.cache or xdg_cache,
        now = opts.now or os.time(),
        window = opts.window or tonumber(getenv("HYPRBRO_CRASH_WINDOW") or "") or 600,
        guard = opts.guard or getenv("HYPRBRO_GUARD") or "on",
    }
    p.lib = opts.lib or abs(getenv("HYPRBRO_LIB")) or (home .. "/.local/lib/hyprbro")
    p.fragments = p.cfgdir .. "/hyprbro"
    p.localdir = p.cfgdir .. "/local"
    p.bailed = p.state .. "/bailed"
    p.sessions = p.state .. "/sessions"
    p.armed = p.state .. "/armed"
    p.status = p.state .. "/loader.json"
    p.reload = p.state .. "/reload"
    p.notified = p.state .. "/notified"
    return p
end

-- bro executable: $HYPRBRO_CONFIG/env has "bro=/path" (written by bro install); else ~/.local/bin/bro
function M.bro_path(p)
    local env = parse_kv(readfile(p.config .. "/env"))
    if env.bro and env.bro ~= "" then return env.bro end
    return p.home .. "/.local/bin/bro"
end

-- During rollback a new loader may run with an older active release. Older
-- session commands print help and exit successfully for @shell and @effects.
-- Resolve the active release at dispatch time, outside the compositor.
local function session_command(p, action, fallback)
    return "bro=" .. shq(M.bro_path(p)) .. [[; if test -x "$bro" &&
        root=$("$bro" --root-path 2>/dev/null) && test -n "$root" &&
        test -f "$root/core/session/shell.sh"; then exec "$bro" session ]]
        .. action .. "; else exec " .. fallback .. "; fi"
end

-- ----------------------------------------------------------------------------------------------- identity
function M.self_identity(p)
    local boot = trim(readfile(p.proc .. "/sys/kernel/random/boot_id"))
    local stat = readfile(p.proc .. "/self/stat")
    local pid = stat and stat:match("^(%d+)")
    local start = stat_starttime(stat)
    if boot == "" or not pid or not start then return nil end
    local flags = {}
    for arg in (readfile(p.proc .. "/self/cmdline") or ""):gmatch("[^%z]+") do
        if arg == "--verify-config" then flags.verify = true end
        if arg == "--safe-mode" then flags.safe = true end
    end
    return { boot = boot, pid = pid, start = start, key = boot .. " " .. pid .. " " .. start, flags = flags,
             sig = getenv("HYPRLAND_INSTANCE_SIGNATURE") or "-" }
end

-- ----------------------------------------------------------------------------------------------- crash guard
-- sessions: one line per Hyprland process that parsed this config:
--   "<boot_id> <pid> <starttime> <epoch> <sig> <decision>"   decision = ok | bench | bench:bruddy | bail
function M.read_sessions(p)
    local list = {}
    for line in (readfile(p.sessions) or ""):gmatch("[^\n]+") do
        local w = words(line)
        if #w >= 6 then
            list[#list + 1] = { boot = w[1], pid = w[2], start = w[3], epoch = tonumber(w[4]) or 0, sig = w[5],
                                decision = w[6], key = w[1] .. " " .. w[2] .. " " .. w[3] }
        end
    end
    return list
end

function M.read_armed(p)
    local list = {}
    for line in (readfile(p.armed) or ""):gmatch("[^\n]+") do
        local w = words(line)
        if #w >= 3 then
            list[#list + 1] = { boot = w[1], pid = w[2], start = w[3], epoch = tonumber(w[4] or ""), so = table.concat(w, " ", 5),
                                key = w[1] .. " " .. w[2] .. " " .. w[3], line = line }
        end
    end
    return list
end

local function crash_report(p, pid, since)
    local path = p.cache .. "/hyprland/hyprlandCrashReport" .. pid .. ".txt"
    if not exists(path) then return nil end
    -- a crash report of an older process with a reused pid would be older than the session
    local mt = nil
    local h = io.popen("stat -c %Y " .. shq(path) .. " 2>/dev/null")
    if h then mt = tonumber(trim(h:read("a"))) h:close() end
    if mt and since and mt + 5 < since then return nil end
    return path
end

-- How did a recorded session end? "alive" | "clean" | "unclean" | "unknown" (+ evidence string)
function M.judge(p, me, s)
    if me and s.boot == me.boot then
        local st = stat_starttime(readfile(p.proc .. "/" .. s.pid .. "/stat"))
        if st and st == s.start then return "alive", "still running" end
    end
    -- An armed plugin only says it was mapped. Normal shutdown can end
    -- the process before its exit hook clears the file. Require compositor
    -- evidence before using those entries to identify an affected plugin.
    local rep = crash_report(p, s.pid, s.epoch)
    if rep then return "unclean", "crash report " .. rep end
    if me and s.boot == me.boot and p.runtime and s.sig ~= "-" then
        local dir = p.runtime .. "/hypr/" .. s.sig
        if exists(dir .. "/hyprland.lock") then return "unclean", "Hyprland's lock file was left behind" end
        if isdir(dir) then return "clean", "lock file removed on exit" end
    end
    return "unknown", "no evidence either way"
end

local function little_bro(path)
    local file = path:match("[^/]*$")
    return file == "hypr-bruddy.so" or file:match("^hypr%-bruddy%-%x+%.so$")
end

-- Every mapped plugin leaves a sentinel on a crash. When several were
-- present, only narrow the bench if the first plugin frame identifies him.
local function bench_little_bro(p, session, dead)
    if not session then return false end
    local pet, other
    for _, a in ipairs(dead) do
        if a.key == session.key then
            if little_bro(a.so) then pet = a.so else other = true end
        end
    end
    if not pet then return false end
    if not other then return true end
    local report = crash_report(p, session.pid, session.epoch)
    local trace = report and (readfile(report) or ""):match("Backtrace:\n(.-)Log tail:")
    return trace and trace:match("/(hypr%-[%w%-]+%.so)") == pet:match("[^/]*$")
end

-- Decide for a process that parses the config for the first time. Pure apart from reads.
-- Returns { decision = "ok"|"bench"|"bench:bruddy"|"bail", reason = text, unclean = n, evidence = {...} }
function M.decide(p, me, sessions, armed)
    local dead_lines = {}
    for _, a in ipairs(armed) do
        local alive = false
        if me and a.key == me.key then alive = true
        elseif me and a.boot == me.boot then
            local st = stat_starttime(readfile(p.proc .. "/" .. a.pid .. "/stat"))
            alive = st ~= nil and st == a.start
        end
        if not alive then
            dead_lines[#dead_lines + 1] = a
        end
    end

    -- Walk back from the newest session: a crash LOOP is consecutive unclean ends; the first session that
    -- ended cleanly (or without evidence) ends the streak. `bro unbail` clears the history altogether.
    local evidence, unclean_recent, last_unclean = {}, 0, false
    local newest, streak = nil, true
    for i = #sessions, 1, -1 do
        local s = sessions[i]
        if not (me and s.key == me.key) then
            local verdict, why = M.judge(p, me, s)
            if verdict ~= "alive" then
                if not newest then
                    newest = s
                    last_unclean = verdict == "unclean"
                end
                if verdict ~= "unclean" then streak = false end
                if streak and verdict == "unclean" and s.epoch >= p.now - p.window then unclean_recent = unclean_recent + 1 end
                evidence[#evidence + 1] = { pid = s.pid, epoch = s.epoch, verdict = verdict, why = why }
            end
        end
    end
    -- An orphan sentinel without a recorded session cannot establish a
    -- crash. drop_armed still removes it so it cannot affect a later login.
    -- start-hyprland restarts a crashed Hyprland with --safe-mode: the previous instance died uncleanly
    if me and me.flags.safe and not last_unclean then
        last_unclean = true
        unclean_recent = unclean_recent + 1
        evidence[#evidence + 1] = { pid = "?", verdict = "unclean", why = "this Hyprland was restarted in safe mode" }
    end

    local d = { decision = "ok", unclean = unclean_recent, evidence = evidence, dead_armed = dead_lines }
    if unclean_recent >= 2 then
        d.decision = "bail"
        d.reason = string.format("Hyprland went down %d times in %d minutes", unclean_recent, math.floor(p.window / 60 + 0.5))
    elseif last_unclean and bench_little_bro(p, newest, dead_lines) then
        d.decision = "bench:bruddy"
        d.reason = "Little Bro was active when the last session ended unexpectedly"
    elseif last_unclean then
        d.decision = "bench"
        d.reason = "the last Hyprland session ended without a clean shutdown (crash, freeze or forced kill)"
    end
    return d
end

local function record_session(p, me, decision)
    local lines = {}
    for line in (readfile(p.sessions) or ""):gmatch("[^\n]+") do lines[#lines + 1] = line end
    lines[#lines + 1] = table.concat({ me.boot, me.pid, me.start, tostring(p.now), me.sig, decision }, " ")
    while #lines > 30 do table.remove(lines, 1) end
    write_atomic(p.sessions, table.concat(lines, "\n") .. "\n")
end

local function drop_armed(p, dead)
    if #dead == 0 then return end
    local drop = {}
    for _, a in ipairs(dead) do drop[a.key] = true end
    local kept = {}
    for _, a in ipairs(M.read_armed(p)) do if not drop[a.key] then kept[#kept + 1] = a.line end end
    if #kept == 0 then os.remove(p.armed) else write_atomic(p.armed, table.concat(kept, "\n") .. "\n") end
end

function M.write_bailed(p, by, reason)
    mkdirs(p.state)
    return write_atomic(p.bailed, "by=" .. by .. "\ntime=" .. os.date("%Y-%m-%dT%H:%M:%S") .. "\nreason=" ..
        tostring(reason):gsub("\n", " ") .. "\n")
end

-- Runs the guard. Returns { decision, reason, first = bool }
function M.guard(p, me)
    if p.guard == "off" or not me then return { decision = "ok", first = false, reason = nil } end
    if me.flags.verify then return { decision = "ok", first = false, verify = true } end
    local sessions = M.read_sessions(p)
    for _, s in ipairs(sessions) do
        if s.key == me.key then return { decision = s.decision, first = false } end -- a reload
    end
    mkdirs(p.state)
    local d = M.decide(p, me, sessions, M.read_armed(p))
    d.first = true
    if d.decision == "bail" and not exists(p.bailed) then M.write_bailed(p, "auto", d.reason) end
    record_session(p, me, d.decision)
    drop_armed(p, d.dead_armed)
    return d
end

-- ----------------------------------------------------------------------------------------------- notify
local function notified_already(p, id)
    for line in (readfile(p.notified) or ""):gmatch("[^\n]+") do if line == id then return true end end
    return false
end

function M.notify(p, hl_api, me, id, text, color, offer)
    -- `Hyprland --verify-config` has no event loop: creating a timer there crashes it (seen on 0.57.2)
    if me and me.flags.verify then return end
    local key = (me and me.key or "?") .. " " .. id
    if notified_already(p, key) then return end
    local function show()
        if notified_already(p, key) then return end
        local kept = {}
        for line in (readfile(p.notified) or ""):gmatch("[^\n]+") do
            if me and line:sub(1, #me.key + 1) == me.key .. " " then kept[#kept + 1] = line end
        end
        kept[#kept + 1] = key
        write_atomic(p.notified, table.concat(kept, "\n") .. "\n")
        if offer and hl_api.exec_cmd then
            local fallback = "hyprctl notify 1 12000 " .. shq(color or "rgba(38d9deff)") .. " " .. shq(text)
            local ok = pcall(hl_api.exec_cmd, session_command(p, "@effects " .. shq(offer), fallback))
            if ok then return end
        end
        if hl_api.notification and hl_api.notification.create then
            hl_api.notification.create({ text = text, timeout = 12000, icon = "warning", color = color or "rgba(38d9deff)" })
        end
    end
    -- deferred: during the very first config load the renderer does not exist yet (see hypr-burn notes)
    if hl_api.timer then
        M._timers = M._timers or {}
        pcall(function()
            M._timers[#M._timers + 1] = hl_api.timer(function() pcall(show) end, { timeout = 2500, type = "oneshot" })
        end)
    end
end

-- ----------------------------------------------------------------------------------------------- plugins
-- The .so of COMP for the running Hyprland, or nil + why. $HYPRBRO_LIB/<comp>/current names the newest
-- build (file name or absolute path). $HYPRBRO_LIB/<comp>/builds ("<file>\t<hyprland commit>", written by
-- `bro pin`) lets a session still running the previous Hyprland keep the build made for it after an
-- upgrade rebuilt the plugin, instead of dlopen'ing one built for the new headers.
function M.plugin_path(p, comp)
    local commit = (getenv("HYPRLAND_INSTANCE_SIGNATURE") or ""):match("^(%x+)_")
    if commit and #commit == 40 and comp:match("^[%w_-]+$") then
        -- The running compositor can differ from the installed one until logout.
        local root = (p.halfpipe or "/usr/lib/bros-halfpipe") .. "/" .. commit .. "/"
        local manifest = readfile(root .. "manifest")
        if manifest then
            local name = comp == "showoff" and "hypr-showoff-mixer.so" or ("hypr-" .. comp .. ".so")
            if manifest:sub(1, 41) == commit .. "_" and exists(root .. name) then return root .. name end
            return nil, "missing matching Halfpipe module for " .. comp
        end
    end
    local dir = p.lib .. "/" .. comp
    local cur = trim(readfile(dir .. "/current") or "")
    if cur == "" then return nil, "not built (" .. dir .. "/current missing)" end
    local path = cur:sub(1, 1) == "/" and cur or (dir .. "/" .. cur)
    local builds = readfile(dir .. "/builds")
    if builds and commit and #commit == 40 then
        local cur_commit, match = nil, nil
        local cur_name = cur:match("[^/]*$")
        for line in builds:gmatch("[^\n]+") do
            local f, c = line:match("^(%S+)\t(%x+)")
            if f == cur_name then cur_commit = c end
            if c == commit and exists(dir .. "/" .. f) then match = f end
        end
        if cur_commit and cur_commit ~= commit then
            if match then return dir .. "/" .. match, nil end
            return nil, "built for a different Hyprland than the one running: log out and back in"
        end
    end
    if not exists(path) then return nil, "missing " .. path end
    return path, nil
end

-- ----------------------------------------------------------------------------------------------- fragments
local function list_lua(dir)
    local out = {}
    if not isdir(dir) then return out end
    local h = io.popen("ls -1 -- " .. shq(dir) .. " 2>/dev/null")
    if not h then return out end
    for name in h:lines() do
        if name:match("%.lua$") and not name:match("^%.") then out[#out + 1] = name end
    end
    h:close()
    return out
end

-- Fragment names: from $HYPRBRO_STATE/fragments.list (kept by bro outside the compositor), so a config
-- parse spawns no process; `ls` only when there is no index yet. Listed files that are gone are skipped.
function M.fragment_names(p)
    local idx = readfile(p.state .. "/fragments.list")
    if not idx then return list_lua(p.fragments), "ls" end
    local out = {}
    for name in idx:gmatch("[^\n]+") do
        if name:match("^%d+%-[%w_%-%.]+%.lua$") and exists(p.fragments .. "/" .. name) then out[#out + 1] = name end
    end
    return out, "index"
end

function M.list_fragments(p)
    local list = {}
    local names, how = M.fragment_names(p)
    M.listing = how
    for _, name in ipairs(names) do
        local order, comp = name:match("^(%d+)%-([%w_%-%.]+)%.lua$")
        if order then list[#list + 1] = { file = name, order = tonumber(order), comp = comp } end
    end
    table.sort(list, function(a, b)
        if a.order ~= b.order then return a.order < b.order end
        return a.file < b.file
    end)
    return list
end

local function run_file(path)
    local t0 = clock_ms()
    local chunk, lerr = loadfile(path)
    if not chunk then return false, tostring(lerr), clock_ms() - t0 end
    local ok, err = pcall(chunk)
    return ok, (not ok) and tostring(err) or nil, clock_ms() - t0
end

-- Keep the existing bindings and extend the same four shortcuts to the numbers after `base`, up to `count`.
-- Workspace 10 uses the physical 0 key, including on AZERTY. Each bind names the same action family as the base
-- config's binds for workspaces 1..3 (config/binds.lua), so a remap of one of these is saved by name.
function M.workspace_binds(hl_api, base, count)
    -- the action names are only passed when the shortcut registry is there to strip them
    local function named(api, action) return api.__shortcuts_raw ~= nil and { action = action } or nil end
    for number = base + 1, count do
        local key = "code:" .. (number == 10 and 19 or 9 + number)
        local relative = "m~" .. number
        hl_api.bind("SUPER + ALT + " .. key, hl_api.dsp.focus({ workspace = number }),
            named(hl_api, "workspace.go." .. number))
        hl_api.bind("SUPER + CONTROL + " .. key, hl_api.dsp.focus({ workspace = relative }),
            named(hl_api, "workspace.go_on_monitor." .. number))
        hl_api.bind("SUPER + SHIFT + CONTROL + " .. key, hl_api.dsp.window.move({ workspace = relative }),
            named(hl_api, "window.to_workspace." .. number))
        hl_api.bind("SUPER + SHIFT + ALT + " .. key, hl_api.dsp.window.move({ workspace = relative, follow = false }),
            named(hl_api, "window.to_workspace_quietly." .. number))
    end
end

local function apply_workspace_count(p, hl_api)
    -- Shared by the shipped base and its older adopted layout. A different
    -- Hyprland config with its own workspace scheme controls its own rules.
    local base = math.tointeger(NUM_WPM)
    if not base or base < 1 or base > 10 or type(MONITOR1) ~= "string" then return end
    local saved = (readfile(p.config .. "/workspaces.count") or ""):gsub("\n+$", "")
    if saved ~= "10" and not saved:match("^[1-9]$") then return end
    local count = tonumber(saved)

    -- Merge the persistent/default flags into the existing numbered rules.
    -- Hyprland retires non-persistent workspaces once they are empty.
    for number = 1, math.max(3, count) do
        local keep = number <= count
        hl_api.workspace_rule({ workspace = tostring(number), default = keep, persistent = keep,
                                monitor = number > 3 and MONITOR1 or nil })
    end
    M.workspace_binds(hl_api, base, count)
end

-- ----------------------------------------------------------------------------------------------- bail look
-- Plain, usable Hyprland: options that exist on this build only (unknown keys would be config errors).
M.PLAIN = {
    { "decoration.screen_shader", "" },
    { "decoration.glow.enabled", false },
    { "decoration.motion_blur.enabled", false },
    { "decoration.wobble.enabled", false },
    { "decoration.blur.enabled", false },
    { "decoration.shadow.enabled", false },
    { "decoration.active_opacity", 1.0 },
    { "decoration.inactive_opacity", 1.0 },
    { "decoration.dim_inactive", false },
}

local function nested(path, value)
    local root, cur = {}, nil
    cur = root
    local parts = {}
    for part in path:gmatch("[^%.]+") do parts[#parts + 1] = part end
    for i = 1, #parts - 1 do
        cur[parts[i]] = {}
        cur = cur[parts[i]]
    end
    cur[parts[#parts]] = value
    return root
end

function M.apply_plain(hl_api)
    local applied = {}
    for _, kv in ipairs(M.PLAIN) do
        local ok, cur = pcall(hl_api.get_config, kv[1])
        if ok and cur ~= nil then
            if pcall(hl_api.config, nested(kv[1], kv[2])) then applied[#applied + 1] = kv[1] end
        end
    end
    -- every animation except the essentials off (fast, still tells you where windows go)
    pcall(hl_api.animation, { leaf = "borderangle", enabled = false })
    return applied
end

-- ----------------------------------------------------------------------------------------------- binds
M.RETRY_LOCK_KEYS = "CONTROL + ALT + L"
M.BAIL_KEYS = "SUPER + CONTROL + ALT + B"
M.UNBAIL_KEYS = "SUPER + CONTROL + ALT + SHIFT + B"

local function note(hl_api, t)
    if hl_api.notification and hl_api.notification.create then pcall(hl_api.notification.create, t) end
end

function M.bail_now(p, hl_api)
    local bro = M.bro_path(p)
    if exists(p.bailed) then
        note(hl_api, { text = "Already bailed, bro. Bring it back: " .. M.UNBAIL_KEYS .. " or `bro unbail`",
                       timeout = 5000, icon = "info" })
        return
    end
    -- the instant part happens right here, in-process: marker first, shader off
    M.write_bailed(p, "key", "panic key " .. M.BAIL_KEYS)
    pcall(hl_api.config, { decoration = { screen_shader = "" } })
    -- the rest (unload plugins, stop effect services, component bail hooks, reload) in bro bail;
    -- if bro itself is broken, a reload alone still skips every fragment
    local cmd = shq(bro) .. " bail --from-key || hyprctl reload"
    note(hl_api, { text = "Bailing...", timeout = 1500, icon = "info" })
    if hl_api.dispatch and hl_api.dsp and hl_api.dsp.exec_cmd then
        pcall(function() hl_api.dispatch(hl_api.dsp.exec_cmd(cmd)) end)
    elseif hl_api.exec_cmd then
        pcall(hl_api.exec_cmd, cmd)
    end
end

-- dont_inhibit: an app holding the keyboard-shortcuts inhibitor (a VM viewer, a remote desktop, some games)
-- switches off every compositor bind without it. The panic key and its way back must always work.
-- Both keys name their action (safety.bail, safety.unbail) like every other shipped bind. The names are only
-- passed when the shortcut registry is there to strip them; a bare Hyprland would not know the option.
local function bind_keys(p, hl_api)
    if not hl_api.bind then return end
    local tagged = hl_api.__shortcuts_raw ~= nil
    pcall(hl_api.bind, M.BAIL_KEYS, function() M.bail_now(p, hl_api) end,
          { description = "Bail: every HyprBro effect off, right now (panic key)", dont_inhibit = true,
            action = tagged and "safety.bail" or nil })
    if hl_api.dsp and hl_api.dsp.exec_cmd then
        -- The dead-lock picture is compositor-owned. Keep its recovery key
        -- even while bailed, and never let an application inhibit it.
        pcall(hl_api.bind, M.RETRY_LOCK_KEYS, hl_api.dsp.exec_cmd(shq(p.lib .. "/bouncer/bouncer") .. " lock --retry"),
              { description = "Bring back a stopped lock screen", locked = true, dont_inhibit = true,
                action = tagged and "safety.retry_lock" or nil })
        pcall(hl_api.bind, M.UNBAIL_KEYS, hl_api.dsp.exec_cmd(shq(M.bro_path(p)) .. " unbail"),
              { description = "Unbail: bring the HyprBro effects back", dont_inhibit = true,
                action = tagged and "safety.unbail" or nil })
    end
end
M.bind_keys = bind_keys

-- Older and adopted autostart callbacks look up hl.exec_cmd at start,
-- after this loader runs. Redirect only the plain shell command. Never
-- register another launch, intercept IPC calls, or rewrite personal Lua.
function M.shelf_start(api, p)
    local exec = api.exec_cmd
    if not exec or api.__bros_shelf then return end
    api.__bros_shelf = true
    api.exec_cmd = function(cmd, ...)
        if cmd == "noctalia" or cmd == "/usr/bin/noctalia" then
            cmd = session_command(p, "@shell", "noctalia")
        end
        return exec(cmd, ...)
    end
end

-- ----------------------------------------------------------------------------------------------- run
function M.run(opts, hl_api)
    hl_api = hl_api or hl
    local p = M.paths(opts)
    local me = M.self_identity(p)
    M._pid = me and me.pid
    local st = { version = M.VERSION, time = os.date("%Y-%m-%dT%H:%M:%S"), pid = me and tonumber(me.pid),
                 sig = me and me.sig, fragments = {}, ["local"] = {}, plugins = {}, errors = 0 }
    M.status, M.paths_used = st, p

    M.shelf_start(hl_api, p)
    local dialogs, path = p.lib .. "/session", getenv("PATH") or ""
    if hl_api.env and exists(dialogs .. "/hyprland-dialog") and not (":" .. path .. ":"):find(":" .. dialogs .. ":", 1, true) then
        pcall(hl_api.env, "PATH", dialogs .. ":" .. path)
    end
    -- Adopted profiles retain their own misc.lua. The Deck fragment below
    -- replaces the base color with the selected palette.
    if hl_api.config then
        pcall(hl_api.config, { misc = { disable_hyprland_logo = true, disable_splash_rendering = true } })
    end

    -- 1. guard
    local okg, g = pcall(M.guard, p, me)
    if not okg then
        st.guard_error = tostring(g)
        g = { decision = "ok" }
    end
    st.guard = { decision = g.decision, reason = g.reason, first_parse = g.first or false, unclean_recent = g.unclean,
                 evidence = g.evidence }
    -- Pin: plugins only on Hyprland feature releases they were tested on ($HYPRBRO_STATE/pin/allow, from
    -- core/pin/versions.lock). A newer Hyprland still gets the whole config, just no plugins.
    local allow = trim(readfile(p.state .. "/pin/allow") or "")
    local running = hl_api.version and select(2, pcall(hl_api.version)) or nil
    st.hyprland = type(running) == "string" and running or nil
    if allow ~= "" and st.hyprland and not M.minor_allowed(st.hyprland, allow) then
        st.pin_blocked = "Hyprland " .. st.hyprland .. " is newer than what HyprBro's plugins were tested on (" .. allow .. ")"
    end
    local bailed_kv = exists(p.bailed) and parse_kv(readfile(p.bailed)) or nil
    st.bailed = bailed_kv ~= nil
    st.bail = bailed_kv
    st.benched = (not st.bailed) and g.decision == "bench"
    M.bailed, M.benched = st.bailed, st.benched

    -- `Hyprland --verify-config` has no event loop; a timer created there (by us or a fragment) crashes it
    if me and me.flags.verify and hl_api.timer then
        pcall(function() hl_api.timer = function() return {} end end)
    end

    -- 2. panic key
    if hl_api.config then pcall(hl_api.config, { misc = { allow_session_lock_restore = true } }) end
    bind_keys(p, hl_api)
    apply_workspace_count(p, hl_api)

    -- plugin gate for everything that runs after this point
    local raw_load = hl_api.plugin and hl_api.plugin.load
    local current = "?"
    local function gated_load(path, ...)
        local rec = { path = tostring(path), comp = current }
        st.plugins[#st.plugins + 1] = rec
        if st.bailed then rec.loaded, rec.why = false, "bailed" return nil end
        if g.decision == "bench:bruddy" and (current == "bruddy" or little_bro(rec.path)) then
            rec.loaded, rec.why = false, "Little Bro paused after a crash"
            return nil
        end
        if st.benched then rec.loaded, rec.why = false, "benched after a crash" return nil end
        if st.pin_blocked then rec.loaded, rec.why = false, "pin: untested Hyprland" return nil end
        rec.loaded = true
        return raw_load(path, ...)
    end
    if raw_load then pcall(function() hl_api.plugin.load = gated_load end) end
    -- For plugin fragments: HyprBro.load_plugin("drip") picks the right build (see plugin_path) and goes
    -- through the same gate; a path works too. Returns nil + reason when nothing is loaded.
    function M.load_plugin(what)
        local path, why = what, nil
        if not tostring(what):find("/") then path, why = M.plugin_path(p, what) end
        if not path then
            st.plugins[#st.plugins + 1] = { comp = what, loaded = false, why = why }
            return nil, why
        end
        if not raw_load then return nil, "no hl.plugin.load" end
        return gated_load(path)
    end

    -- Auto-reload: Hyprland's require() with a glob tracks the pattern's parent directory (inotify) even
    -- when nothing matches (the no-match error is expected). Watched: local/ (your edits reload at once)
    -- and $HYPRBRO_STATE/reload/, where bro touches `stamp` ONCE per batch of fragment changes (a deck ride
    -- rewriting five fragments = one reload, not five). The fragment dir itself is not watched.
    -- (stamp is created by bro install before this watch exists; creating it here only as a last resort)
    if not (me and me.flags.verify) and not getenv("HYPRBRO_NO_TRACK") then
        mkdirs(p.reload)
        if not exists(p.reload .. "/stamp") then
            local f = io.open(p.reload .. "/stamp", "w")
            if f then f:write("0\n") f:close() end
        end
        pcall(require, p.reload .. "/*.hyprbro-watch")
    end

    -- `bro session start` once per Hyprland start (spot the rig; re-apply a deck ride that happened while
    -- Noctalia wasn't up) and `bro spot --quiet` on monitor hotplug, so the rig remembers a dock that was
    -- unplugged when you installed. Event-driven: nothing runs otherwise; spot only rewrites on change.
    if not (me and me.flags.verify) and hl_api.on and not getenv("HYPRBRO_NO_SPOT") then
        local bro = shq(M.bro_path(p))
        pcall(hl_api.on, "hyprland.start", function() pcall(hl_api.exec_cmd, bro .. " session start >/dev/null 2>&1") end)
        pcall(hl_api.on, "monitor.added", function() pcall(hl_api.exec_cmd, bro .. " spot --quiet >/dev/null 2>&1") end)
    end

    -- Games open on their own desktop, "gaming". When the last one closes, go back to the desktop before it, as
    -- SUPER + D does. A launcher that closes before its game opens gets a moment first.
    if not (me and me.flags.verify) and hl_api.on and hl_api.timer then
        pcall(hl_api.on, "window.close", function()
            local active = hl_api.get_active_workspace()
            if not active or active.name ~= "gaming" then return end
            M._game_over = hl_api.timer(function()
                active = hl_api.get_active_workspace()
                if active and active.name == "gaming" and active.windows == 0 then
                    hl_api.dispatch(hl_api.dsp.focus({ workspace = "previous" }))
                end
            end, { timeout = 1500, type = "oneshot" })
        end)
    end

    -- Safe mode already fired hyprland.start with its built-in recovery
    -- config. The first real parse must start the shell itself, once.
    if me and me.flags.safe and g.first and hl_api.exec_cmd then
        pcall(hl_api.exec_cmd, "noctalia")
        pcall(hl_api.exec_cmd, shq(M.bro_path(p)) .. " session start")
    end

    -- 3. fragments
    if not st.bailed then
        local okl, frags = pcall(M.list_fragments, p)
        for _, f in ipairs(okl and frags or {}) do
            current = f.comp
            M.current = f.comp
            local ok, err, ms = run_file(p.fragments .. "/" .. f.file)
            st.fragments[#st.fragments + 1] = { file = f.file, comp = f.comp, ok = ok, error = err, ms = ms }
            if not ok then st.errors = st.errors + 1 end
        end
        current, M.current = "?", nil
    end

    -- 4. local overlay (yours; loads while bailed too). Hyprland's own require("<dir>/*.lua") loads every file
    -- in name order, reports a broken one in its config errors (hyprctl configerrors) and watches the dir for
    -- your edits — no process spawned. Outside Hyprland (no wildcard require) the files load one by one.
    current = "local"
    if isdir(p.localdir) then
        local t0 = clock_ms()
        local okr, res = pcall(require, p.localdir .. "/*.lua")
        if okr and type(res) == "table" then
            local names -- only looked up for a file that errored
            for i, v in ipairs(res) do
                local failed = type(v) == "table" and next(v) == nil -- Hyprland's marker for a file that errored
                if failed then names = names or list_lua(p.localdir) end
                st["local"][#st["local"] + 1] = { file = failed and names[i] or "#" .. i, ok = not failed, told = failed or nil,
                                                  error = failed and "see bro notices log" or nil }
                if failed then st.errors = st.errors + 1 end
            end
            st.local_ms = clock_ms() - t0
        elseif not tostring(res):find("wildcard", 1, true) then -- plain Lua: no wildcard require
            for _, name in ipairs(list_lua(p.localdir)) do
                local ok, err, ms = run_file(p.localdir .. "/" .. name)
                st["local"][#st["local"] + 1] = { file = name, ok = ok, error = err, ms = ms }
                if not ok then st.errors = st.errors + 1 end
            end
        end -- else: Hyprland said the wildcard matched nothing (no .lua files there): fine
    end
    current = "?"
    st.listing = M.listing

    -- 5. bailed look + notes
    if st.bailed then
        st.plain = M.apply_plain(hl_api)
        if bailed_kv.by == "auto" then
            M.notify(p, hl_api, me, "bailed", "BrOS paused visual effects after repeated desktop crashes. Press " ..
                     M.UNBAIL_KEYS .. " to restore them.", "rgba(ffdf44ff)", "effects")
        else
            M.notify(p, hl_api, me, "bailed", "Bailed. Effects are off. Bring them back with " .. M.UNBAIL_KEYS .. ".", "rgba(ffdf44ff)")
        end
    elseif g.decision == "bench:bruddy" then
        M.notify(p, hl_api, me, "benched", "BrOS paused Little Bro after a desktop crash. Press " ..
                 M.UNBAIL_KEYS .. " to bring him back.", "rgba(ff922bff)", "pet")
    elseif st.benched then
        M.notify(p, hl_api, me, "benched", "BrOS paused visual effects after a desktop crash. Press " ..
                 M.UNBAIL_KEYS .. " to restore them.", "rgba(ff922bff)", "effects")
    end
    if st.pin_blocked and not st.bailed and #st.plugins > 0 then
        M.notify(p, hl_api, me, "pin:" .. st.hyprland, "Your desktop effects need a matching build\n" ..
            "Run bro update to get one.\nVersion " .. st.hyprland .. ", tested on " .. allow .. ".x", "rgba(ff922bff)")
    end
    -- one-off note from the pacman hook (Pin rebuilt or disabled plugins during an upgrade)
    local notice = p.state .. "/pin/notice"
    if g.first and exists(notice) then
        local text = trim(readfile(notice))
        if text ~= "" then M.notify(p, hl_api, me, "pin-notice", text, "rgba(38d9deff)") end
        os.rename(notice, notice .. ".shown")
    end
    if st.errors > 0 then
        local names = {}
        for _, f in ipairs(st.fragments) do if not f.ok then names[#names + 1] = f.file end end
        for _, f in ipairs(st["local"]) do
            if not f.ok and not f.told then names[#names + 1] = "local/" .. f.file end -- Hyprland tells the rest, with the line
        end
        if #names > 0 then
            M.notify(p, hl_api, me, "errors:" .. table.concat(names, ","), "Some desktop settings failed and were skipped\n" ..
                "Run bro doctor to find out why.\n" .. table.concat(names, ", "), "rgba(ff4545ff)")
        end
    end

    -- 6. status for bro doctor (not in verify mode: that is a separate, short-lived process)
    if not (me and me.flags.verify) then
        mkdirs(p.state)
        write_atomic(p.status, json(st) .. "\n")
    end
    return st
end

HyprBro = M
if rawget(_G, "hl") ~= nil and not getenv("HYPRBRO_NO_AUTORUN") and not rawget(_G, "HYPRBRO_NO_AUTORUN") then
    local ok, err = pcall(M.run)
    if not ok then
        M.last_error = tostring(err)
        pcall(function()
            M._timers = { hl.timer(function()
                pcall(hl.notification.create, { text = "Your desktop settings didn’t finish loading\nRun bro doctor to find out why.\n" .. tostring(err),
                                                timeout = 15000, icon = "error" })
            end, { timeout = 2500, type = "oneshot" }) }
        end)
    end
end
return M
