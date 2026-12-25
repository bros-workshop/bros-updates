--!nonstrict
-- Drawing a tree is not proof it reached the screen. Only Qoopa's frame
-- callback may acknowledge a challenge, never an IPC or update callback.
local runtime = noctalia.getenv("XDG_RUNTIME_DIR") .. "/bro-hey-bro-"
local test = noctalia.getenv("TOPSHELF_TESTBED") == "1"
local output = barWidget.outputName()
local challenge, fixture, interval, shown, spoken
local mic = noctalia.state.get("audio.mic") or {}
local function eligible()
  return output and output ~= "" and output == noctalia.focusedOutputName()
    and not (noctalia.state.get("covered") or {})[output] and mic.mute == false
end

-- The person's own wake phrase from Big Bro's settings. Read once per listening token:
-- saving a new phrase restarts the detector, which brings a new token.
local function phrase()
  local base = noctalia.getenv("HYPRBRO_CONFIG")
  if not base or base == "" then
    local config = noctalia.getenv("XDG_CONFIG_HOME")
    if not config or config == "" then config = noctalia.getenv("HOME") .. "/.config" end
    base = config .. "/hyprbro"
  end
  local ok, data = pcall(noctalia.json.decode, noctalia.readFile(base .. "/bigbro.json") or "")
  if ok and type(data) == "table" and type(data.wake_phrase) == "string" and data.wake_phrase ~= "" then
    return data.wake_phrase
  end
  return "Hey Bro"
end

local function refresh()
  local token = nil
  if eligible() then
    local request = noctalia.readFile(runtime .. "request") or ""
    local id, stamp = string.match(request, "^(%x+) (%d+)$")
    if id and math.abs(noctalia.nowMs() - tonumber(stamp)) < 800 then token = id end
  end
  local lit = token ~= nil or fixture == "phrase"
  if lit and (token == nil or token ~= challenge) then spoken = phrase() end
  challenge = token
  local muted = mic.mute ~= false
  local tip = if lit then "Listening for “" .. spoken .. "”" elseif mic.error then mic.error
    elseif muted then "Microphone off" else "Microphone on"
  local look = (if muted then "off " else "on ") .. (if lit then "lit " else "") .. tip
  -- The dot stays lit all day. Send the picture only when it changes.
  if look ~= shown then
    shown = look
    local kids = { ui.glyph({ name = if muted then "microphone-off" else "microphone", size = 16 }) }
    if lit then
      table.insert(kids, ui.box({ width = 6, height = 6, radius = 3, translateX = -6, translateY = -5,
        fill = "primary" }))
    end
    barWidget.render(ui.row({ width = 16, height = 16, align = "center", gap = 0 }, kids))
    barWidget.setTooltip(tip)
  end
  if token and barWidget.requestPresentation then barWidget.requestPresentation(token) end
  local delay = if token then 150 else 3600000
  if delay ~= interval then
    interval = delay
    noctalia.setUpdateInterval(delay)
  end
end

local function confirm(token, screen)
  if challenge == token and screen == output and eligible() then
    noctalia.writeFile(runtime .. "frame", string.format("%s %.0f %s", token, noctalia.nowMs(), screen))
  end
end

function onPresented(token, screen)
  if barWidget.requestPresentation then confirm(token, screen) end
end

function update()
  -- 5.6 compatibility: only a later scheduled update may confirm a tree
  -- already submitted by this placement. IPC and state events never confirm.
  local previous = challenge
  refresh()
  if previous and not barWidget.requestPresentation then confirm(previous, output) end
end
function onIpc(event, payload)
  if test and event == "fixture" then
    fixture = payload
    mic = { mute = payload == "off" }
  end
  refresh()
end
function onClick() noctalia.togglePanel("hyprbro/topshelf:microphone") end
function onRightClick()
  local bro = noctalia.getenv("HOME") .. "/.local/bin/bro"
  noctalia.runAsync({ if noctalia.fileExists(bro) then bro else "bro", "studio", "bigbro" })
end
function onMiddleClick() noctalia.togglePanel("hyprbro/topshelf:customize") end
-- A state event carries no focused output, so eligible() would always say no and
-- drop the dot the moment recording starts. Let the next update() look instead.
local function soon()
  if interval ~= 50 then
    interval = 50
    noctalia.setUpdateInterval(50)
  end
end
noctalia.state.watch("audio.mic", function(value) mic = value or {}; soon() end)
noctalia.state.watch("covered", soon)
refresh()
