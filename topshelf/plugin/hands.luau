--!nonstrict
-- The sign that a camera is on for High Five. Its helper (highfive/helper/main.cpp) opens no camera before this is on
-- screen and closes it when this goes, so only a frame that reached the screen may answer (as in heybro.luau).
-- There is nothing here while the camera is off. One press turns it off.
local runtime = noctalia.getenv("XDG_RUNTIME_DIR") .. "/bro-hands-"
local output = barWidget.outputName()
local FOR = {
  stop = { "Camera on", "Show an open palm and Big Bro stops talking" },
  turn = { "Camera on", "Turn the cube by hand" },
}
local word, what, shown, interval

local function uncovered()
  return output and output ~= "" and output == noctalia.focusedOutputName()
    and not (noctalia.state.get("covered") or {})[output]
end

local function refresh()
  local request = noctalia.readFile(runtime .. "request") or ""
  local id, stamp, use = string.match(request, "^(%x+) (%d+) (%a+)$")
  local on = id and FOR[use] and math.abs(noctalia.nowMs() - tonumber(stamp)) < 800
  word = if on then id else nil
  what = if on then use else nil
  if what ~= shown then
    shown = what
    if what then
      barWidget.render(ui.row({ height = 20, paddingH = 8, gap = 5, align = "center", radius = 10, fill = "primary" }, {
        ui.glyph({ name = "camera", size = 13, color = "on_primary" }),
        ui.label({ text = "Camera", fontSize = 10, fontWeight = "bold", color = "on_primary" }),
      }))
      barWidget.setTooltip({ FOR[what], { "Click", "Turn it off" } })
    else
      barWidget.render(ui.row({ gap = 0 }, {}))
    end
    barWidget.setVisible(what ~= nil)
    noctalia.state.set("hands", what ~= nil)   -- chip.luau makes room
  end
  if word and uncovered() then barWidget.requestPresentation(word) end
  local delay = if word then 150 else 3600000
  if delay ~= interval then
    interval = delay
    noctalia.setUpdateInterval(delay)
  end
end

function onPresented(token, screen)
  if token == word and screen == output and uncovered() then
    noctalia.writeFile(runtime .. "frame", string.format("%s %.0f %s", token, noctalia.nowMs(), screen))
  end
end

function update() refresh() end
function onIpc() refresh() end
function onClick() if word then noctalia.writeFile(runtime .. "off", "1") end end
function onRightClick()
  local bro = noctalia.getenv("HOME") .. "/.local/bin/bro"
  noctalia.runAsync({ if noctalia.fileExists(bro) then bro else "bro", "studio", "highfive" })
end
function onMiddleClick() noctalia.togglePanel("hyprbro/topshelf:customize") end
refresh()
