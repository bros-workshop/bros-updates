--!nonstrict
-- Top Shelf rack: a row of glanceable meters in one bar widget.
--
-- Cost rules (RESEARCH.md section 5, docs/perf/topshelf.md): every rack draws the pulse service's one `reading`
-- (lib/reading.luau) when it comes, so all racks and the battery of a bar land in the same bar commit; an unchanged
-- tree is a no-op for Noctalia, so values are quantized (LED segments, watts in 0.5 W steps, net in two significant
-- digits) and sparklines advance every 2nd tick only; while nobody is looking (idle) the tick slows to 15 s and
-- sparklines/peaks freeze; it stops while a fullscreen window covers this bar or Send is locked-in.
-- Without a cheap GPU counter a rack holds Noctalia's probe, which walks every fd of every process (~11 ms CPU/s at a
-- 2 s poll), and then only in full-send, at the user's gpu_poll_seconds.
local core = require("./lib/core.luau")
local counters = require("./lib/counters.luau")
local reading = require("./lib/reading.luau")
-- self-heal handle: Pulse rewrites it (same bytes) to get this entry reloaded if Noctalia ever disables it
local _heal = require("./lib/heal/rack.luau")
local TESTBED = noctalia.getenv("TOPSHELF_TESTBED") == "1"

local METERS = noctalia.getConfig("meters") or { "cpu" }
local SPARK = noctalia.getConfig("spark") or {}
local history = require("./lib/history.luau")
local layouts = require("./meter_layout.luau")
local layout = layouts.selected(noctalia.getConfig("paired_cell") == true, noctalia.getConfig("pieces"),
  noctalia.getConfig("leaves"))
-- Without a layout every meter here is drawn below, and with a list of pieces the ones in rows are.
local ownRows = not layout or #layout.rows > 0
local HISTORY = if ownRows then noctalia.getConfig("history_style") or "columns" else "layout"
-- What the graphs remember outlives this widget: the shell builds it again after every change of its settings.
local windows = {}
for _, id in ipairs({ "cpu", "gpu", "net" }) do windows[id] = noctalia.state.get("rack.past." .. id) or {} end
local function useHistory(id, value)
  return HISTORY ~= "classic" and windows[id] ~= nil and (id ~= "gpu" or value ~= nil or HISTORY == "columns" or layout ~= nil)
end
local STYLE = noctalia.getConfig("style") or "led"
-- Older generated bars used stack as a style. Keep those bars compact until the next apply.
local COMPACT = STYLE == "stack" or noctalia.getConfig("compact") == true
local MODE = noctalia.getConfig("colors") or "deck"
local NSEG = math.clamp(core.num(noctalia.getConfig("segments"), 8), 4, 16)
local HEADLINE = noctalia.getConfig("headline") == true
-- Arcade has three rows. The full stack needs the tall Arcade bar. In a regular
-- bar give the letters and the readout their own baselines, with room for the LEDs.
local barOrder = noctalia.getSetting("bar.order")
local barPath = "bar." .. (if type(barOrder) == "table" and barOrder[1] then barOrder[1] else "default")
local shortBar = core.num(noctalia.getSetting(barPath .. ".thickness"), 35) < 48
local LABELS = noctalia.getConfig("labels") ~= false
local VALUES = noctalia.getConfig("values") ~= false
local PEAK = noctalia.getConfig("peak_hold") ~= false
local NSPARK = math.clamp(core.num(noctalia.getConfig("spark_samples"), 30), 8, 120)
local PERIOD = math.max(1000, core.num(noctalia.getConfig("period_ms"), 2000))
local CHILL = math.max(1, core.num(noctalia.getConfig("chill_factor"), 2))
local IDLE_PERIOD = math.max(PERIOD, core.num(noctalia.getConfig("idle_period_ms"), 15000))
local PAUSE_FS = noctalia.getConfig("pause_fullscreen") ~= false
local PEAK_TICKS = 5
-- sparkline look: "rainbow" = deck rainbow by value (bands), "time" = rainbow along time, "accent" = one color;
-- paired net graph: "split" = download cool half / upload warm half of the rainbow, "mirror" = upload above a
-- baseline, download flipped below it, "accent" = the old two-color line
local SPARK_STYLE = noctalia.getConfig("spark_style") or "rainbow"
local NET_SPARK = noctalia.getConfig("net_spark") or "split"

