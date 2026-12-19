--!nonstrict
-- Heat takes priority over low charge, then the busiest component.
-- The independent cell still shows its warning when both alarms are active.
return function(m, s)
  local function tower(label, v, a, offset, scale, color, id)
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
  local flow = s.net.picture
  return m.row(5, {
    m.row(0, { tower("C", s.cpu.v, s.cpu.picture, 0, 100, m.load(s.cpu.v), "cpu"),
      tower("G", s.gpu.v, s.gpu.picture, 0, 100, m.load(s.gpu.v), "gpu"),
      tower("R", s.ram.v, nil, 0, 1, m.violet, "ram") }),
    m.pill(65, alert or m.down, m.pair(
      if alert then m.alert(lead, alert, if #lead > 8 then 8.5 else 9.5) else m.text(lead, 59, "center", 9.5, nil, true),
      m.text(sub, 59, "center", 8, m.label)), s.tip("temp")),
    m.row(0, { tower("↓", flow and flow[11] / 20, flow, 0, 20, m.down, "net"),
      tower("↑", flow and flow[22] / 20, flow, 11, 20, m.up, "net"),
      tower("W", s.watts.v, nil, 0, 1, m.heat(s.watts.v), "watts") }),
  })
end
