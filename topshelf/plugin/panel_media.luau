--!nonstrict
-- Top Shelf media panel (replaces Noctalia's control-center media tab: the bar's media widget opens this).
-- Cover art in an octagon frame, title / artist / album, a progress track with the gem, transport buttons. Reads
-- noctalia.mediaPlayer() (the shell's active MPRIS player); controls via `noctalia msg media ...`. Ticks once a
-- second only while open and playing.
local core = require("./lib/core.luau")
local H = require("./lib/house.luau")
local sys = require("./lib/sys.luau")

local W = 356   -- panel width 384 - 2 x Noctalia's panel padding (14, Style::panelPadding)
local open = false
local render

local function mmss(ms)
  local s = math.max(0, math.floor((ms or 0) / 1000))
  return string.format("%d:%02d", s // 60, s % 60)
end

local function artPath(p)
  local u = p and p.artUrl or ""
  if string.sub(u, 1, 7) == "file://" then
    local f = string.gsub(string.sub(u, 8), "%%(%x%x)", function(h) return string.char(tonumber(h, 16)) end)
    if noctalia.fileExists(f) then return f end
  end
  return nil
end

render = function()
  if not open then return end
  local p = noctalia.mediaPlayer()
  local kids = { H.header("Media", p and (p.identity or "") or "nothing playing", W) }
  if p == nil then
    kids[#kids + 1] = H.card({ ui.row({ gap = 8, align = "center", justify = "center", height = 60 }, {
      ui.glyph({ name = "music-off", size = 18, color = "on_surface_variant" }),
      H.label("No player is running.", 11, "on_surface_variant", "medium"),
    }) })
    panel.render(H.stage(kids, { gap = 10, width = W }))
    return
  end
  local art = artPath(p)
  local playing = p.status == "Playing"
  kids[#kids + 1] = ui.row({ gap = 12, align = "center" }, {
    H.frame({ w = 96, h = 96, cut = 12, ew = 1.5, row = true, justify = "center", gap = 0,
      fill = core.alpha(H.pal.accent2, 0.18), edge = core.alpha(H.pal.accent2, 0.5), lead = H.pal.accent2, glow = 2.5,
      rainbow = playing and H.RAINBOW }, {
      if art then ui.image({ path = art, width = 70, height = 70, radius = 2, fit = "cover" })
        else ui.glyph({ name = "music", size = 30, color = H.pal.accent2 }),
    }),
    ui.column({ gap = 3, flexGrow = 1 }, {
      ui.label({ text = p.title or "", fontSize = 13, fontWeight = "heavy", color = "on_surface", maxLines = 2, maxWidth = W - 120 }),
      H.label(table.concat(p.artists or {}, ", "), 11, H.pal.accent, "bold", W - 120),
      H.label(p.album or "", 10, "on_surface_variant", "medium", W - 120),
    }),
  })
  local len = p.lengthMs or 0
  local frac = if len > 0 then math.clamp((p.positionMs or 0) / len, 0, 1) else 0
  kids[#kids + 1] = H.card({
    H.ledSlider(frac, 26, function(v)
      -- seek: Noctalia's IPC has none; playerctl when installed (the player name is the MPRIS bus name's tail)
      local name = string.match(p.busName or "", "^org%.mpris%.MediaPlayer2%.(.+)$")
      if len > 0 and name and noctalia.commandExists("playerctl") then
        sys.act({ "playerctl", "--player=" .. name, "position", tostring(math.floor(v * len / 1000)) })
      end
    end, { w = 9, h = 8, gap = 2, label = "position" }),
    ui.row({ gap = 6 }, {
      H.label(mmss(p.positionMs), 9.5, "on_surface_variant", "medium"), ui.spacer({ flexGrow = 1 }),
      H.label(if len > 0 then mmss(len) else "live", 9.5, "on_surface_variant", "medium"),
    }),
    ui.row({ gap = 10, justify = "center", align = "center" }, {
      H.iconButton("player-skip-back", function() sys.msg("media", "previous") end, false, "previous"),
      H.iconButton(if playing then "player-pause" else "player-play", function() sys.msg("media", "toggle") end, true, "play/pause"),
      H.iconButton("player-skip-forward", function() sys.msg("media", "next") end, false, "next"),
    }),
  }, { gap = 8 })
  panel.render(H.stage(kids, { gap = 10, width = W }))
end
H.bind(panel, function() render() end)

function onOpen()
  open = true
  H.opened()
  noctalia.setUpdateInterval(1000)
  render()
end
function onClose() open = false; noctalia.setUpdateInterval(3600000) end
function update()
  if not open then return end
  local p = noctalia.mediaPlayer()
  if p and p.status == "Playing" then render() end
end
function onFrameTick() if open then H.tick() end end
function onIpc(event, payload)
  if not H.TEST then return end
  if event == "press-all" then H.pressAll()
  elseif event == "press" then H.press(payload) elseif event == "hover" then H.hoverSim(payload) end
end
noctalia.setUpdateInterval(3600000)