local pal = core.palette()
local deckColors = core.segmentColors(pal, NSEG, MODE)
local heatColors = core.segmentColors(pal, NSEG, "heat")
-- per-meter overrides: meter_colors = { temp = "heat", cpu = "accent", ... }
local PER = noctalia.getConfig("meter_colors") or {}
local perCache = {}
local function colorsFor(id, fallback)
  local m = PER[id] or (if #METERS == 1 then MODE else nil)
  if m ~= "deck" and m ~= "heat" and m ~= "accent" then return fallback end
  if perCache[m] == nil then perCache[m] = core.segmentColors(pal, NSEG, m) end
  return perCache[m]
end
local muted = "on_surface_variant"

local output = barWidget.outputName()
local vertical = barWidget.isVertical()

-- shared state published by the pulse service
local send = core.normLevel(noctalia.state.get("send"))
local idle = noctalia.state.get("idle") == true
local covered = noctalia.state.get("covered") or {}

-- --------------------------------------------------------------------------------------------- sources
local hist = {}   -- meter -> {values...} (0..1), newest last
local hist2 = {}  -- second series (net tx)
local peaks = {}  -- meter -> { v, ticks }
local given = nil -- test bed: readings for a picture
local wantGpu = core.has(METERS, "gpu") or core.has(METERS, "gputemp")
local gpuHeld = false

reading.ask("meters")
if wantGpu then reading.ask("gpu", noctalia.getConfig("gpu_card") or "") end
if core.has(METERS, "watts") or core.has(METERS, "battery") then reading.ask("power") end
if core.has(METERS, "disk") then reading.ask("disk") end
-- The very first rack is quicker than the service, and one whose service is gone goes on alone (update).
local own = nil
local function readAlone()
  own = own or reading.new(math.max(30000, 2.5 * IDLE_PERIOD))
  return own()
end
-- What the meters show. A rack that starts again draws the last one until the next.
local now = noctalia.state.get("reading") or readAlone()
local gpuShown = nil      -- what the panel was told
local wattsSrc = nil

local function setGpu(on)
  -- Noctalia's own GPU probe only when no cheap counter exists, and only in full-send
  if not now.card or now.card.kind then return end
  on = on and send == "full-send"
  if wantGpu and gpuHeld ~= on then
    if noctalia.setGpuMonitoring(on) then gpuHeld = on end
  end
end

-- --------------------------------------------------------------------------------------------- meters
-- each returns: value (0..1, raw B/s for directional history, or nil), text, label, colors, series2 (optional)
local function meterCpu(s)
  local v = counters.gauge(s and s.cpu and s.cpu.usagePercent, 0, 101)
  if v then v = math.min(v, 100) end
  if useHistory("cpu") then return v and v / 100, nil, "CPU", deckColors end
  return v and v / 100, v and string.format("%d%%", math.round(v)), "CPU", deckColors
end
local function meterGpu(s)
  local v = if now.card and now.card.kind and not given then (now.card.busy and now.card.busy * 100) else counters.gauge(s and s.gpu and s.gpu.usagePercent, 0, 100)
  return v and v / 100, v and string.format("%d%%", math.round(v)) or "—", "GPU", deckColors
end
local function meterRam(s)
  local v = s and s.ram and s.ram.usagePercent
  local txt = v and s.ram.usedMb and string.format("%.1fG", s.ram.usedMb / 1024)
  return v and v / 100, txt, "RAM", deckColors
end
local function meterSwap(s)
  local u, t = s and s.swap and s.swap.usedMb, s and s.swap and s.swap.totalMb
  if not u or not t or t <= 0 then return nil, "—", "SWP", deckColors end
  return u / t, string.format("%d%%", math.round(100 * u / t)), "SWP", deckColors
end
local function tempValue(c)
  return math.clamp((c - 35) / 65, 0, 1)
end
local function meterTemp(s)
  local c = counters.gauge(s and s.cpu and s.cpu.tempC, -30, 130)
  return c and tempValue(c), c and string.format("%d°", math.round(c)) or "—", "TMP", heatColors
end
local function meterGpuTemp(s)
  local c = counters.gauge(s and s.gpu and s.gpu.tempC, -30, 130)
  return c and tempValue(c), c and string.format("%d°", math.round(c)) or "—", "GTP", heatColors
end
local function meterDisk(_s)
  local v = now.disk and now.disk.usagePercent
  return v and v / 100, v and string.format("%d%%", math.round(v)) or "—", "SSD", deckColors
end
local function rates(s)
  -- Noctalia's sampler computes the rates; drop anything beyond 100 Gbit/s (an interface counter reset) as "—"
  local rx = counters.gauge(s and s.net and s.net.rxBytesPerSec, 0, 12.5e9)
  local tx = counters.gauge(s and s.net and s.net.txBytesPerSec, 0, 12.5e9)
  if rx and tx then return rx, tx end
  return nil, nil
end
local function meterNet(s)
  local rx, tx = rates(s)
  if rx == nil then return nil, "—", "NET", deckColors end
  if useHistory("net") then return rx, nil, "NET", deckColors, tx end
  local flows = { down = "↓" .. core.bytes(rx), up = "↑" .. core.bytes(tx) }
  return core.netScale(rx), flows[layouts.abreast[1]] .. " " .. flows[layouts.abreast[2]], "NET", deckColors, core.netScale(tx)
end
local function meterWatts(_s)
  local w, src, top = reading.watts(now.power or {})
  if src ~= wattsSrc then hist.watts = nil; wattsSrc = src end
  -- one self-explanatory label ("PKG" failed the glance test); what it measures is in the hover text
  return w and math.clamp(w / top, 0, 1), reading.wattsText(w), "PWR", heatColors
end
local function meterBattery(_s)
  local bat = now.power or {}
  if bat.cap == nil then return nil, "—", "BAT", deckColors end
  local t = core.duration(bat.minutes)
  local txt = string.format("%d%%", bat.cap) .. (if t then " " .. t else "")
  local lbl = if bat.status == "Charging" then "CHG" elseif counters.batteryFull(bat.status, bat.cap) then "FUL" else "BAT"
  -- battery reads naturally as heat reversed: low = critical
  local cols = {}
  for i = 1, NSEG do cols[i] = heatColors[NSEG + 1 - i] end
  return bat.cap / 100, txt, lbl, cols
end

local READERS = {
  cpu = meterCpu, gpu = meterGpu, ram = meterRam, swap = meterSwap, temp = meterTemp, gputemp = meterGpuTemp,
  disk = meterDisk, net = meterNet, watts = meterWatts, battery = meterBattery,
}

local histVer = 0    -- bumped whenever a sparkline moves (part of the render signature)
local function push(t, key, v, n)
  histVer += 1
  local h = t[key]
  if h == nil then
    -- warm start: the last two minutes, or a flat line at the first value instead of a ramp from zero
    h = history.line(windows[key] or {}, n, t == hist2)
    for i = 1, n do h[i] = math.clamp(if not h[i] then v or 0 elseif key == "net" then core.netScale(h[i]) else h[i], 0, 1) end
    t[key] = h
  end
  table.remove(h, 1)
  h[n] = math.clamp(v or 0, 0, 1)
end

-- --------------------------------------------------------------------------------------------- render
local frozen = false
local lastSample = {}
local pieced = {}      -- the same for pieces

-- hover text for every abbreviation on the bar (static: a changing tooltip would make the tree differ every tick)
local FLOWS = { down = "↓ download", up = "↑ upload" }
local function flows(stacked)
  local order = if stacked then layouts.stacked else layouts.abreast
  return FLOWS[order[1]] .. ", " .. FLOWS[order[2]]
end
local function explain(id, stacked)
  if id == "watts" then return reading.wattsTip(wattsSrc) end
  if id == "gpu" then
    local kind = now.card and now.card.kind
    local how = if kind == "rc6" or kind == "xe" then "share of time the GPU was out of its idle (RC6) state"
      elseif kind == "amd" then "amdgpu busy percent" else "BrOS's GPU probe"
    return "GPU - graphics load: " .. how
  end
  return ({
    cpu = "CPU - processor load: share of time all cores were busy (2 s samples)",
    ram = "RAM - memory in use (used / total)",
    swap = "SWP - swap in use",
    temp = "TMP - CPU temperature (package sensor)",
    gputemp = "GTP - GPU temperature",
    disk = "SSD - root disk space used",
    net = "NET - network traffic per second: " .. flows(stacked) .. " (all interfaces)",
    battery = "BAT - battery charge and time left (CHG = charging, FUL = full)",
  })[id] or id
end
local function explainSpark(id)
  local every = PERIOD * 2 / 1000
  local window = math.round(every * NSPARK / 60 * 10) / 10
  if id == "net" then
    return string.format("network: %s; log scale to 10 MB/s; a point every %g s, last %g min",
      if NET_SPARK == "mirror" then flows(true) .. " below the line" else "↓ download cool colors, ↑ upload warm colors", every, window)
  end
  return string.format("%s history: a point every %g s (full-send), last %g min, scale 0-100 %%", string.upper(id), every, window)
end

-- sparkline: rainbow by value = N clipped bands each showing the same graph in one deck color (bottom = cool,
-- top = hot); by time = N side-by-side slices of the series; mirror = upload above a baseline, download flipped below
local function bands(vals, cols, w, h, flip)
  -- Qoopa accepts only positive scales. Reverse time before rotating so newest stays on the right.
  if flip then
    local reversed = table.create(#vals)
    for i = 1, #vals do reversed[i] = vals[#vals + 1 - i] end
    vals = reversed
  end
  local n = #cols
  local bh = h / n
  local rows = {}
  for k = 1, n do
    -- the graph keeps its full height inside the band (minHeight: the band row would otherwise squash it to bh)
    rows[k] = ui.row({ height = bh, width = w, clip = true, gap = 0, align = "start" }, {
      ui.column({ width = w, height = h, minHeight = h, gap = 0, translateY = -(k - 1) * bh }, {
        ui.graph({ values = vals, color = if flip then cols[k] else cols[n + 1 - k], lineWidth = 1.2,
          fillOpacity = 0.22, width = w, height = h, rotation = if flip then 180 else nil }),
      }),
    })
  end
  return ui.column({ gap = 0, width = w, height = h }, rows)
end
local function sparkNode(id, w, h)
  local v1, v2 = hist[id], hist2[id]
  if v1 == nil then return nil end
  local rb = pal.rainbow
  local node
  if (id ~= "net" and SPARK_STYLE == "accent") or (id == "net" and NET_SPARK == "accent") then
    local cols = lastSample[id] and lastSample[id].cols or deckColors
    node = ui.graph({ values = v1, values2 = v2, color = cols[math.max(1, math.floor(#cols * 0.75))],
      color2 = core.alpha(pal.accent2, 0.9), lineWidth = 1.2, fillOpacity = 0.25, width = w, height = h })
  elseif id == "net" and v2 then
    local cool = { rb[7], rb[6], rb[5], rb[4] }   -- download, low -> high: violet .. green
    local warm = { rb[3], rb[2], rb[1] }          -- upload, low -> high: yellow .. red
    if NET_SPARK == "mirror" then
      local half, upTop = h / 2, layouts.stacked[1] == "up"
      node = ui.column({ gap = 0, width = w, height = h }, {
        bands(if upTop then v2 else v1, if upTop then warm else cool, w, half, false),
        ui.box({ width = w, height = 0.6, fill = "outline_variant/0.5" }),
        bands(if upTop then v1 else v2, if upTop then cool else warm, w, half - 0.6, true),
      })
    else
      -- both series in one box: download = cool bands, upload = warm bands, painted over each other
      node = ui.row({ gap = 0, width = w, height = h }, {
        bands(v1, cool, w, h, false),
        ui.row({ width = w, height = h, translateX = -w, gap = 0 }, { bands(v2, warm, w, h, false) }),
      })
      node = ui.row({ width = w, height = h, clip = true, gap = 0 }, { node })
    end
  elseif SPARK_STYLE == "time" then
    local n, slices = #rb, {}
    local per = math.max(2, math.ceil(#v1 / n))
    for k = 1, n do
      local a, b = (k - 1) * per + 1, math.min(#v1, k * per + 1)   -- overlap one sample so the line joins
      if a > #v1 then break end
      local seg = {}
      for i = a, b do seg[#seg + 1] = v1[i] end
      slices[#slices + 1] = ui.graph({ values = seg, color = rb[k], lineWidth = 1.2, fillOpacity = 0.22,
        width = w * (b - a) / math.max(1, #v1 - 1), height = h })
    end
    node = ui.row({ gap = 0, width = w, height = h, align = "end" }, slices)
  else
    local lowToHigh = {}
    for i = #rb, 1, -1 do lowToHigh[#lowToHigh + 1] = rb[i] end   -- violet (idle) .. red (flat out)
    node = bands(v1, lowToHigh, w, h, false)
  end
  return ui.row({ gap = 0, tooltip = explainSpark(id) }, { node })
end

-- Compact columns share a 64-unit row: label, ring and a fixed right edge for the value.
local tight, labelWidth
local function dense(on)
  COMPACT, tight = on, on and HISTORY == "columns"
  labelWidth = if tight then 19 else 21
end
dense(COMPACT)
local function historyNode(id, s)
  local a, cols = s.picture, s.cols
  local track = core.alpha(cols[1], 0.26)
  local function tint(n)
    return cols[math.clamp(math.round(n * #cols / 10), 1, #cols)]
  end
  local function box(w, h, color)
    return ui.box({ width = w, height = h, radius = 1, fill = color })
  end
  local function line(n, width, color)
    return ui.progress({ progress = n / 32, width = width, height = 4, radius = 2, fill = color, track = track })
  end
  local function ring(n, color)
    return ui.ring({ progress = math.max(n, 0) / 10, thickness = 2.5, width = 12, height = 12, fill = color, track = track })
  end
  local kids = {}
  local tip = if id == "net" then "Click for current rates. Each arrow uses its own recent high." else s.label .. " sample unavailable."
  if HISTORY == "columns" and id ~= "net" then
    if a then tip = "12-second peaks, oldest first. The separate last bar is current load. Click for " .. s.label .. " percent." end
    for i = 1, 11 do
      local n = if a then a[i] else -1
      kids[i] = box(if i == 11 then 6 else 4.5, math.max(1.5, n * 1.2),
        if n < 0 then "on_surface_variant/0.35" elseif i == 11 then "on_surface" elseif n == 0 then track else tint(n))
    end
  elseif not a then
    kids[1] = ui.label({ text = "—", color = muted })
  elseif id == "net" then
    -- Range has its two lines one above the other, the rest stand side by side.
    for j, way in ipairs(if HISTORY == "range" then layouts.stacked else layouts.abreast) do
      local n = if way == "down" then a[1] else a[2]
      local color = if way == "down" then cols[math.ceil(#cols * 0.7)] else cols[2]
      local arrow = ui.label({ text = if way == "down" then "↓" else "↑", fontSize = if tight then 8.5 else 10,
        fontWeight = "bold", color = if n == 0 then muted else color })
      local flow = { arrow }
      if HISTORY == "range" then
        -- Stagger the arrows so their tips stay separate even at 1×.
        flow[1] = ui.row({ width = 17, justify = if j == 1 then "start" else "end" }, { arrow })
        flow[2] = line(n, 48, color)
      elseif HISTORY == "dials" then
        flow[2] = ring(n, color)
      else
        local dots = HISTORY == "signs"
        for i = 1, if dots then 3 else 5 do
          flow[i + 1] = ui.box({ width = if dots then 5 elseif tight then 2 else 3, height = if dots then 5 else i * 2,
            radius = if dots then 2.5 else 1, fill = if i <= n then color else track })
        end
      end
      kids[j] = ui.row({ gap = if tight then 0.8 else 1.5, align = if HISTORY == "columns" then "end" else "center", height = if HISTORY == "range" then 7 else 12 }, flow)
    end
  elseif HISTORY == "range" then
    tip = s.label .. " now above the recent average. Tick marks the peak. Click for percent."
    kids[1] = ui.column({ gap = 2 }, { line(a[1], 64, tint(7)), line(a[2], 64, tint(4)) })
    kids[2] = ui.box({ width = 1.5, height = 12, translateX = a[3] * 2 - 65, fill = "on_surface" })
  elseif HISTORY == "signs" then
    tip = s.label .. " load and trend. Lightning means a spike, equals means sustained load. Click for percent."
    local v = a[1] / 10
    if STYLE == "ring" then kids[1] = ring(a[1], tint(a[1]))
    elseif STYLE == "bar" then kids[1] = line(v * 32, 42, tint(a[1]))
    elseif STYLE == "slashes" then kids[1] = core.slashes(v, cols, 40, 6)
    else kids[1] = core.led(v, nil, cols, { w = math.min(4, 40 / #cols - 1), h = 6, gap = 1 }) end
    kids[2] = ui.label({ text = a[2], fontSize = 11, fontWeight = "bold", color = "on_surface" })
  else
    tip = "Four 24-second " .. s.label .. " averages, then current load. Click for percent."
    for i, n in ipairs(a) do kids[i] = ring(n, if i == 5 then "on_surface" else tint(6)) end
  end
  local graph
  if id == "net" and HISTORY == "range" then
    graph = ui.column({ gap = 0 }, kids)
  else
    graph = ui.row({ gap = if id == "net" or HISTORY == "signs" then 4 else 1.5,
      height = 12, align = if HISTORY == "columns" then "end" else "center" }, kids)
  end
  local row = { graph }
  if LABELS then
    local label = ui.row({ width = labelWidth }, { ui.label({ text = s.label, fontSize = 7.5, fontWeight = "bold", color = muted }) })
    table.insert(row, if id == "net" then 1 else 2, label)
  end
  return ui.row({ gap = if id == "net" then 3 else 5, align = "center", tooltip = tip }, row)
end

local function meterNode(id, v, txt, label, cols, v2, dimmed)
  local kids = {}
  local top = {}
  local snug = HEADLINE and shortBar and VALUES and LABELS
  if LABELS then
    table.insert(top, ui.label({ text = label, fontSize = if snug then 8 else 8.5, fontWeight = "bold", color = muted }))
  end
  if VALUES and txt then
    table.insert(top, ui.label({ text = txt, fontSize = if snug then 12 elseif HEADLINE then 14 else 9.5, fontWeight = "medium",
      color = if dimmed then muted else "on_surface" }))
  end
  if snug then
    top[1] = ui.row({ height = 9, align = "center" }, { top[1] })
    if top[2] then top[2] = ui.row({ height = 15, align = "center" }, { top[2] }) end
  end
  local gauge
  if STYLE == "ring" then
    gauge = ui.ring({ progress = v or 0, fill = cols[math.clamp(math.round((v or 0) * #cols), 1, #cols)],
      track = core.alpha(cols[1], 0.18), thickness = 2.5, width = 16, height = 16 })
    local ring = ui.row({ gap = 4, align = "center", tooltip = explain(id) },
      { gauge, ui.column({ gap = 0, justify = "center" }, top) })
    if not core.has(SPARK, id) or hist[id] == nil then return ring end
    return ui.row({ gap = 5, align = "center" }, { ring, sparkNode(id, 38, 18) })
  elseif STYLE == "slashes" then
    gauge = core.slashes(v, cols, if HEADLINE then 76 else 60, if snug then 6 else 8)
  elseif STYLE == "bar" then
    gauge = ui.progress({ progress = v or 0, width = if HEADLINE then 76 else NSEG * 5.5, height = 5, radius = 2.5,
      fill = cols[math.clamp(math.round((v or 0) * #cols), 1, #cols)], track = core.alpha(cols[1], 0.16) })
  else
    local pk = peaks[id]
    gauge = core.led(v, if PEAK and pk and not dimmed then pk.v else nil, cols, { w = 5, h = if snug then 6 else 8, gap = 1.5 })
  end
  if HEADLINE then
    for _, node in ipairs(top) do table.insert(kids, node) end
  elseif #top > 0 then table.insert(kids, ui.row({ gap = 4, align = "center" }, top)) end
  table.insert(kids, gauge)
  local col = ui.column({ gap = if HEADLINE then 0 else 2, justify = "center", align = "start", tooltip = explain(id) }, kids)
  if not core.has(SPARK, id) or hist[id] == nil then return col end
  return ui.row({ gap = 5, align = "center" }, { col, sparkNode(id, 38, 18) })
end

-- Two rows share a column and a history trace. Keep both within a 36-unit bar.
local function shortText(id, s)
  if id == "battery" and now.power and now.power.cap then return string.format("%d%%", now.power.cap) end
  if id == "net" and s.txt and s.txt ~= "—" then
    local rx, tx = string.match(s.txt, "↓(%S+)"), string.match(s.txt, "↑(%S+)")
    if rx then
      local net = (given or now).net
      return if (net.txBytesPerSec or 0) > (net.rxBytesPerSec or 0) then tx .. "↑" else rx .. "↓"
    end
  end
  return s.txt
end

local function stackRow(id, s, dimmed)
  local kids = {}
  if LABELS then
    table.insert(kids, ui.row({ width = labelWidth }, { ui.label({ text = s.label, fontSize = 7.5, fontWeight = "bold", color = muted }) }))
  end
  local level = s.v or 0
  local fill = s.cols[math.clamp(math.round(level * #s.cols), 1, #s.cols)]
  local track = core.alpha(s.cols[1], 0.23)
  if STYLE == "ring" then
    table.insert(kids, ui.ring({ progress = level, fill = fill, track = track, thickness = 2, width = 12, height = 12 }))
  elseif STYLE == "slashes" then
    table.insert(kids, core.slashes(s.v, s.cols, 40, 6))
  elseif STYLE == "bar" then
    table.insert(kids, ui.progress({ progress = level, fill = fill, track = track, width = 39, height = 5, radius = 2.5 }))
  else
    local pk = peaks[id]
    table.insert(kids, core.led(s.v, if PEAK and pk and not dimmed then pk.v else nil, s.cols,
      { w = math.min(4, 40 / NSEG - 1), h = 5, gap = 1, r = 1 }))
  end
  if VALUES then
    table.insert(kids, ui.row({ width = if tight then 27 else 30, justify = "end" }, { ui.label({ text = shortText(id, s) or "—", fontSize = 8, fontWeight = "medium",
      color = if dimmed then muted else "on_surface" }) }))
  end
  return ui.row({ gap = 3, align = "center", tooltip = explain(id) }, kids)
end

-- -> the nodes, and the meters each of them shows
local function stackNodes(ids, dimmed)
  local nodes, shows, col, traces, two = {}, {}, {}, {}, {}
  local function flush()
    if #col == 0 then return end
    table.insert(nodes, ui.column({ gap = 2, justify = "center" }, col))
    table.insert(shows, two)
    -- Two Classic traces share the same width as one, in meter order.
    if #traces > 0 then
      table.insert(nodes, ui.column({ gap = 2 }, traces))
      table.insert(shows, two)
    end
    col, traces, two = {}, {}, {}
  end
  for _, id in ipairs(ids) do
    local s = lastSample[id]
    if s then
      table.insert(col, if useHistory(id, s.v) then historyNode(id, s) else stackRow(id, s, dimmed))
      table.insert(two, id)
      if not useHistory(id, s.v) and core.has(SPARK, id) and hist[id] then
        table.insert(traces, sparkNode(id, 30, 12))
      end
      if #col == 2 then flush() end
    end
  end
  flush()
  return nodes, shows
end

-- what the bar would show, as a string: the lit LEDs (and peak) per meter, the texts, the sparklines' version, the
-- dimmed/frozen state and the sources the hover texts name. Ticks whose quantized display didn't change build
-- nothing (Noctalia already skips an identical tree, but building it costs the callback CPU: the tick callback
-- overran Noctalia's 25 ms budget on a loaded, throttled laptop).
local lastSig = nil
local function renderSig(dimmed)
  local parts = { tostring(dimmed), tostring(frozen), tostring(histVer), tostring(wattsSrc), tostring(now.card and now.card.kind), STYLE,
    tostring(core.darkText()) }
  if layout then
    local told = layout.signature(pieced, parts, now.power or {})
    if not ownRows then return told end
    parts = { told }
  end
  for _, id in ipairs(if layout then layout.rows else METERS) do
    local s = lastSample[id]
    if s then
      if useHistory(id, s.v) then
        parts[#parts + 1] = if s.picture then table.concat(s.picture, ",") else "—"
        continue
      end
      local n = if STYLE == "slashes" then 5 else math.max(1, #(s.cols or {}))
      local lit = if s.v == nil then -1 else math.clamp(math.round(s.v * n), 0, n)
      local pk = peaks[id]
      parts[#parts + 1] = string.format("%s:%d:%d:%s:%s", id, lit, if pk and pk.v then math.round(pk.v * n) else -1, tostring(s.txt),
        if s.v2 ~= nil then tostring(math.round(s.v2 * n)) else "-")
    end
  end
  return table.concat(parts, "|")
end

local function openNodes(ids, dimmed)
  local nodes, shows = {}, {}
  for _, id in ipairs(ids) do
    local s = lastSample[id]
    if s then
      table.insert(shows, { id })
      table.insert(nodes, if useHistory(id, s.v) then historyNode(id, s)
        else meterNode(id, s.v, s.txt, s.label, s.cols, s.v2, dimmed))
    end
  end
  return nodes, shows
end

local function render(dimmed, force)
  if output and covered[output] then return end
  local sig = renderSig(dimmed)
  if sig == lastSig and not force then return end
  lastSig = sig
  local tips = {}
  local nodes = if layout then { layout.draw(pieced, explain, function(row, ids)
      dense(row == "labels-right")
      HEADLINE = row == "arcade"
      local kids, shows = (if COMPACT then stackNodes else openNodes)(ids, dimmed)
      return kids, if tight then 12 elseif COMPACT then 6 else 10, shows
    end) }
    elseif COMPACT then stackNodes(METERS, dimmed) else openNodes(METERS, dimmed)
  local container = if vertical then ui.column else ui.row
  barWidget.render(container({ gap = if tight then 12 elseif COMPACT then 6 else 10, align = "center", opacity = if dimmed then 0.45 else 1 }, nodes))
  -- per-meter hover texts carry the explanations; the widget-level tooltip only says when the rack is frozen
  if frozen then table.insert(tips, { "Top Shelf", if send == "locked-in" then "locked-in: frozen" else "paused" }) end
  barWidget.setTooltip(if #tips > 0 then tips else nil)
end

local tickN = 0
local function sample()
  local s = given or now
  tickN += 1
  local at = if given then noctalia.nowMs() else now.at or 0
  local pushSpark = (tickN % 2 == 1) and not idle
  for _, id in ipairs(METERS) do
    local reader = READERS[id]
    if reader then
      local v, txt, label, cols, v2 = reader(s)
      cols = colorsFor(id, cols)
      lastSample[id] = { v = v, txt = txt, label = label, cols = cols, v2 = v2 }
      if id == "gpu" then
        -- The panel consumes this same reading, including on RC6-only machines.
        local pct = if v then math.round(v * 100) else -1
        if pct ~= gpuShown then
          gpuShown = pct
          noctalia.state.set("rack.gpu", pct)
        end
        if v == nil then
          windows.gpu, hist.gpu, peaks.gpu = {}, nil, nil
        end
      end
      local window = windows[id]
      if window and v ~= nil and history.record(window, at, if id == "net" then s.net.rxBytesPerSec else v,
          if id == "net" then s.net.txBytesPerSec else nil) then
        noctalia.state.set("rack.past." .. id, window)
      end
      if layout then      -- a piece gets the raw rates and the whole two minutes, whatever stands in rows beside it
        local one = { v = v, v2 = v2, txt = txt, label = label, past = window }
        if id == "net" then one.v, one.v2 = rates(s) end
        if window and one.v ~= nil then
          one.picture = if id == "net" then history.net(window, "layout", one.v, one.v2) else history.load(window, "layout", one.v)
        end
        pieced[id] = one
        if not ownRows then continue end
      end
      if useHistory(id, v) then
        if v ~= nil then
          lastSample[id].picture = if id == "net" then history.net(window, HISTORY, v, v2)
            else history.load(window, HISTORY, v)
        end
        continue
      end
      if v ~= nil and core.has(SPARK, id) and (pushSpark or hist[id] == nil) then
        push(hist, id, v, NSPARK)
        if v2 ~= nil then push(hist2, id, v2, NSPARK) end
      end
      if PEAK and v ~= nil and not idle then
        local pk = peaks[id]
        if pk == nil or v >= pk.v or pk.ticks <= 0 then
          peaks[id] = { v = v, ticks = PEAK_TICKS }
        else
          pk.ticks -= 1
        end
      end
    end
  end
end

-- --------------------------------------------------------------------------------------------- scheduling
local lastTickAt = 0

local function active()
  return send ~= "locked-in" and not (PAUSE_FS and output and covered[output])
end

local function applyMode()
  if not active() then
    if not frozen then
      if TESTBED then noctalia.log("topshelf rack " .. tostring(output) .. " frozen") end
      frozen = true
      setGpu(false)
      render(true)
    end
    return
  end
  if frozen then
    if TESTBED then noctalia.log("topshelf rack " .. tostring(output) .. " resumed") end
    frozen = false
    setGpu(true)
    now = noctalia.state.get("reading") or now
    sample(); render(false)
    if output then noctalia.state.set("rack.at." .. output, noctalia.nowMs()) end
  else
    setGpu(true)
  end
end

local function tick(r)
  lastTickAt, now = noctalia.nowMs(), r
  if not active() then return applyMode() end
  setGpu(true)
  sample()
  render(false)
  if output then noctalia.state.set("rack.at." .. output, lastTickAt) end
end

-- the pulse service's reading (one per plugin: every widget of the bar renders in the same frame)
-- guarded: an error here must not count toward Noctalia disabling the meters (5 errors a minute)
noctalia.state.watch("reading", function(r)
  local ok, err = pcall(tick, r)
  if not ok then noctalia.log("topshelf rack tick failed: " .. tostring(err)); lastSig = nil end
end)

noctalia.getSetting("theme")   -- a change of look comes to onConfigChanged
function onConfigChanged() noctalia.setUpdateInterval(450) end
-- a change of look, and the watchdog: if the pulse service is gone, read slowly on our own
function update()
  noctalia.setUpdateInterval(30000)
  render(frozen)
  if noctalia.nowMs() - lastTickAt > math.max(3 * PERIOD, 10000) and not idle then
    tick(readAlone())
  end
end

noctalia.state.watch("send", function(v)
  send = core.normLevel(v)
  applyMode()
end)
noctalia.state.watch("idle", function(v)
  idle = v == true
  applyMode()
end)
noctalia.state.watch("covered", function(v)
  covered = v or {}
  applyMode()
end)

function onIpc(event, payload)
  -- test bed: an error outside the guard (five get the widget disabled: the self-heal test)
  if TESTBED and event == "crash" then error("test crash") end
  if event == "refresh" then tick(now) end
  if event == "seed" and TESTBED and payload and payload ~= "" then
    -- tools/bar-tiles.py: these readings, and what the last two minutes were
    given = noctalia.json.decode(payload)
    for id, past in pairs(given.past) do
      windows[id] = {}
      for i, b in ipairs(past) do history.record(windows[id], noctalia.nowMs() - (10 - i) * 12000, b[1], b[2]) end
    end
    hist, hist2, peaks, tickN = {}, {}, {}, 0
    sample(); render(false, true)
  elseif event == "seed" and TESTBED then
    -- shots: two minutes of plausible history at once (sparklines otherwise take 2 min to fill)
    for _, id in ipairs(METERS) do
      if core.has(SPARK, id) and (id ~= "gpu" or (lastSample.gpu and lastSample.gpu.v)) then
        local a, b = {}, {}
        for i = 1, NSPARK do
          local t = i / NSPARK
          a[i] = math.clamp(0.18 + 0.55 * math.sin(t * 9.0) ^ 2 * t + 0.08 * math.sin(i * 1.7), 0, 1)
          b[i] = math.clamp(0.12 + 0.35 * math.sin(t * 5.0 + 1) ^ 2 + 0.05 * math.sin(i * 2.3), 0, 1)
        end
        hist[id] = if id == "gpu" then b else a
        if id == "net" then hist2[id] = b end
      end
    end
    render(false, true)
  end
end

-- click: the shelf (its system strip, quick settings); middle: HyprBro Customize (meters, colors, order)
function onClick() noctalia.togglePanel("hyprbro/topshelf:shelf") end
function onMiddleClick() noctalia.togglePanel("hyprbro/topshelf:customize") end

function onExit()
  if gpuShown then noctalia.state.set("rack.gpu", -1) end
  setGpu(false)
end

setGpu(active())
if active() then
  sample()
  render(false)
end
applyMode()
noctalia.setUpdateInterval(30000)
