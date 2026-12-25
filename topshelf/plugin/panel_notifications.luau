--!nonstrict
local core = require("./lib/core.luau")
local H = require("./lib/house.luau")
local sys = require("./lib/sys.luau")

local W = 376
local PAGE_SIZE = 8
local native = type(panel.notificationHistory) == "function"
local open = false
local st
local render

local function blank()
  return {
    filter = "All", query = "", listRevision = 0, cardRevision = 0, page = 1, mode = "list", times = {}, reply = "",
  }
end

local function changeView(mode)
  st.mode, st.note, st.reply = mode, nil, ""
  render()
end

local function setQuery(value)
  if value == st.query then return end
  st.query, st.page = value, 1
  st.listRevision += 1
  render()
end

local function findRow(id)
  for _, n in ipairs(st.history.rows) do
    if n.id == id then return n end
  end
  return nil
end

local function command(name, id, serial, value)
  if st.pending then return end
  st.pending, st.note = name, nil
  panel.notificationHistoryCommand(name, id, serial, value)
end

local function openRow(n)
  st.selected = n.id
  if not n.seen then command("read", n.id, n.serial) end
  changeView("detail")
end

local function icon(n, size)
  return ui.glyph({ name = "bell", size = size, color = if n.urgency == 2 then H.pal.bad else H.pal.accent })
end

local function summary(n)
  if n.title ~= "" then return n.title end
  if n.body ~= "" then return n.body end
  return n.app
end

local function timeLabel(n, full)
  if n.receivedMs <= 0 then return if full then "Time unavailable" else "" end
  local unix = n.receivedMs / 1000
  if full then
    return noctalia.formatTime("{:%b %d, %Y}", unix) .. " · " .. noctalia.formatTime(noctalia.timeFormat(), unix)
  end
  local memo = st.times[n.id]
  if memo and memo.at == n.receivedMs then return memo.text end
  local isToday = noctalia.formatTime("{:%Y-%j}", unix) == noctalia.formatTime("{:%Y-%j}")
  local label = noctalia.formatTime(if isToday then noctalia.timeFormat() else "{:%b %d}", unix)
  st.times[n.id] = { at = n.receivedMs, text = label }
  return label
end

local function notificationRow(n)
  local canActivate = st.history.canActivate == true
  local details = H.target("Details for notification " .. n.id, function() openRow(n) end)
  local action = H.target("Open notification " .. n.id, function()
    if canActivate then command("activate", n.id, n.serial) else openRow(n) end
  end)
  if type(ui.notificationHistoryCard) == "function" then
    local card = ui.notificationHistoryCard({
      key = "notification-" .. n.id .. "-" .. n.serial .. "-" .. st.cardRevision,
      id = n.id, serial = n.serial, width = W - (if canActivate then 44 else 10),
      tooltip = timeLabel(n, true), onClick = action,
      onSwipeDismiss = H.guarded("dismiss notification", function() command("remove", n.id, n.serial) end),
    })
    if not canActivate then return card end
    return ui.row({ key = "row-" .. n.id, gap = 4, align = "center", width = W - 10 }, {
      card, ui.button({ glyph = "chevron-right", tooltip = "Notification details",
        controlSize = "sm", variant = "ghost", onClick = details }),
    })
  end
  local tone = if n.urgency == 2 then H.pal.bad else H.pal.accent
  local row = H.frame({
    key = "notification-" .. n.id, w = W - 10, cut = 7, cuts = { tl = true, br = true },
    ew = 1, padH = 3, gap = 8, row = true, onClick = action,
    onMiddleClick = H.guarded("dismiss notification", function() command("remove", n.id, n.serial) end),
    fill = if n.seen then "surface_container/0.25" else core.alpha(tone, 0.09),
    edge = if n.seen then "outline_variant/0.45" else core.alpha(tone, 0.4),
    lead = if n.seen then "outline_variant/0.65" else tone,
    glow = if n.seen then 1 else 2,
  }, {
    icon(n, 22),
    ui.column({ flexGrow = 1, gap = 4 }, {
      ui.row({ gap = 6, align = "center" }, {
        H.label(n.app, 9.5, if n.seen then "on_surface_variant" else tone, "bold", W - 175),
        if n.seen then ui.box({ width = 4, height = 4, fill = "#00000000" })
          else ui.box({ width = 4, height = 4, fill = tone, rotation = 45, softness = 1 }),
        ui.spacer({ flexGrow = 1 }),
        H.label(timeLabel(n, false), 9.5, "on_surface_variant", "medium", 88),
      }),
      H.label(summary(n), 11.5, "on_surface", if n.seen then "medium" else "bold", W - 83),
      if n.title ~= "" and n.body ~= "" then
        H.label(n.body, 10, "on_surface_variant", "medium", W - 83)
      else ui.spacer({ height = 0.01 }),
    }),
    if canActivate then ui.button({ glyph = "chevron-right", tooltip = "Notification details",
      controlSize = "sm", variant = "ghost", onClick = details })
      else ui.glyph({ name = "chevron-right", size = 13, color = "on_surface_variant" }),
  })
  return row
