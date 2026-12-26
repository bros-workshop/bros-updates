--!nonstrict
-- What came due: one card each in the corner across from the notices, until somebody answers. Pulse reads the list,
-- shows this layer while something is due and takes it away after the last answer. Over a full-screen game or film it
-- is one small line at the edge that takes no clicks, and the card comes when the person is back at the desktop.
local core = require("./lib/core.luau")
local H = require("./lib/house.luau")
local R = require("./lib/reminders.luau")

local W = 348
local MOST = 3
local due = noctalia.state.get("reminders.due") or {}
local edge = noctalia.state.get("reminders.edge") == true
local sent = {}     -- answered here; the list follows a moment later
local render

local function answer(verb, item)
  sent[item.id] = true
  render()
  noctalia.runAsync(R.command(verb, item.id), function(r)
    if r.exitCode ~= 0 then sent[item.id] = nil; render() end     -- it is still there to answer
  end)
end

local function plate(look, color)
  return H.frame({ w = 42, h = 42, cut = 9, ew = 1, row = true, justify = "center", align = "center", gap = 0,
    fill = core.alpha(color, 0.16), edge = core.alpha(color, 0.55), lead = color, glow = 2 }, {
    ui.glyph({ name = look.glyph, size = 21, color = color }) })
end

local function card(item, more)
  local look = R.card(item, os.time())
  local color = H.pal[look.color] or H.pal.accent
  local buttons = {
    H.action("check", "Done", function() answer("@done", item) end, H.pal.good, nil, "done " .. item.id),
    H.action("clock", "In 10 minutes", function() answer("@soon", item) end, nil, nil, "soon " .. item.id),
  }
  if item.kind == "reminder" then
    buttons[3] = H.action("sunrise", "Tomorrow", function() answer("@tomorrow", item) end, H.pal.accent2, nil, "tomorrow " .. item.id)
  end
  return H.frame({ key = "due-" .. item.id, w = W, cut = 13, cuts = { tl = true, br = true }, ew = 1, padH = 4, padV = 5, gap = 11,
    fill = "surface/0.97", edge = "outline_variant/0.55", lead = color, rainbow = H.RAINBOW, glow = 2.5 }, {
    ui.row({ gap = 12, align = "center" }, {
      plate(look, color),
      ui.column({ gap = 2, flexGrow = 1 }, {
        ui.label({ text = look.line, fontSize = 10, fontWeight = "bold", color = color, maxLines = 1, maxWidth = W - 96 }),
        ui.label({ text = look.title, fontSize = 16, fontWeight = "heavy", color = "on_surface", maxLines = 2, maxWidth = W - 96 }),
      }),
    }),
    ui.row({ gap = 7, align = "center" }, buttons),
    if more > 0 then H.label(more .. (if more == 1 then " more is" else " more are") .. " on the calendar.", 10, "on_surface_variant", "medium") else nil,
  })
end

local function line(item)
  local look = R.card(item, os.time())
  local color = H.pal[look.color] or H.pal.accent
  return H.frame({ h = 32, cut = 8, cuts = { tl = true, bl = true }, ew = 1, padH = 6, row = true, gap = 8, fill = "surface/0.82",
    edge = "outline_variant/0.4", lead = color, glow = 1.5 }, {
    ui.glyph({ name = look.glyph, size = 14, color = color }),
    H.label(look.title, 11, "on_surface", "bold", 230),
  })
end

render = function()
  local open = {}
  for _, item in ipairs(due) do if not sent[item.id] then open[#open + 1] = item end end
  if edge then
    layer.render(ui.row({ paddingV = 4 }, { if open[1] then line(open[1]) else nil }))
    return
  end
  local cards = {}
  for i = 1, math.min(#open, MOST) do cards[i] = card(open[i], if i == MOST then #open - MOST else 0) end
  layer.render(ui.column({ padding = 14 }, { H.stage(cards, { gap = 10, width = W }) }))
end
H.bind(layer, function() render() end)

noctalia.state.watch("reminders.due", function(v)
  due = v or {}
  local still = {}
  for _, item in ipairs(due) do still[item.id] = sent[item.id] end
  sent = still
  render()
end)
noctalia.state.watch("reminders.edge", function(v) edge = v == true; H.opened(); render() end)

function onFrameTick() H.tick() end
function onIpc(event, payload)
  if H.TEST and event == "press" then H.press(payload) end
end
H.opened()
render()
