--!nonstrict
-- Top Shelf island: the pill that grows out of the bar center for an event, holds, and folds back.
--
-- Lifecycle (cost): the pulse service shows this layer when a card arrives; the layer runs frame ticks only while
-- something moves (grow ~0.23 s, shrink ~0.19 s, a segment pop 0.18 s, a size tween/crossfade 0.18 s, the
-- notification edge sweep 0.45 s), is static otherwise (hold = one update() timer), and hides itself at the end,
-- which destroys the surface and this runtime. At rest it does not exist.
--
-- Steadiness rules (round 2, "the pill jiggles"): once open, a card's geometry never depends on its values. Every
-- level card has the same fixed width and fixed-width slots (glyph | LED bar | number, number right-aligned), so a
-- burst of volume events only relights segments. Sizes are snapped to the output's physical pixel grid with the
-- surface's parity, so the pill is centered on whole pixels. An event that arrives while the pill is folding back
-- reopens it without the overshoot spring; only a fresh open springs. The one deliberate motion on repeats: the
-- newest lit segment pops (scaleY + glow, paint-only, 180 ms) and a segment that goes dark fades.
local core = require("./lib/core.luau")

local pal = core.palette()
local SURF_W = core.num(noctalia.getConfig("island_width"), 440)
local SURF_H = 150
local HOLD = core.num(noctalia.getConfig("island_hold_ms"), 1600)
local TESTBED = noctalia.getenv("TOPSHELF_TESTBED") == "1"

local function barHeight()
  local h = core.num(noctalia.getConfig("bar_height"), 0)
  if h > 0 then return h end
  local order = noctalia.getSetting("bar.order")
  local name = (type(order) == "table" and order[1]) or "default"
  return core.num(noctalia.getSetting("bar." .. name .. ".thickness"), 34)
end
local UI = core.num(noctalia.getSetting("accessibility.ui_scale"), 1)
if UI <= 0 then UI = 1 end
local BAR_H = barHeight() / UI            -- the bar's thickness is logical px; this surface's content is in UI units
local PILL_H = math.max(18, BAR_H - 4)
local LED_N = 16
local LED_W, LED_GAP = 6, 2
local ledColors = core.segmentColors(pal, LED_N, "deck")
local batColors = {}
do
  local heat = core.segmentColors(pal, 10, "heat")
  for i = 1, 10 do batColors[i] = heat[11 - i] end
end

-- physical pixels per UI unit on this output (UI scale x output scale), for pixel snapping
local PX = UI
do
  local name = layer.outputName()
  for _, o in ipairs(noctalia.outputs() or {}) do
    if o.name == name and tonumber(o.scale) then PX = UI * tonumber(o.scale) end
  end
end
-- snap a centered size so (SURF - size) is an even number of physical pixels: whole-pixel edges on both sides
local function snap(size, surf)
  local margin = (surf - size) * PX
  margin = 2 * math.floor(margin / 2 + 0.5)
  return surf - margin / PX
end

local function dbg(msg)
  if TESTBED then noctalia.log(string.format("island %d %s", noctalia.nowMs() % 100000, msg)) end
end
-- latency probe (test bed): card issued by pulse -> this runtime loaded -> first render -> first frame callback
local latency = { loaded = noctalia.nowMs(), rendered = false, framed = false }

-- ------------------------------------------------------------------------------------------ state
local current = noctalia.state.get("island.card")
local prev = nil             -- card being crossfaded out
local queue = {}             -- notifications waiting behind the one on screen
local phase = "in"           -- in | hold | out
local p = 0                  -- 0 = resting pill, 1 = fully open
local tMs = 0
local springy = true         -- only a fresh open uses the overshoot spring
local holdUntil = 0
local sizeFrom, sizeTo, sizeT = nil, nil, 1     -- open-size tween between card kinds
local fadeT = 1                                  -- content crossfade 0..1
local pop = { idx = 0, t = 1, drop = 0 }         -- level-card segment pop / drop
local sweepT = 1                                 -- notification rainbow edge sweep
local lastLit = nil
local interactive = false

