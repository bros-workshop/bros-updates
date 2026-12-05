--!nonstrict
-- Top Shelf cell: the battery, as a glyph + a skin + time left (or time to full).
--
-- Skins: "segments" (10 LEDs, 10 % each, the last one partially lit for the remainder), "hearts" (5 heart
-- containers, 20 % each in quarters, a heart flashes when it is lost), "potion" (a flask whose liquid is the
-- charge, bubbles while charging). Glyph: battery level icon, a haloed bolt while charging, a plug when full.
--
-- Cost: one sysfs read on every 15th shared tick (30 s at 2 s ticks: battery changes slowly) or right after a
-- power_supply event from the pulse service; reading on the shared tick puts the repaint in the racks' bar commit. Charging animation, only while charging and only in full-send/chill, never while covered/idle/locked-in:
--   segments  a highlight sweeps across the lit segments once every 8 s (chill 24 s): ~12 frames at 70 ms -> ~1.5
--             repaints/s averaged over full-send, 0.5/s in chill
--   hearts    the heart being filled beats once every 6 s: 4 frames
--   potion    two bubble frames, one step every 1.5 s (0.7 repaints/s); chill: every 4 s
-- Losing a heart: 3 flash frames (event-bound).
local core = require("./lib/core.luau")
local counters = require("./lib/counters.luau")
local control = require("./lib/send_control.luau")

local SKIN = noctalia.getConfig("skin") or "segments"
local MODE = noctalia.getConfig("colors") or "deck"
local SHOW_TIME = noctalia.getConfig("show_time") ~= false
local SAMPLE_MS = 30000
local pal = core.palette()
local N = 10
local cols = core.segmentColors(pal, N, MODE)
local output = barWidget.outputName()
local TESTBED = noctalia.getenv("TOPSHELF_TESTBED") == "1"

local send = core.normLevel(noctalia.state.get("send"))
local sendStatus = noctalia.state.get("send-control-status") or {}
local idle = noctalia.state.get("idle") == true
local covered = noctalia.state.get("covered") or {}

-- ------------------------------------------------------------------------------------------ battery data
local bat = { path = nil, cap = nil, status = nil, minutes = nil, rateEma = nil }
do
  local names = noctalia.listDir("/sys/class/power_supply") or {}
  table.sort(names)
  for _, n in ipairs(names) do
    if string.match(n, "^BAT") and bat.path == nil then bat.path = "/sys/class/power_supply/" .. n .. "/uevent" end
  end
end
-- test bed: a fake battery file can stand in (TOPSHELF_FAKE_BATTERY=/path/to/uevent)
if TESTBED and noctalia.getenv("TOPSHELF_FAKE_BATTERY") then bat.path = noctalia.getenv("TOPSHELF_FAKE_BATTERY") end

local function parse(data)
  local f = {}
  for k, v in string.gmatch(data or "", "POWER_SUPPLY_([%w_]+)=([^\n]+)") do f[k] = v end
  local cap = counters.gauge(tonumber(f.CAPACITY), 0, 110)   -- some drivers report 101 %; garbage -> "—"
  if cap then cap = math.min(cap, 100) end
  local status = f.STATUS
  local now_, full = tonumber(f.ENERGY_NOW), tonumber(f.ENERGY_FULL)
  local rate = tonumber(f.POWER_NOW)
  if now_ == nil and tonumber(f.CHARGE_NOW) then
    now_, full, rate = tonumber(f.CHARGE_NOW), tonumber(f.CHARGE_FULL), tonumber(f.CURRENT_NOW)
  end
  -- smooth the draw so the estimate does not jump with every load spike (signed currents count by magnitude)
  if rate and rate < 0 then rate = -rate end
  if rate and rate > 0 then
    if bat.rateEma == nil or status ~= bat.status then bat.rateEma = rate else bat.rateEma = bat.rateEma * 0.6 + rate * 0.4 end
  end
  if now_ and full and now_ > full then now_ = full end
  -- nil (no time shown) for nonsense: no rate yet, or a near-zero rate right after plugging in / at the end of a charge
  return cap, status, counters.batteryMinutes(status, now_, full, bat.rateEma)
end

-- ------------------------------------------------------------------------------------------ animation state
local anim = nil          -- { kind = "sweep"|"beat"|"bubble"|"flash", step, steps, stepMs, arg }
local nextAnimAt = 0
local bubble = 0
local lastHearts = nil

local function charging() return bat.status == "Charging" end
local function animAllowed()
  return charging() and send ~= "locked-in" and not idle and not (output and covered[output])
end
local function animGap()
  if SKIN == "potion" then return if send == "chill" then 4000 else 1500 end
  if SKIN == "hearts" then return if send == "chill" then 18000 else 6000 end
  return if send == "chill" then 24000 else 8000
