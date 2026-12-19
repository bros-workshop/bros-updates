--!nonstrict
-- Shared labels down the middle, newest bars and numbers on the inside.
return function(m, s)
  local function half(id, text, reverse)
    local bars = m.bars(s, id, 7, 2.6, 1, 11.5, reverse, false, 3.4)
    local value = m.text(text, 25, if reverse then "start" else "end", 8.5)
    return m.row(3, if reverse then { value, bars } else { bars, value },
      s.tip(if id == "down" or id == "up" then "net" else id))
  end
  local nodes = {
    m.pair(m.row(0, { m.name("RAM", 20), m.text(s.ram.txt, 29) }, s.tip("ram")),
      m.row(0, { m.name("TMP", 20), m.temperature(s, 29, "end", 9) }, s.tip("temp"))),
    m.row(4, {
      m.pair(half("cpu", s.cpu.txt, false), half("down", s.down, false)),
      m.pair(m.row(4, { m.name("CPU", 18, "end"), m.name("GPU", 18) }),
        m.row(1, { m.text("↓", 9, "center", 9, m.down, true), m.name("NET", 20, "center"),
          m.text("↑", 9, "center", 9, m.up, true) }, s.tip("net"))),
      m.pair(half("gpu", s.gpu.txt, true), half("up", s.up, true)),
    }),
  }
  if not s.paired then
    nodes[3] = m.pair(m.row(0, { m.text(s.watts.txt, 28, "start"), m.name("PWR", 21, "end") }, s.tip("watts")),
      m.row(0, { m.text(s.source, 28, "start", 9, m.good), m.name("SRC", 21, "end") }))
  end
  return m.row(11, nodes)
end