local function chill() return current and current.send == "chill" end
-- volume / brightness are instant feedback: a snappier open with the value readable early (round 3: "the pill
-- takes a moment too long to wake on first press" - card->readable was 219-235 ms, now ~60 ms)
local function isLevel(c) return c ~= nil and (c.kind == "volume" or c.kind == "brightness") end
local function inMs()
  local ms = if chill() then 140 elseif current and current.kind == "notify" then 420 else 230
  if isLevel(current) then ms = if chill() then 120 else 160 end
  return ms
end
local function outMs() return if chill() then 120 else 190 end

local function holdFor(c)
  if c == nil then return HOLD end
  if c.kind == "notify" then
    if c.urgency == 2 then return nil end                     -- critical: stays until dismissed
    return math.max(HOLD, 4500)
  end
  if c.kind == "media" then return math.max(HOLD, 3800) end
  if c.kind == "send" or c.kind == "deck" or c.kind == "rec" or c.kind == "timer-done" then return math.max(HOLD, 2600) end
  return HOLD
end

-- ------------------------------------------------------------------------------------------ easing
local function easeOutBack(x)
  local c1 = if chill() then 0.0 else 1.25
  local c3 = c1 + 1
  return 1 + c3 * (x - 1) ^ 3 + c1 * (x - 1) ^ 2
end
local function spring(x) -- under-damped spring, ~10 % overshoot, settled at x = 1
  if chill() then return 1 - (1 - x) ^ 3 end
  return 1 - math.exp(-6 * x) * math.cos(9 * x)
end
local function easeOutCubic(x) return 1 - (1 - x) ^ 3 end
local function easeInCubic(x) return x * x * x end

-- ------------------------------------------------------------------------------------------ content
local function txt(t, size, weight, color, maxW, align)
  return ui.label({ text = t or "", fontSize = size, fontWeight = weight, color = color, maxLines = 1, maxWidth = maxW,
    textAlign = align })
end
local function slot(w, justify, kids) return ui.row({ width = w, align = "center", justify = justify or "center" }, kids) end

local function volumeGlyph(v, muted)
  if muted or v <= 0.001 then return "volume-off" end
  if v < 0.34 then return "volume-3" end
  if v < 0.67 then return "volume-2" end
  return "volume"
end

local function levelBar(value, muted)
  local lit = if muted then 0 else math.clamp(math.round(math.min(value, 1) * LED_N), 0, LED_N)
  if not muted and value > 0.004 and lit == 0 then lit = 1 end
  local kids = {}
  for i = 1, LED_N do
    local c = ledColors[i]
    local props = { width = LED_W, height = 10, radius = 2 }
    if i <= lit then
      props.fill, props.softness = c, 2
      if i == pop.idx and pop.t < 1 then
        local k = 1 - easeOutCubic(pop.t)
        props.scaleY = 1 + 0.55 * k
        props.scaleX = 1 + 0.2 * k
        props.softness = 2 + 3 * k
        props.fill = core.mix(c, "#ffffff", 0.45 * k)
      end
    elseif i == pop.drop and pop.t < 1 then
      props.fill, props.softness = core.alpha(c, 0.14 + 0.6 * (1 - easeOutCubic(pop.t))), 1.5
    else
      props.fill, props.softness = core.alpha(c, 0.14), 1
    end
    kids[i] = ui.box(props)
  end
  return ui.row({ gap = LED_GAP, align = "center", width = LED_N * LED_W + (LED_N - 1) * LED_GAP }, kids)
end

local function levelRow(glyph, value, label, muted)
  return {
    slot(22, "center", { ui.glyph({ name = glyph, size = 17, color = if muted then "on_surface_variant" else pal.accent }) }),
    levelBar(value, muted),
    slot(40, "end", { txt(label, 12, "bold", if muted then "on_surface_variant" else "on_surface", 40, "end") }),
  }
end

local function swatch()
  local kids = {}
  for i, c in ipairs(pal.rainbow) do kids[i] = ui.box({ width = 7, height = 14, radius = 3, fill = c, softness = 1.6 }) end
  return ui.row({ gap = 3, align = "center" }, kids)
end

local iconCache = {}
local function appIcon(c)
  local key = (c.entry or "") .. "|" .. (c.icon or "") .. "|" .. (c.app or "")
  if iconCache[key] == nil then
    local path = nil
    for _, cand in ipairs({ c.entry or "", c.app or "", c.icon or "" }) do
      if type(cand) == "string" and cand ~= "" then
        path = noctalia.appIconPath(cand, math.ceil(38 * PX))
        if path then break end
      end
    end
    iconCache[key] = path or false
  end
  return iconCache[key] or nil
end

local URGENCY = {
  [0] = { border = "outline_variant", tag = "on_surface_variant" },
  [1] = { border = pal.accent, tag = pal.accent },
  [2] = { border = pal.bad, tag = pal.bad },
}

local function rainbowSweep(width, t)
  -- a thin deck-rainbow edge drawn left to right across the card's foot, then it settles to 35 %
  local n = #pal.rainbow
  local kids = {}
  local shown = width * easeOutCubic(math.clamp(t, 0, 1))
  local segW = width / n
  for i, c in ipairs(pal.rainbow) do
    local vis = math.clamp(shown - (i - 1) * segW, 0, segW)
    kids[i] = ui.box({ width = math.max(vis, 0.01), height = 2, fill = if t >= 1 then core.alpha(c, 0.35) else c, softness = 1.5 })
  end
  return ui.row({ gap = 0, width = width, height = 2 }, kids)
end

-- returns (width, height, children, radius, extras)
local function layout(c)
  local k = c.kind
  if k == "volume" then
    local v = core.num(c.value, 0)
    return 330, PILL_H, levelRow(volumeGlyph(v, c.muted), v, if c.muted then "MUTE" else tostring(math.round(v * 100)), c.muted)
  elseif k == "brightness" then
    local v = core.num(c.value, 0)
    return 330, PILL_H, levelRow("brightness-up", v, tostring(math.round(v * 100)), false)
  elseif k == "plugged" or k == "unplugged" then
    local cap = core.num(c.value, nil)
    local kids = {
      slot(22, "center", { ui.glyph({ name = if k == "plugged" then "bolt" else "battery-2", size = 17,
        color = if k == "plugged" then pal.warn else pal.accent }) }),
      slot(96, "start", { txt(c.title, 12, "bold", "on_surface") }),
    }
    if cap then
      table.insert(kids, core.led(cap / 100, nil, batColors, { w = 6, h = 10, gap = 2, r = 2, glow = 2 }))
      table.insert(kids, slot(40, "end", { txt(string.format("%d%%", cap), 12, "medium", "on_surface_variant", 40, "end") }))
    end
    return 330, PILL_H, kids
  elseif k == "rec" then
    return 380, PILL_H, { ui.box({ width = 10, height = 10, radius = 5, fill = pal.bad, softness = 2.5 }), txt(c.title, 12, "bold", "on_surface") }
  elseif k == "rec-stop" then
    return 250, PILL_H, { ui.glyph({ name = "player-stop", size = 15, color = "on_surface_variant" }), txt(c.title, 12, "bold", "on_surface") }
  elseif k == "send" then
    local lv = core.LEVELS[c.level] or core.LEVELS["full-send"]
    local col = ({ ["full-send"] = pal.accent2, ["chill"] = pal.good, ["locked-in"] = pal.warn })[c.level] or pal.accent
    return 400, PILL_H, { ui.glyph({ name = lv.glyph, size = 17, color = col }), txt(lv.label, 12, "heavy", col),
      txt(c.body, 11, "medium", "on_surface_variant", 260) }
  elseif k == "deck" then
    return 360, PILL_H, { swatch(), txt(c.title, 12, "bold", "on_surface"), txt(c.body, 11, "medium", "on_surface_variant") }
  elseif k == "timer" or k == "timer-done" then
    local secs = core.num(c.value, 0)
    local right = if k == "timer" then string.format("%d:%02d", math.floor(secs / 60), secs % 60) else c.body
    return 300, PILL_H, { ui.glyph({ name = if k == "timer" then "hourglass" else "alarm", size = 17, color = pal.accent }),
      txt(c.title, 12, "bold", "on_surface"), txt(right, 12, "medium", if k == "timer" then "on_surface_variant" else pal.warn) }
  elseif k == "media" then
    local art
    if c.art then
      art = ui.image({ path = c.art, width = 46, height = 46, radius = 10, fit = "cover" })
    else
      art = ui.row({ width = 46, height = 46, radius = 10, fill = core.alpha(pal.accent2, 0.25), align = "center", justify = "center" },
        { ui.glyph({ name = "music", size = 20, color = pal.accent2 }) })
    end
    return SURF_W - 20, PILL_H + 46, {
      art,
      ui.column({ gap = 2, justify = "center", flexGrow = 1 }, {
        txt(c.player ~= "" and string.upper(c.player) or "NOW PLAYING", 8.5, "bold", pal.accent),
        txt(c.title, 13, "bold", "on_surface", SURF_W - 140),
        txt(c.body, 11, "medium", "on_surface_variant", SURF_W - 140),
      }),
      ui.glyph({ name = "player-play", size = 16, color = "on_surface_variant" }),
    }, 20
  elseif k == "notify" then
    local u = URGENCY[c.urgency or 1] or URGENCY[1]
    local icon = appIcon(c)
    local tile
    if icon then
      tile = ui.image({ path = icon, width = 38, height = 38, radius = 10, fit = "contain",
        appIconTint = if noctalia.getConfig("tint_app_icons") == false then nil else pal.accent })
    else
      tile = ui.row({ width = 38, height = 38, radius = 10, fill = core.alpha(pal.accent, 0.22), align = "center", justify = "center" },
        { ui.glyph({ name = if c.urgency == 2 then "alert-triangle" else "bell-ringing", size = 18, color = u.tag }) })
    end
    local W = SURF_W - 20
    local head = { txt(string.upper(c.app ~= "" and c.app or "notification"), 8.5, "bold", u.tag, W - 170) }
    if #queue > 0 then
      table.insert(head, ui.row({ fill = core.alpha(pal.accent2, 0.25), radius = 6, paddingH = 5 },
        { txt("+" .. #queue, 8.5, "bold", pal.accent2) }))
    end
    if c.urgency == 2 then
      table.insert(head, ui.row({ fill = core.alpha(pal.bad, 0.25), radius = 6, paddingH = 5 }, { txt("CRITICAL", 8, "heavy", pal.bad) }))
    end
    return W, PILL_H + 44, {
      tile,
      ui.column({ gap = 1, justify = "center", flexGrow = 1 }, {
        ui.row({ gap = 6, align = "center" }, head),
        txt(c.title, 12.5, "bold", "on_surface", W - 120),
        txt(c.body, 11, "medium", "on_surface_variant", W - 120),
      }),
      ui.button({ glyph = "x", glyphSize = 12, variant = "ghost", controlSize = "sm", tooltip = "dismiss",
        onClick = function() dismiss(false) end }),
    }, 18, { border = u.border, borderWidth = if c.urgency == 2 then 1.5 else 1, sweep = true, click = true }
  end
  return 260, PILL_H, { txt(c.title or k, 12, "bold", "on_surface") }
end

-- ------------------------------------------------------------------------------------------ render
local function restSize() return PILL_H * 2.6, PILL_H end

local function openSize()
  local w1, h1 = layout(current)
  w1 = math.min(w1, SURF_W - 8)
  if sizeFrom and sizeT < 1 then
    local e = easeOutCubic(sizeT)
    return sizeFrom[1] + (w1 - sizeFrom[1]) * e, sizeFrom[2] + (h1 - sizeFrom[2]) * e
  end
  return w1, h1
end

local function render()
  if current == nil then
    layer.render(ui.column({ width = SURF_W, height = SURF_H }, {}))
    return
  end
  local shownCard = if prev and fadeT < 0.5 then prev else current
  local _, _, kids, r1, ex = layout(shownCard)
  local w1, h1 = openSize()
  local w0, h0 = restSize()
  local sizeE, alphaT
  if phase == "out" then
    sizeE = easeInCubic(p)
    alphaT = math.clamp(p * 1.6 - 0.3, 0, 1)
  else
    sizeE = if springy then (if current.kind == "notify" then spring(p) else easeOutBack(p)) else easeOutCubic(p)
    alphaT = if isLevel(current) then math.clamp((p - 0.05) / 0.3, 0, 1) else math.clamp((p - 0.35) / 0.65, 0, 1)
  end
  if prev and fadeT < 1 then alphaT *= math.abs(1 - 2 * fadeT) end
  if TESTBED and not latency.readable and current.at and alphaT >= 0.9 then
    latency.readable = true
    dbg(string.format("latency card->readable %d ms", noctalia.nowMs() - current.at))
  end
  local w = snap(math.max(w0 + (w1 - w0) * sizeE, 10), SURF_W)
  local h = math.max(h0 + (h1 - h0) * math.clamp(sizeE, 0, 1.12), 10)
  h = math.floor(h * PX + 0.5) / PX
  local radius = math.min(r1 or PILL_H / 2, h / 2)
  ex = ex or {}
  local inner = { ui.row({ gap = 10, align = "center", justify = "center", opacity = alphaT, flexGrow = 1 }, kids) }
  local body = ui.row({
    width = w, height = h, radius = radius,
    fill = "surface/0.93", border = ex.border or core.alpha(pal.accent, 0.55), borderWidth = ex.borderWidth or 1,
    paddingH = 14, gap = 10, align = "center", justify = "center", clip = true, opacity = math.clamp(p * (if isLevel(current) then 8 else 3), 0, 1),
    onClick = if ex.click and phase == "hold" then function() dismiss(true) end else nil,
  }, inner)
  local stack = { body }
  if ex.sweep then
    -- the edge line sits just under the card; it costs frames only while it draws (sweepT < 1)
    table.insert(stack, ui.row({ width = w, justify = "center", opacity = alphaT },
      { rainbowSweep(math.max(w - 2 * radius, 10), sweepT) }))
  end
  layer.render(ui.column({ width = SURF_W, height = SURF_H, align = "center", justify = "start", gap = 0,
    paddingV = math.max(1, (BAR_H - PILL_H) / 2) }, stack))
  if TESTBED and not latency.rendered and current and current.at then
    latency.rendered = true
    dbg(string.format("latency card->load %d ms, card->first render %d ms", latency.loaded - current.at, noctalia.nowMs() - current.at))
  end
end

-- ------------------------------------------------------------------------------------------ animation
local function animating()
  return phase ~= "hold" or sizeT < 1 or fadeT < 1 or pop.t < 1 or (current and current.kind == "notify" and sweepT < 1)
end
local function syncTick() layer.setNeedsFrameTick(animating() == true) end

local function setInteractive(on)
  if on == interactive then return end
  interactive = on
  local h = if on then math.ceil((PILL_H + 44 + 14) * UI) else math.ceil(SURF_H * UI)
  noctalia.layer.configure("island", { clickThrough = not on, height = h })
end

local function startIn(fresh)
  springy = fresh
  if fresh then p = 0 end
  phase = "in"
  tMs = p * inMs()
  if current and current.kind == "notify" then sweepT = 0 end
  syncTick()
end

local function startHold()
  phase = "hold"
  p = 1
  local hold = holdFor(current)
  dbg("hold " .. tostring(hold))
  if hold then
    holdUntil = noctalia.nowMs() + hold
    noctalia.setUpdateInterval(hold)
  else
    holdUntil = math.huge
    noctalia.setUpdateInterval(3600000)
  end
  setInteractive(current ~= nil and current.kind == "notify")
  syncTick()
  render()
end

local function startOut()
  dbg("out")
  setInteractive(false)
  phase = "out"
  tMs = 0
  syncTick()
end

-- switch the open card to another one: tween the size, crossfade the content, no re-spring
local function swapTo(c)
  local w, h = openSize()
  prev = current
  current = c
  sizeFrom, sizeT = { w, h }, 0
  fadeT = 0
  if c.kind == "notify" then sweepT = 0 end
  setInteractive(c.kind == "notify" and phase == "hold")
  syncTick()
end

function dismiss(invoke)
  if invoke then noctalia.runAsync({ "noctalia", "msg", "notification-invoke-latest" }) end
  if current and #queue > 0 then
    local nxt = table.remove(queue, 1)
    swapTo(nxt)
    holdUntil = noctalia.nowMs() + (holdFor(nxt) or 0)
    noctalia.setUpdateInterval(holdFor(nxt) or 3600000)
    if holdFor(nxt) == nil then holdUntil = math.huge end
  else
    queue = {}
    noctalia.setUpdateInterval(3600000)
    startOut()
  end
end

function onFrameTick(deltaMs)
  if TESTBED and not latency.framed and current and current.at then
    latency.framed = true
    dbg(string.format("latency card->first frame callback %d ms", noctalia.nowMs() - current.at))
  end
  local dt = tonumber(deltaMs) or 16
  if dt > 50 then dt = 50 end         -- coalesced frames: still show the motion
  if phase == "in" then
    tMs += dt
    p = math.clamp(tMs / inMs(), 0, 1)
    if p >= 1 then startHold() end
  elseif phase == "out" then
    tMs += dt
    p = math.clamp(1 - tMs / outMs(), 0, 1)
  end
  if sizeT < 1 then sizeT = math.min(1, sizeT + dt / 180) end
  if fadeT < 1 then
    fadeT = math.min(1, fadeT + dt / 180)
    if fadeT >= 1 then prev = nil end
  end
  if pop.t < 1 then pop.t = math.min(1, pop.t + dt / 180) end
  if sweepT < 1 and p > 0.6 then sweepT = math.min(1, sweepT + dt / 450) end
  render()
  if phase == "out" and p <= 0 then
    layer.setNeedsFrameTick(false)
    local latest = noctalia.state.get("island.card")
    if latest == nil or current == nil or latest.seq == current.seq then
      noctalia.layer.hide("island")
    end
    return
  end
  syncTick()
end

function update()
  if phase == "hold" and noctalia.nowMs() >= holdUntil - 20 then
    if current and #queue > 0 then
      dismiss(false)
    else
      noctalia.setUpdateInterval(3600000)
      startOut()
    end
  end
end

local function levelOf(c)
  if c.kind ~= "volume" and c.kind ~= "brightness" then return nil end
  if c.muted then return 0 end
  local lit = math.clamp(math.round(math.min(core.num(c.value, 0), 1) * LED_N), 0, LED_N)
  if core.num(c.value, 0) > 0.004 and lit == 0 then lit = 1 end
  return lit
end

noctalia.state.watch("island.card", function(c)
  if c == nil or (current and c.seq == current.seq) then return end
  local sameKind = current ~= nil and current.kind == c.kind
  -- a notification on screen is not pushed away: other notifications and passive cards (REC, media, Send, deck,
  -- charging, timers) queue behind it; volume/brightness are live feedback, so they take over at once and the
  -- notification comes back after them
  if current and current.kind == "notify" and phase ~= "out" then
    if c.kind == "volume" or c.kind == "brightness" then
      table.insert(queue, 1, current)
    else
      table.insert(queue, c)
      render()
      return
    end
  end
  local lit = levelOf(c)
  if sameKind and lit and lastLit and lit ~= lastLit then
    if lit > lastLit then pop = { idx = lit, t = 0, drop = 0 } else pop = { idx = 0, t = 0, drop = lastLit } end
  end
  if lit then lastLit = lit end
  if phase == "hold" then
    if sameKind then
      current = c                               -- update in place: same size, same slots, only segments change
      holdUntil = noctalia.nowMs() + (holdFor(c) or 0)
      noctalia.setUpdateInterval(holdFor(c) or 3600000)
    else
      swapTo(c)
      holdUntil = noctalia.nowMs() + (holdFor(c) or 0)
      noctalia.setUpdateInterval(holdFor(c) or 3600000)
    end
    syncTick()
    render()
  elseif phase == "in" then
    if sameKind then current = c else swapTo(c) end
    render()
  else -- folding back: reopen from where it is, no overshoot
    if not sameKind then swapTo(c) else current = c end
    startIn(false)
    render()
  end
end)

local startedAt = noctalia.nowMs()
noctalia.state.watch("island.dismiss", function(v)
  -- only a clear issued after this runtime started (state outlives runtimes)
  if type(v) == "number" and v >= startedAt and current ~= nil and phase ~= "out" then queue = {}; dismiss(false) end
end)

noctalia.setUpdateInterval(3600000)
if current then lastLit = levelOf(current) end
startIn(true)
render()