end

-- ------------------------------------------------------------------------------------------ render
local function glyphNode()
  local cap = bat.cap or 0
  if charging() then
    local hot = anim ~= nil and (anim.kind == "sweep" or anim.kind == "beat")
    return ui.row({ width = 18, height = 18, radius = 9, align = "center", justify = "center",
      fill = core.alpha(pal.warn, if hot then 0.32 else 0.16), border = core.alpha(pal.warn, if hot then 0.85 else 0.45),
      borderWidth = 1 }, {
      ui.glyph({ name = "bolt-filled", size = 12, color = pal.warn }),
    })
  end
  if bat.status == "Full" or bat.status == "Not charging" then
    return ui.row({ width = 18, justify = "center" }, { ui.glyph({ name = "plug-connected", size = 14, color = pal.good }) })
  end
  local name = if cap >= 75 then "battery-4" elseif cap >= 50 then "battery-3" elseif cap >= 25 then "battery-2"
    elseif cap >= 10 then "battery-1" else "battery"
  return ui.row({ width = 18, justify = "center" },
    { ui.glyph({ name = name, size = 15, color = if cap < 10 then pal.bad else "on_surface_variant" }) })
end

local function segmentsNode()
  local cap = bat.cap or 0
  local lit = math.floor(cap / 10)
  local frac = (cap % 10) / 10
  local sweepAt = if anim and anim.kind == "sweep" then anim.step else -1
  local kids = {}
  for i = 1, N do
    local c = cols[i]
    local props = { width = 4.5, height = 9, radius = 1.4 }
    if i <= lit then
      props.fill, props.softness = c, 1.6
    elseif i == lit + 1 and frac > 0 then
      props.fill, props.softness = core.alpha(c, 0.22 + 0.6 * frac), 1.3        -- the remainder
    else
      props.fill, props.softness = core.alpha(c, 0.13), 1
    end
    if i == sweepAt then
      props.fill = core.mix(c, "#ffffff", 0.55)
      props.softness = 3.2
      props.scaleY = 1.18
    end
    kids[i] = ui.box(props)
  end
  return ui.row({ gap = 1.5, align = "center" }, kids)
end

local HEART_DIR = "assets/skins/hearts/"
local function heartStates()
  local cap = bat.cap or 0
  local s = {}
  for i = 1, 5 do
    s[i] = math.clamp(math.floor((cap - 20 * (i - 1)) / 5 + 0.0001), 0, 4)   -- quarters
  end
  return s
end
local QNAME = { [0] = "empty", "q1", "half", "q3", "full" }
local function heartsNode()
  local s = heartStates()
  local kids = {}
  local filling = nil
  for i = 1, 5 do if s[i] < 4 then filling = i; break end end
  for i = 1, 5 do
    local file = HEART_DIR .. QNAME[s[i]] .. ".png"
    local props = { path = file, width = 13, height = 12, fit = "contain" }
    if anim and anim.kind == "flash" and anim.arg == i and anim.step % 2 == 0 then
      props.path = HEART_DIR .. "flash.png"
    end
    if anim and anim.kind == "beat" and i == filling then
      local k = ({ 1.22, 1.12, 1.05, 1.0 })[anim.step] or 1
      props.scale = k
    end
    kids[i] = ui.image(props)
  end
  return ui.row({ gap = 1, align = "center" }, kids)
end

local function potionNode()
  local cap = bat.cap or 0
  local lv = math.clamp(math.floor(cap / 10 + 0.5), 0, 10)
  local file = "assets/skins/potion/L" .. lv
  if charging() and bubble > 0 and lv >= 2 then file ..= "b" .. bubble end
  return ui.image({ path = file .. ".png", width = 12, height = 16, fit = "contain" })
end

local function render()
  local pinned = sendStatus.choice and sendStatus.choice ~= "auto"
  local mode = control.LEVELS[sendStatus.level]
  local dim = if send == "locked-in" then 0.5 else 1
  local symbols = { ui.row({ opacity = dim }, { glyphNode() }) }
  if pinned and mode then
    table.insert(symbols, ui.glyph({ name = "pin-filled", size = 10, color = pal[mode.color] }))
  end
  local kids = {}
  if SKIN == "hearts" then table.insert(kids, heartsNode())
  elseif SKIN == "potion" then table.insert(kids, potionNode())
  else table.insert(kids, segmentsNode()) end
  if SHOW_TIME then
    local t = core.duration(bat.minutes)
    local label = if counters.batteryFull(bat.status, bat.cap) then "full"
      elseif t then t elseif bat.cap then tostring(bat.cap) .. "%" else "—"
    table.insert(kids, ui.row({ width = 30 }, { ui.label({ text = label, fontSize = 9, fontWeight = "medium",
      color = if charging() then pal.warn else "on_surface" }) }))
  end
  barWidget.render(ui.row({ gap = 4, align = "center" }, {
    ui.row({ gap = 1, align = "center" }, symbols),
    ui.row({ gap = 4, align = "center", opacity = dim }, kids),
  }))
  local tips = { { "Battery", bat.cap and (bat.cap .. "%") or "—" }, { "State", bat.status or "unknown" } }
  local t = core.duration(bat.minutes)
  if t then table.insert(tips, { if charging() then "Full in" else "Left", t }) end
  if mode then table.insert(tips, { "Send", mode.label .. (if pinned then " · pinned" else " · auto") }) end
  barWidget.setTooltip(tips)
