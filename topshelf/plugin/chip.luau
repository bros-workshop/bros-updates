--!nonstrict
-- Top Shelf chip: HyprBro state at a glance - Send level glyph, REC dot, BAILED pill, and the shelf's handle.
-- The handle is the deck swatch with a small chevron (show_swatch = true, the older bar) or, with show_swatch = false,
-- an outlined chip that says SHELF with a drawer glyph: nothing bar-like that could be read as the volume beside it.
-- Event-driven: renders on load and when the pulse service publishes a change. Only a running timer's countdown ticks,
-- once a second, and not under a full-screen window or in Locked-in.
local core = require("./lib/core.luau")
local house = require("./lib/house.luau")
local reminders = require("./lib/reminders.luau")

local SHOW_LEVEL = noctalia.getConfig("show_level") == true
local SHOW_SWATCH = noctalia.getConfig("show_swatch") ~= false
local SHOW_SEND = noctalia.getConfig("show_send") == true
local pal = core.palette()
local deckName = noctalia.getConfig("deck_name") or "?"

local send = core.normLevel(noctalia.state.get("send"))
local rec = noctalia.state.get("rec") == true
local bailed = noctalia.state.get("bailed")
if bailed == nil then bailed = noctalia.fileExists(core.stateDir() .. "/bailed") end
local timer = noctalia.state.get("timer")
local camera = noctalia.state.get("hands") == true

local LEVEL_COLOR = {
  ["full-send"] = pal.accent2,
  ["chill"] = pal.good,
  ["locked-in"] = pal.warn,
}

local covered = (noctalia.state.get("covered") or {})[barWidget.outputName() or ""] == true

local function counting() return timer ~= nil and timer.endsAt ~= nil and not covered and send ~= "locked-in" end

-- The time left, and when to look again. The last digits keep their room, so the bar never shifts.
local function countdown()
  local text, wait = reminders.countdown((timer.endsAt - noctalia.nowMs()) / 1000)
  return ui.row({ width = if #text > 5 then 48 elseif #text > 4 then 36 else 29, gap = 0 }, {
    ui.label({ text = text, fontSize = 11, fontWeight = "bold", color = "on_surface", maxLines = 1 }) }), wait
end

local function swatch()
  local kids = {}
  local n = math.min(#pal.rainbow, 8)
  for i = 1, n do
    kids[i] = ui.box({ width = 3, height = 10, radius = 1.5, fill = pal.rainbow[i], softness = 1.3 })
  end
  return ui.row({ gap = 1.5, align = "center" }, kids)
end

-- the shelf's own handle: the house's cut-corner outline, a drawer glyph (no audio meaning) and the word
local function shelfHandle(short)
  return house.pill({ tint = pal.accent2, cut = 5, w = if short then 28 else 66, h = 24, row = true, justify = "center", align = "center",
    edge = core.alpha(pal.accent2, 0.85), ew = 1 }, { ui.row({ gap = 4, align = "center" }, {
      ui.glyph({ name = "layout-navbar-expand", size = 13, color = pal.accent2 }),
      if short then nil else ui.label({ text = "SHELF", fontSize = 9.5, fontWeight = "bold", color = "on_surface" }),
    }) })
end

local function render()
  local lv = core.LEVELS[send]
  local kids = {}
  -- The HUD has no room to spare. While the camera's sign is up, this gives it the room of its own words.
  local short = SHOW_LEVEL and camera
  if bailed then
    table.insert(kids, ui.row({ fill = core.alpha(pal.bad, 0.22), border = core.alpha(pal.bad, 0.8), borderWidth = 1,
      radius = 7, paddingH = 6, paddingV = 1, gap = 4, align = "center" }, {
      ui.glyph({ name = "parachute", size = 12, color = pal.bad }),
      ui.label({ text = "BAILED", fontSize = 9, fontWeight = "bold", color = pal.bad }),
    }))
  end
  if rec then
    table.insert(kids, ui.box({ width = 8, height = 8, radius = 4, fill = pal.bad, softness = 2 }))
  end
  if timer and timer.endsAt then
    table.insert(kids, ui.glyph({ name = "hourglass", size = 13, color = pal.accent }))
    if counting() and not short then table.insert(kids, (countdown())) end
  end
  if (SHOW_SEND or SHOW_LEVEL) and not short then
    table.insert(kids, ui.glyph({ name = lv.glyph, size = 14, color = LEVEL_COLOR[send] or pal.accent }))
  end
  if SHOW_LEVEL and not short then
    table.insert(kids, ui.label({ text = lv.short, fontSize = 9, fontWeight = "bold", color = LEVEL_COLOR[send] }))
  end
  if noctalia.getConfig("deck_label") then
    table.insert(kids, ui.column({ gap = 0, align = "start" }, {
      ui.label({ text = "DECK", fontSize = 9, fontWeight = "bold", color = pal.accent }),
      ui.label({ text = deckName, fontSize = 16, fontWeight = "bold", maxWidth = 142, maxLines = 1 }),
    }))
  elseif SHOW_SWATCH then
    table.insert(kids, swatch())
    -- the chip is the shelf's door: a small chevron says "this opens something"
    table.insert(kids, ui.glyph({ name = "chevron-down", size = 10, color = "on_surface_variant" }))
  else
    table.insert(kids, shelfHandle(short))
  end
  barWidget.render(ui.row({ gap = 5, align = "center" }, kids))
  local tips = {
    { "Shelf", "click: quick settings, media, power (SUPER+X)" },
    { "Send", lv.label },
    { "Deck", deckName },
  }
  if timer and timer.endsAt then
    local name = if (timer.label or "") ~= "" then string.upper(string.sub(timer.label, 1, 1)) .. string.sub(timer.label, 2) else "Timer"
    table.insert(tips, { name, "until " .. reminders.clock(math.floor(timer.endsAt / 1000)) })
  end
  if rec then table.insert(tips, { "Screen", "being recorded / shared" }) end
  if bailed then table.insert(tips, { "Bailed", "effects off - run: bro unbail" }) end
  barWidget.setTooltip(tips)
end

local function beat()
  if counting() then
    local _, wait = countdown()
    noctalia.setUpdateInterval(wait)
  else
    noctalia.setUpdateInterval(core.lookWait())
  end
end
noctalia.state.watch("send", function(v) send = core.normLevel(v); beat(); render() end)
noctalia.state.watch("rec", function(v) rec = v == true; render() end)
noctalia.state.watch("bailed", function(v) bailed = v == true; render() end)
noctalia.state.watch("hands", function(v) camera = v == true; render() end)
noctalia.state.watch("timer", function(v) timer = v; beat(); render() end)
noctalia.state.watch("covered", function(v)
  covered = (v or {})[barWidget.outputName() or ""] == true
  if timer then beat(); render() end
end)

function onConfigChanged() noctalia.setUpdateInterval(450) end
function update()
  beat()
  render()
end
render()
if timer then beat() end

function onClick() noctalia.togglePanel("hyprbro/topshelf:shelf") end

function onMiddleClick() noctalia.togglePanel("hyprbro/topshelf:customize") end
