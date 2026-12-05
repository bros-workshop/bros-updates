--!nonstrict
local H = require("./lib/house.luau")
local control = require("./lib/send_control.luau")
local pal = H.pal
local W = 384
local open, prediction, message = false, nil, nil
local revision = 0
local render

local function refresh()
  revision += 1
  local current = revision
  prediction, message = nil, "Reading charger, games and power rules…"
  local started = noctalia.runAsync(control.command("predict"), H.guarded("auto prediction", function(result)
    if not open or current ~= revision then return end
    local data = if result.exitCode == 0 then noctalia.json.decode(result.stdout) else nil
    if type(data) == "table" and data.level ~= "auto" and control.LEVELS[data.level] then
      prediction = data
    else
      message = "Automatic choice unavailable"
    end
    render()
  end))
  if not started then message = "Automatic choice unavailable" end
end

render = function()
  if not open then return end
  local status = noctalia.state.get("send-control-status") or { choice = "auto" }
  local busy = noctalia.state.get("send-control-busy")
  local active = control.LEVELS[status.level]
  local sub = ""
  if active then
    sub = if status.choice == "auto" then "Riding Auto · " .. active.label .. " now" else "Riding " .. active.label
  end
  local rows = {}
  for _, key in ipairs(control.ORDER) do
    local mode = control.LEVELS[key]
    local selected = status.choice == key
    local title = mode.label
    local detail = mode.effect
    if key == "auto" then
      if prediction then
        title ..= "  →  " .. control.LEVELS[prediction.level].label
        detail = table.concat(prediction.reasons or {}, " · ")
      else
        detail = message
      end
    end
    local mark = if busy == key then "APPLYING…" elseif selected then "CURRENT" else ""
    rows[#rows + 1] = H.listRow(mode.label, selected, {
      ui.glyph({ name = mode.icon, color = pal[mode.color], size = 18 }),
      ui.column({ gap = 2 }, {
        H.label(title, 13, "on_surface", "bold", W - 60),
        ui.label({ text = detail or "", fontSize = 10.5, color = "on_surface_variant", maxWidth = W - 115, maxLines = 2 }),
      }),
      ui.spacer({ flexGrow = 1 }),
      H.label(mark, 8, pal[mode.color], "heavy"),
    }, function()
      if busy or selected then return end
      noctalia.state.set("send-control-request", { choice = key, at = noctalia.nowMs() })
    end, if key == "auto" then 52 else 46, pal[mode.color])
  end
  local statusLine = noctalia.state.get("send-control-error") or "Middle-click or scroll the battery to cycle."
  panel.render(H.stage({
    H.header("Send", sub, W),
    H.card(rows, { gap = 2 }),
    H.label(statusLine, 10, "on_surface_variant", "medium", W),
  }, { width = W }))
end

H.bind(panel, render)
noctalia.state.watch("send-control-status", H.guarded("status", render))
noctalia.state.watch("send-control-busy", H.guarded("busy", render))
noctalia.state.watch("send-control-error", H.guarded("error", render))
noctalia.state.watch("power", H.guarded("power", function()
  if open then refresh(); render() end
end))

function onOpen()
  H.guard("open", function()
    open = true
    H.opened()
    refresh()
    render()
  end)
end

function onClose()
  open = false
  revision += 1
end

function onFrameTick()
  if open then H.tick() end
end

function onIpc(event, payload)
  if not H.TEST then return end
  if event == "press" then H.press(payload) end
  if event == "timing" then noctalia.log("topshelf send timings " .. noctalia.json.encode(H.timing)) end
end