end

-- ------------------------------------------------------------------------------------------ scheduling
local nextSampleAt = 0

local function schedule()
  local now = noctalia.nowMs()
  local due = math.min(nextSampleAt, now + 3600000)
  if anim then
    due = math.min(due, now + anim.stepMs)
  elseif animAllowed() then
    if nextAnimAt <= now then nextAnimAt = now + animGap() end
    due = math.min(due, nextAnimAt)
  end
  noctalia.setUpdateInterval(math.max(16, math.floor(due - now)))
end

local function startAnim(kind, arg)
  if kind == "sweep" then
    anim = { kind = "sweep", step = 1, steps = math.max(1, math.floor((bat.cap or 0) / 10)) + 1, stepMs = 70 }
  elseif kind == "beat" then
    anim = { kind = "beat", step = 1, steps = 4, stepMs = 90 }
  elseif kind == "flash" then
    anim = { kind = "flash", step = 0, steps = 5, stepMs = 90, arg = arg }
  end
end

local function sample(cb)
  if not bat.path then return cb() end
  noctalia.readFileAsync(bat.path, function(data)
    if data then
      local cap, status, minutes = parse(data)
      bat.cap, bat.status, bat.minutes = cap, status, minutes
    end
    cb()
  end)
end

local function afterSample()
  -- losing a heart: flash the one that dropped a whole heart's worth or more of quarters
  if SKIN == "hearts" and bat.cap then
    local s = heartStates()
    if lastHearts then
      for i = 5, 1, -1 do
        if s[i] == 0 and lastHearts[i] > 0 then startAnim("flash", i); break end   -- a heart just emptied
      end
    end
    lastHearts = s
  end
  render()
  schedule()
end

function update()
  local now = noctalia.nowMs()
  if anim then
    anim.step += 1
    if anim.step > anim.steps then anim = nil; nextAnimAt = now + animGap() end
    render()
    schedule()
    return
  end
  if now >= nextSampleAt - 20 then
    nextSampleAt = math.huge          -- the shared tick takes it from here
    sample(afterSample)
    return
  end
  if animAllowed() and now >= nextAnimAt - 20 then
    if SKIN == "potion" then
      bubble = if bubble == 1 then 2 else 1
      nextAnimAt = now + animGap()
      render()
    elseif SKIN == "hearts" then
      startAnim("beat")
      render()
    else
      startAnim("sweep")
      render()
    end
  end
  schedule()
end

local function refreshNow()
  nextSampleAt = 0
  noctalia.setUpdateInterval(16)
end

noctalia.state.watch("power", function() refreshNow() end)         -- plug / unplug from the pulse service
noctalia.state.watch("tick", function(n)
  if type(n) == "number" and n % 15 == 0 then sample(afterSample) end
end)
noctalia.state.watch("send", function(v) send = core.normLevel(v); render(); schedule() end)
noctalia.state.watch("send-control-status", function(v) sendStatus = v or {}; render() end)
noctalia.state.watch("idle", function(v) idle = v == true; schedule() end)
noctalia.state.watch("covered", function(v) covered = v or {}; schedule() end)

local function cycle(direction)
  noctalia.state.set("send-control-request", { step = direction, at = noctalia.nowMs() })
end

function onClick() noctalia.togglePanel(control.PANEL) end
function onMiddleClick() cycle(1) end
function onScroll(axis, steps, startsGesture)
  if axis == "vertical" and startsGesture and steps ~= 0 then cycle(if steps > 0 then 1 else -1) end
end

function onIpc(event, payload)
  if event == "refresh" then refreshNow()
  elseif TESTBED and event == "click" then onClick()
  elseif TESTBED and event == "middle" then onMiddleClick()
  elseif TESTBED and event == "scroll" then onScroll("vertical", tonumber(payload) or 0, true) end
end

sample(afterSample)
nextSampleAt = math.huge
render()
