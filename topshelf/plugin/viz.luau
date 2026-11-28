--!nonstrict
-- Top Shelf viz (opt-in): a small LED spectrum fed by Noctalia's own PipeWire analyzer.
--
-- Does it animate when nothing plays? No. Noctalia's analyzer goes idle after 1 s of silent frames and then stops
-- calling onAudioSpectrum at all (pipewire_spectrum.cpp: idle -> no FFT ticks). On the first idle report this widget
-- draws one static, dim strip (same size, so nothing on the bar moves) and does nothing until sound returns: zero
-- redraws while silent. While audio plays it redraws at most `fps` times a second (default 15), full-send only;
-- in chill/locked-in it shows the static strip. Noctalia keeps a monitor capture stream open while this widget is
-- placed, so the generator only places it when `viz = true` and Send is full-send.
local core = require("./lib/core.luau")

local FPS = math.clamp(core.num(noctalia.getConfig("fps"), 15), 5, 30)
local BANDS = math.clamp(core.num(noctalia.getConfig("audio_spectrum_bands"), 10), 4, 32)
local ROWS = 4
local pal = core.palette()
local cols = core.segmentColors(pal, BANDS, "deck")
local send = core.normLevel(noctalia.state.get("send"))
local lastMs = 0
local static = false

local renders = 0
local TESTBED = noctalia.getenv("TOPSHELF_TESTBED") == "1"
local function strip(levels)
  renders += 1
  if TESTBED and (renders <= 3 or renders % 50 == 0) then noctalia.log("topshelf viz render #" .. renders .. (if levels then "" else " (still)")) end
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
  end
end

function onAudioSpectrum(csv, state)
  if send ~= "full-send" then return rest() end
  if string.sub(state or "0", 1, 1) ~= "1" then return rest() end
  local now = noctalia.nowMs()
  if now - lastMs < 1000 / FPS then return end
  lastMs = now
  local levels, i = {}, 0
  for token in string.gmatch(csv or "", "[^,]+") do
    i += 1
    if i > BANDS then break end
    levels[i] = math.clamp(math.round(math.clamp(tonumber(token) or 0, 0, 1) * ROWS), 0, ROWS)
  end
  static = false
  strip(levels)
end

noctalia.state.watch("send", function(v)
  send = core.normLevel(v)
  if send ~= "full-send" then static = false; rest() end
end)

barWidget.setTooltip("spectrum (full-send only; still when silent)")
rest()

function onMiddleClick() noctalia.togglePanel("hyprbro/topshelf:customize") end
