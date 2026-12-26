--!nonstrict
-- Shared drawing vocabulary for the pieces (pieces.luau) and the battery (cell.luau). Pieces use the rack's existing
-- samples, clock, sleep policy and click targets. The cell keeps its own Send gestures.
local core = require("./lib/core.luau")
local pal = core.palette()
local rb = pal.rainbow
local M = {
  blue = rb[6] or pal.accent, violet = rb[7] or pal.accent2,
  down = rb[5] or pal.accent, up = rb[2] or pal.warn,
  good = pal.good, bad = pal.bad, label = "on_surface_variant",
  -- Upload and download: from the top where they are stacked, from the left where they stand side by side.
  stacked = { "up", "down" },
  abreast = { "down", "up" },
}
local loadStops = { M.blue, M.down, pal.good, rb[3] or pal.warn, M.up, pal.bad }
local heatStops = { pal.good, pal.good, pal.warn, pal.bad }
function M.load(v) return core.sample(loadStops, v or 0) end
function M.heat(v) return core.sample(heatStops, v or 0) end

function M.row(gap, kids, tip)
  return ui.row({ gap = gap, align = "center", tooltip = tip }, kids)
end
function M.pair(top, bottom, gap)
  return ui.column({ gap = gap or 0, align = "center", justify = "center" }, { top, bottom })
end
function M.slot(w, align, kid, h, tip)
  return ui.row({ width = w, height = h or 13, justify = align, align = "center", tooltip = tip }, { kid })
end
function M.text(text, w, align, size, color, bold, tip)
  return M.slot(w, align or "end", ui.label({ text = text or "—", color = color or "on_surface",
    shadow = not core.darkText(), fontSize = size or 9, fontWeight = if bold then "bold" else "medium" }), 13, tip)
end
function M.name(text, w, align)
  return M.text(text, w, align or "start", 7.5, M.label, true)
end
function M.pill(w, tint, content, tip)
  local glass = if noctalia.getConfig("glass_pills") then ui.glassRow else nil
  local draw = glass or ui.row
  return draw({ width = w, height = 28, radius = 10, gap = 0, align = "center", justify = "center",
    fill = core.glassFill(tint), border = tint, borderWidth = 1, tooltip = tip }, { content })
end
function M.alert(text, color, size)
  return ui.row({ height = size + 1, paddingH = 2, fill = color, radius = 2, align = "center", justify = "center" }, {
    ui.label({ text = text, color = "#12060a", fontSize = size, fontWeight = "bold" }),
  })
end
function M.temperature(s, w, align, size)
  if s.hot then return M.slot(w, align, M.alert(s.temp.txt, "#ff922b", size)) end
  return M.text(s.temp.txt, w, align, size, nil, true)
end

-- Each series ends with the current reading. Mirroring changes order,
-- hanging changes vertical alignment. Missing buckets stay faint and distinct.
function M.bars(s, id, n, w, gap, height, reverse, hanging, nowWidth, colored)
  local net = id == "down" or id == "up"
  local a = (if net then s.net else s[id]).picture
  local last = if id == "up" then 22 else 11
  local kids = {}
  for i = 0, n do
    local j = if reverse then i else n - i
    local level = if a then a[last - j] else -1
    local v = level / (if net then 20 else 100)
    local color = if level < 0 then "on_surface_variant/0.35" elseif j == 0 and not colored then "on_surface"
      elseif net then M[id] else M.load(v)
    kids[i + 1] = ui.box({ width = if j == 0 then nowWidth or w else w, height = math.max(1.3, v * height),
      radius = 0.8, fill = color })
  end
  return ui.row({ height = height, gap = gap, align = if hanging then "start" else "end",
    tooltip = s.tip(if net then "net" else id) }, kids)
end

local function rate(v)
  local text = core.bytes(v)
  return (string.gsub(text, "%.0([BKMG])$", "%1"))
end
-- What these pieces would show, as a string. It also works out what several of them ask for.
local function signature(s, reads, parts)
  if s.net then s.down, s.up = rate(s.net.v), rate(s.net.v2) end
  if s.temp then s.hot = (s.temp.v or 0) >= 55 / 65 end
  for _, id in ipairs(reads) do
    local item = s[id]
    if not item then continue end
    if id == "cpu" or id == "gpu" or id == "net" then
      parts[#parts + 1] = if item.picture then table.concat(item.picture, ",") else "—"
      if id == "net" then parts[#parts + 1] = s.down .. "|" .. s.up end
    else
      parts[#parts + 1] = item.txt or "—"
      if id == "ram" then parts[#parts + 1] = math.round((item.v or 0) * 100) end
    end
  end
  return table.concat(parts, "|")
end

-- What this rack draws when it draws pieces: `own`, or the ones of its meter layout. `leaves`: when each of its own goes.
function M.selected(paired, own, leaves)
  local layout = noctalia.getConfig("meter_layout")
  if (not own or #own == 0) and (not layout or layout == "labels-right") then return nil end
  local pieces = require("./pieces.luau")
  local list = pieces.list(layout, paired, own)
  if not list then return nil end
  local reads, told = pieces.reads(list)
  local output = barWidget.outputName() or ""
  local function visible(s, parts, battery)
    if table.find(list, "power:spine") then
      -- The user can hide a laptop's cell, even while it is discharging.
      s.source = if not battery.path then "AC" elseif battery.status == "Discharging" then "BAT"
        elseif battery.status == "Charging" or battery.status == "Full" then "AC" else "—"
      parts[#parts + 1] = s.source
    end
    if paired and table.find(list, "summary:headline") then
      local low = noctalia.state.get("cell.low." .. output)
      s.low = if low and low ~= "" then low else nil
      parts[#parts + 1] = s.low or ""
    end
    pieces.traffic(list, M, s, parts)
    return signature(s, told, parts)
  end
  return { rows = pieces.rows(list), signature = visible, draw = function(s, tip, rows)
    for _, id in ipairs(reads) do
      if not s[id] then return ui.row({}, {}) end
    end
    s.tip = tip
    for _, id in ipairs({ "cpu", "gpu" }) do
      local item = s[id]
      if item then item.txt = if item.picture then tostring(item.picture[11]) .. "%" else "—" end
    end
    return pieces.draw(list, M, s, rows, own and leaves)
  end }
end
return M
