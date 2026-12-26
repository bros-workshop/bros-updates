--!nonstrict
-- Every look a meter has, and the bars they make. A piece is written PIECE:LOOK, a meter layout is a list of them, and
-- M.draw puts any list side by side.
--
-- `air` is the room a look wants beside it: the gap between two neighbors is the larger of theirs, so pills stand close
-- and loose bars keep their distance, wherever they come from. Towers stand shoulder to shoulder.
-- `reads` names the meters a look shows. A look that is one drawing of several readings stays one piece.
-- Upload and download stand in m.stacked's order where one is above the other, and in m.abreast's side by side.
-- tools/pieces.json has the names people know the looks by, and the same meter layouts for the generator.
local core = require("./lib/core.luau")
local history = require("./lib/history.luau")
local M = {}
local looks = {}

local function look(name, air, reads, draw)
  looks[name] = { air = air, reads = string.split(reads, " "), draw = draw, tower = string.match(name, ":tower$") ~= nil }
end

local LAYOUTS = {
  ["four-questions"] = { "internet:house", "load:four-questions", "heat:four-questions", "memory:four-questions", "power:four-questions" },
  ["horizon"] = { "load:horizon", "heat:horizon", "internet:horizon" },
  ["wings"] = { "memory:wings", "load:wings", "internet:wings" },
  ["twin-dials"] = { "load:twin-dials", "memory:twin-dials", "internet:twin-dials" },
  ["spine"] = { "memory:spine", "load:spine", "power:spine" },
  ["headline"] = { "processor:tower", "graphics:tower", "memory:tower", "summary:headline", "internet:tower", "power:tower" },
}
-- With a battery beside them these have the power in the battery's own pill (cell.luau).
local WITH_BATTERY = { ["power:four-questions"] = true, ["power:spine"] = true }

-- ------------------------------------------------------------------ parts more than one look uses
local ARROW = { up = "↑", down = "↓" }
local AT = { down = 11, up = 22 }          -- where a direction's current step is in the traffic picture
local function flow(s, way)
  return s.net.picture and s.net.picture[AT[way]] / 20
end

-- Work above and below one horizon.
local function chart(m, s, above, below, mirror)
  return ui.column({ gap = .5, align = "center" }, {
    m.bars(s, above, 10, 3, 1.1, 12, mirror, false, 4),
    ui.box({ width = 45, height = 1, fill = "on_surface_variant/0.7" }),
    m.bars(s, below, 10, 3, 1.1, 12, mirror, true, 4),
  })
end

-- A clockwise arc on each side. Slide the right arc's start back by its sweep so both halves grow from the bottom
-- without a negative scale.
local function dial(left, right, lc, rc, center, tip)
  local layers = {}
  local number = center.children[1]
  if ui.can and ui.can.centerInk and number.type == "label" then      -- in a ring it shows when a number isn't in the middle
    number.props.textAlign, number.props.centerInk = "center", true
  end
  local function arc(angle, sweep, color)
    local x = -28 * #layers
    table.insert(layers, ui.row({ width = 28, minWidth = 28, height = 28, translateX = x }, {
      ui.ring({ width = 28, height = 28, rotation = angle, thickness = 2.8,
        progress = sweep / 360, fill = color, track = "#00000000" }),
    }))
  end
  arc(188, 164, "on_surface_variant/0.3")
  arc(8, 164, "on_surface_variant/0.3")
  local sweep = 164 * (right or 0)
  arc(188, 164 * (left or 0), lc)
  arc(172 - sweep, sweep, rc)
  table.insert(layers, ui.row({ width = 28, minWidth = 28, height = 28, translateX = -112,
    align = "center", justify = "center" }, { center }))
  return ui.row({ width = 28, height = 28, gap = 0, align = "center", tooltip = tip }, layers)
end
local function besideDial(m, s, id, label, reverse, color)
  return m.pair(m.text(label, 20, if reverse then "start" else "end", if color then 10 else 7.5,
    color or m.label, true, s.tip(if color then "net" else id)),
    m.bars(s, id, 5, 2.4, .9, 12, reverse, false, 3.4))
