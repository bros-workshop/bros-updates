--!nonstrict
-- Full-height histories open out from the shared heat and power readout.
return function(m, s)
  local ram = {}
  for i = 1, 6 do
    ram[i] = ui.box({ width = 14, height = 3, radius = 1,
      fill = if i > 6 - math.round((s.ram.v or 0) * 6) then m.violet else "on_surface_variant/0.28" })
  end
  local function side(id, reverse)
    local align = if reverse then "end" else "start"
    local bars = m.bars(s, id, 7, 2.6, 1, 24, reverse, false, 3.4)
    local text = m.pair(m.name(s[id].label, 25, align), m.text(s[id].txt, 25, align))
    return m.row(4, if reverse then { text, bars } else { bars, text }, s.tip(id))
  end
  local function flow(arrow, color, rate)
    return m.row(0, { m.text(arrow, 7, "center", 8.5, color, true), m.text(rate, 24, "end", 8) })
  end
  return m.row(7, {
    m.row(4, { ui.column({ gap = 1.2 }, ram),
      m.pair(m.name("RAM", 30), m.text(s.ram.txt, 30, "start")) }, s.tip("ram")),
    m.row(5, { side("cpu", false),
      m.pill(35, m.heat(s.temp.v), m.pair(m.temperature(s, 31, "center", 10),
        m.text(s.watts.txt, 30, "center", 8.5, m.label, false, s.tip("watts"))), s.tip("temp")),
      side("gpu", true) }),
    m.row(4, { m.pair(flow("↓", m.down, s.down), flow("↑", m.up, s.up)),
      m.pair(m.bars(s, "down", 4, 2.2, .75, 11, true, false, nil, true),
        m.bars(s, "up", 4, 2.2, .75, 11, true, true, nil, true), 2) }, s.tip("net")),
  })
end
