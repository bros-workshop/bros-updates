--!nonstrict
-- Top Shelf volume capsule (the bar's way into the Mixer): speaker | level | chevron, outlined as one unit.
--   click: the Mixer (apps first: "Firefox at 80%, the game at 50%")   chevron: Details (every device, every move)
--   right click: mute or unmute the default output                     wheel: 5 points a step
-- Every change goes through `bro mixer ... --json`, the same operation as the panel and the spoken sentences, and the
-- capsule repaints from the mixer's verified reply. A step up stops at 100 unless the output is already above it
-- (mixer.py's next_level). The live level comes from Pulse's `pactl subscribe` stream (asked for through the plugin
-- state "audio.volume.want", so it runs even when the island's volume card is off) plus one `wpctl get-volume` read at
-- load. Idle cost: nothing (no process of its own); one small repaint per volume change.
local core = require("./lib/core.luau")
local house = require("./lib/house.luau")
local sys = require("./lib/sys.luau")

local pal = core.palette()
local cur = { v = nil, muted = false }
local busy, queued = false, 0      -- wheel steps that arrived while a change was in flight (sent as one)
local problem = nil                -- the mixer's own words for the last change that did not happen
local problemAt = 0
local render

local function broPath()
  local bro = (noctalia.getenv("HOME") or "") .. "/.local/bin/bro"
  return if noctalia.fileExists(bro) then bro else "bro"
end

local function set(v, muted)
  if v == nil then return end
  muted = muted == true
  if cur.v ~= v or cur.muted ~= muted then
    cur.v, cur.muted = v, muted
    render()
  end
end

-- the mixer's --json reply; in the test bed (TOPSHELF_TESTBED=1) sys.act only logs, so an empty reply is "logged"
local function mixer(words, done)
  local argv = { broPath(), "mixer" }
  for _, w in ipairs(words) do argv[#argv + 1] = w end
  argv[#argv + 1] = "--json"
  busy = true
  local started = sys.act(argv, function(r)
    busy = false
    local out = noctalia.string.trim(r.stdout or "")
    local ok, data = pcall(noctalia.json.decode, out)
    if not ok or type(data) ~= "table" then data = nil end
    local good = (r.exitCode or 0) == 0 and data ~= nil and data.ok ~= false
    if sys.TEST and out == "" and (r.exitCode or 0) == 0 then good, data = true, {} end
    if good then
      problem = nil
    else
      problem = (data and (data.error or data.message)) or noctalia.string.trim(r.stderr or "")
      if problem == "" then problem = "The audio service did not answer." end
      problemAt = noctalia.nowMs()
    end
    done(good, data or {})
    render()
  end)
  if started == false then busy = false end
end

local function step(n)            -- n > 0 louder, in wheel steps of 5 points
  if n == 0 then return end
  if busy then queued += n; return end
  mixer({ "volume", "default", if n > 0 then "up" else "down", tostring(5 * math.abs(n)) }, function(good, data)
    if good and tonumber(data.level) then set(tonumber(data.level) / 100, cur.muted) end
    local more = queued
    queued = 0
    if more ~= 0 then step(more) end
  end)
end

local function openMixer(mode)
  -- togglePanel takes no context: the panel's onOpen reads this request (fresh for 1.5 s) and clears it
  if mode then noctalia.state.set("audio.open", { mode = mode, at = noctalia.nowMs() }) end
  noctalia.togglePanel("hyprbro/topshelf:audio")
end

render = function()
  local v, muted = cur.v, cur.muted
  local shown = if v == nil then "–" else tostring(math.round(v * 100))
  local text = if muted then "off · " .. shown elseif v == nil then "–" else shown .. "%"
  local dim = "on_surface_variant/0.7"
  local warn = problem ~= nil and noctalia.nowMs() - problemAt < 8000
  local content = {
    ui.glyph({ name = if muted then "volume-off" else "volume", size = 14, color = if muted then dim else "on_surface" }),
    ui.row({ width = 40, justify = "end" }, { ui.label({ text = text, fontSize = 11, fontWeight = "medium",
      color = if muted then dim else "on_surface" }) }),
    ui.box({ width = 1, height = 14, fill = "on_surface_variant/0.55" }),
    -- its own roomy hit area: the capsule's height, 22 units wide
    ui.row({ width = 22, height = 22, align = "center", justify = "center", onClick = function() openMixer("details") end }, {
      ui.glyph({ name = "chevron-down", size = 13, color = "on_surface" }) }),
  }
  barWidget.render(house.pill({ tint = if warn then pal.warn else pal.accent, cut = 5, h = 24, row = true, gap = 5, padH = 3, align = "center", justify = "center",
    edge = if warn then pal.warn else "on_surface_variant/0.7", ew = 1 }, content))
  local tips = {
    { "Volume", (if v == nil then "unknown" else shown .. "%") .. (if muted then " (muted)" else "") },
    { "Click", "Mixer" },
    { "Chevron", "Details" },
    { "Right click", if muted then "unmute" else "mute" },
    { "Scroll", "louder or quieter" },
  }
  if warn then table.insert(tips, 1, { "Not done", problem }) end
  barWidget.setTooltip(tips)
end

noctalia.runAsync({ "wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@" }, function(r)
  if (r.exitCode or 0) ~= 0 then return end
  set(tonumber(string.match(r.stdout or "", "Volume:%s*([%d%.]+)")), string.find(r.stdout or "", "MUTED", 1, true) ~= nil)
end)
noctalia.state.watch("audio.volume", function(t) if type(t) == "table" then set(t.v, t.muted) end end)
local t0 = noctalia.state.get("audio.volume")
if type(t0) == "table" then set(t0.v, t0.muted) end
noctalia.state.set("audio.volume.want", true)
function onConfigChanged() noctalia.setUpdateInterval(450) end
function update()
  noctalia.setUpdateInterval(core.lookWait())
  render()
end
render()

function onClick() openMixer(nil) end
function onRightClick()
  mixer({ "mute", "default", "toggle" }, function(good, data)
    if good and data.mute ~= nil then set(cur.v, data.mute == true) end
  end)
end
function onScroll(axis, steps)
  if axis ~= "vertical" then return end
  step(-math.round(steps))        -- the host reports a wheel-up as a negative step
end
function onMiddleClick() noctalia.togglePanel("hyprbro/topshelf:customize") end
