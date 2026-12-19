--!nonstrict
-- A clockwise arc on each side. Slide the right arc's start back by its
-- sweep so both halves grow from the bottom without a negative scale.
return function(m, s)
  local function dial(left, right, lc, rc, center, tip)
    local layers = {}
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
  local function side(id, label, reverse, color)
    return m.pair(m.text(label, 20, if reverse then "start" else "end", if color then 10 else 7.5,
      color or m.label, true, s.tip(if color then "net" else id)),
      m.bars(s, id, 5, 2.4, .9, 12, reverse, false, 3.4))
  end
  local function detail(id)
    return m.row(0, { m.name(s[id].label, 20), m.text(s[id].txt, 28) }, s.tip(id))
  end
  local flow = s.net.picture
  local d = if flow then flow[11] / 20 else nil
  local u = if flow then flow[22] / 20 else nil
  local rate = if (s.net.v or 0) >= (s.net.v2 or 0) then s.down else s.up
  return m.row(12, {
    m.row(4, { side("cpu", "CPU", false),
      dial(s.cpu.v, s.gpu.v, m.load(s.cpu.v), m.load(s.gpu.v),
        m.temperature(s, 24, "center", 7.5), s.tip("temp")), side("gpu", "GPU", true) }),
    m.pair(detail("ram"), detail("watts")),
    m.row(4, { side("down", "↓", false, m.down),
      dial(d, u, m.down, m.up, m.text(rate, 23, "center", 7.5, nil, true), s.tip("net")),
      side("up", "↑", true, m.up) }),
  })
end
