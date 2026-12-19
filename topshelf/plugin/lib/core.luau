--!nonstrict
-- Shared helpers for every Top Shelf entry: deck colors, LED rendering, formatting, Send policy.
local M = {}

-- ------------------------------------------------------------------------------------------ colors
local function parseHex(hex)
  if type(hex) ~= "string" then return nil end
  local h = string.match(hex, "^#?(%x%x%x%x%x%x)")
  if not h then return nil end
  return tonumber(string.sub(h, 1, 2), 16), tonumber(string.sub(h, 3, 4), 16), tonumber(string.sub(h, 5, 6), 16)
end
M.parseHex = parseHex

local function toHex(r, g, b, a)
  local s = string.format("#%02x%02x%02x", math.clamp(math.round(r), 0, 255), math.clamp(math.round(g), 0, 255),
    math.clamp(math.round(b), 0, 255))
  if a ~= nil and a < 1 then
    s ..= string.format("%02x", math.clamp(math.round(a * 255), 0, 255))
  end
  return s
end
M.toHex = toHex

-- color with alpha (0..1) -> #rrggbbaa
function M.alpha(hex, a)
  local r, g, b = parseHex(hex)
  if not r then return hex end
  return toHex(r, g, b, a)
end

function M.mix(a, b, t)
  local r1, g1, b1 = parseHex(a)
  local r2, g2, b2 = parseHex(b)
  if not r1 or not r2 then return a or b end
  return toHex(r1 + (r2 - r1) * t, g1 + (g2 - g1) * t, b1 + (b2 - b1) * t)
end

-- sample a multi-stop gradient at t (0..1)
function M.sample(stops, t)
  local n = #stops
  if n == 0 then return "#ffffff" end
  if n == 1 then return stops[1] end
  t = math.clamp(t, 0, 1) * (n - 1)
  local i = math.floor(t)
  if i >= n - 1 then return stops[n] end
  return M.mix(stops[i + 1], stops[i + 2], t - i)
end

-- deck palette from plugin settings (written by gen-noctalia.py from the resolved deck)
function M.palette()
  local p = {
    rainbow = noctalia.getConfig("rainbow") or {},
    accent = noctalia.getConfig("accent") or "#38d9de",
    accent2 = noctalia.getConfig("accent2") or "#b669ff",
    good = noctalia.getConfig("good") or "#45da72",
    warn = noctalia.getConfig("warn") or "#ffdf44",
    bad = noctalia.getConfig("bad") or "#ff4545",
  }
  if #p.rainbow == 0 then p.rainbow = { p.accent, p.accent2 } end
  return p
end

-- one color per LED segment
function M.segmentColors(pal, n, mode)
  local out = {}
  for i = 1, n do
    local t = if n > 1 then (i - 1) / (n - 1) else 0
    if mode == "heat" then
      out[i] = M.sample({ pal.good, pal.good, pal.warn, pal.bad }, t)
    elseif mode == "accent" then
      out[i] = M.mix(pal.accent, pal.accent2, t)
    else
      out[i] = M.sample(pal.rainbow, t)
    end
  end
  return out
end