end

local function tower(m, s, label, v, a, offset, scale, color, id)
  local layers = { ui.box({ width = 5, height = 16, radius = 1.4, fill = "on_surface_variant/0.26" }) }
  if v then
    local peak = v
    if a then
      for i = 1, 10 do peak = math.max(peak, a[i + offset] / scale) end
    end
    local h = math.max(1.6, v * 16)
    layers[2] = ui.box({ width = 5, height = h, radius = 1.4, translateX = -5, fill = color })
    layers[3] = ui.box({ width = 7, height = 1.2, radius = .5, translateX = -11,
      translateY = .6 - math.max(h, peak * 16), fill = "on_surface" })
  end
  return m.pair(ui.row({ width = 5, height = 16, gap = 0, align = "end", tooltip = s.tip(id) }, layers),
    m.slot(10, "center", m.name(label, 10, "center"), 11, s.tip(id)))
end

-- A name and its value: one line of two.
local function line(m, s, id, name, wide, value)
  return m.row(0, { m.name(name, wide), value }, s.tip(id))
end

-- ------------------------------------------------------------------ Four questions: how hard, how hot, how full, how long
look("internet:house", 8, "net", function(m, s)
  local top, foot = m.stacked[1], m.stacked[2]
  return m.row(3, {
    m.pair(m.bars(s, top, 6, 2.2, .9, 10, false, false, nil, true),
      m.bars(s, foot, 6, 2.2, .9, 10, false, true, nil, true), 2),
    m.pair(m.text(ARROW[top] .. s[top], 29, "start", 8), m.text(ARROW[foot] .. s[foot], 29, "start", 8)),
  }, s.tip("net", true))
end)
look("load:four-questions", 5, "cpu gpu", function(m, s)
  local function load(id, glyph)
    return m.row(3, {
      ui.glyph({ name = glyph, size = 11, color = m.label }),
      m.bars(s, id, 6, 2.6, 1, 10, false, false, 3.4), m.text(s[id].txt, 25, "end", 8.5),
    }, s.tip(id))
  end
  return m.pill(82, m.blue, m.pair(load("cpu", "cpu"), load("gpu", "cube")))
end)
look("heat:four-questions", 5, "temp", function(m, s)
  local heat = m.heat(s.temp.v)
  return m.pill(40, heat, m.pair(ui.glyph({ name = if s.hot then "flame-filled" else "temperature", size = 11, color = heat }),
    m.temperature(s, 32, "center", 10)), s.tip("temp"))
end)
look("memory:four-questions", 5, "ram", function(m, s)
  local ram = {}
  for i = 1, 5 do
    ram[i] = ui.box({ width = 4.5, height = 6, radius = 1,
      fill = if s.ram.v and i <= math.max(1, math.round(s.ram.v * 5)) then m.violet else "on_surface_variant/0.3" })
  end
  return m.pill(40, m.violet, m.pair(m.slot(30, "center", m.row(.6, ram), 11),
    m.text(s.ram.txt, 34, "center", 10, nil, true)), s.tip("ram"))
end)
look("power:four-questions", 5, "watts", function(m, s)
  return m.pill(82, m.good, m.pair(ui.glyph({ name = "plug-connected", size = 11, color = m.good }),
    m.text(s.watts.txt, 60, "center", 10, nil, true)), s.tip("watts"))
end)

-- ------------------------------------------------------------------ The internet, seven more ways
-- They share one scale (history.traffic), so a quiet line looks quiet. A number that isn't moving is a little calmer than
-- one that is.
local CALM, FAINT, DIM = "on_surface/0.8", "on_surface_variant/0.35", "on_surface_variant/0.85"
local GLYPH = { up = "arrow-up", down = "arrow-down" }
local BIG = { up = "arrow-big-up-filled", down = "arrow-big-down-filled" }
local function sign(names, way, size, color)
  return ui.glyph({ name = names[way], size = size, color = color })
