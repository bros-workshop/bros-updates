--!nonstrict
-- Pulse reads the local cache. Studio shows the signed release summary and preferences.
local core = require("./lib/core.luau")
local status

local function render(value)
  status = if type(value) == "table" and type(value.tag) == "string" then value else nil
  if not status then
    barWidget.render(ui.row({ gap = 0 }, {}))
    barWidget.setVisible(false)
    return
  end
  local title = "Update available: " .. status.tag
  local accent = core.palette().accent
  barWidget.render(ui.row({ gap = 4, align = "center" }, {
    ui.glyph({ name = "download", size = 13, color = accent }),
    ui.label({ text = status.tag, fontSize = 9, fontWeight = "bold", color = accent }),
  }))
  barWidget.setVisible(true)
  barWidget.setTooltip({ { title, status.summary or "" }, { "Click", "Open Updates in BrOS Studio" } })
end

noctalia.state.watch("update.badge", render)
render(noctalia.state.get("update.badge"))

local function terminalCheck(bro)
  if noctalia.commandExists("kitty") then
    return { "kitty", "--hold", bro, "update", "check" }
  elseif noctalia.commandExists("alacritty") then
    return { "alacritty", "--hold", "-e", bro, "update", "check" }
  elseif noctalia.commandExists("foot") then
    return { "foot", "--hold", bro, "update", "check" }
  elseif noctalia.commandExists("xdg-terminal-exec") then
    return { "xdg-terminal-exec", bro, "update", "check" }
  end
  return nil
end

function onClick()
  if not status then return end
  local bro = (noctalia.getenv("HOME") or "") .. "/.local/bin/bro"
  if not noctalia.fileExists(bro) then bro = "bro" end
  local fallback = terminalCheck(bro)
  -- Detach from Noctalia's captured subprocess timeout, including the fallback.
  local argv = { "sh", "-c", 'bro=$1; shift; "$bro" studio updates || { [ "$#" -gt 0 ] && exec "$@"; }', "topshelf-updates", bro }
  for _, arg in ipairs(fallback or {}) do table.insert(argv, arg) end
  if not noctalia.runAsync(argv) and fallback then noctalia.runAsync(fallback) end
end

function onMiddleClick() noctalia.togglePanel("hyprbro/topshelf:customize") end
