--!nonstrict
-- Top Shelf chip: HyprBro state at a glance - Send level glyph, deck swatch, REC dot, BAILED pill.
-- Purely event-driven: renders on load and when the pulse service publishes a change. No timer.
local core = require("./lib/core.luau")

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

local LEVEL_COLOR = {
  ["full-send"] = pal.accent2,
  ["chill"] = pal.good,
  ["locked-in"] = pal.warn,
}

local function swatch()
  local kids = {}
  local n = math.min(#pal.rainbow, 8)
  for i = 1, n do
    kids[i] = ui.box({ width = 3, height = 10, radius = 1.5, fill = pal.rainbow[i], softness = 1.3 })
  end
  return ui.row({ gap = 1.5, align = "center" }, kids)
end

local function render()
  local lv = core.LEVELS[send]
  local kids = {}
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
  end
  if SHOW_SEND or SHOW_LEVEL then
    table.insert(kids, ui.glyph({ name = lv.glyph, size = 14, color = LEVEL_COLOR[send] or pal.accent }))
  end
  if SHOW_LEVEL then
    table.insert(kids, ui.label({ text = lv.short, fontSize = 9, fontWeight = "bold", color = LEVEL_COLOR[send] }))
  end
  if SHOW_SWATCH then table.insert(kids, swatch()) end
  if #kids == 0 then kids = { swatch() } end
  -- the chip is the shelf's door: a small chevron says "this opens something"
  table.insert(kids, ui.glyph({ name = "chevron-down", size = 10, color = "on_surface_variant" }))
  barWidget.render(ui.row({ gap = 5, align = "center" }, kids))
  local tips = {
    { "Shelf", "click: quick settings, media, power (SUPER+X)" },
    { "Send", lv.label },
    { "Deck", deckName },
  }
  if rec then table.insert(tips, { "Screen", "being recorded / shared" }) end
  if bailed then table.insert(tips, { "Bailed", "effects off - run: bro unbail" }) end
  barWidget.setTooltip(tips)
end

noctalia.state.watch("send", function(v) send = core.normLevel(v); render() end)
noctalia.state.watch("rec", function(v) rec = v == true; render() end)
noctalia.state.watch("bailed", function(v) bailed = v == true; render() end)
noctalia.state.watch("timer", function(v) timer = v; render() end)

render()

function onClick() noctalia.togglePanel("hyprbro/topshelf:shelf") end

function onMiddleClick() noctalia.togglePanel("hyprbro/topshelf:customize") end
