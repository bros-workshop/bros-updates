--!nonstrict
-- Top Shelf calendar (replaces Noctalia's control-center calendar tab: the bar's clock opens this).
-- Big clock + date, a month grid of chamfered day cells (today in the deck rainbow, days with events dotted), month
-- paging, and the next events from Noctalia's synced calendars (noctalia.calendarEvents, read-only).
local core = require("./lib/core.luau")
local H = require("./lib/house.luau")

local W = 356   -- panel width 384 - 2 x Noctalia's panel padding (14, Style::panelPadding)
local open = false
local view = { y = nil, m = nil }   -- shown month
local render

local function today()
  local t = os.date("*t")
  return t.year, t.month, t.day
end

local function daysIn(y, m)
  return os.date("*t", os.time({ year = y, month = m + 1, day = 0, hour = 12 })).day
end

local function eventsByDay(y, m)
  local evs = noctalia.calendarEvents()
  local by, upcoming = {}, {}
  if evs == nil then return by, nil end
  local now = noctalia.nowMs()
  for _, e in ipairs(evs) do
    local t = os.date("*t", math.floor((e.startMs or 0) / 1000))
    if t.year == y and t.month == m then by[t.day] = (by[t.day] or 0) + 1 end
    if (e.endMs or 0) >= now then table.insert(upcoming, e) end
  end
  table.sort(upcoming, function(a, b) return (a.startMs or 0) < (b.startMs or 0) end)
  return by, upcoming
end

local function dayCell(d, isToday, busy, cw)
  local key = "day " .. d
  return H.frame({ w = cw, h = 30, cut = 5, cuts = { tl = true, br = true }, ew = 1, row = true, justify = "center", gap = 0,
    fill = if isToday then "surface_container/0.5" else "surface_container/0.18",
    edge = if isToday then H.pal.accent else "outline_variant/0.3", lead = if isToday then H.pal.accent else "outline_variant/0.5",
    rainbow = isToday and H.RAINBOW, glow = if isToday then 2.5 else 1 }, {
    ui.column({ gap = 1, align = "center" }, {
      H.label(tostring(d), 10.5, if isToday then "on_surface" else "on_surface_variant", if isToday then "heavy" else "medium"),
      ui.box({ width = 4, height = 2, radius = 1, fill = if busy then H.pal.accent2 else "#00000000" }),
    }),
  })
end

render = function()
  if not open then return end
  local ty, tm, td = today()
  local y, m = view.y or ty, view.m or tm
  local by, upcoming = eventsByDay(y, m)
  local kids = { H.header("Calendar", os.date("%A", os.time()), W) }
  kids[#kids + 1] = ui.row({ gap = 10, align = "center" }, {
    ui.label({ text = os.date("%H:%M"), fontSize = 30, fontWeight = "heavy", color = "on_surface" }),
    ui.column({ gap = 1 }, {
      H.label(os.date("%A"), 11, H.pal.accent, "bold"),
      H.label(os.date("%B %d, %Y"), 10.5, "on_surface_variant", "medium"),
    }),
  })
  -- month grid
  local first = os.date("*t", os.time({ year = y, month = m, day = 1, hour = 12 }))
  local lead = (first.wday + 5) % 7          -- Monday first
  local n = daysIn(y, m)
  local cw = math.floor((W - 24 - 6 * 4) / 7)
  local rows = {}
  local hdr = {}
  for _, dn in ipairs({ "MO", "TU", "WE", "TH", "FR", "SA", "SU" }) do
    hdr[#hdr + 1] = ui.row({ width = cw, justify = "center" }, { H.caption(dn) })
  end
  rows[#rows + 1] = ui.row({ gap = 4 }, hdr)
  local cells = {}
  for _ = 1, lead do cells[#cells + 1] = ui.box({ width = cw, height = 30 }) end
  for d = 1, n do
    cells[#cells + 1] = dayCell(d, y == ty and m == tm and d == td, (by[d] or 0) > 0, cw)
    if #cells == 7 then rows[#rows + 1] = ui.row({ gap = 4 }, cells); cells = {} end
  end
  if #cells > 0 then rows[#rows + 1] = ui.row({ gap = 4 }, cells) end
  kids[#kids + 1] = H.card({
    ui.row({ gap = 6, align = "center" }, {
      H.iconButton("chevron-left", function()
        m -= 1; if m < 1 then m = 12; y -= 1 end; view.y, view.m = y, m; render()
      end, false, "previous month"),
      ui.spacer({ flexGrow = 1 }),
      H.label(os.date("%B %Y", os.time({ year = y, month = m, day = 1, hour = 12 })), 11.5, "on_surface", "bold"),
      ui.spacer({ flexGrow = 1 }),
      H.iconButton("chevron-right", function()
        m += 1; if m > 12 then m = 1; y += 1 end; view.y, view.m = y, m; render()
      end, false, "next month"),
    }),
    ui.column({ gap = 4 }, rows),
  }, { gap = 8 })
  -- upcoming
  local list = { H.caption("Up next") }
  if upcoming == nil then
    list[#list + 1] = H.label("No calendars synced (Noctalia settings > Calendar).", 10, "on_surface_variant", "medium", W - 40)
  elseif #upcoming == 0 then
    list[#list + 1] = H.label("Nothing coming up.", 10, "on_surface_variant", "medium")
  else
    for i, e in ipairs(upcoming) do
      if i > 4 then break end
      local when = if e.allDay then os.date("%a %d · all day", math.floor(e.startMs / 1000))
        else os.date("%a %d · %H:%M", math.floor(e.startMs / 1000))
      list[#list + 1] = ui.row({ gap = 8, align = "center" }, {
        ui.box({ width = 3, height = 22, radius = 1, fill = if e.colorHex and e.colorHex ~= "" then e.colorHex else H.pal.accent2 }),
        ui.column({ gap = 0 }, { H.label(e.title, 10.5, "on_surface", "bold", W - 60), H.label(when, 9, "on_surface_variant", "medium") }),
      })
    end
  end
  kids[#kids + 1] = H.card(list, { gap = 6 })
  panel.render(H.stage(kids, { gap = 10, width = W }))
end
H.bind(panel, function() render() end)

function onOpen()
  open = true
  view.y, view.m = nil, nil
  H.opened()
  noctalia.setUpdateInterval(30000)    -- the clock's minutes
  render()
end
function onClose() open = false; noctalia.setUpdateInterval(3600000) end
function update() if open then render() end end
function onFrameTick() if open then H.tick() end end
function onIpc(event, payload)
  if not H.TEST then return end
  if event == "press-all" then H.pressAll()
  elseif event == "press" then H.press(payload) elseif event == "hover" then H.hoverSim(payload) end
end
noctalia.setUpdateInterval(3600000)
