--!nonstrict
-- One battery sample every 15 shared ticks and on power events. No animation
-- clock. Retain the previous tree until the visible state or tooltip changes.
local core = require("./lib/core.luau")
local counters = require("./lib/counters.luau")
local control = require("./lib/send_control.luau")
local battery = require("./lib/battery.luau")
local pixels = require("./lib/battery_pixels.luau")

local SKIN = noctalia.getConfig("skin") or "boost"
local COUNT = if noctalia.getConfig("hearts") == "three" then 3 else 5
local PIXEL = noctalia.getConfig("pixel") and (SKIN == "hearts" or SKIN == "coins" or SKIN == "ammo" or SKIN == "boost")
local SHOW_TIME = noctalia.getConfig("show_time") ~= false
local HP = noctalia.getConfig("hp")
local pal = core.palette()
local cols = core.segmentColors(pal, 10, noctalia.getConfig("colors") or "deck")
local output = barWidget.outputName()
local layout = noctalia.getConfig("meter_layout")
local questions = layout == "four-questions"
local spine = layout == "spine"
local sharesPower = questions or spine
local meters = require("./meter_layout.luau")
-- The power these two write in the battery's pill, from the same reading as the meters.
local reading = require("./lib/reading.luau")
local watts = {}
local function hear(now)
  local w, from = reading.watts(now and now.power or {})
  watts = { text = reading.wattsText(w), tip = reading.wattsTip(from) }
end
local TESTBED = noctalia.getenv("TOPSHELF_TESTBED") == "1"
local send = core.normLevel(noctalia.state.get("send"))
local sendStatus = noctalia.state.get("send-control-status") or {}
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
  if not rate or rate == 0 then bat.rateEma = nil end
  if rate and rate > 0 then
    if bat.rateEma == nil or status ~= bat.status then bat.rateEma = rate else bat.rateEma = bat.rateEma * 0.6 + rate * 0.4 end
  end
  if now_ and full and now_ > full then now_ = full end
  -- nil (no time shown) for nonsense: no rate yet, or a near-zero rate right after plugging in / at the end of a charge
  return cap, status, counters.batteryMinutes(status, now_, full, bat.rateEma)
end

local function pixelGrid()
  for _, entry in ipairs(noctalia.getConfig("pixel_scales") or {}) do
    local name, display, bar = string.match(entry, "^(.+)=(.+):(.+)$")
    if name == output then return pixels.grid(math.max(0.25, tonumber(display) or 1), math.max(0.2, tonumber(bar) or 1)) end
  end
  local scale = 1
  for _, monitor in ipairs(noctalia.outputs()) do
    if monitor.name == output then scale *= monitor.scale or 1; break end
  end
  return pixels.grid(math.max(0.25, scale), 1)
end

local function image(name, level, w, h)
  return ui.image({ path = "assets/skins/cell/" .. name .. level .. ".png", width = w, height = h, fit = "stretch" })
end

-- Slice the same two textures at the fill boundary. No per-percent assets.
local function sprite(name, fraction, low, w, h)
  local lit = if low then 2 else 1
  if fraction <= 0 or fraction >= 1 then return image(name, if fraction <= 0 then 0 else lit, w, h) end
  -- The slanted Boost frame includes a small unlit border on both sides.
  local cut = if name == "boost" then w * (3 + 83 * fraction) / 93 else w * fraction
  local function part(level, x, width)
    return ui.row({ width = width, height = h, clip = true }, {
      ui.column({ minWidth = w, width = w, translateX = -x }, { image(name, level, w, h) }),
    })
  end
  return ui.row({ gap = 0 }, { part(lit, 0, cut), part(0, cut, w - cut) })
end

local function markerNode(mark, grid)
  if mark == "plug" then return ui.glyph({ name = "plug-connected", size = 11, color = pal.good }) end
  if mark == "" then return nil end
  if PIXEL and not HP then return pixels.sprite(mark, 1, false, grid) end
  if mark == "low" then return ui.label({ text = "!", fontSize = 14, fontWeight = "bold", color = if core.darkText() then "#c0301c" else "#ff7161" }) end
  return ui.glyph({ name = "bolt-filled", size = 13, color = if core.darkText() then "#8a5a00" else "#ffda64" })
end

