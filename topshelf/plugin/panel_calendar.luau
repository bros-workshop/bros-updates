--!nonstrict
-- Top Shelf calendar (replaces Noctalia's control-center calendar tab: the bar's clock opens this).
-- Big clock + date, a month grid of chamfered day cells (today in the deck rainbow, days with events dotted), month
-- paging, and the next events from Noctalia's synced calendars (noctalia.calendarEvents, read-only). Reminders, timers and
-- alarms (reminders/) are here too: on their days, in a list, and set, moved and removed in plain words. A click on a
-- day shows what is on it, and what is typed then goes on that day.
local core = require("./lib/core.luau")
local H = require("./lib/house.luau")
local R = require("./lib/reminders.luau")

local W = 356   -- panel width 384 - 2 x Noctalia's panel padding (14, Style::panelPadding)
local open = false
local view = { y = nil, m = nil }   -- shown month
local render
-- reminders: the list, the words being typed, what BrOS answered, the row that is open and its new time
local mine = { rows = {}, text = "", moved = "", rev = 0, said_n = 0, opened = 0 }
local SHOWN = 4
local GLYPH = { reminder = "bell", timer = "hourglass", alarm = "alarm" }
local COLOR = { reminder = "accent", timer = "accent2", alarm = "warn" }

local function bro(args, done)
  noctalia.runAsync(R.command(table.unpack(args)), function(r)
    done(if r.exitCode == 0 then noctalia.json.decode(r.stdout or "") else nil)
    if open then render() end
  end)
end

local function readMine()
  bro({ "@list" }, function(rows) mine.rows = if type(rows) == "table" then rows else {} end)
end

-- What BrOS understood, or its question. A question keeps the words, so they can be changed.
local function answered(said)
  mine.busy = false
  mine.said = if type(said) == "table" then said else { text = "That didn’t work. Try again.", ok = false, choices = {} }
  mine.said_n += 1
  mine.reveal = "said-" .. mine.said_n
  if mine.said.ok then mine.text, mine.moved, mine.row, mine.rev = "", "", nil, mine.rev + 1 end
  readMine()
end

local function send(...)
  if mine.busy then return end
  mine.busy = true
  bro({ ... }, answered)
  render()
end

local function ask(words)
  if words == "" then return end
  if mine.day then send("@on", mine.day, words) else send("@hear", words) end
end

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