end
local function going(t, way) return t[way][11] > 0 end
local function ink(on) return if on then "on_surface" else CALM end
local function blocks(n, w, h, gap, color)      -- how much, out of five
  local kids = {}
  for i = 1, 5 do kids[i] = ui.box({ width = w, height = h, radius = 1, fill = if i <= n then color else FAINT }) end
  return ui.row({ gap = gap, align = "center" }, kids)
end
local function past(m, t, way, n, w, gap, hanging)      -- the last n steps, then now
  local kids = {}
  for i = 0, n do
    local v, now = t[way][11 - n + i], i == n
    kids[i + 1] = ui.box({ width = if now then 3.4 else w, height = if v < 1 then 1.3 else math.max(1.8, v / 2), radius = .8,
      fill = if v < 0 then FAINT elseif v == 0 then core.alpha(m[way], .7) elseif now then "on_surface" else m[way] })
  end
  return ui.row({ height = 10, gap = gap, align = if hanging then "start" else "end" }, kids)
end
-- `both(way)` is one line. Up on top, unless m.stacked says otherwise.
local function lines(m, both, gap) return m.pair(both(m.stacked[1]), both(m.stacked[2]), gap) end

look("internet:matching-pill", 5, "net", function(m, s)
  local t = s.traffic
  return m.pill(82, m.down, lines(m, function(way)
    local on = going(t, way)
    return m.row(3, { sign(GLYPH, way, 11, if on then m[way] else DIM), past(m, t, way, 6, 2.6, 1, false),
      m.text(t.says[way], 25, "end", 8.5, ink(on)) })
  end), t.tip)
end)
look("internet:two-numbers", 5, "net", function(m, s)
  local t = s.traffic
  return m.pill(48, m.down, lines(m, function(way)
    local on = going(t, way)
    return m.row(1, { sign(BIG, way, 11, if on then m[way] else DIM),
      m.text(t.says[way], 26, "end", 9, ink(on), on and way == t.lead) })
  end), t.tip)
end)
look("internet:mirror", 5, "net", function(m, s)
  local t = s.traffic
  local on = going(t, t.lead)
  return m.pill(76, m.down, m.row(4, {
    ui.column({ gap = .6, align = "start" }, { past(m, t, m.stacked[1], 9, 2.6, 1, false), past(m, t, m.stacked[2], 9, 2.6, 1, true) }),
    m.pair(sign(GLYPH, t.lead, 11, if on then m[t.lead] else DIM), m.text(t.says[t.lead], 26, "center", 9.5, ink(on), true)),
  }), t.tip)
end)
look("internet:blocks", 5, "net", function(m, s)
  local t = s.traffic
  return m.pill(46, m.down, lines(m, function(way)
    return m.slot(38, "center", m.row(2.5, { sign(GLYPH, way, 10, if going(t, way) then m[way] else DIM),
      blocks(t.five[way], 4.5, 7, .8, m[way]) }), 12)
  end), t.tip)
end)
look("internet:one-number", 5, "net", function(m, s)
  local t, arrows = s.traffic, {}
  for i, way in ipairs(m.stacked) do arrows[i] = m.slot(12, "center", sign(BIG, way, 10.5, if going(t, way) then m[way] else DIM)) end
  return m.pill(42, m.down, m.pair(m.row(1, arrows), m.text(t.says[t.lead], 34, "center", 10, ink(going(t, t.lead)), true)), t.tip)
end)
look("internet:rings", 5, "net", function(m, s)      -- the outer ring stands higher, so it is the one on top
  local t, rings, arrows = s.traffic, {}, {}
  for i, way in ipairs(m.stacked) do
    local size, v = if i == 1 then 23 else 15.6, t[way][11]
    rings[i] = ui.row({ width = 24, minWidth = 24, height = 24, translateX = -24 * (i - 1), align = "center", justify = "center" }, {
      ui.ring({ width = size, height = size, thickness = 2.8, progress = if v < 1 then 0 else math.max(.06, v / 20),
        fill = m[way], track = core.alpha(m[way], .22) }) })
    arrows[i] = m.slot(11, "center", sign(GLYPH, way, 10.5, if v > 0 then m[way] else core.alpha(m[way], .6)))
  end
  return m.pill(62, m.down, m.row(4, { ui.row({ width = 24, height = 24, gap = 0, align = "center" }, rings),
    m.pair(m.row(1, arrows), m.text(t.says[t.lead], 26, "center", 9.5, ink(going(t, t.lead)), true)) }), t.tip)
end)
-- A globe until something moves. It keeps its full width, so nothing beside it does.
look("internet:wakes-up", 5, "net", function(m, s)
  local t = s.traffic
  local color = m[t.lead]
  local body = if not t.awake then m.pill(28, "on_surface_variant/0.55", ui.glyph({ name = "world", size = 14, color = CALM }))
    else m.pill(56, m.down, m.pair(m.row(2, { sign(BIG, t.lead, 12, color), m.text(t.says[t.lead], 28, "center", 10.5, "on_surface", true) }),
      blocks(t.five[t.lead], 7.2, 3, 1, color), 1.5))
  return ui.row({ width = 56, height = 28, justify = "end", align = "center", tooltip = t.tip }, { body })
end)
local TRAFFIC = { ["internet:matching-pill"] = "past", ["internet:two-numbers"] = "", ["internet:mirror"] = "past",
  ["internet:blocks"] = "", ["internet:one-number"] = "", ["internet:rings"] = "", ["internet:wakes-up"] = "sleeps" }