local function meter(cap, low, grid, marker)
  if SKIN == "boost" then
    return if PIXEL then pixels.boost(cap, low, grid) else sprite("boost", cap / 100, low, if questions then 64 else 58, if questions then 11 else 12)
  elseif SKIN == "reactor" then
    local color = if low then "#ff685b" else "#60caff"
    local size = if questions then 12 else 18
    local center = marker or ui.box({ width = 4, height = 4, radius = 2, fill = color })
    return ui.row({ gap = 3, align = "center" }, {
      ui.row({ width = size, height = size, align = "center", gap = 0 }, {
        ui.ring({ progress = cap / 100, thickness = if questions then 2 else 2.5,
          width = size, height = size, fill = color, track = "#4c435e" }),
        ui.row({ width = size, translateX = -size, justify = "center" }, { center }),
      }),
      ui.label({ text = tostring(cap), fontSize = 9, color = color, fontWeight = "bold" }),
    })
  elseif SKIN == "potion" then
    return ui.image({ path = "assets/skins/potion/L" .. battery.steps(cap, 10) .. ".png", width = 12, height = if questions then 12 else 16, fit = "contain" })
  elseif SKIN == "slashes" then
    return core.slashes(cap / 100, cols, 60, 9)
  elseif SKIN == "segments" then
    local kids = {}
    for i, c in ipairs(cols) do
      local f = math.clamp(cap / 10 - i + 1, 0, 1)
      kids[i] = ui.box({ width = 4.5, height = 9, radius = 1.4, softness = if f == 1 then 1.6 else 1,
        fill = if f == 1 then c else core.alpha(c, if f == 0 then 0.13 else 0.22 + 0.6 * f) })
    end
    return ui.row({ gap = 1.5, align = "center" }, kids)
  end
  local n = if SKIN == "ammo" then 10 elseif SKIN == "coins" then 5 else COUNT
  local units = if SKIN == "ammo" then 1 else 4
  local filled = battery.steps(cap, n * units)
  local width = if SKIN == "ammo" then 4.5 elseif SKIN == "coins" then 11 else 13
  local kids = {}
  for i = 1, n do
    local f = math.clamp(filled / units - i + 1, 0, 1)
    kids[i] = if PIXEL then pixels.sprite(SKIN, f, low, grid) else sprite(SKIN, f, low, width, 13)
  end
  return ui.row({ gap = if PIXEL then grid.step else 1, align = "center" }, kids)
end

