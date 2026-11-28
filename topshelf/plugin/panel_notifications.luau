--!nonstrict
-- Top Shelf notification center (replaces Noctalia's control-center notifications tab: the bar's bell opens this).
-- Cards in the island's look (app icon, app, age, title, two lines of body, urgency edge), newest first, from the
-- pulse service's in-memory history (since Top Shelf started; never on disk). Do-not-disturb, clear all, dismiss
-- one. Clicking a card can't run the app's action (no plugin API for it), so it dismisses it.
local core = require("./lib/core.luau")
local H = require("./lib/house.luau")
local sys = require("./lib/sys.luau")

local W = 376   -- panel width 404 - 2 x Noctalia's panel padding (14, Style::panelPadding)
local open = false
local st = { dnd = false, hist = {} }
local render

local function readDnd()
  if sys.FAKE() then
    st.dnd = st.dnd == true
    return
  end
  noctalia.runAsync({ "noctalia", "msg", "notification-dnd-status" }, function(r)
    local on = string.find(string.lower(r.stdout or ""), "on", 1, true) ~= nil
      or string.find(string.lower(r.stdout or ""), "true", 1, true) ~= nil
    if on ~= st.dnd then st.dnd = on; render() end
  end)
end

local function ago(at)
  local s = math.max(0, math.floor((noctalia.nowMs() - (at or 0)) / 1000))
  if s < 60 then return "now" end
  if s < 3600 then return string.format("%dm", s // 60) end
  if s < 86400 then return string.format("%dh", s // 3600) end
  return string.format("%dd", s // 86400)
end

local function dismiss(id)
  local h = {}
  for _, n in ipairs(noctalia.state.get("notif.history") or {}) do if n.id ~= id then table.insert(h, n) end end
  noctalia.state.set("notif.history", h)
end

local function iconFor(n)
  for _, cand in ipairs({ n.entry, n.app, n.icon }) do
    if cand and cand ~= "" then
      local p = noctalia.appIconPath(cand, 32)
      if p then return p end
    end
  end
  return nil
end

local function cardNode(n)
  local urgent = n.urgency == 2
  local ic = iconFor(n)
  local key = "notification " .. tostring(n.id)
  return H.frame({ cut = 8, cuts = { tl = true, br = true }, ew = 1, padH = 2, gap = 4,
    fill = if urgent then core.alpha(H.pal.bad, 0.12) else "surface_container/0.30",
    edge = if urgent then core.alpha(H.pal.bad, 0.6) else "outline_variant/0.5",
    lead = if urgent then H.pal.bad else core.alpha(H.pal.accent, 0.8), glow = if urgent then 2.5 else 1.5,
    onClick = H.target(key, function() dismiss(n.id) end) }, {
    ui.row({ gap = 8, align = "center" }, {
      if ic then ui.image({ path = ic, width = 18, height = 18, radius = 3 })
        else ui.glyph({ name = "bell", size = 15, color = H.pal.accent }),
      H.label(n.app or "", 9.5, H.pal.accent, "heavy", W - 120),
      ui.spacer({ flexGrow = 1 }),
      H.label(ago(n.at), 9, "on_surface_variant", "medium"),
    }),
    H.label(n.title or "", 11.5, "on_surface", "bold", W - 40),
    ui.label({ text = n.body or "", fontSize = 10, color = "on_surface_variant", maxLines = 2, maxWidth = W - 40,
      visible = n.body ~= nil and n.body ~= "" }),
  })
end

render = function()
  if not open then return end
  st.hist = noctalia.state.get("notif.history") or {}
  local kids = { H.header("Notifications", if #st.hist == 0 then "all clear" else (#st.hist .. " since login"), W) }
  kids[#kids + 1] = ui.row({ gap = 8, align = "center" }, {
    H.tile(if st.dnd then "bell-off" else "bell", "Do not disturb", if st.dnd then "on: island only" else "off", st.dnd, function()
      st.dnd = not st.dnd; render(); sys.msg("notification-dnd-toggle")
    end, 180),
    H.tile("trash", "Clear all", "history + active", false, function()
      noctalia.state.set("notif.history", {})
      sys.msg("notification-clear-history"); sys.msg("notification-clear-active")
    end, 180),
  })
  if #st.hist == 0 then
    kids[#kids + 1] = H.card({ ui.row({ gap = 8, align = "center", justify = "center", height = 54 }, {
      ui.glyph({ name = "bell-check", size = 18, color = H.pal.good }),
      H.label("Nothing new. Notifications show up here and in the island.", 10.5, "on_surface_variant", "medium", W - 70),
    }) })
  else
    -- as many cards as the screen fits (~96 units each), then a count
    local fit = math.max(1, math.floor((H.availH() - 150) / 96))
    local cards = {}
    for i, n in ipairs(st.hist) do
      if i > fit then break end
      cards[#cards + 1] = cardNode(n)
    end
    kids[#kids + 1] = ui.column({ gap = 8 }, cards)
    if #st.hist > fit then
      kids[#kids + 1] = H.label(string.format("+%d older (clear all to start fresh)", #st.hist - fit), 9.5, "on_surface_variant", "medium")
    end
  end
  panel.render(H.stage(kids, { gap = 10, width = W }))
end
H.bind(panel, function() render() end)

noctalia.state.watch("notif.history", function() if open then render() end end)

function onOpen()
  open = true
  H.opened()
  readDnd()
  render()
end

function onClose() open = false end
function onFrameTick() if open then H.tick() end end

function onIpc(event, payload)
  if not H.TEST then return end
  if event == "press-all" then H.pressAll()
  elseif event == "press" then H.press(payload) elseif event == "hover" then H.hoverSim(payload) end
end
