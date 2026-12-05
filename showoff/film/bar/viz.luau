--!nonstrict
-- Show Off film copy of Top Shelf's viz widget (topshelf/plugin/viz.luau). bar.py lays it over the SANDBOX copy of
-- the plugin only; nothing plays on the stage, so instead of Noctalia's analyzer (it has no onAudioSpectrum here)
-- the film rig sends the score's precomputed levels over IPC:
--   noctalia msg plugin hyprbro/topshelf:viz all levels 0.1,0.8,...   (any band count)
-- Same cells, colors, rows and send rule as the original; added: IPC input and resampling to this widget's bands.
local core = require("./lib/core.luau")

local BANDS = math.clamp(core.num(noctalia.getConfig("audio_spectrum_bands"), 10), 4, 32)
local ROWS = 4
local pal = core.palette()
local cols = core.segmentColors(pal, BANDS, "deck")
local send = core.normLevel(noctalia.state.get("send"))
local static = false
local lastKey = nil

local function strip(levels)
  local columns = {}
  for i = 1, BANDS do
    local lit = levels and levels[i] or 0
    local cells = {}
    for r = ROWS, 1, -1 do
      cells[#cells + 1] = ui.box({ width = 3, height = 3, radius = 1,
        fill = if r <= lit then cols[i] else core.alpha(cols[i], 0.10), softness = if r <= lit then 1.4 else 1 })
    end
    columns[i] = ui.column({ gap = 1 }, cells)
  end
  barWidget.render(ui.row({ gap = 1.5, align = "center" }, columns))
end

local function rest()
  if not static then
    strip(nil)
    static = true
    lastKey = nil
  end
end

local function feed(csv)
  if send ~= "full-send" then return rest() end
  local input = {}
  for token in string.gmatch(csv or "", "[^,]+") do
    input[#input + 1] = math.clamp(tonumber(token) or 0, 0, 1)
  end
  local n = #input
  if n == 0 then return rest() end
  local levels, key = {}, {}
  for i = 1, BANDS do
    -- each output band is the loudest of the input bands it covers, so beats survive the downsample
    local a = math.floor((i - 1) * n / BANDS) + 1
    local b = math.max(a, math.floor(i * n / BANDS))
    local v = 0
    for j = a, math.min(b, n) do v = math.max(v, input[j]) end
    levels[i] = math.clamp(math.round(v * ROWS), 0, ROWS)
    key[i] = tostring(levels[i])
  end
  local k = table.concat(key)
  if k == lastKey then return end
  lastKey = k
  static = false
  strip(levels)
end

function onIpc(event, payload)
  if event == "levels" then feed(payload) elseif event == "rest" then rest() end
end

noctalia.state.watch("send", function(v)
  send = core.normLevel(v)
  if send ~= "full-send" then static = false; rest() end
end)

barWidget.setTooltip("spectrum (film feed)")
rest()
