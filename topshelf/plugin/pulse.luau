--!nonstrict
-- Top Shelf pulse: the plugin's event hub (a [[service]] singleton, no UI).
--
-- Publishes shared state for the bar widgets:
--   send      "full-send" | "chill" | "locked-in"     (per-component Send snapshot, reconciled on each tick; IPC fast path)
--   bailed    bool                                     (file <state_dir>/bailed, IPC bail/unbail)
--   idle      bool  nobody touched input for idle_seconds (ext-idle-notify; widgets slow down)
--   covered   { [connector] = true } outputs whose bar is under a fullscreen window or DPMS-off
--   rec       bool  a screencast/recording session has been running for >= 1.5 s
--   timer     { endsAt, label } | nil
-- and drives the island layer with cards (state "island.card" + noctalia.layer.show("island")).
--
-- The shared clock reconciles Send and coverage, even when sampling is paused. Event sources: Hyprland socket2 (in-process), idle watch, IPC, and - only for the island events
-- that are switched on - three long-lived, blocking helpers: `pactl subscribe` (volume), `udevadm monitor`
-- (backlight + power_supply uevents), `dbus-monitor` (MPRIS PropertiesChanged + Notify calls).
local core = require("./lib/core.luau")
local reading = require("./lib/reading.luau")
local control = require("./lib/send_control.luau")
local sharing = require("./lib/sharing.luau")

local ISLAND = noctalia.getConfig("island") ~= false
local EVENTS = noctalia.getConfig("island_events") or {}
local IDLE_S = core.num(noctalia.getConfig("idle_seconds"), 90)
local PAUSE_FS = noctalia.getConfig("pause_fullscreen") ~= false
local ISLAND_W = core.num(noctalia.getConfig("island_width"), 440)
local DECK = noctalia.getConfig("deck_name") or "?"
local STATE_DIR = core.stateDir()
local TESTBED = noctalia.getenv("TOPSHELF_TESTBED") == "1"

local muted = {}          -- runtime per-event switch (IPC "event NAME off|on")
local function want(ev) return ISLAND and core.has(EVENTS, ev) and not muted[ev] end

-- Helpers must die with Noctalia: Noctalia forks each runStream child from a dedicated thread that lives exactly as
-- long as the child (process.cpp runAsync -> std::thread -> runSyncProcess), so a parent-death signal only fires when
-- Noctalia itself goes away (a crash or SIGKILL would otherwise leave them reparented to systemd --user).
local DIE = if noctalia.commandExists("setpriv") then "exec setpriv --pdeathsig TERM -- " else "exec "

local send = "full-send"
local bailed = noctalia.fileExists(STATE_DIR .. "/bailed")
noctalia.state.set("bailed", bailed)
noctalia.state.set("send", send)
noctalia.state.set("covered", {})
noctalia.state.set("idle", false)
noctalia.state.set("rec", (noctalia.state.get("shares") or {}).shared == true)

-- ------------------------------------------------------------------------------------------ scheduler
-- One-shot timers on top of the service update() clock. With nothing due, the interval is an hour.
local tasks = {}   -- name -> { at, fn }
local expectWake, lateEst = nil, 0   -- the host adds a per-runtime phase to every new interval: measure, subtract
local function reschedule()
  local now = noctalia.nowMs()
  local nextAt = nil
  for _, t in pairs(tasks) do
    if nextAt == nil or t.at < nextAt then nextAt = t.at end
  end
  if nextAt == nil then
    expectWake = nil
    noctalia.setUpdateInterval(3600000)
  else
    local d = math.max(16, math.floor(nextAt - now - lateEst))
    expectWake = now + d
    noctalia.setUpdateInterval(d)
  end
end
local function after(name, ms, fn)
  tasks[name] = { at = noctalia.nowMs() + ms, fn = fn }
  reschedule()
end
local function cancel(name)
  if tasks[name] then tasks[name] = nil; reschedule() end
end
function update()
  local now = noctalia.nowMs()
  if expectWake then
    local late = now - expectWake
    if late > -20 and late < 700 then lateEst = math.clamp(lateEst * 0.6 + late * 0.4, 0, 600) end
  end
  local due = {}
  for name, t in pairs(tasks) do
    if t.at <= now + 8 then table.insert(due, name) end
  end
  for _, name in ipairs(due) do
    local t = tasks[name]
    tasks[name] = nil
    if t then t.fn() end
  end
  reschedule()
end

-- ------------------------------------------------------------------------------------------ shared tick
-- One clock and one reading of the computer for every Top Shelf bar widget: racks and the battery draw when `reading`
-- changes, so a bar gets one commit per tick instead of one per widget (perf audit: two racks were landing ~56 ms apart
-- = two full-bar commits). `tick` counts them for whoever needs only the time.
local PERIOD = math.max(1000, core.num(noctalia.getConfig("period_ms"), 2000))
local CHILL = math.max(1, core.num(noctalia.getConfig("chill_factor"), 2))
local IDLE_PERIOD = math.max(PERIOD, core.num(noctalia.getConfig("idle_period_ms"), 15000))
local tickN, idleNow = 0, false
local armTick, readSendFile, recomputeCovered, checkStreams, checkRacks, showDue
local lastBeat = noctalia.nowMs()
local take = reading.new(math.max(30000, 2.5 * IDLE_PERIOD))
local function read() local now = take(); if now then noctalia.state.set("reading", now, { together = true }) end end
local function beat()
  read()
  tickN += 1
  noctalia.state.set("tick", tickN)
