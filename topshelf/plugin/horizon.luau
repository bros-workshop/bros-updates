--!nonstrict
-- Work above and below one horizon, with the newest samples facing inward.
return function(m, s)
  local function chart(a, b, mirror)
    return ui.column({ gap = .5, align = "center" }, {
      m.bars(s, a, 10, 3, 1.1, 12, mirror, false, 4),
      ui.box({ width = 45, height = 1, fill = "on_surface_variant/0.7" }),
      m.bars(s, b, 10, 3, 1.1, 12, mirror, true, 4),
    })
  end
  local function load(id)
    return m.row(0, { m.name(s[id].label, 19), m.text(s[id].txt, 26) }, s.tip(id))
  end
  local function flow(arrow, color, text)
    return m.row(1, { m.text(arrow, 9, "center", 9, color, true), m.text(text, 27, "start") }, s.tip("net"))
  end
  local center = m.pair(
    m.row(1, { m.slot(27, "start", m.temperature(s, 27, "start", 9), 13, s.tip("temp")),
      m.text(s.watts.txt, 30, "end", 9.5, nil, true, s.tip("watts")) }),
    m.row(0, { m.name("RAM", 23), m.text(s.ram.txt, 35) }, s.tip("ram")))
  return m.row(10, {
    m.row(4, { m.pair(load("cpu"), load("gpu")), chart("cpu", "gpu", false) }),
    center,
    m.row(4, { chart("down", "up", true), m.pair(flow("↓", m.down, s.down), flow("↑", m.up, s.up)) }),
  })
end