-- marks = the colors of what is on that day, three at most
local function dayCell(d, isToday, marks, cw, iso, past)
  local key = "day " .. iso
  local chosen = mine.day == iso
  local hov = not past and H.hovered(key)
  local dots = {}
  for i = 1, math.min(#marks, 3) do dots[i] = ui.box({ width = if #marks > 1 then 5 else 9, height = 2.5, radius = 1, fill = marks[i] }) end
  local click, hover
  if not past then
    click, hover = H.target(key, function()
      mine.day = if chosen then nil else iso
      mine.said, mine.row, mine.all = nil, nil, false
      mine.reveal = "mine"
      render()
    end)
  end
  return H.frame({ w = cw, h = 30, cut = 5, cuts = { tl = true, br = true }, ew = 1, row = true, justify = "center", gap = 0,
    fill = if chosen then core.alpha(H.pal.accent, 0.22) elseif isToday or hov then "surface_container/0.5" else "surface_container/0.18",
    edge = if isToday or chosen then H.pal.accent else "outline_variant/0.3",
    lead = if isToday or chosen or hov then H.pal.accent else "outline_variant/0.5",
    rainbow = isToday and H.RAINBOW, glow = if isToday or chosen then 2.5 else 1, onClick = click, onHover = hover }, {
    ui.column({ gap = 1, align = "center" }, {
      H.label(tostring(d), 10.5, if isToday or chosen then "on_surface" else "on_surface_variant", if isToday or chosen then "heavy" else "medium"),
      ui.row({ height = 2.5, gap = 2 }, dots),
    }),
  })
end

local function mineRow(r)
  local chosen = mine.row == r.id
  local color = H.pal[COLOR[r.kind] or "accent"]
  return H.listRow("mine-" .. r.id, chosen, {
    ui.glyph({ name = GLYPH[r.kind] or "bell", size = 15, color = color }),
    ui.column({ gap = 0, flexGrow = 1 }, {
      H.label(r.title, 11, "on_surface", "bold", W - 90),
      H.label(r.when, 9.5, if r.due then color else "on_surface_variant", "medium", W - 90),
    }),
    ui.glyph({ name = if chosen then "chevron-up" else "chevron-down", size = 12, color = "on_surface_variant" }),
  }, function()
    mine.row = if chosen then nil else r.id
    mine.moved, mine.reveal = "", if chosen then nil else "move-" .. r.id
    render()
  end, 38)
end

local function reminders()
  local rows, kids = {}, {}
  for _, r in ipairs(mine.rows) do
    if not mine.day or table.find(r.days or {}, mine.day) then rows[#rows + 1] = r end
  end
  if mine.day then
    local y, m, d = string.match(mine.day, "^(%d+)-(%d+)-(%d+)$")
    kids[1] = ui.row({ gap = 6, align = "center" }, {
      H.label(string.gsub(os.date("%A, %B %d", R.wall(tonumber(y), tonumber(m), tonumber(d), 12, 0, 0)), " 0", " "), 11.5, H.pal.accent, "bold"),
      ui.spacer({ flexGrow = 1 }),
      H.label(if #rows == 0 then "nothing yet" else "", 10, "on_surface_variant", "medium"),
    })
  end
  kids[#kids + 1] = ui.row({ gap = 6, align = "center" }, {
    ui.input({ key = "remind-" .. mine.rev .. (mine.day or ""), focus = mine.day ~= nil, value = mine.text, placeholder = if mine.day then "Dentist at 3 PM" else "Call Mom tomorrow at 6 PM",
      controlSize = "sm", flexGrow = 1, onChange = function(v) mine.text = v end, onSubmit = ask }),
    H.action("bell-plus", "Remind me", function() ask(mine.text) end),
  })
  local said = mine.said
  if said then
    kids[#kids + 1] = ui.label({ text = said.text, fontSize = 11, fontWeight = "bold", maxLines = 3, maxWidth = W - 24,
      color = if said.ok then H.pal.good else "on_surface" })
    local buttons = {}
    for i, choice in ipairs(said.choices or {}) do
      if i > 4 then break end
      buttons[#buttons + 1] = H.action("clock", choice.label, function() send("@do", choice["do"]) end, nil, W - 70)
    end
    local short = #buttons == 2 and #said.choices[1].label < 20 and #said.choices[2].label < 20
    if #buttons > 0 then kids[#kids + 1] = (if short then ui.row else ui.column)({ gap = 6, align = "start" }, buttons) end
    local after = {}
    if said.undo then after[#after + 1] = H.action("arrow-back-up", "Undo", function() send("@hear", "undo the reminder") end) end
    if said.also then after[#after + 1] = H.action("clock", "Make it " .. string.match(said.also.label, "at ([^,]+)$"), function() send("@do", said.also["do"]) end) end
    if #after > 0 then kids[#kids + 1] = ui.row({ gap = 6 }, after) end
    kids[#kids] = ui.column({ key = "said-" .. mine.said_n, gap = 0 }, { kids[#kids] })
  end
  for i, r in ipairs(rows) do
    if i > SHOWN and not mine.all then break end
    kids[#kids + 1] = mineRow(r)
    if mine.row == r.id then
      kids[#kids + 1] = ui.row({ key = "move-" .. r.id, gap = 6, align = "center", paddingH = 4 }, {
        ui.input({ key = "to-" .. r.id, placeholder = "Friday at 7 PM", focus = true, controlSize = "sm", flexGrow = 1,
          onChange = function(v) mine.moved = v end, onSubmit = function(v) if v ~= "" then send("@move", r.id, v) end end }),
        H.action("clock-edit", "Move", function() if mine.moved ~= "" then send("@move", r.id, mine.moved) end end),
        H.action("trash", if r.due then "Done" else "Remove", function() send(if r.due then "@done" else "@forget", r.id) end, H.pal.bad),
      })
    end
  end
  if #rows > SHOWN then
    kids[#kids + 1] = ui.row({ gap = 5, align = "center", justify = "center", paddingV = 3,
      onClick = H.target("more", function() mine.all = not mine.all; render() end) }, {
      H.label(if mine.all then "Show fewer" else (#rows - SHOWN) .. " more", 10, H.pal.accent, "bold"),
      ui.glyph({ name = if mine.all then "chevron-up" else "chevron-down", size = 12, color = H.pal.accent }),
    })
  end
  return H.card(kids, { key = "mine", gap = 6 })
end

render = function()
  if not open then return end
  local ty, tm, td = today()
  local y, m = view.y or ty, view.m or tm
  local by, upcoming = eventsByDay(y, m)
  local on = {}
  for _, r in ipairs(mine.rows) do
    for _, day in ipairs(r.days or {}) do
      on[day] = on[day] or {}
      local color = H.pal[COLOR[r.kind] or "accent"]
      if not table.find(on[day], color) then table.insert(on[day], color) end
    end
  end
  local kids = {}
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
    local iso = string.format("%04d-%02d-%02d", y, m, d)
    local marks = on[iso] or {}
    if by[d] then table.insert(marks, 1, H.pal.good) end
    cells[#cells + 1] = dayCell(d, y == ty and m == tm and d == td, marks, cw, iso, iso < string.format("%04d-%02d-%02d", ty, tm, td))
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
  kids[#kids + 1] = reminders()
  -- upcoming
  local list = { H.caption("Up next") }
  if upcoming and #upcoming == 0 then
    list[#list + 1] = H.label("Nothing coming up.", 10, "on_surface_variant", "medium")
  elseif upcoming then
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
  if upcoming then kids[#kids + 1] = H.card(list, { gap = 6 }) end   -- no calendars, no list
  -- a long month, a list and a question together can be taller than the screen: everything under the header scrolls
  panel.render(H.stage({ H.header("Calendar", os.date("%A", os.time()), W),
    H.scroll({ key = "calendar-" .. mine.opened, reveal = mine.reveal, gap = 10 }, kids) }, { gap = 10, width = W, grow = 2 }))
end
H.bind(panel, function() render() end)
noctalia.state.watch("reminders.at", function() if open then readMine() end end)     -- set or answered somewhere else

function onOpen()
  open = true
  view.y, view.m = nil, nil
  mine.said, mine.row, mine.all, mine.text, mine.busy, mine.rev = nil, nil, false, "", false, mine.rev + 1
  mine.day, mine.reveal, mine.opened = nil, nil, mine.opened + 1
  readMine()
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