end
reading.asked(function() after("asked", 60, read) end)      -- a new bar's racks ask one after the other

local function allCovered()
  local cov = noctalia.state.get("covered") or {}
  local any = false
  for _, o in ipairs(noctalia.outputs() or {}) do
    any = true
    if not cov[o.name] then return false end
  end
  return any
end

local function tickPeriod()
  if send == "locked-in" then return IDLE_PERIOD end
  local p = PERIOD
  if send == "chill" then p *= CHILL end
  if idleNow then p = math.max(p, IDLE_PERIOD) end
  return p
end

armTick = function(now)
  if now then lastBeat = noctalia.nowMs() end
  if now and send ~= "locked-in" and not allCovered() then beat() end
  local due = noctalia.nowMs() + tickPeriod()
  after("tick", tickPeriod(), function()
    lastBeat = noctalia.nowMs()
    -- the computer slept, or somebody set the clock: a clock on the bar reads the time again
    if math.abs(lastBeat - due) > 1500 then noctalia.state.set("clock.moved", lastBeat) end
    readSendFile(false, true)
    recomputeCovered()
    checkStreams()
    if send ~= "locked-in" and not allCovered() then
      checkRacks()                       -- did every rack answer the previous tick?
      beat()
      if TESTBED and tickN <= 40 then noctalia.log(string.format("topshelf tick %d at %d", tickN, noctalia.nowMs() % 100000)) end
    end
    armTick(false)
  end)
end

