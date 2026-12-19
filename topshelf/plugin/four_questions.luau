--!nonstrict
-- How hard, how hot, how full, how long. When a battery is present the
-- fourth pill belongs to cell.luau so the whole pill keeps its Send actions.
return function(m, s)
  local function load(id, glyph)
    return m.row(3, {
      ui.glyph({ name = glyph, size = 11, color = m.label }),
      m.bars(s, id, 6, 2.6, 1, 10, false, false, 3.4), m.text(s[id].txt, 25, "end", 8.5),
    }, s.tip(id))
  end
  local heat = m.heat(s.temp.v)
  local ram = {}
  for i = 1, 5 do
    ram[i] = ui.box({ width = 4.5, height = 6, radius = 1,
      fill = if s.ram.v and i <= math.max(1, math.round(s.ram.v * 5)) then m.violet else "on_surface_variant/0.3" })
  end
  local traffic = m.row(3, {
    m.pair(m.bars(s, "down", 6, 2.2, .9, 10, false, false, nil, true),
      m.bars(s, "up", 6, 2.2, .9, 10, false, true, nil, true), 2),
    m.pair(m.text("↓" .. s.down, 29, "start", 8), m.text("↑" .. s.up, 29, "start", 8)),
  }, s.tip("net"))
  local pills = {
    m.pill(82, m.blue, m.pair(load("cpu", "cpu"), load("gpu", "cube"))),
    m.pill(40, heat, m.pair(ui.glyph({ name = if s.hot then "flame-filled" else "temperature", size = 11, color = heat }),
      m.temperature(s, 32, "center", 10)), s.tip("temp")),
    m.pill(40, m.violet, m.pair(m.slot(30, "center", m.row(.6, ram), 11),
      m.text(s.ram.txt, 34, "center", 10, nil, true)), s.tip("ram")),
  }
  if not s.paired then
    pills[4] = m.pill(82, m.good, m.pair(ui.glyph({ name = "plug-connected", size = 11, color = m.good }),
      m.text(s.watts.txt, 60, "center", 10, nil, true)), s.tip("watts"))
  end
  return m.row(8, { traffic, m.row(5, pills) })
end