local function short(v)
  local unit, x = "K", v / 1e3
  if v >= 995e6 then unit, x = "G", v / 1e9 elseif v >= 995e3 then unit, x = "M", v / 1e6 end
  if x >= 100 then return string.format("%d%s", math.round(x / 10) * 10, unit) end
  if x >= 9.95 or unit == "K" then return string.format("%d%s", math.round(x), unit) end
  return (string.gsub(string.format("%.1f%s", x, unit), "%.0(%a)$", "%1"))
end
local wokenAt = 0
-- What the seven need to know, worked out once a tick, and what they would show as a string. While Wakes up is the only
-- one and sleeps, that stays the same: a quiet bar is not drawn again for the odd packet.
function M.traffic(list, m, s, parts)
  local kinds = {}
  for _, name in ipairs(list) do if TRAFFIC[name] then kinds[TRAFFIC[name]] = true end end
  if next(kinds) == nil then return end
  local rx, tx = s.net.v or 0, s.net.v2 or 0
  local t = history.traffic(s.net.past or {}, rx, tx)
  local most, now = math.max(rx, tx), noctalia.nowMs()
  t.lead = if tx > rx then "up" else "down"
  t.says = { up = if s.net.v2 then short(tx) else "—", down = if s.net.v then short(rx) else "—" }
  -- Up at 100 KB/s. Back to sleep when it has been under half of that for a few seconds: a web page comes in bursts.
  if most >= 100e3 or wokenAt > 0 and most >= 50e3 then wokenAt = now elseif now - wokenAt > 5000 then wokenAt = 0 end
  t.awake = wokenAt > 0
  local names = { up = "↑ Upload ", down = "↓ Download " }
  local first, second = m.stacked[1], m.stacked[2]
  t.tip = if not t.awake and not (kinds.past or kinds[""]) then "The internet is quiet. The numbers come up when something moves."
    else names[first] .. t.says[first] .. "B/s\n" .. names[second] .. t.says[second] .. "B/s"
  s.traffic = t
  parts[#parts + 1] = tostring(t.awake)
  if t.awake or kinds.past or kinds[""] then
    for _, way in ipairs(m.stacked) do parts[#parts + 1] = t.says[way] .. t[way][11] .. t.five[way] end
  end
  if kinds.past then parts[#parts + 1] = table.concat(t.up, ",") .. "|" .. table.concat(t.down, ",") end
end

-- ------------------------------------------------------------------ Horizon: the newest samples face inward
look("load:horizon", 10, "cpu gpu", function(m, s)
  local function load(id) return line(m, s, id, s[id].label, 19, m.text(s[id].txt, 26)) end
  return m.row(4, { m.pair(load("cpu"), load("gpu")), chart(m, s, "cpu", "gpu", false) })
end)
look("heat:horizon", 10, "temp watts ram", function(m, s)          -- with power and memory
  return m.pair(
    m.row(1, { m.slot(27, "start", m.temperature(s, 27, "start", 9), 13, s.tip("temp")),
      m.text(s.watts.txt, 30, "end", 9.5, nil, true, s.tip("watts")) }),
    line(m, s, "ram", "RAM", 23, m.text(s.ram.txt, 35)))
end)
look("internet:horizon", 10, "net", function(m, s)
  local top, foot = m.stacked[1], m.stacked[2]
  local function rate(way)
    return m.row(1, { m.text(ARROW[way], 9, "center", 9, m[way], true), m.text(s[way], 27, "start") }, s.tip("net", true))
  end
  return m.row(4, { chart(m, s, top, foot, true), m.pair(rate(top), rate(foot)) })
end)

-- ------------------------------------------------------------------ Wings: full-height histories open out from heat and power
look("memory:wings", 7, "ram", function(m, s)
  local ram = {}
  for i = 1, 6 do
    ram[i] = ui.box({ width = 14, height = 3, radius = 1,
      fill = if i > 6 - math.round((s.ram.v or 0) * 6) then m.violet else "on_surface_variant/0.28" })
  end
  return m.row(4, { ui.column({ gap = 1.2 }, ram),
    m.pair(m.name("RAM", 30), m.text(s.ram.txt, 30, "start")) }, s.tip("ram"))
end)
look("load:wings", 7, "cpu gpu temp watts", function(m, s)
  local function side(id, reverse)
    local align = if reverse then "end" else "start"
    local bars = m.bars(s, id, 7, 2.6, 1, 24, reverse, false, 3.4)
    local text = m.pair(m.name(s[id].label, 25, align), m.text(s[id].txt, 25, align))
    return m.row(4, if reverse then { text, bars } else { bars, text }, s.tip(id))
  end
  return m.row(5, { side("cpu", false),
    m.pill(35, m.heat(s.temp.v), m.pair(m.temperature(s, 31, "center", 10),
      m.text(s.watts.txt, 30, "center", 8.5, m.label, false, s.tip("watts"))), s.tip("temp")),
    side("gpu", true) })
end)
look("internet:wings", 7, "net", function(m, s)
  local top, foot = m.stacked[1], m.stacked[2]
  local function rate(way)
    return m.row(0, { m.text(ARROW[way], 7, "center", 8.5, m[way], true), m.text(s[way], 24, "end", 8) })
  end
  return m.row(4, { m.pair(rate(top), rate(foot)),
    m.pair(m.bars(s, top, 4, 2.2, .75, 11, true, false, nil, true),
      m.bars(s, foot, 4, 2.2, .75, 11, true, true, nil, true), 2) }, s.tip("net", true))
end)

-- ------------------------------------------------------------------ Twin dials
look("load:twin-dials", 12, "cpu gpu temp", function(m, s)
  return m.row(4, { besideDial(m, s, "cpu", "CPU", false),
    dial(s.cpu.v, s.gpu.v, m.load(s.cpu.v), m.load(s.gpu.v), m.temperature(s, 24, "center", 7.5), s.tip("temp")),
    besideDial(m, s, "gpu", "GPU", true) })
end)
look("memory:twin-dials", 12, "ram watts", function(m, s)          -- with power
  local function detail(id) return line(m, s, id, s[id].label, 20, m.text(s[id].txt, 28)) end
  return m.pair(detail("ram"), detail("watts"))
end)
look("internet:twin-dials", 12, "net", function(m, s)
  local left, right = m.abreast[1], m.abreast[2]
  local rate = if (s.net.v or 0) >= (s.net.v2 or 0) then s.down else s.up
  return m.row(4, { besideDial(m, s, left, ARROW[left], false, m[left]),
    dial(flow(s, left), flow(s, right), m[left], m[right], m.text(rate, 23, "center", 7.5, nil, true), s.tip("net")),
    besideDial(m, s, right, ARROW[right], true, m[right]) })
end)

-- ------------------------------------------------------------------ Spine: shared labels down the middle, the newest inside
look("memory:spine", 11, "ram temp", function(m, s)          -- with heat
  return m.pair(line(m, s, "ram", "RAM", 20, m.text(s.ram.txt, 29)),
    line(m, s, "temp", "TMP", 20, m.temperature(s, 29, "end", 9)))
end)
look("load:spine", 11, "cpu gpu net", function(m, s)
  local left, right = m.abreast[1], m.abreast[2]
  local function half(id, text, reverse)
    local bars = m.bars(s, id, 7, 2.6, 1, 11.5, reverse, false, 3.4)
    local value = m.text(text, 25, if reverse then "start" else "end", 8.5)
    return m.row(3, if reverse then { value, bars } else { bars, value },
      s.tip(if id == "down" or id == "up" then "net" else id))
  end
  return m.row(4, {
    m.pair(half("cpu", s.cpu.txt, false), half(left, s[left], false)),
    m.pair(m.row(4, { m.name("CPU", 18, "end"), m.name("GPU", 18) }),
      m.row(1, { m.text(ARROW[left], 9, "center", 9, m[left], true), m.name("NET", 20, "center"),
        m.text(ARROW[right], 9, "center", 9, m[right], true) }, s.tip("net"))),
    m.pair(half("gpu", s.gpu.txt, true), half(right, s[right], true)),
  })
end)
look("power:spine", 11, "watts", function(m, s)
  return m.pair(m.row(0, { m.text(s.watts.txt, 28, "start"), m.name("PWR", 21, "end") }, s.tip("watts")),
    m.row(0, { m.text(s.source, 28, "start", 9, m.good), m.name("SRC", 21, "end") }))
end)

-- ------------------------------------------------------------------ Headline: towers on both sides of one line of news
look("processor:tower", 5, "cpu", function(m, s)
  return tower(m, s, "C", s.cpu.v, s.cpu.picture, 0, 100, m.load(s.cpu.v), "cpu")
end)
look("graphics:tower", 5, "gpu", function(m, s)
  return tower(m, s, "G", s.gpu.v, s.gpu.picture, 0, 100, m.load(s.gpu.v), "gpu")
end)
look("memory:tower", 5, "ram", function(m, s) return tower(m, s, "R", s.ram.v, nil, 0, 1, m.violet, "ram") end)
look("internet:tower", 5, "net", function(m, s)
  local kids = {}
  for i, way in ipairs(m.abreast) do
    kids[i] = tower(m, s, ARROW[way], flow(s, way), s.net.picture, AT[way] - 11, 20, m[way], "net")
  end
  return m.row(0, kids)
end)
look("power:tower", 5, "watts", function(m, s) return tower(m, s, "W", s.watts.v, nil, 0, 1, m.heat(s.watts.v), "watts") end)
-- Heat takes priority over low charge, then the busiest component. The battery still shows its own warning when both
-- alarms are on.
look("summary:headline", 5, "cpu gpu ram temp net watts", function(m, s)
  local lead, sub, alert = "All calm", s.temp.txt .. " · " .. s.watts.txt, nil
  local busiest = s.cpu
  for _, item in ipairs({ s.gpu, s.ram }) do
    if (item.v or 0) > (busiest.v or 0) then busiest = item end
  end
  local load = busiest.label .. " " .. (busiest.txt or "—")
  if s.hot then
    lead, alert = "Hot " .. s.temp.txt, "#ff922b"
    if busiest.v then sub = load end
  elseif s.low then
    lead, alert = s.low .. " left", "#ff8276"
  elseif (busiest.v or 0) >= .8 then
    lead = load
  elseif (s.net.v or 0) >= 1e6 or (s.net.v2 or 0) >= 1e6 then
    lead = if s.net.v >= s.net.v2 then "↓ " .. s.down else "↑ " .. s.up
  elseif not s.cpu.v or not s.temp.v then
    lead = "No data"
  end
  return m.pill(65, alert or m.down, m.pair(
    if alert then m.alert(lead, alert, if #lead > 8 then 8.5 else 9.5) else m.text(lead, 59, "center", 9.5, nil, true),
    m.text(sub, 59, "center", 8, m.label)), s.tip("temp"))
end)

-- ------------------------------------------------------------------ one meter the way the rack draws it (rack.luau)
for id, piece in pairs({ cpu = "processor", gpu = "graphics", temp = "heat", ram = "memory", net = "internet", watts = "power",
  disk = "disk", swap = "swap", gputemp = "graphics-heat" }) do
  for _, row in ipairs({ "labels-right", "hud", "arcade" }) do looks[piece .. ":" .. row] = { reads = { id }, row = row } end
end

-- ------------------------------------------------------------------ lists
-- The pieces of a meter layout, or nil when the rack draws its own meters. A name nobody here knows is left out.
function M.list(layout, paired, own)
  local names = if own and #own > 0 then own else LAYOUTS[layout]
  if not names then return nil end
  local out = {}
  for _, name in ipairs(names) do
    if looks[name] and (names == own or not (paired and WITH_BATTERY[name])) then table.insert(out, name) end
  end
  return out
end
-- The meters of these that the rack draws itself.
function M.rows(list)
  local out = {}
  for _, name in ipairs(list) do
    if looks[name].row then table.insert(out, looks[name].reads[1]) end
  end
  return out
end

-- The meters these pieces show, each once, and those of them M.traffic doesn't tell about.
function M.reads(list)
  local out, told = {}, {}
  for _, name in ipairs(list) do
    for _, id in ipairs(looks[name].reads) do
      if not table.find(out, id) then table.insert(out, id) end
      if not TRAFFIC[name] and not looks[name].row and not table.find(told, id) then table.insert(told, id) end
    end
  end
  return out, told
end

-- `rows(row, ids)` draws meters the rack's own way: a list of nodes, and the room between them.
-- Let Studio see each part on presets too. Only bars with `leaves` give the shell a rank for hiding it.
function M.draw(list, m, s, rows, leaves)
  local kids, before, i = {}, nil, 1
  local parts = ui.can and ui.can.parts
  local ranked = parts and leaves and #leaves == #list
  local function stand(it, node, when)
    local air = if before and not (before.tower and it.tower) then math.max(before.air, it.air) else 0
    if parts then
      node = ui.row({ align = "center", lead = air, givesWay = when }, { node })
    elseif air > 0 then
      table.insert(kids, ui.row({ width = air, height = 1 }, {}))
    end
    table.insert(kids, node)
    before = it
  end
  local function when(at) return if ranked then tonumber(leaves[at]) or 0 else 0 end
  while i <= #list do
    local it = looks[list[i]]
    if it.row then      -- neighbors in the same rows share their columns
      local ids, last = {}, {}
      while list[i] and looks[list[i]].row == it.row do
        table.insert(ids, looks[list[i]].reads[1])
        last[ids[#ids]] = when(i)
        i += 1
      end
      local nodes, air, shows = rows(it.row, ids)
      for at, node in ipairs(nodes) do      -- two in one column leave together, with the later of them
        local go = 0
        for _, id in ipairs(shows[at]) do go = if last[id] == 0 then 99 else math.max(go, last[id]) end
        stand({ air = air }, node, if go == 99 then 0 else go)
      end
    else
      stand(it, it.draw(m, s), when(i))
      i += 1
    end
  end
  return m.row(0, kids)
end

return M