-- ------------------------------------------------------------------------------------------ self-heal
-- Noctalia disables an entry after 5 errors a minute or 3 CPU-budget overruns in a row, until the plugin reloads.
-- Our entries contain their own failures (lib/house.luau M.guard); this is the last line. An entry found disabled is
-- reloaded by rewriting a module only it requires (lib/heal/<entry>.luau, the same bytes: Noctalia reloads an entry
-- on any completed write to one of its modules, and an open panel gets onOpen again). Checks are event-driven, never
-- polled: Customize is pinged when a Noctalia panel surface opens (one `noctalia msg` per open; a disabled runtime
-- can't take the ping), the racks through the heartbeat they leave on every tick. At most one heal per entry per
-- 20 s and three per 10 minutes; then a notification gives the manual restart.
local heals = {}
local function heal(entry, why)
  local t = noctalia.nowMs()
  local h = heals[entry] or { at = {}, gaveUp = false }
  heals[entry] = h
  local recent = {}
  for _, x in ipairs(h.at) do if t - x < 600000 then recent[#recent + 1] = x end end
  h.at = recent
  if #recent == 0 then h.gaveUp = false end
  if #recent > 0 and t - recent[#recent] < 20000 then return end
  if #recent >= 3 then
    if not h.gaveUp then
      h.gaveUp = true
      noctalia.log("topshelf heal: " .. entry .. " gave up (" .. tostring(why) .. ")")
      noctalia.notifyError("Top Shelf", string.format("%s keeps stopping (%s). Restart the plugin: noctalia msg plugins disable hyprbro/topshelf; noctalia msg plugins enable hyprbro/topshelf",
        entry, tostring(why)))
    end
    return
  end
  local path = noctalia.pluginDir() .. "/lib/heal/" .. entry .. ".luau"
  local body = noctalia.readFile(path)
  if body == nil or body == "" then return end
  table.insert(h.at, t)
  noctalia.log("topshelf heal: reloading " .. entry .. " (" .. tostring(why) .. ")")
  noctalia.writeFile(path, body)
end

local pinging = false
local function pingCustomize()
  if pinging then return end
  pinging = true
  local ok = noctalia.runAsync({ "noctalia", "msg", "plugin", "hyprbro/topshelf:customize", "all", "ping" }, function(r)
    pinging = false
    local said = (r.stderr or "") .. (r.stdout or "")
    -- "callback failed": the runtime exists and refuses events (disabled); an entry never opened answers otherwise
    if r.exitCode ~= 0 and string.find(said, "callback failed", 1, true) then heal("customize", "turned off after errors") end
  end)
  if not ok then pinging = false end
end

-- racks: each tick they stamp rack.at.<output>; three ticks in a row without a new stamp on an output that is
-- neither covered nor locked-in = that rack stopped (it would freeze the meters)
local rackSeen = {}
checkRacks = function()
  if send == "locked-in" or idleNow then rackSeen = {}; return end
  local cov = noctalia.state.get("covered") or {}
  for _, o in ipairs(noctalia.outputs() or {}) do
    local stamp = noctalia.state.get("rack.at." .. o.name)
    if stamp ~= nil and not cov[o.name] then
      local r = rackSeen[o.name]
      if r and r.stamp == stamp then
        r.miss += 1
        if r.miss >= 3 then r.miss = 0; heal("rack", "no meter update on " .. o.name) end
      else
        rackSeen[o.name] = { stamp = stamp, miss = 0 }
      end
    else
      rackSeen[o.name] = nil
    end
  end
end

-- ------------------------------------------------------------------------------------------ island
local seq = 0
local lastCard = {}
local islandOff = false   -- runtime switch (IPC "island off|on"; Lift's baseline phase)
local function card(c)
  if not ISLAND or islandOff or bailed or send == "locked-in" then return end
  -- covered output: no island over a fullscreen game
  local focused = noctalia.focusedOutputName()
  local cov = noctalia.state.get("covered") or {}
  if focused and cov[focused] and not c.force then return end
  seq += 1
  c.seq = seq
  c.send = send
  c.at = noctalia.nowMs()
  lastCard = c
  if TESTBED then noctalia.log("topshelf card " .. tostring(c.kind) .. " #" .. seq) end
  noctalia.state.set("island.card", c)
  noctalia.layer.show("island")
end

-- ------------------------------------------------------------------------------------------ send / bail
local function setSend(level, announce, ticking)
  level = core.normLevel(level)
  local changed = level ~= send
  send = level
  noctalia.state.set("send", level)
  if changed and not ticking then armTick(true) end
  if changed and announce and want("send") then
    local lv = core.LEVELS[level]
    local blurb = ({
      ["full-send"] = "everything on. let it rip.",
      ["chill"] = "battery mode: slower meters, lighter effects.",
      ["locked-in"] = "game time: bar frozen, effects off.",
    })[level]
    if level ~= "locked-in" then card({ kind = "send", level = level, title = lv.label, body = blurb }) end
  end
end

-- Send keeps the global level in <state>/send and per-component levels in <state>/send.json
-- ("components": {"topshelf": "chill"}); prefer ours.
local sendChoice, sendLevel
local function syncSendChoice(j)
  local level = if type(j) == "table" and core.LEVELS[j.level] then j.level else send
  local choice = if type(j) == "table" and j.mode == "pinned" then level else "auto"
  if sendChoice == choice and sendLevel == level then return end
  sendChoice, sendLevel = choice, level
  noctalia.state.set("send-control-status", { choice = choice, level = level })
end

local function shelfSendLevel(j)
  return type(j) == "table" and ((type(j.components) == "table" and j.components.topshelf) or j.level)
end

local function acceptSendSnapshot(j, announce, ticking, fallback)
  local level = shelfSendLevel(j)
  if not core.LEVELS[level] then level = fallback end
  if core.LEVELS[level] and send ~= level then setSend(level, announce, ticking) end
  syncSendChoice(j)
end

readSendFile = function(announce, ticking)
  local data = noctalia.readFile(STATE_DIR .. "/send.json")
  local j = data and noctalia.json.decode(data)
  local fallback
  if not core.LEVELS[shelfSendLevel(j)] then
    fallback = noctalia.string.trim(noctalia.readFile(STATE_DIR .. "/send") or "")
  end
  acceptSendSnapshot(j, announce, ticking, fallback)
end

-- Serialize actions across every bar and open panel. Wheel bursts while a command runs
-- are ignored, so they cannot queue surprise profile switches after the user stops.
local applyingSend = false
noctalia.state.set("send-control-busy", false)
local function applySendRequest(request)
  if applyingSend or type(request) ~= "table" then return end
  local choice = request.choice
  if request.step == 1 or request.step == -1 then
    choice = control.cycle(sendChoice, request.step)
  end
  if not control.LEVELS[choice] or choice == sendChoice then return end
  applyingSend = true
  noctalia.state.set("send-control-busy", choice)
  noctalia.state.set("send-control-error", false)
  local function done(result, raw)
    applyingSend = false
    local ok, err = pcall(function()
      if raw then acceptSendSnapshot(noctalia.json.decode(raw), false) end
    end)
    if not ok then noctalia.log("topshelf send status: " .. tostring(err)) end
    noctalia.state.set("send-control-busy", false)
    if not result or result.exitCode ~= 0 or not raw or not ok or sendChoice ~= choice then
      local msg = "Send could not finish. Run bro send for status."
      noctalia.state.set("send-control-error", msg)
      noctalia.notify("Send", msg)
    elseif request.step then
      local mode = control.LEVELS[choice].label
      local actual = control.LEVELS[sendLevel]
      noctalia.notify("Send · " .. mode,
        if choice == "auto" then "Automatic: " .. actual.label else "Pinned until you choose Auto.")
    end
  end
  local function readResult(result)
    if not noctalia.readFileAsync(STATE_DIR .. "/send.json", function(raw) done(result, raw) end) then
      done(result, nil)
    end
  end
  if not noctalia.runAsync(control.command(choice), readResult) then done(nil, nil) end
end

noctalia.state.watch("send-control-request", function(request)
  local ok, err = pcall(applySendRequest, request)
  if not ok then
    applyingSend = false
    noctalia.state.set("send-control-busy", false)
    noctalia.log("topshelf send action: " .. tostring(err))
  end
end)

-- ------------------------------------------------------------------------------------------ covered outputs
-- Query only the active workspace of each monitor. Named workspaces have no numeric
-- id, and listing every client each tick would copy titles and data for hidden windows.
local coverQuery = [[
local covered = {}
for _, monitor in ipairs(hl.get_monitors({all = true})) do
  local ws = monitor.active_special_workspace or monitor.active_workspace
  if not monitor.dpms_status or not monitor.enabled or (ws and ws.fullscreen_mode >= 2) then
    table.insert(covered, monitor.name)
  end
end
return table.concat(covered, "\n")
]]
local previousCoverage = ""
local function publishCoverage(snapshot)
  if snapshot == previousCoverage then return end
  previousCoverage = snapshot
  local covered = {}
  for name in string.gmatch(snapshot, "[^\r\n]+") do covered[name] = true end
  noctalia.state.set("covered", covered)
end

local querying = false
recomputeCovered = function()
  if querying or not PAUSE_FS or noctalia.compositor.name() ~= "hyprland" then return end
  querying = true
  local started = core.hypr("repl", coverQuery, function(r)
    querying = false
    publishCoverage(if r.exitCode == 0 then noctalia.string.trim(r.stdout or "") else "")
    if #(noctalia.state.get("reminders.due") or {}) > 0 then showDue() end
  end)
  if not started then querying = false; publishCoverage("") end
end

-- ------------------------------------------------------------------------------------------ Hyprland events
local COVER_EVENTS = {
  fullscreen = true, workspace = true, workspacev2 = true, focusedmon = true, focusedmonv2 = true,
  moveworkspace = true, moveworkspacev2 = true, closewindow = true, openwindow = true, movewindow = true,
  movewindowv2 = true, monitoradded = true, monitorremoved = true, monitoraddedv2 = true, monitorremovedv2 = true,
}
local shares = sharing.new({
  after = after, cancel = cancel, now = noctalia.nowMs,
  changed = function(on)
    noctalia.state.set("rec", on)
    if not want("recording") then return end
    if on then
      card({ kind = "rec", title = "Screen is being recorded", body = "or shared - the red dot stays up while it lasts" })
    else
      card({ kind = "rec-stop", title = "Recording stopped" })
    end
  end,
  any = function(cb)
    core.hypr("-j", "monitors", function(r) cb(if r.exitCode == 0 then string.find(r.stdout or "", '"RECORD"', 1, true) ~= nil else nil) end)
  end,
  keep = function(saved) noctalia.state.set("shares", saved) end,   -- lives as long as the shell
}, noctalia.state.get("shares"))
local hyprSub = nil

local function onHypr(event, data)
  if event == "openlayer" and string.match(data or "", "^noctalia%-.*panel") then
    after("heal-ping", 700, pingCustomize)
    return
  end
  if event == "reset" then
    shares.reset()
    after("cover", 300, recomputeCovered)
    return
  end
  if COVER_EVENTS[event] then
    after("cover", 120, recomputeCovered)
  elseif event == "screencast" then
    shares.heard(string.sub(data or "0", 1, 1) == "1")
  end
end

-- ------------------------------------------------------------------------------------------ volume (pactl)
local vol = { v = nil, muted = nil, lastQuery = 0 }
local function queryVolume(show)
  noctalia.runAsync({ "wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@" }, function(r)
    if r.exitCode ~= 0 then return end
    local v = tonumber(string.match(r.stdout or "", "Volume:%s*([%d%.]+)"))
    local muted = string.find(r.stdout or "", "MUTED", 1, true) ~= nil
    if v == nil then return end
    local changed = vol.v ~= nil and (math.abs(v - vol.v) > 0.001 or muted ~= vol.muted)
    vol.v, vol.muted = v, muted
    noctalia.state.set("audio.volume", { v = v, muted = muted })   -- the bar's volume capsule (volcap.luau) paints this
    if show and changed then
      card({ kind = "volume", value = math.clamp(v, 0, 1.5), muted = muted })
    end
  end)
end

-- runStream has no exit callback. Its shell announces its PID before exec, so the
-- recovery tick can check the exact child in procfs without launching another process.
-- One subscription for all outputs. Serialize reads so a late result cannot
-- restore an earlier default, and forget the previous serial on reconnect.
local micBusy, micAgain, previousInput = false, false, nil
local function readMic()
  if TESTBED then return end
  if micBusy then micAgain = true; return end
  micBusy = true
  local bro = noctalia.getenv("HOME") .. "/.local/bin/bro"
  local argv = { if noctalia.fileExists(bro) then bro else "bro", "mixer", "microphone", "sync", "--json" }
  if previousInput then
    table.insert(argv, "--previous")
    table.insert(argv, previousInput)
  end
  local function done(r)
    micBusy = false
    local ok, data = pcall(noctalia.json.decode, r.stdout or "")
    if not ok or type(data) ~= "table" then data = { error = "Microphone unavailable" } end
    previousInput = if data.current and data.current.serial then (if data.mute then "" else "on-") .. tostring(data.current.serial) else nil
    noctalia.state.set("audio.mic", data)
    if micAgain then micAgain = false; after("microphone", 30, readMic) end
  end
  if not noctalia.runAsync(argv, done) then done({}) end
end
noctalia.state.watch("audio.mic.refresh", readMic)

local streams = {}
local function startStream(name, cmd, onLine)
  local stream = { pid = nil, retry = 0 }
  local function start()
    stream.pid = nil
    stream.retry = noctalia.nowMs() + 30000
    noctalia.runStream("echo $$; " .. DIE .. cmd, function(line)
      if stream.pid == nil then
        stream.pid = tonumber(line)
        if name == "pactl" then previousInput = nil; readMic() end
        return
      end
      onLine(line)
    end)
  end
  stream.start = start
  streams[name] = stream
  start()
end
checkStreams = function()
  for name, stream in pairs(streams) do
    if stream.pid then
      local comm = noctalia.readFile("/proc/" .. stream.pid .. "/comm")
      if not comm or noctalia.string.trim(comm) ~= name then
        stream.pid = nil
        if noctalia.nowMs() >= stream.retry then stream.start() end
      end
    elseif noctalia.nowMs() >= stream.retry then
      stream.start()
    end
  end
end

local volumeStarted = false
local function startVolume()
  if volumeStarted then return end
  volumeStarted = true
  queryVolume(false)
  startStream("pactl", "env LC_ALL=C pactl subscribe 2>/dev/null", function(line)
    if string.find(line, "on source", 1, true) or string.find(line, "on server", 1, true) then
      after("microphone", 30, readMic)
    end
    if string.find(line, "on sink #", 1, true) or string.find(line, "on server", 1, true) then
      -- leading edge: the first event of a burst queries at once (first-press latency); the rest coalesce
      local t = noctalia.nowMs()
      if t - vol.lastQuery > 150 then
        vol.lastQuery = t
        queryVolume(want("volume"))
      else
        after("volume", 40, function() vol.lastQuery = noctalia.nowMs(); queryVolume(want("volume")) end)
      end
    end
  end)
end

-- ------------------------------------------------------------------------------------------ udev (backlight, power)
local bl = { dir = nil, v = nil, max = nil }
local power = { online = nil, path = nil, bat = nil }

local function readBacklight(show)
  if not bl.dir then return end
  noctalia.readFileAsync(bl.dir .. "/brightness", function(data)
    local v = tonumber(noctalia.string.trim(data or ""))
    if v == nil or bl.max == nil or bl.max <= 0 then return end
    local changed = bl.v ~= nil and v ~= bl.v
    bl.v = v
    if show and changed then card({ kind = "brightness", value = v / bl.max }) end
  end)
end

local function readPower(show)
  if not power.path then return end
  noctalia.readFileAsync(power.path, function(data)
    local on = noctalia.string.trim(data or "") == "1"
    local changed = power.online ~= nil and on ~= power.online
    power.online = on
    if show and changed and want("charging") then
      local capTxt = nil
      if power.bat then
        local c = noctalia.readFile(power.bat .. "/capacity")
        capTxt = c and noctalia.string.trim(c)
      end
      card({ kind = if on then "plugged" else "unplugged", value = tonumber(capTxt or ""),
        title = if on then "Charging" else "On battery" })
    end
  end)
end

local function discoverUdev()
  local names = noctalia.listDir("/sys/class/backlight") or {}
  table.sort(names)
  -- prefer the raw hardware interface (intel_backlight, amdgpu_bl*) over acpi_video*
  for _, n in ipairs(names) do
    if not string.match(n, "^acpi_video") then bl.dir = "/sys/class/backlight/" .. n; break end
  end
  if bl.dir == nil and names[1] then bl.dir = "/sys/class/backlight/" .. names[1] end
  if bl.dir then
    local m = noctalia.readFile(bl.dir .. "/max_brightness")
    bl.max = tonumber(noctalia.string.trim(m or ""))
  end
  for _, n in ipairs(noctalia.listDir("/sys/class/power_supply") or {}) do
    local t = noctalia.readFile("/sys/class/power_supply/" .. n .. "/type")
    t = t and noctalia.string.trim(t)
    if t == "Mains" and power.path == nil then power.path = "/sys/class/power_supply/" .. n .. "/online" end
    if t == "Battery" and power.bat == nil then power.bat = "/sys/class/power_supply/" .. n end
  end
end

local function startUdev()
  discoverUdev()
  readBacklight(false)
  readPower(false)
  local subs = {}
  if want("brightness") and bl.dir then table.insert(subs, "--subsystem-match=backlight") end
  if want("charging") and power.path then table.insert(subs, "--subsystem-match=power_supply") end
  if #subs == 0 then return end
  startStream("udevadm", "udevadm monitor --kernel " .. table.concat(subs, " ") .. " 2>/dev/null", function(line)
    if string.find(line, "(backlight)", 1, true) then
      local t = noctalia.nowMs()                 -- leading edge, like volume
      if t - (bl.lastRead or 0) > 120 then bl.lastRead = t; readBacklight(true)
      else after("backlight", 30, function() bl.lastRead = noctalia.nowMs(); readBacklight(true) end) end
    elseif string.find(line, "(power_supply)", 1, true) then
      after("power", 250, function()
        readPower(true)
        noctalia.state.set("power", noctalia.nowMs())   -- the battery widget re-reads right away
      end)
    end
  end)
end

-- ------------------------------------------------------------------------------------------ media + notifications (dbus-monitor)
local media = { key = nil }
local artCache = {}

local function hash(s)
  local h = 5381
  for i = 1, #s do h = (h * 33 + string.byte(s, i)) % 4294967296 end
  return string.format("%08x", h)
end

local function artPath(url, cb)
  if url == nil or url == "" then return cb(nil) end
  if string.sub(url, 1, 7) == "file://" then return cb(noctalia.string.urlDecode(string.sub(url, 8))) end
  if string.sub(url, 1, 1) == "/" then return cb(url) end
  if not string.match(url, "^https?://") or noctalia.getSetting("shell.offline_mode") == true then return cb(nil) end
  if noctalia.getSetting("shell.remote_images") == false then return cb(nil) end
  if artCache[url] then return cb(artCache[url]) end
  local dir = noctalia.pluginDataDir()
  if not dir then return cb(nil) end
  noctalia.mkdirAll(dir .. "/art")
  local dest = dir .. "/art/" .. hash(url) .. ".img"
  if noctalia.fileExists(dest) then artCache[url] = dest; return cb(dest) end
  noctalia.download(url, dest, function(ok)
    if ok then artCache[url] = dest; cb(dest) else cb(nil) end
  end)
end

local function checkMedia()
  local p = noctalia.mediaPlayer()
  if TESTBED then
    noctalia.log("topshelf media check: " .. (if p then tostring(p.status) .. " " .. tostring(p.title) else "no player"))
  end
  if p == nil or p.status ~= "Playing" then return end
  local key = (p.busName or "") .. "|" .. (p.title or "") .. "|" .. table.concat(p.artists or {}, ",")
  if key == media.key then return end
  media.key = key
  artPath(p.artUrl, function(path)
    card({ kind = "media", title = p.title or "", body = table.concat(p.artists or {}, ", "),
      album = p.album or "", art = path, player = p.identity or "" })
  end)
end

-- A Notify call prints as a header line, then its arguments one per line at three spaces:
--   string app_name / uint32 replaces_id / string app_icon / string summary / string body / array actions /
--   array hints (dict entries, deeper indent: string "urgency" -> variant byte N, "desktop-entry" -> variant string)
-- / int32 expire_timeout. A message is complete when the next header arrives or 60 ms later.
local notif = nil
local function flushNotif()
  local n = notif
  notif = nil
  if n == nil or #n.strings < 4 then return end
  -- our own notifications (noctalia.notify, Top Shelf timers) come from the shell: not mirrored
  card({ kind = "notify", app = n.strings[1], icon = n.strings[2], title = n.strings[3], body = n.strings[4],
    urgency = n.urgency or 1, entry = n.entry })
end

local function onDbusLine(line)
  local c1 = string.sub(line, 1, 1)
  if c1 ~= " " then
    -- header: finish the previous message
    if notif then cancel("notif"); flushNotif() end
    if string.sub(line, 1, 6) == "signal" and string.find(line, "member=PropertiesChanged", 1, true) then
      after("media", 250, checkMedia)
    elseif string.sub(line, 1, 11) == "method call" and string.find(line, "member=Notify", 1, true) then
      notif = { strings = {}, key = nil }
      after("notif", 60, flushNotif)
    end
    return
  end
  if notif == nil then return end
  local top = string.match(line, "^   string \"(.*)\"$") or string.match(line, "^   string \"(.*)$")
  if top then
    table.insert(notif.strings, top)
    return
  end
  local key = string.match(line, "^%s+string \"([%w%-_]+)\"$")
  if key then notif.key = key; return end
  if notif.key == "urgency" then
    local b = string.match(line, "variant%s+byte%s+(%d+)")
    if b then notif.urgency = tonumber(b); notif.key = nil end
  elseif notif.key == "desktop-entry" then
    local e = string.match(line, "variant%s+string \"(.-)\"")
    if e then notif.entry = e; notif.key = nil end
  end
end

local function startDbus()
  local rules = {}
  if want("media") then
    table.insert(rules, "\"type='signal',interface='org.freedesktop.DBus.Properties',member='PropertiesChanged',path='/org/mpris/MediaPlayer2'\"")
  end
  -- Older shells still need the D-Bus mirror. Qoopa sends only the winning
  -- Island rule after checking app, content, urgency and quiet time.
  if want("notifications") and not noctalia.filteredIsland then
    table.insert(rules, "\"type='method_call',interface='org.freedesktop.Notifications',member='Notify'\"")
  end
  if #rules == 0 then return end
  startStream("dbus-monitor", "dbus-monitor --session " .. table.concat(rules, " ") .. " 2>/dev/null", onDbusLine)
end

-- ------------------------------------------------------------------------------------------ timer
-- reminders/ keeps the list and systemd rings it, so nothing here waits. The bar reads the file when it starts and when
-- bro remind says that it changed: the chip counts a running timer down, the reminder layer has what is due.
local reminders = require("./lib/reminders.luau")
local DATA_DIR = (function()
  local home = noctalia.getenv("XDG_DATA_HOME")
  return (if home and home ~= "" then home else noctalia.expandPath("~/.local/share")) .. "/hyprbro"
end)()
local onEdge = {}     -- shown over a full-screen window already

showDue = function()
  local due = noctalia.state.get("reminders.due") or {}
  local focused = noctalia.focusedOutputName()
  local full = focused ~= nil and (noctalia.state.get("covered") or {})[focused] == true
  local fresh = false
  for _, item in ipairs(due) do if not onEdge[item.id] then fresh = true end end
  cancel("reminder-edge")
  if #due == 0 or full and not fresh then
    if #due == 0 then onEdge = {} end
    noctalia.layer.hide("reminder")
    return
  end
  noctalia.state.set("reminders.edge", full)
  noctalia.layer.configure("reminder", { clickThrough = full, margins = if full then { bottom = 90 } else {},
    anchors = { if string.find(noctalia.getSetting("notification.position") or "", "bottom") then "top" else "bottom", "right" } })
  noctalia.layer.show("reminder")
  if full then
    after("reminder-edge", 12000, function()
      for _, item in ipairs(due) do onEdge[item.id] = true end
      noctalia.layer.hide("reminder")
    end)
  end
end

local function readReminders()
  local raw = noctalia.readFile(DATA_DIR .. "/reminders.json")
  local items = reminders.read(raw and noctalia.json.decode(raw))
  local timer = reminders.timer(items)
  noctalia.state.set("timer", if timer then { endsAt = timer.at * 1000, label = timer.what } else nil)
  noctalia.state.set("reminders.due", reminders.due(items))
  noctalia.state.set("reminders.at", noctalia.nowMs())     -- an open calendar reads the list again
  showDue()
end

local function timerCard(payload)
  readReminders()
  local c = noctalia.json.decode(payload or "")
  if type(c) == "table" and type(c.title) == "string" and want("timer") then
    card({ kind = "timer", title = c.title, value = tonumber(c.value) or 0, body = "started" })
  end
end

-- ------------------------------------------------------------------------------------------ helper streams
-- Started once, only for the island events that are on. Bail does not kill them (runStream has no stop handle);
-- the bail hook removes Top Shelf from the bar and `card()` drops everything while bailed. They end with the
-- plugin runtime (disable / reload / shell exit).
local streamsStarted = false
function startStreams()
  if streamsStarted or bailed or not ISLAND then return end
  streamsStarted = true
  if want("volume") or noctalia.state.get("audio.volume.want") then startVolume() end
  if want("brightness") or want("charging") then startUdev() end
  if want("media") or want("notifications") then startDbus() end
end

-- the bar's volume capsule needs the level live even when the island's volume card is off: one shared stream, no timer
noctalia.state.watch("audio.volume.want", function(v) if v and not bailed then startVolume() end end)
if noctalia.state.get("audio.volume.want") and not bailed then startVolume() end

-- ------------------------------------------------------------------------------------------ demo cards (tests, screenshots)
local DEMO = {
  volume = function(p) return { kind = "volume", value = tonumber(p) or 0.62, muted = false } end,
  mute = function() return { kind = "volume", value = 0.62, muted = true } end,
  brightness = function(p) return { kind = "brightness", value = tonumber(p) or 0.45 } end,
  media = function(p)
    return { kind = "media", title = "Midnight City", body = "M83", album = "Hurry Up, We're Dreaming",
      art = if p ~= "" then p else nil, player = "Spotify" }
  end,
  plugged = function() return { kind = "plugged", value = 64, title = "Charging" } end,
  unplugged = function() return { kind = "unplugged", value = 64, title = "On battery" } end,
  rec = function() return { kind = "rec", title = "Screen is being recorded", body = "or shared - the red dot stays up while it lasts" } end,
  send = function() return { kind = "send", level = "chill", title = "CHILL", body = "battery mode: slower meters, lighter effects." } end,
  deck = function() return { kind = "deck", title = DECK, body = "new deck dropped" } end,
  timer = function() return { kind = "timer", title = "Pizza", value = 720, body = "started" } end,
  notify = function()
    return { kind = "notify", app = "Thunderbird", title = "Workspace demo", body = "Workspace switch complete" }
  end,
  app = function() return { kind = "notify", app = "kitty", title = "Build finished", body = "12 minutes, no errors" } end,
}

function onIpc(event, payload)
  if event == "health" and string.match(payload or "", "^health%.[%w_]+$") then
    local now = noctalia.nowMs()
    local slack = 2 * tickPeriod() + 1500
    local stale = now - lastBeat > slack
    local cov = noctalia.state.get("covered") or {}
    if send ~= "locked-in" then
      for _, o in ipairs(noctalia.outputs() or {}) do
        local stamp = noctalia.state.get("rack.at." .. o.name)
        if not cov[o.name] and stamp and now - stamp > slack then stale = true end
      end
    end
    noctalia.writeFile(STATE_DIR .. "/topshelf/" .. payload, noctalia.json.encode({
      level = send, stale = stale, tick = tickN, covered = cov, idle = idleNow,
    }))
  elseif TESTBED and event == "stall-clock" then
    cancel("tick")
  elseif TESTBED and event == "heal" then
    heal(payload or "customize", "test")
  elseif TESTBED and event == "ping-customize" then
    pingCustomize()
  elseif event == "send" then
    setSend(payload, not applyingSend)
    local raw = noctalia.readFile(STATE_DIR .. "/send.json")
    syncSendChoice(raw and noctalia.json.decode(raw))
  elseif event == "reload-send" then
    readSendFile(true)
  elseif event == "bail" then
    bailed = true
    noctalia.state.set("bailed", true)
  elseif event == "unbail" then
    bailed = false
    noctalia.state.set("bailed", false)
    startStreams()
  elseif event == "deck" then
    if want("deck") then card({ kind = "deck", title = payload ~= "" and payload or DECK, body = "new deck dropped" }) end
  elseif event == "timer" then
    timerCard(payload)
  elseif event == "reminders" or event == "reminder-due" then
    readReminders()
  elseif event == "notification" and want("notifications") then
    local c = noctalia.json.decode(payload or "")
    if type(c) == "table" and c.kind == "notify" then card(c) end
  elseif event == "card" then
    -- raw card from a script: noctalia msg plugin hyprbro/topshelf:pulse all card '{"kind":"notify",...}'
    local c = noctalia.json.decode(payload or "")
    if type(c) == "table" then card(c) end
  elseif event == "demo" then
    local kind, rest = string.match(payload or "", "^(%S+)%s*(.*)$")
    local f = kind and DEMO[kind]
    if f then
      local c = f(rest or "")
      c.force = true
      card(c)
    end
  elseif event == "island" then
    islandOff = payload == "off"
  elseif event == "event" then
    local name, onoff = string.match(payload or "", "^(%S+)%s+(%S+)$")
    if name then muted[name] = onoff == "off" end
  elseif event == "island-clear" then
    noctalia.state.set("island.dismiss", noctalia.nowMs())   -- e.g. a critical card that waits to be dismissed
  elseif event == "idle" then
    idleNow = payload == "1" or payload == "true"
    noctalia.state.set("idle", idleNow)
    armTick(not idleNow)
  elseif event == "covered" then
    recomputeCovered()
  elseif event == "studio-copies" then
    shares.studio()
  end
end

function onResume()
  -- sampling baselines and Hyprland state may be stale after a sleep
  after("cover", 500, recomputeCovered)
  queryVolume(false)
  readBacklight(false)
  readPower(false)
end

-- ------------------------------------------------------------------------------------------ start
-- The layer surface is sized in logical px, its ui.* content in UI units (x accessibility.ui_scale):
-- size the surface for the content.
do
  local ui = core.num(noctalia.getSetting("accessibility.ui_scale"), 1)
  if ui <= 0 then ui = 1 end
  local props = { width = math.ceil(ISLAND_W * ui), height = math.ceil(150 * ui) }
  -- test bed only: pin the island to the captured headless output (the nested window steals focus)
  local pin = noctalia.getenv("TOPSHELF_ISLAND_OUTPUT")
  if TESTBED and pin and pin ~= "" then props.output = pin end
  noctalia.layer.configure("island", props)
end
readSendFile(false)
readReminders()
if IDLE_S > 0 then
  noctalia.idle.watch(IDLE_S, function(isIdle)
    idleNow = isIdle
    noctalia.state.set("idle", isIdle)
    armTick(not isIdle)                         -- back at the keyboard: fresh values right away
    if isIdle then after("cover", 200, recomputeCovered) end
  end, { ignoreInhibitors = true })
end
if noctalia.compositor.name() == "hyprland" then
  -- only what onHypr acts on: window titles alone can change many times a second
  local events = { "openlayer", "screencast" }
  for name in pairs(COVER_EVENTS) do table.insert(events, name) end
  hyprSub = noctalia.compositor.subscribe({ events = events }, onHypr)
  after("cover", 400, recomputeCovered)
  after("rec-ask", 700, shares.reset)
end
-- A single directory watcher publishes Core's saved update check to every bar.
local function shellQuote(s)
  return "'" .. string.gsub(s, "'", "'\\''") .. "'"
end
local configHome = noctalia.getenv("XDG_CONFIG_HOME")
local configDir = noctalia.getenv("HYPRBRO_CONFIG")
if not configDir or configDir == "" then
  configDir = (if configHome and configHome ~= "" then configHome else noctalia.expandPath("~/.config")) .. "/hyprbro"
end
noctalia.state.set("update.badge", {})
noctalia.runStream(DIE .. "python3 -I " .. shellQuote(noctalia.pluginDir() .. "/bin/watch-updates.py") ..
  " " .. shellQuote(STATE_DIR) .. " " .. shellQuote(configDir), function(line)
  local ok, decoded = pcall(noctalia.json.decode, line)
  noctalia.state.set("update.badge", if ok and type(decoded) == "table" then decoded else {})
end)
if not bailed then startVolume() end
startStreams()
armTick(true)
if TESTBED then noctalia.log("topshelf pulse: testbed mode, events=" .. table.concat(EVENTS, ",")) end
reschedule()