-- A tilted strip clipped at the row edges gives full steps the Deck's
-- exact color. The hollow mask follows that same 30:96 slope and keeps
-- the center transparent. Mid-gray avoids the shell inverting dark tints.
function M.slashes(value, colors, width, height)
  local lit = math.clamp(math.round((value or 0) * 5), 0, 5)
  local kids = {}
  local pitch = width / 5
  local angle = math.atan(pitch * 30 / 96 / height)
  for i = 1, 5 do
    local color = colors[1 + math.round((i - 1) * (#colors - 1) / 4)]
    if i <= lit then
      kids[i] = ui.row({ width = pitch, height = height, justify = "center", align = "center" }, {
        ui.box({ width = pitch * 66 / 96 * math.cos(angle), height = height, scaleY = 3,
          rotation = math.deg(angle), radius = 0, softness = 0, fill = color }),
      })
    else
      kids[i] = ui.image({ path = "assets/skins/slash-empty.svg", appIconTint = color, fit = "stretch",
        width = pitch, height = height, opacity = if value == nil then 0.45 else 1 })
    end
  end
  return ui.row({ height = height, clip = true, gap = 0, align = "center" }, kids)
end

-- ------------------------------------------------------------------------------------------ LED bar
-- value/peak in 0..1 (peak may be nil). Quantized: the tree only changes when a segment flips,
-- so most ticks are no-ops for the renderer.
function M.led(value, peak, colors, o)
  o = o or {}
  local n = #colors
  local lit = math.clamp(math.round((value or 0) * n), 0, n)
  if value ~= nil and value > 0.02 and lit == 0 then lit = 1 end
  local pk = if peak ~= nil then math.clamp(math.round(peak * n), 0, n) else 0
  local w, h, gap = o.w or 4, o.h or 7, o.gap or 1.5
  local dimA = o.dim or 0.16
  local kids = {}
  for i = 1, n do
    local c = colors[i]
    local fill, soft
    if value == nil then
      fill, soft = M.alpha(c, 0.07), 1
    elseif i <= lit then
      fill, soft = c, o.glow or 1.6
    elseif i == pk then
      fill, soft = M.alpha(c, 0.55), 1.2
    else
      fill, soft = M.alpha(c, dimA), 1
    end
    kids[i] = ui.box({ width = w, height = h, radius = o.r or 1.4, fill = fill, softness = soft })
  end
  return ui.row({ gap = gap, align = "center" }, kids)
end

-- ------------------------------------------------------------------------------------------ formatting
-- two significant digits (486K -> 490K, 1.63M -> 1.6M): the text changes far less often, so do bar commits
function M.bytes(bps)
  if bps == nil then return "—" end
  local unit, x = "B", bps
  if bps >= 1e9 then unit, x = "G", bps / 1e9 elseif bps >= 1e6 then unit, x = "M", bps / 1e6
  elseif bps >= 1e3 then unit, x = "K", bps / 1e3 end
  if x >= 100 then return string.format("%.0f%s", math.round(x / 10) * 10, unit) end
  if x >= 10 then return string.format("%.0f%s", math.round(x), unit) end
  return string.format("%.1f%s", math.round(x * 10) / 10, unit)
end

function M.duration(minutes)
  if minutes == nil or minutes ~= minutes or minutes <= 0 then return nil end
  minutes = math.max(1, math.round(minutes))
  if minutes >= 60 then return string.format("%dh%02d", math.floor(minutes / 60), minutes % 60) end
  return string.format("%dm", minutes)
end

-- log scale so a 50 KB/s trickle and a 100 MB/s download are both visible
function M.netScale(bps)
  return math.clamp(math.log(1 + (bps or 0) / 10000) / math.log(1001), 0, 1)
end

-- ------------------------------------------------------------------------------------------ Send policy
M.LEVELS = {
  ["full-send"] = { glyph = "rocket", label = "FULL SEND", short = "SEND" },
  ["chill"] = { glyph = "leaf", label = "CHILL", short = "CHILL" },
  ["locked-in"] = { glyph = "crosshair", label = "LOCKED IN", short = "LOCK" },
}

function M.normLevel(s)
  s = noctalia.string.trim(s or "")
  if M.LEVELS[s] then return s end
  return "full-send"
end

function M.stateDir()
  local d = noctalia.getConfig("state_dir") or "~/.local/state/hyprbro"
  return noctalia.expandPath(d)
end

-- clamp a number to a sane value
function M.num(v, d)
  v = tonumber(v)
  if v == nil or v ~= v then return d end
  return v
end

function M.has(list, x)
  for _, v in ipairs(list or {}) do
    if v == x then return true end
  end
  return false
end

return M
