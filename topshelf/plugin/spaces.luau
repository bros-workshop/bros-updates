--!nonstrict
-- Top Shelf spaces: the workspace indicator (replaces Noctalia's stock `workspaces` pills), Kickflip's companion.
--
-- Styles (widget setting `style`, deck/customize `workspaces`): "gems" (default) - a faceted gem per workspace of this
-- bar's monitor in the deck rainbow color of its ring position (hollow = empty, filled = occupied, red = urgent until
-- visited, the active one bigger with a white-hot facet) and a light that travels between them; "cube" - a miniature
-- prism whose faces are the workspaces, turning with the real cube.
--
-- Driven 1:1 by Kickflip (round 4): while a spin runs Kickflip posts `kickflip>>begin,MON,FROM,TO,DIR,WRAP,SOURCE`,
-- `progress,MON,POS` (fractional position in the monitor's workspace order, modulo the ring with wrap) and
-- `end,MON,WS,OUTCOME` on Hyprland's event socket. The light / the prism sits exactly at POS, so a held swipe drags it,
-- a release lets it land with the cube (Kickflip's `tight` settle: near-critically damped, no bounce). On the ring's
-- seam (last -> first with `wrap = true`) the gem light goes AROUND THE BACK of the row - under the gems, dim
-- and small - as a continuous function of the position, so dragging back and forth retraces it.
-- Without Kickflip (not installed, off, or no `begin` within 150 ms of a workspace change) the same motion is
-- simulated from Hyprland's workspace event with Kickflip's settle constants (`hyprctl -j kickflip`, else tight).
--
-- Cost: socket2 in-process, nothing at rest; one bar commit per Kickflip progress event (only while the cube moves)
-- or per 16 ms frame of the fallback (<= ~400 ms); chill / locked-in = instant state change.
local core = require("./lib/core.luau")
local clock = require("./lib/clocktext.luau")
local face = require("./lib/clockface.luau")

local pal = core.palette()
local output = barWidget.outputName()
local TESTBED = noctalia.getenv("TOPSHELF_TESTBED") == "1"
local STYLE = noctalia.getConfig("style") or "gems"
local STATIC = STYLE == "arcade" or STYLE == "dots" or STYLE == "numbers"
local send = core.normLevel(noctalia.state.get("send"))

local SLOT = 17                      -- UI units per gem slot
local ws = {}                        -- ring: { id, name, windows, urgent } sorted by id, this monitor only
local active = nil                   -- active workspace id on this monitor
local focusedMon = nil
local kf = { present = false, wrap = false, k = 400, c = 34, m = 1 }   -- Kickflip state (hyprctl -j kickflip)
local motion = nil   -- { pos = continuous ring position, target = index-1 (continuous), src = "kickflip"|"sim", t = ms, v = vel }
local pendingSim = nil               -- fallback switch waiting to see whether Kickflip takes it

local function log(msg) if TESTBED then noctalia.log("topshelf spaces " .. tostring(output) .. " " .. msg) end end

local function indexOf(id)
  for i, w in ipairs(ws) do if tostring(w.id) == tostring(id) or w.name == tostring(id) then return i end end
  return nil
end
local function ringColor(i) return pal.rainbow[((i - 1) % #pal.rainbow) + 1] end

-- --------------------------------------------------------------------------------------------- gems
local function gem(i, w, lit)
  local col = ringColor(i)
  local occupied = (w.windows or 0) > 0
  local size = if lit then 11 elseif occupied then 8 else 7
  local fill = if w.urgent then core.alpha(pal.bad, 0.85) elseif lit then core.alpha(col, 0.95)
    elseif occupied then core.alpha(col, 0.55) else "#00000000"
  local edge = if w.urgent then pal.bad elseif lit then "#ffffff" else core.alpha(col, if occupied then 0.9 else 0.55)
  local kids = {
    ui.box({ width = size, height = size, rotation = 45, fill = fill, border = edge, borderWidth = if lit then 1.3 else 1,
      softness = if lit or w.urgent then 2.2 else 1 }),
  }
  if lit then
    table.insert(kids, ui.row({ width = 0, height = 0 }, {
      ui.box({ width = 4, height = 4, rotation = 45, fill = "#ffffff", softness = 1.5, translateX = -size / 2 - 2, translateY = -2 }),
    }))
  end
  return ui.row({ width = SLOT, height = 20, align = "center", justify = "center", gap = 0,
    tooltip = "workspace " .. (w.name or tostring(w.id)) .. (if occupied then string.format(" · %d window%s", w.windows, if w.windows == 1 then "" else "s") else " · empty")
      .. (if w.urgent then " · wants attention" else ""),
    onClick = function() core.hypr("dispatch", string.format("hl.dsp.focus({ workspace = %d })", w.id)) end,
  }, kids)
end

-- one light node: x in slot units (0 = first slot's center); behind = under the gems (dim, small, a bit low).
-- It sits in a SLOT-wide column at its layer's left edge (a width-0 column is not zero-wide in Noctalia: it sizes to
-- its content, so nodes laid out side by side drifted apart), centered there, then moved by a paint-only translate.
local function lightNode(x, behind, a, col, k, tail, dir)
  local s = if behind then 6 else 12
  local tx = x - k * 0.18 * dir
  return ui.column({ width = SLOT, height = 20, align = "center", justify = "center", gap = 0 }, {
    ui.box({ width = s, height = s, rotation = 45,
      fill = core.alpha(if k == 0 then "#ffffff" else col, (if behind then 0.35 else 0.9) * a * (1 - k / (tail + 1))),
      border = core.alpha(col, (if behind then 0.4 else 1) * a), borderWidth = 1, softness = if behind then 2.5 else 2,
      translateX = tx * SLOT, translateY = if behind then 3 else 0 }),
  })
end

-- equal-width layers painted over each other: the i-th child of the outer row is laid out at i*total, so it is
-- shifted back by that much (paint-only); later layers paint on top
local function layered(total, layers)
  local out = {}
  for i, kids in ipairs(layers) do
    out[i] = ui.row({ width = total, minWidth = total, height = 20, gap = 0, align = "center", justify = "start",
      translateX = -(i - 1) * total }, kids)
  end
  return out
end

-- where the light is for a ring position v in [0, n): on a gem's slot, or on the seam (n-1 .. n) going round the back
local function lightAt(v, n, dir, col)
  local under, over, squash = {}, {}, 1
  local tail = if motion and math.abs(motion.v or 0) > 0.002 then 2 else 0
  if v <= n - 1 then
    for k = tail, 0, -1 do table.insert(over, lightNode(v, false, 1, col, k, tail, dir)) end
  else
    local f = v - (n - 1)                              -- 0 at the last gem .. 1 at the first, around the back
    local edgeR, edgeL = n - 0.45, -0.55
    if f < 0.25 then
      local q = f / 0.25
      for k = tail, 0, -1 do table.insert(over, lightNode((n - 1) + (edgeR - (n - 1)) * q, false, 1 - 0.4 * q, col, k, tail, dir)) end
    elseif f < 0.75 then
      local q = (f - 0.25) / 0.5
      for k = 3, 0, -1 do table.insert(under, lightNode(edgeR + (edgeL - edgeR) * q, true, 1, col, k, 3, -1)) end
    else
      local q = (f - 0.75) / 0.25
      for k = tail, 0, -1 do table.insert(over, lightNode(edgeL + (0 - edgeL) * q, false, 0.6 + 0.4 * q, col, k, tail, dir)) end
    end
    squash = 1 - 0.08 * math.sin(math.pi * f)          -- the row turns like the cube's ring
  end
  return under, over, squash
end

local function renderGems()
  local n = #ws
  local total = n * SLOT
  local ai = indexOf(active)
  local under, over, squash = {}, {}, 1
  local litIndex = ai
  if motion then
    local v = motion.pos % n
    local nearest = math.floor(v + 0.5) % n + 1
    local col = ringColor(nearest)
    under, over, squash = lightAt(v, n, if (motion.dir or 1) >= 0 then 1 else -1, col)
    litIndex = nil                                     -- the gem lights up when the light lands
  end
  local gems = {}
  for i, w in ipairs(ws) do gems[i] = gem(i, w, i == litIndex) end
  local layers = {}
  for _, nd in ipairs(under) do table.insert(layers, { nd }) end
  table.insert(layers, gems)
  for _, nd in ipairs(over) do table.insert(layers, { nd }) end
  return ui.row({ width = total, gap = 0, align = "center", scaleX = squash }, layered(total, layers))
end

-- --------------------------------------------------------------------------------------------- cube (prism)
local CUBE_W, CUBE_H = 40, 18
local function renderCube()
  local n = #ws
  local faces = math.max(n, 3)                           -- a ring of n faces (2 workspaces: a 3-sided prism)
  local v = if motion then motion.pos else ((indexOf(active) or 1) - 1)
  local R = CUBE_W / 2 / math.sin(math.pi / faces) / (if faces == 3 then 1.0 else 1.15)
  local items = {}
  for i = 1, n do
    local phi = ((i - 1) - v) * 2 * math.pi / faces
    local c = math.cos(phi)
    if c > 0.02 then
      local xl = R * math.sin(phi - math.pi / faces)
      local xr = R * math.sin(phi + math.pi / faces)
      table.insert(items, { i = i, c = c, xl = math.min(xl, xr), xr = math.max(xl, xr) })
    end
  end
  table.sort(items, function(a, b) return a.c < b.c end)   -- back to front
  local nodes = {}
  for _, it in ipairs(items) do
    local w = ws[it.i]
    local col = ringColor(it.i)
    local wid = math.max(1, it.xr - it.xl)
    local front = it.c > 0.92
    local isActive = w.id == active and not motion
    local label = if wid > 11 then { ui.label({ text = w.name or tostring(w.id), fontSize = 9.5, fontWeight = "heavy",
      color = if front then "#ffffff" else core.alpha("#ffffff", 0.4 + 0.5 * it.c), maxLines = 1 }) } else {}
    table.insert(nodes, { ui.column({ width = wid, height = 20, align = "center", justify = "center", gap = 0,
      translateX = CUBE_W / 2 + it.xl }, {
      ui.row({ width = wid, height = CUBE_H, radius = 2, align = "center", justify = "center", gap = 0,
        fill = core.alpha(col, (if w.urgent then 0.9 else 0.25 + 0.55 * it.c) * (if (w.windows or 0) > 0 or isActive then 1 else 0.55)),
        border = if w.urgent then pal.bad elseif isActive then "#ffffff" else core.alpha(col, 0.5 + 0.5 * it.c),
        borderWidth = if isActive then 1.3 else 1, softness = if isActive then 2 else 1,
        onClick = function() core.hypr("dispatch", string.format("hl.dsp.focus({ workspace = %d })", w.id)) end,
        tooltip = "workspace " .. (w.name or tostring(w.id)),
      }, label),
    }) })
  end
  if #nodes == 0 then nodes = { {} } end
  return ui.row({ width = CUBE_W, height = 20, gap = 0, align = "center" }, layered(CUBE_W, nodes))
end

local function workspaceMarkers()
  local nodes = {}
  for i, w in ipairs(ws) do
    local selected = w.id == active
    local color = if w.urgent then pal.bad else pal.accent
    local numbered = STYLE == "numbers"
    local mark = if numbered then
      ui.label({ text = tostring(w.id), fontFamily = "monospace", fontSize = 11, fontWeight = "bold",
        color = if selected or w.urgent then color else "on_surface_variant" })
    else
      ui.box({ width = if selected then 19 else 9, height = 5, radius = 2.5,
        fill = if w.urgent or selected then color else "outline_variant",
        border = if w.urgent or selected then nil else "on_surface/0.47", borderWidth = 0.8 })
    table.insert(nodes, ui.row({ paddingV = 2, paddingH = if numbered then 6 else 2,
      fill = if numbered and selected then core.alpha(color, 0.2) else "#00000000", radius = 5,
      tooltip = "Workspace " .. tostring(w.name),
      onClick = function() core.hypr("dispatch", string.format("hl.dsp.focus({ workspace = %d })", w.id)) end,
    }, { mark }))
  end
  return ui.row({ gap = 1, align = "center" }, nodes)
end

-- Arcade's clock over the workspace dots: the clock somebody typed, or the layout's own
local TOP, HALF, UNDER = noctalia.getConfig("clock_top") or {}, noctalia.getConfig("clock_half") or {}, noctalia.getConfig("clock_under") or {}
local TYPED = #TOP + #UNDER > 0
local STACK = noctalia.getConfig("clock_style") == "two-lines"
local SECONDS = clock.seconds(TOP) or clock.seconds(UNDER)
local DOT = noctalia.getConfig("clock_dot") == true and pal.accent
local function arcadeClock()
  local size = noctalia.getConfig("clock_pixels") or 21
  if not TYPED then
    local format = if noctalia.getConfig("clock_twelve") then "%I:%M %p" else "%H:%M"
    if noctalia.getConfig("clock_date") then format = "%a %d %b  " .. format end
    return ui.label({ text = os.date(format), fontSize = size, fontWeight = "bold", fontFamily = "monospace" })
  end
  local at = math.floor(noctalia.nowMs() / 1000)
  local function format(code) return noctalia.formatTime(code, at) end
  local top, half, under = clock.text(TOP, format, true), clock.text(HALF, format), clock.text(UNDER, format)
  if STACK then return face.stack(top, half, under, noctalia.getConfig("clock_mark") or 22, "monospace", DOT and
    clock.dot(DOT, format, noctalia.getColor("surface"), noctalia.getColor("secondary"))) end
  return face.line(top, { size = size, weight = "bold", family = "monospace" })
end

local function render()
  if STYLE == "arcade" then
    barWidget.render(ui.column({ gap = if STACK then 3 else 0, align = "center" }, {
      ui.row({ onClick = function() noctalia.togglePanel("hyprbro/topshelf:calendar") end }, { arcadeClock() }),
      workspaceMarkers(),
    }))
    return
  end
  if #ws == 0 then
    barWidget.render(ui.row({ gap = 0 }, { ui.box({ width = 1, height = 1, fill = "#00000000" }) }))
    return
  end
  if STATIC then barWidget.render(workspaceMarkers()); return end
  barWidget.render(if STYLE == "cube" then renderCube() else renderGems())
end

-- --------------------------------------------------------------------------------------------- motion
-- Kickflip's settle as a spring (mass m, stiffness k, damping c): tight = 400 / 34 / 1 (damping ratio 0.85)
local function stepSpring(dt)
  local s = dt / 1000
  local x, v = motion.pos - motion.target, motion.v or 0
  local h = 0.004
  while s > 0 do
    local d = math.min(h, s)
    local a = (-kf.k * x - kf.c * v) / kf.m
    v += a * d
    x += v * d
    s -= d
  end
  motion.pos, motion.v = motion.target + x, v
  return math.abs(x) < 0.003 and math.abs(v) < 0.05
end

local function settle()
  motion = nil
  noctalia.setUpdateInterval(3600000)
  render()
end

-- simulate a switch (no Kickflip): from index a to b, the shorter way around when wrap is on
local function simulate(fromId, toId)
  local a, b = indexOf(fromId), indexOf(toId)
  local n = #ws
  if a == nil or b == nil or a == b or send ~= "full-send" then motion = nil; render(); return end
  local fwd, back = (b - a) % n, (a - b) % n
  local delta
  if kf.wrap and n > 2 then delta = if fwd <= back then fwd else -back else delta = b - a end
  motion = { pos = a - 1, target = a - 1 + delta, v = 0, dir = if delta > 0 then 1 else -1, src = "sim", t = noctalia.nowMs() }
  log(string.format("sim %s -> %s delta %+d%s", tostring(fromId), tostring(toId), delta,
    if (a - 1 + delta) >= n or (a - 1 + delta) < 0 then " WRAP" else ""))
  noctalia.setUpdateInterval(16)
  render()
end

local function nextMinute()
  noctalia.setUpdateInterval(if DOT and core.young() then 450 else clock.wait(SECONDS, noctalia.nowMs()))
end
if DOT and STYLE == "arcade" then
  noctalia.getSetting("theme")      -- as in clock.luau
  function onConfigChanged() noctalia.setUpdateInterval(450) end
end

function update()
  if STYLE == "arcade" then render(); nextMinute(); return end
  if motion and motion.src == "sim" then
    local now = noctalia.nowMs()
    local done = stepSpring(math.min(50, now - motion.t))
    motion.t = now
    if done then settle() else render() end
  elseif pendingSim and noctalia.nowMs() >= pendingSim.at then
    local p = pendingSim
    pendingSim = nil
    simulate(p.from, p.to)
  end
end

-- Kickflip events (socket2 "kickflip>>WHAT,..." -> event "kickflip", data "WHAT,...")
local function onKickflip(data)
  if STATIC then return end
  local f = {}
  for part in string.gmatch(data .. ",", "([^,]*),") do table.insert(f, part) end
  local what, mon = f[1], f[2]
  if mon ~= output then return end
  kf.present = true
  if send ~= "full-send" and what ~= "end" then return end      -- chill / locked-in: instant state change
  if what == "begin" then
    pendingSim = nil
    local a = indexOf(f[3]) or ((indexOf(active) or 1))
    motion = motion or { pos = a - 1, v = 0 }
    motion.src, motion.dir, motion.wrap = "kickflip", tonumber(f[5]) or 0, f[6] == "1"
    noctalia.setUpdateInterval(3600000)
    log("kickflip begin " .. data)
  elseif what == "progress" then
    local p = tonumber(f[3])
    if p == nil or #ws == 0 then return end
    local n = #ws
    if motion == nil then motion = { pos = p, v = 0, src = "kickflip", dir = 0 } end
    -- unwrap across the seam so the position stays continuous (2.98 -> 0.02 is +0.04, not -2.96)
    local prev = motion.pos
    local base = prev - (prev % n)
    local cand = base + p
    if cand - prev > n / 2 then cand -= n elseif prev - cand > n / 2 then cand += n end
    motion.v = (cand - prev)
    if motion.dir == 0 and cand ~= prev then motion.dir = if cand > prev then 1 else -1 end
    motion.pos = cand
    render()
  elseif what == "end" then
    if f[4] ~= "retarget" then
      local id = tonumber(f[3]) or f[3]
      if f[4] == "settled" and indexOf(id) then active = ws[indexOf(id)].id end
      log("kickflip end " .. data)
      settle()
    end
  end
end

-- --------------------------------------------------------------------------------------------- data
local function query()
  local function apply(wsl, mons)
    local urgentIds = {}
    for _, w in ipairs(ws) do if w.urgent then urgentIds[w.id] = true end end
    local list = {}
    for _, w in ipairs(wsl) do
      if w.monitor == output and type(w.id) == "number" and w.id > 0 then
        table.insert(list, { id = w.id, name = w.name, windows = w.windows or 0, urgent = urgentIds[w.id] })
      end
    end
    table.sort(list, function(a, b) return a.id < b.id end)
    ws = list
    for _, m in ipairs(mons) do
      if m.name == output and m.activeWorkspace and motion == nil then active = m.activeWorkspace.id end
      if m.focused then focusedMon = m.name end
    end
    render()
  end
  core.hypr("-j", "workspaces", function(w)
    if w.exitCode ~= 0 then return end
    core.hypr("-j", "monitors", function(m)
      if m.exitCode ~= 0 then return end
      apply(noctalia.json.decode(w.stdout or "[]") or {}, noctalia.json.decode(m.stdout or "[]") or {})
    end)
  end)
end

local function readKickflip()
  core.hypr("-j", "kickflip", function(r)
    local d = r.exitCode == 0 and noctalia.json.decode(r.stdout or "") or nil
    if type(d) == "table" and d.active ~= false and d.enabled ~= false then
      kf.present, kf.wrap = true, d.wrap == true
      local s = d.settle or d.spring or {}
      kf.k, kf.c, kf.m = tonumber(s.stiffness) or 400, tonumber(s.damping) or 34, tonumber(s.mass) or 1
    else
      kf.present = false
    end
    log(string.format("kickflip present=%s wrap=%s settle %g/%g/%g", tostring(kf.present), tostring(kf.wrap), kf.k, kf.c, kf.m))
  end)
end

local refreshPending = false
local function refreshSoon()
  if refreshPending then return end
  refreshPending = true
  noctalia.runAsync({ "sleep", "0.12" }, function() refreshPending = false; query() end)
end

-- a workspace change: Kickflip (when present) follows with begin/progress within a frame or two; give it 150 ms
local function switched(prev, id)
  active = id
  for _, w in ipairs(ws) do if w.id == id then w.urgent = nil end end
  if not indexOf(id) then refreshSoon(); return end
  if STATIC then render(); return end
  if motion and motion.src == "kickflip" then return end     -- the cube is already driving
  if kf.present then
    pendingSim = { from = prev, to = id, at = noctalia.nowMs() + 150 }
    noctalia.setUpdateInterval(50)
  else
    simulate(prev, id)
  end
end

-- Hyprland socket2 lines: event = before ">>", data = after. Only the events used here are asked for.
local REFRESH = { createworkspacev2 = true, destroyworkspacev2 = true, moveworkspacev2 = true, openwindow = true,
  closewindow = true, movewindowv2 = true }
local events = { "workspacev2", "focusedmonv2", "urgent", "configreloaded" }
for name in pairs(REFRESH) do table.insert(events, name) end
if not STATIC then table.insert(events, "kickflip") end
noctalia.compositor.subscribe({ events = events }, function(event, data)
  local raw = tostring(data or "")
  if event == "kickflip" then
    onKickflip(raw)
  elseif event == "workspacev2" then
    local id = tonumber(string.match(raw, "^(%-?%d+)"))
    if id and focusedMon == output and id ~= active then switched(active, id) end
  elseif event == "focusedmonv2" then
    focusedMon = string.match(raw, "^([^,]+)")
    local id = tonumber(string.match(raw, ",(%-?%d+)$"))
    if focusedMon == output and id and id ~= active then switched(active, id) end
  elseif event == "urgent" then
    core.hypr("-j", "clients", function(r)
      for _, c in ipairs(noctalia.json.decode(r.stdout or "[]") or {}) do
        if ("0x" .. raw == c.address or raw == c.address) and c.workspace then
          for _, w in ipairs(ws) do if w.id == c.workspace.id and w.id ~= active then w.urgent = true end end
        end
      end
      render()
    end)
  elseif event == "configreloaded" then
    readKickflip()
    refreshSoon()
  elseif REFRESH[event] then
    refreshSoon()
  end
end)

function onScroll(axis, steps)
  if axis ~= "vertical" or steps == 0 then return end
  core.hypr("dispatch", string.format("hl.dsp.focus({ workspace = \"%s\" })", if steps > 0 then "m+1" else "m-1"))
end

function onMiddleClick() noctalia.togglePanel("hyprbro/topshelf:customize") end

-- --------------------------------------------------------------------------------------------- test bed
-- The headless bed has no Kickflip and no touchpad: `kfplay SPEC` replays a Kickflip-shaped event stream through the
-- very handler the socket2 events use: a held swipe (finger drags POS), the release, then Kickflip's tight settle,
-- one progress event per 16 ms. SPEC = FROM>TO[:wrap] (ring indices are workspace ids here) or `drag` (a swipe held
-- half-way, dragged back and released where it started: an aborted flip). `switch A>B` = a workspace event without
-- Kickflip (the fallback).
local play = nil
local function playStep()
  if play == nil then return end
  local e = table.remove(play, 1)
  if e == nil then play = nil; return end
  onKickflip(e)
  noctalia.runAsync({ "sleep", "0.016" }, playStep)
end

local function kfSequence(spec)
  local n = #ws
  local a, b, w = string.match(spec, "^(%d+)>(%d+)(:?w?r?a?p?)$")
  local seq = {}
  local function prog(p) table.insert(seq, string.format("progress,%s,%.4f", output, p % n)) end
  if spec == "drag" then
    local s0 = (indexOf(active) or 1) - 1
    table.insert(seq, string.format("begin,%s,%s,?,0,0,swipe", output, tostring(active)))
    for i = 1, 18 do prog(s0 + 0.55 * math.sin(i / 18 * math.pi / 2)) end
    for i = 18, 0, -1 do prog(s0 + 0.55 * math.sin(i / 18 * math.pi / 2)) end
    table.insert(seq, string.format("end,%s,%s,aborted", output, tostring(active)))
    return seq
  end
  a, b = tonumber(a), tonumber(b)
  local ia, ib = indexOf(a), indexOf(b)
  if ia == nil or ib == nil then return seq end
  local wrapping = w == ":wrap"
  local delta = ib - ia
  if wrapping then delta = if ib < ia then (ib + n) - ia else ib - (ia + n) end
  local dir = if delta > 0 then 1 else -1
  table.insert(seq, string.format("begin,%s,%d,%d,%d,%d,swipe", output, a, b, dir, if wrapping then 1 else 0))
  local p0 = ia - 1
  -- the finger: 40 % of a face in ~200 ms
  for i = 1, 12 do prog(p0 + dir * 0.4 * (i / 12)) end
  -- release: Kickflip's tight settle from there to the target, finger velocity carried in
  local x, v, target = p0 + dir * 0.4, dir * 2.2, p0 + delta
  for _ = 1, 60 do
    local s = 0.016
    while s > 0 do
      local d = math.min(0.004, s)
      local acc = (-kf.k * (x - target) - kf.c * v) / kf.m
      v += acc * d; x += v * d; s -= d
    end
    prog(x)
    if math.abs(x - target) < 0.002 and math.abs(v) < 0.03 then break end
  end
  table.insert(seq, string.format("end,%s,%d,settled", output, b))
  return seq
end

function onIpc(event, payload)
  if not TESTBED then return end
  if event == "wrap" then kf.wrap = payload == "on"; log("wrap " .. tostring(kf.wrap))
  elseif event == "kickflip" then kf.present = payload == "on"; log("kickflip present " .. tostring(kf.present))
  elseif event == "switch" then
    local a, b = string.match(payload or "", "^(%d+)>(%d+)$")
    a, b = tonumber(a), tonumber(b)
    if a and b then focusedMon = output; switched(a, b) end
  elseif event == "kfplay" then
    play = kfSequence(payload or "")
    log("kfplay " .. tostring(payload) .. " (" .. #play .. " events)")
    playStep()
  elseif event == "fake" then
    ws = { { id = 1, name = "1", windows = 2 }, { id = 2, name = "2", windows = 0 }, { id = 3, name = "3", windows = 1 } }
    active = 1
    render()
  end
end

noctalia.state.watch("send", function(v) send = core.normLevel(v) end)
if STYLE == "arcade" then
  nextMinute()
  noctalia.state.watch("clock.moved", function() render(); nextMinute() end)
else
  noctalia.setUpdateInterval(3600000)
end
if not STATIC then readKickflip() end
query()
render()
