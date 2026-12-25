--!nonstrict
-- Top Shelf power: the power button, colored by the Send level.
--   full-send  bright accent glyph in a soft neon halo (fill + bright edge)
--   chill      dim glyph, no halo
--   locked-in  amber glyph, thin edge, no glow (game time: quiet but distinct)
--   bailed     red edge (effects are off)
-- Event-driven: renders on load and when the pulse service publishes `send` / `bailed` (Send's hook -> IPC). No timer.
-- Left click: HyprBro's power menu (`bro peace`, Peace Out) when it exists, else Noctalia's session panel.
-- Right click: the same.
local core = require("./lib/core.luau")

local pal = core.palette()
local send = core.normLevel(noctalia.state.get("send"))
local bailed = noctalia.state.get("bailed") == true

local function render()
  local glyphColor, fill, border = pal.accent2, nil, nil
  if bailed then
    glyphColor, fill, border = pal.bad, core.alpha(pal.bad, 0.12), core.alpha(pal.bad, 0.7)
  elseif send == "full-send" then
    glyphColor, fill, border = if core.darkText() then pal.accent2 else core.mix(pal.accent2, "#ffffff", 0.25), core.alpha(pal.accent2, 0.22), core.alpha(pal.accent2, 0.85)
  elseif send == "chill" then
    glyphColor = "on_surface_variant/0.55"
  else -- locked-in
    glyphColor, border = pal.warn, core.alpha(pal.warn, 0.45)
  end
  local glyph = ui.glyph({ name = "power", size = 14, color = glyphColor })
  local node
  if ui.glassRow and noctalia.getConfig("glass_pills") then
    local tint = if bailed then pal.bad elseif send == "locked-in" then pal.warn else pal.accent2
    node = ui.glassRow({ width = 24, height = 24, radius = 12, fill = core.glassFill(), border = tint,
      borderWidth = 1, align = "center", justify = "center" }, { glyph })
  elseif send == "full-send" and not bailed then
    -- neon halo without overlap tricks: a faint outer disc around a bright-edged ring
    node = ui.row({ width = 24, height = 24, radius = 12, fill = core.alpha(pal.accent2, 0.10),
      border = core.alpha(pal.accent2, 0.22), borderWidth = 1, align = "center", justify = "center" }, {
      ui.row({ width = 18, height = 18, radius = 9, fill = fill, border = border, borderWidth = 1,
        align = "center", justify = "center" }, { glyph }),
    })
  else
    node = ui.row({ width = 24, height = 24, align = "center", justify = "center" }, {
      ui.row({ width = 18, height = 18, radius = 9, fill = fill, border = border, borderWidth = if border then 1 else 0,
        align = "center", justify = "center" }, { glyph }),
    })
  end
  barWidget.render(node)
  local lv = core.LEVELS[send]
  barWidget.setTooltip({ { "Power", "click: power menu" }, { "Send", if bailed then "BAILED" else lv.label } })
end

-- `bro peace` is probed once at load (not per click: `bro help` costs ~100 ms), and clicks within 1.5 s of a launch
-- are ignored so Peace Out can never be started twice (a second instance would capture the first one's surfaces)
local peaceBin = nil
noctalia.runAsync({ "sh", "-c",
  'b=$(command -v bro || echo "$HOME/.local/bin/bro"); [ -x "$b" ] && "$b" help 2>/dev/null | grep -qw peace && printf %s "$b"' },
  function(r) if r.exitCode == 0 and r.stdout and r.stdout ~= "" then peaceBin = r.stdout end end)
local lastLaunch = -1e9

function onClick()
  local t = noctalia.nowMs()
  if t - lastLaunch < 1500 then return end
  lastLaunch = t
  if noctalia.getenv("TOPSHELF_TESTBED") == "1" then noctalia.log("topshelf power click -> " .. (peaceBin or "session panel")) end
  if peaceBin then
    noctalia.runAsync({ peaceBin, "peace" })
  else
    noctalia.runAsync({ "noctalia", "msg", "panel-toggle", "session" })
  end
end

-- test bed only: the headless bed has no pointer, so `noctalia msg plugin hyprbro/topshelf:power all click` stands in
function onIpc(event)
  if event == "click" and noctalia.getenv("TOPSHELF_TESTBED") == "1" then onClick() end
end

-- right click: the same (no path leads back to Noctalia's stock session panel while Peace Out exists)
function onRightClick()
  lastLaunch = -1e9
  onClick()
end

noctalia.state.watch("send", function(v) send = core.normLevel(v); render() end)
noctalia.state.watch("bailed", function(v) bailed = v == true; render() end)
function onConfigChanged() noctalia.setUpdateInterval(450) end
function update()
  noctalia.setUpdateInterval(core.lookWait())
  render()
end
render()

function onMiddleClick() noctalia.togglePanel("hyprbro/topshelf:customize") end