local last, lastTip = nil, nil
local function render()
  if not bat.path or (output and covered[output]) then return end
  local cap = bat.cap
  local mark = battery.marker(bat.status, cap)
  local t = core.duration(bat.minutes)
  local pinned = sendStatus.choice and sendStatus.choice ~= "auto"
  local mode = control.LEVELS[sendStatus.level]
  local dim = if send == "locked-in" then 0.5 else 1
  local dark = core.darkText()
  local grid = if PIXEL then pixelGrid() else nil
  local step = if grid then grid.step else 0
  local sig = table.concat({ tostring(cap), bat.status or "", t or "", tostring(pinned), tostring(sendStatus.level), tostring(dim), tostring(step), tostring(dark) }, "|")
  if sharesPower then sig ..= tostring(watts.text) .. tostring(watts.tip) end
  if sig == lastTip then return end
  local tips = { { "Battery", cap and cap .. "%" or "—" }, { "State", bat.status or "unknown" } }
  if t then table.insert(tips, { if mark == "charge" then "Full in" else "Left", t }) end
  if mode then table.insert(tips, { "Send", mode.label .. (if pinned then " · pinned" else " · auto") }) end
  barWidget.setTooltip(tips)
  lastTip = sig
  local low = mark == "low"
  local color = if low then (if dark then "#c0301c" else "#ff8276")
    elseif mark == "charge" then (if dark then "#8a5a00" else "#ffda64") else "on_surface"
  local label = if counters.batteryFull(bat.status, cap) or (cap == 100 and bat.status ~= "Discharging") then "full"
    elseif t then t elseif cap then tostring(cap) .. "%" else "—"
  local told = if low then label else ""      -- the meters' summary says it too
  if noctalia.state.get("cell.low." .. (output or "")) ~= told then noctalia.state.set("cell.low." .. (output or ""), told) end
  local level = cap
  if cap and not HP then
    if SKIN == "hearts" then level = battery.steps(cap, COUNT * 4)
    elseif SKIN == "coins" then level = battery.steps(cap, 20)
    elseif SKIN == "ammo" or SKIN == "potion" then level = battery.steps(cap, 10)
    elseif SKIN == "boost" and PIXEL then level = battery.steps(cap, 44) end
  end
  sig = table.concat({ tostring(level), mark, if SHOW_TIME and not HP then label else "",
    if pinned then tostring(sendStatus.level) else "", tostring(dim), tostring(step), tostring(dark) }, "|")
  if sharesPower then sig ..= tostring(watts.text) .. tostring(watts.tip) end
  if last == sig then return end
  local marker = markerNode(mark, grid)
  local kids = {}
  if pinned and mode then table.insert(kids, ui.glyph({ name = "pin-filled", size = 10, color = pal[mode.color] })) end
  if HP then
    local line = { ui.label({ text = "HP", color = if mark == "" then pal.good else color, fontWeight = "bold", fontSize = 10 }),
      ui.label({ text = if cap then cap .. " / 100" else "—", fontFamily = "monospace", fontSize = 13 }) }
    if marker then table.insert(line, marker) end
    table.insert(kids, ui.column({ gap = 2, align = "start" }, {
      ui.row({ gap = 6, align = "center" }, line),
      if SKIN == "slashes" then core.slashes(cap and cap / 100, cols, 116, 8) else ui.progress({ width = 116, height = 5, radius = 2,
        progress = (cap or 0) / 100, fill = if mark == "" then pal.good else color, track = core.alpha(pal.good, 0.22) }),
    }))
    barWidget.render(ui.row({ gap = 3, align = "center", opacity = dim }, kids))
  else
    -- Reserve the status slot even when there is no bolt or warning.
    local skin = if cap then meter(cap, low, grid, if questions then nil else marker) else ui.box({ width = 1, height = 1, fill = "#00000000" })
    local pin = kids[1]
    local badge = if SKIN == "reactor" and cap and not questions then nil else marker
    local repeated = SKIN == "reactor" and cap and not t and label ~= "full" and not sharesPower
    local time = if (SHOW_TIME and not repeated) or not cap then label else ""
    local node
    if questions then
      local info = {}
      if pin then table.insert(info, pin) end
      if low then
        table.insert(info, meters.alert("! " .. time, "#ff8276", 8))
      else
        if badge then table.insert(info, badge) end
        table.insert(info, ui.label({ text = time, color = color, fontSize = 8.5, fontWeight = "bold" }))
      end
      node = meters.pill(82, if low then pal.bad else pal.good, meters.pair(
        meters.slot(72, "center", skin, 13),
        meters.row(0, { meters.text(watts.text, 25, "start", 8.5, meters.label, false, watts.tip),
          meters.slot(45, "end", meters.row(0, info)) })))
    else
      local icons = {}
      if pin then table.insert(icons, pin) end
      if badge then table.insert(icons, badge) end
      local width = if SKIN == "hearts" and COUNT == 5 then 72 elseif SKIN == "potion" then 14
        elseif SKIN == "reactor" then 41 else 60
      local body = meters.row(1, { meters.slot(width, "center", skin, 20),
        meters.slot(if pin then 24 else 14, "center", meters.row(0, icons), 18) })
      if spine then
        local caption = if mark == "charge" then "FULL" elseif t then "LEFT" else "BAT"
        local value = if low then meters.slot(30, "start", meters.alert(time, "#ff8276", 8.5))
          else meters.text(time, 30, "start", 9, color)
        node = meters.row(9, { meters.pair(
          meters.row(0, { meters.text(watts.text, 30, "start"), meters.name("PWR", 21, "end") }, watts.tip),
          meters.row(0, { value, meters.name(caption, 21, "end") })), body })
      else
        node = meters.row(1, { body, meters.text(time, 31, "start", 9, color) })
      end
    end
    barWidget.render(ui.row({ key = SKIN .. tostring(PIXEL), gap = 0, align = "center", opacity = dim }, { node }))
  end
  last = sig
end

local function sample()
  if not bat.path then return end
  noctalia.readFileAsync(bat.path, function(data)
    bat.cap, bat.status, bat.minutes = parse(data or "")
    render()
  end)
end

local function refreshNow() noctalia.setUpdateInterval(16) end
function onConfigChanged() noctalia.setUpdateInterval(450) end
function update()
  noctalia.setUpdateInterval(core.lookWait())
  sample()
end
if sharesPower then
  reading.ask("meters")
  reading.ask("power")
  hear(noctalia.state.get("reading"))
  noctalia.state.watch("reading", function(now) hear(now); render() end)
end
noctalia.state.watch("power", refreshNow)
noctalia.state.watch("tick", function(n)
  if type(n) == "number" and n % 15 == 0 then sample() end
end)
noctalia.state.watch("send", function(v) send = core.normLevel(v); render() end)
noctalia.state.watch("send-control-status", function(v) sendStatus = v or {}; render() end)
noctalia.state.watch("covered", function(v) covered = v or {}; render() end)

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

sample()
