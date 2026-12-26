--!nonstrict
-- Top Shelf clock: the clock as somebody typed it (Toggles, Clock), on one line or two (Studio, Top Shelf).
-- tools/gen-noctalia.py gives it what to write. A bar nobody changed keeps the shell's own clock.
local clock = require("./lib/clocktext.luau")
local face = require("./lib/clockface.luau")

local TOP, HALF, UNDER = noctalia.getConfig("top") or {}, noctalia.getConfig("half") or {}, noctalia.getConfig("under") or {}
local STACK = noctalia.getConfig("style") == "two-lines"
local CENTER = noctalia.getConfig("center_ink") == true
local FULL = noctalia.getConfig("full") or {}
local MARK = noctalia.getConfig("mark") or 22
local DOT = noctalia.getConfig("dot") == true and (noctalia.getConfig("accent") or "#38d9de")      -- a dot for PM
local FAMILY = if (noctalia.getConfig("family") or "") ~= "" then noctalia.getConfig("family") else nil
local LOOK = { size = noctalia.getConfig("pixels") or 14 }
local SECONDS = clock.seconds(TOP) or clock.seconds(UNDER)
local born = noctalia.nowMs()
local shown

local function refresh()
  local young = DOT and noctalia.nowMs() - born < 440      -- core.lookWait says why
  noctalia.setUpdateInterval(if young then 450 else clock.wait(SECONDS, noctalia.nowMs()))
  local at = math.floor(noctalia.nowMs() / 1000)
  local function format(code) return noctalia.formatTime(code, at) end
  local top, half, under = clock.text(TOP, format, true), clock.text(HALF, format), clock.text(UNDER, format)
  local dot = DOT and clock.dot(DOT, format, noctalia.getColor("surface"), noctalia.getColor("secondary"))
  local now = table.concat({ top, half, under, dot or "" }, "\n")
  if now == shown then return end
  shown = now
  barWidget.render(ui.row({ paddingH = 2, align = "center" }, { if STACK then face.stack(top, half, under, MARK, FAMILY, dot, CENTER) else face.line(top, LOOK) }))
  barWidget.setTooltip(clock.text(FULL, format))
end

function update() refresh() end
if DOT then
  noctalia.getSetting("theme")      -- a change of look comes to onConfigChanged, and the dot can need another color
  function onConfigChanged() noctalia.setUpdateInterval(450) end
end
function onClick() noctalia.togglePanel("hyprbro/topshelf:calendar") end
function onMiddleClick() noctalia.togglePanel("hyprbro/topshelf:customize") end

-- the clock was set, or the computer slept
noctalia.state.watch("clock.moved", refresh)
refresh()