end

local function filtered()
  local matches, unread = {}, 0
  local query = panel.notificationHistorySearchKey(noctalia.string.trim(st.query))
  for _, n in ipairs(st.history.rows) do
    if not n.seen then unread += 1 end
    local inFilter = st.filter == "All" or (st.filter == "Unread" and not n.seen) or (st.filter == "Active" and n.active)
    if inFilter and (query == "" or string.find(n.searchText, query, 1, true)) then
      matches[#matches + 1] = n
    end
  end
  if st.history.groupByApp then
    -- Keep newest apps first, and newest messages first within each app.
    local buckets, order = {}, {}
    for _, n in ipairs(matches) do
      if not buckets[n.app] then
        buckets[n.app] = {}
        order[#order + 1] = n.app
      end
      table.insert(buckets[n.app], n)
    end
    matches = {}
    for _, app in ipairs(order) do
      for _, n in ipairs(buckets[app]) do table.insert(matches, n) end
    end
  end
  return matches, unread
end

local function filterButton(label)
  return ui.button({
    text = label, controlSize = "sm", variant = "ghost", enabled = true, selected = st.filter == label,
    onClick = H.target(label, function()
      st.filter, st.page = label, 1
      st.listRevision += 1
      render()
    end),
  })
end

local function listView(kids)
  local matches, unread = filtered()
  local pages = math.max(1, math.ceil(#matches / PAGE_SIZE))
  st.page = math.min(st.page, pages)
  local first = (st.page - 1) * PAGE_SIZE + 1
  local last = math.min(#matches, first + PAGE_SIZE - 1)
  kids[#kids + 1] = ui.row({ gap = 8, align = "center" }, {
    ui.input({ key = "notification-search", value = st.query, placeholder = "Search notifications",
      controlSize = "sm", flexGrow = 1, onChange = H.guarded("search", setQuery) }),
    H.iconButton(if st.history.dnd then "bell-off" else "bell", function()
      command("dnd", if st.history.dnd then 0 else 1)
    end, st.history.dnd, "Do not disturb"),
    H.iconButton("settings", function() changeView("settings") end, false, "History settings"),
  })
  kids[#kids + 1] = ui.row({ gap = 4, align = "center" }, {
    filterButton("All"), filterButton("Unread"), filterButton("Active"),
    ui.spacer({ flexGrow = 1 }),
    H.label(if unread > 0 then unread .. " unread" else "All read", 10, "on_surface_variant", "medium"),
  })
  local cards = {}
  local lastDay
  for i = first, last do
    local n = matches[i]
    local day = if n.receivedMs > 0 then noctalia.formatTime("{:%A, %b %d, %Y}", n.receivedMs / 1000) else "Date unavailable"
    if day ~= lastDay then
      lastDay = day
      cards[#cards + 1] = H.caption(day, W - 18)
    end
    cards[#cards + 1] = notificationRow(n)
  end
  if #matches == 0 then
    local empty = if #st.history.rows == 0 then "No notifications in history" else "No matching notifications"
    cards[1] = H.card({
      ui.row({ gap = 8, height = 54, align = "center", justify = "center" }, {
        ui.glyph({ name = if #st.history.rows == 0 then "bell-check" else "search", size = 17, color = H.pal.accent }),
        H.label(empty, 11, "on_surface_variant", "medium", W - 60),
      }),
    })
  end
  kids[#kids + 1] = H.scroll({ key = "history-" .. st.listRevision .. "-" .. st.page, gap = 6 }, cards)
  local grow = #kids
  if pages > 1 then
    kids[#kids + 1] = ui.row({ gap = 8, justify = "center", align = "center" }, {
      ui.button({ glyph = "chevron-left", tooltip = "Newer page", enabled = st.page > 1, controlSize = "sm",
        variant = "ghost", onClick = H.target("Newer page", function() st.page -= 1; render() end) }),
      H.label(first .. "–" .. last .. " of " .. #matches, 10, "on_surface_variant", "medium"),
      ui.button({ glyph = "chevron-right", tooltip = "Older page", enabled = st.page < pages, controlSize = "sm",
        variant = "ghost", onClick = H.target("Older page", function() st.page += 1; render() end) }),
    })
  end
  if #st.history.rows > 0 then
    local controls = { H.action("trash", "Clear history", function()
      st.clearCount, st.clearSerial = #st.history.rows, st.history.serial
      changeView("clear")
    end, H.pal.bad) }
    if unread > 0 then
      controls[#controls + 1] = H.action("checks", "Mark all read", function() command("read-all") end)
    end
    kids[#kids + 1] = ui.row({ gap = 8 }, controls)
  end
  return grow
end

local function back()
  return H.action("arrow-left", "Back to history", function() changeView("list") end)
end

local function detailView(kids, n)
  kids[#kids + 1] = ui.row({ gap = 8, align = "center" }, {
    back(), ui.spacer({ flexGrow = 1 }),
    H.iconButton("trash", function() command("remove", n.id, n.serial) end, false, "Remove notification"),
  })
  local details = {
    ui.row({ gap = 9, align = "center" }, {
      icon(n, 28),
      ui.column({ flexGrow = 1, gap = 4 }, {
        H.label(n.app, 12, H.pal.accent, "bold", W - 76),
        H.label(timeLabel(n, true), 10, "on_surface_variant", "medium", W - 84),
      }),
    }),
    H.caption((if n.active then "Active" else "History") .. (if n.urgency == 2 then " · Critical" else "")
      .. (if n.category ~= "" then " · " .. n.category else ""), W - 42),
  }
  if n.title ~= "" then
    details[#details + 1] = ui.label({ text = n.title, fontSize = 15, fontWeight = "bold", maxWidth = W - 48 })
  end
  if n.body ~= "" then
    details[#details + 1] = ui.label({ text = n.body, fontSize = 12, color = "on_surface", maxWidth = W - 48 })
  end
  local blocks = { H.card(details, { padding = 6, gap = 10 }) }
  for i = 1, #n.actions - 1, 2 do
    local key, label = n.actions[i], n.actions[i + 1]
    if key == "inline-reply" then
      blocks[#blocks + 1] = ui.row({ gap = 8, align = "center" }, {
        ui.input({ key = "reply-" .. n.id .. "-" .. n.serial, value = st.reply, placeholder = "Reply to " .. n.app,
          controlSize = "sm", flexGrow = 1, onChange = function(value) st.reply = value end }),
        H.action("send", "Send reply", function()
          if noctalia.string.trim(st.reply) == "" then return end
          if #st.reply > 4096 then st.note = "Reply exceeds 4,096 bytes."; render(); return end
          command("reply", n.id, n.serial, st.reply)
        end),
      })
    else
      local text = if key == "default" then "Open in app" elseif label ~= "" then label else "Run app action"
      blocks[#blocks + 1] = ui.row({ gap = 8 }, {
        ui.button({ key = "action-" .. i, text = text, width = W - 10, variant = "outline", contentAlign = "start",
          controlSize = "sm", onClick = H.target(text, function() command("action", n.id, n.serial, key) end) }),
      })
    end
  end
  kids[#kids + 1] = H.scroll({ key = "detail-" .. n.id, gap = 8 }, blocks)
  local grow = #kids
  kids[#kids + 1] = ui.row({ gap = 8 }, {
    H.action(if n.seen then "circle-dot" else "check", if n.seen then "Mark unread" else "Mark read", function()
      command(if n.seen then "unread" else "read", n.id, n.serial)
    end),
  })
  return grow
end

local function settingsView(kids)
  local hours = st.history.retentionHours
  local storage = if st.history.storageReady then "Saved history is encrypted."
    elseif st.history.storageNeedsRecovery then "Open Toggles to recover encrypted storage."
    else "History is available for this session while encrypted storage is unavailable."
  kids[#kids + 1] = back()
  kids[#kids + 1] = H.card({
    H.label("History settings", 13, "on_surface", "bold"),
    ui.label({ text = storage, fontSize = 11, color = "on_surface_variant", maxWidth = W - 38 }),
    H.label(if hours > 0 then "Retention: " .. hours .. " hours" else "Retention: no time limit", 11, "on_surface", "medium"),
    H.label("Up to 100 notifications", 10, "on_surface_variant", "medium"),
    ui.row({ gap = 8 }, {
      H.action("settings", "Open notification settings in Toggles", function()
        H.closeThen(function() panel.close(); sys.msg("settings-open", "notifications") end)
      end),
    }),
  }, { padding = 6 })
end

local function clearView(kids)
  kids[#kids + 1] = H.card({
    H.label("Clear notification history?", 13, "on_surface", "bold"),
    ui.label({ text = "Remove " .. st.clearCount .. " notifications from history and dismiss their active alerts.",
      fontSize = 11, color = "on_surface_variant", maxWidth = W - 38 }),
    ui.row({ gap = 8 }, {
      H.action("arrow-left", "Cancel", function() changeView("list") end),
      H.action("trash", "Clear " .. st.clearCount .. " notifications", function()
        command("clear", nil, st.clearSerial)
      end, H.pal.bad),
    }),
  }, { padding = 6 })
end

render = function()
  if not open then return end
  if not native then
    panel.render(H.stage({
      H.header("Notifications", "", W),
      H.card({ H.action("history", "Open notification history", function()
        H.closeThen(function() panel.close(); sys.msg("panel-toggle", "control-center", "notifications") end)
      end) }),
    }, { width = W }))
    return
  end
  if st.history == nil then return end
  local total = #st.history.rows
  local kids = { H.header("Notifications", total .. (if total == 1 then " notification" else " notifications"), W) }
  local grow
  if st.mode == "detail" then
    local n = findRow(st.selected)
    if n then
      grow = detailView(kids, n)
    else
      st.mode = "list"
      grow = listView(kids)
    end
  elseif st.mode == "settings" then
    settingsView(kids)
  elseif st.mode == "clear" then
    clearView(kids)
  else
    grow = listView(kids)
  end
  if st.note then
    kids[#kids + 1] = ui.label({ text = st.note, fontSize = 10.5, color = H.pal.warn, maxWidth = W })
  end
  panel.render(H.stage(kids, { gap = 8, width = W, grow = grow }))
end

local function refresh()
  if not open or not native then return false end
  local snapshot = panel.notificationHistory(st.history and st.history.revision)
  if snapshot == nil then return false end
  st.history = snapshot
  return true
end

H.bind(panel, function() render() end)

function onOpen()
  open, st = true, blank()
  H.opened()
  panel.setWantsSecondTicks(native)
  refresh()
  render()
end

function onClose()
  open, st = false, nil
  panel.setWantsSecondTicks(false)
  panel.render(ui.column({}, {}))
end

function onFrameTick() if open then H.tick() end end
function update() if refresh() then render() end end

function onHistoryCommand(ok)
  if not open then return end
  local sent = st.pending
  st.pending = nil
  refresh()
  if ok then
    if sent == "clear" or sent == "remove" then st.mode = "list" end
    if sent == "reply" then st.reply = "" end
  else
    st.note = if sent == "clear" then "History changed. Review it before clearing."
      else "Notification changed or its action is no longer available."
    if sent == "clear" then st.mode = "list" end
    if sent == "remove" then st.cardRevision += 1 end
  end
  render()
end

function onIpc(event, payload)
  if not H.TEST or not open then return end
  if event == "press" then H.press(payload)
  elseif event == "search" and native then setQuery(payload)
  elseif event == "history-status" and st.history then
    local matches, unread = filtered()
    noctalia.log(string.format("topshelf history: total=%d matches=%d unread=%d view=%s page=%d retention=%d",
      #st.history.rows, #matches, unread, st.mode, st.page, st.history.retentionHours))
  end
end
