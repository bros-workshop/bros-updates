--!nonstrict
-- Top Shelf "shelf" panel: the SUPER+X quick menu in the house style (a lighter replacement for Noctalia's
-- control center home tab, which stays one click away). Quick tiles, LED sliders for volume and brightness, the
-- playing track with transport, a system strip, and the power row.
-- Reads: `noctalia msg wifi-status / bluetooth-status / notification-dnd-status / caffeine-status`, noctalia.nightlight,
-- wpctl, sysfs backlight, noctalia.mediaPlayer(), noctalia.systemStats(). Writes: noctalia IPC only.
-- Cost: reads on open and every 2 s while open; nothing while closed.
local core = require("./lib/core.luau")
local H = require("./lib/house.luau")
local sys = require("./lib/sys.luau")

local W = 396   -- panel width 424 - 2 x Noctalia's panel padding (14, Style::panelPadding)
local st = { wifi = false, bt = false, dnd = false, night = false, caffeine = false, micmute = false,
  volume = 0, muted = false, brightness = nil, player = nil }
local open = false
local openGeneration = 0
local render

-- By day the schedule only waits for the evening: the tile says from when, in the words Afterglow uses.
local function readNight(nl)
  if not sys.held("shelf-night") then st.night = nl.enabled == true end
  local at = nl.state == "waiting" and string.match(nl.text or "", "%d[%d:]* [ap]m")
  st.nightSays = if at then "from " .. at elseif nl.state == "paused" then "paused" else nil
end

local function readStatus()
  if sys.FAKE() then
    local f = sys.fixture()
    if st.loaded ~= "fixture" then
      local t = f.toggles or {}
      st.wifi, st.bt, st.dnd, st.night, st.caffeine, st.micmute = t.wifi, t.bluetooth, t.dnd, t.nightlight, t.caffeine, t.micmute
      st.volume = ((f.audio or {}).sinks or {})[1] and f.audio.sinks[1].volume or 0.5
      st.brightness = f.brightness
      st.loaded = "fixture"
    end
    st.player = noctalia.mediaPlayer()
    render()
    return
  end
  -- tagged lines (a status that prints nothing or two lines can't shift the others) and exact words ("disconnected"
  -- contains "on"); anything the user just changed is held, so a poll catching the old state can't flip it back
  local generation = openGeneration
  noctalia.runAsync({ "sh", "-c",
    "echo \"WIFI $(noctalia msg wifi-status 2>/dev/null | head -n1)\"; echo \"BT $(noctalia msg bluetooth-status 2>/dev/null | head -n1)\";"
      .. " echo \"DND $(noctalia msg notification-dnd-status 2>/dev/null | head -n1)\";"
      .. " echo \"CAFFEINE $(noctalia msg caffeine-status 2>/dev/null | head -n1)\";"
      .. " echo \"VOL $(wpctl get-volume @DEFAULT_AUDIO_SINK@ 2>/dev/null)\"; echo \"MIC $(wpctl get-volume @DEFAULT_AUDIO_SOURCE@ 2>/dev/null)\";"
      .. " for d in /sys/class/backlight/*; do [ -e \"$d/brightness\" ] && echo \"BL $(cat $d/brightness) $(cat $d/max_brightness)\" && break; done" },
    function(r)
      if not open or generation ~= openGeneration then return end
      local out = r.stdout or ""
      local f = {}
      for tag, rest in string.gmatch(out, "(%u+) ?([^\n]*)") do f[tag] = noctalia.string.trim(rest) end
      st.loaded = "real"   -- the machine's state: a later fixture read must replace it
      local function word(v) return string.lower(v or "") end
      local function put(key, v) if v ~= nil and not sys.held("shelf-" .. key) then st[key] = v end end
      if f.WIFI and f.WIFI ~= "" then put("wifi", word(f.WIFI) == "on" or word(f.WIFI) == "enabled") end
      if f.BT and f.BT ~= "" then put("bt", word(f.BT) == "on" or word(f.BT) == "enabled") end
      if f.DND and f.DND ~= "" then put("dnd", word(f.DND) == "on" or word(f.DND) == "true") end
      if f.CAFFEINE == "on" or f.CAFFEINE == "off" then put("caffeine", f.CAFFEINE == "on") end
      local v = tonumber(string.match(f.VOL or "", "Volume:%s*([%d%.]+)"))
      if v then put("volume", v); put("muted", string.find(f.VOL, "MUTED", 1, true) ~= nil) end
      if f.MIC and f.MIC ~= "" then put("micmute", string.find(f.MIC, "MUTED", 1, true) ~= nil) end
      local b, m = string.match(out, "BL (%d+) (%d+)")
      if b and tonumber(m) and tonumber(m) > 0 then put("brightness", tonumber(b) / tonumber(m)) end
      render()
    end)
  if noctalia.nightlight and noctalia.nightlight.state then
    local ok, nl = pcall(noctalia.nightlight.state)
    if ok and type(nl) == "table" then readNight(nl) end
  end
  st.player = noctalia.mediaPlayer()
end

local function tiles()
  local function t(glyph, glyphOff, label, key, on, act, says)
    return H.tile(if on then glyph else glyphOff, label, if on then says or "on" else "off", on, function()
      st[key] = not st[key]; sys.hold("shelf-" .. key, 3000); render(); act()
    end, (W - 2 * 8) / 3)
  end
  return ui.column({ gap = 8 }, {
    ui.row({ gap = 8 }, {
      t("wifi", "wifi-off", "Wi-Fi", "wifi", st.wifi, function() sys.msg("wifi-toggle") end),
      t("bluetooth", "bluetooth-off", "Bluetooth", "bt", st.bt, function() sys.msg("bluetooth-toggle") end),
      t("bell-off", "bell", "Do not disturb", "dnd", st.dnd, function() sys.msg("notification-dnd-toggle") end),
    }),
    ui.row({ gap = 8 }, {
      t("moon", "sun", "Night light", "night", st.night, function()
        if sys.TEST then sys.msg("nightlight-toggle") else noctalia.nightlight.toggle() end
      end, st.nightSays),
      t("coffee", "coffee", "Caffeine", "caffeine", st.caffeine, function()
        sys.msg(if st.caffeine then "caffeine-enable" else "caffeine-disable")
      end),
      t("microphone-off", "microphone", "Mic mute", "micmute", st.micmute, function() sys.msg("mic-mute") end),
    }),
  })
end

local function sliders()
  local rows = {
    ui.row({ gap = 8, align = "center" }, {
      ui.row({ width = 24, justify = "center" }, { ui.glyph({ name = if st.muted then "volume-off" else "volume", size = 15, color = H.pal.accent }) }),
      H.ledSlider(st.volume, 24, function(v)
        st.volume, st.muted = v, false; sys.hold("shelf-volume", 2500); sys.hold("shelf-muted", 2500); render()
        sys.msg("volume-set", tostring(math.round(v * 100)))
      end, { w = 8, h = 13, muted = st.muted, label = "volume" }),
      ui.row({ width = 32, justify = "end" }, { H.label(tostring(math.round(st.volume * 100)), 11, "on_surface", "bold") }),
    }),
  }
  if st.brightness then
    rows[#rows + 1] = ui.row({ gap = 8, align = "center" }, {
      ui.row({ width = 24, justify = "center" }, { ui.glyph({ name = "sun", size = 15, color = H.pal.warn }) }),
      H.ledSlider(st.brightness, 24, function(v)
        st.brightness = v; sys.hold("shelf-brightness", 2500); render()
        sys.msg("brightness-set", tostring(math.round(v * 100)))
      end, { w = 8, h = 13, mode = "heat", label = "brightness" }),
      ui.row({ width = 32, justify = "end" }, { H.label(tostring(math.round(st.brightness * 100)), 11, "on_surface", "bold") }),
    })
  end
  return H.card(rows, { gap = 10 })
end

local function media()
  local p = st.player
  if p == nil then return nil end
  local playing = p.status == "Playing"
  return H.card({
    ui.row({ gap = 10, align = "center" }, {
      H.frame({ w = 34, h = 34, cut = 8, ew = 1, row = true, justify = "center", gap = 0, fill = core.alpha(H.pal.accent2, 0.22),
        edge = core.alpha(H.pal.accent2, 0.5), lead = H.pal.accent2, glow = 2 },
        { ui.glyph({ name = "music", size = 16, color = H.pal.accent2 }) }),
      ui.column({ gap = 1, flexGrow = 1 }, {
        H.label(p.title, 11.5, "on_surface", "bold", W - 190),
        H.label(table.concat(p.artists or {}, ", "), 10, "on_surface_variant", "medium", W - 190),
      }),
      H.iconButton("player-skip-back", function() sys.msg("media", "previous") end, false, "previous"),
      H.iconButton(if playing then "player-pause" else "player-play", function() sys.msg("media", "toggle") end, true, "play/pause"),
      H.iconButton("player-skip-forward", function() sys.msg("media", "next") end, false, "next"),
    }),
  })
end

local function system()
  local s = noctalia.systemStats()
  local function mini(label, v, txt, mode)
    return ui.column({ gap = 3 }, {
      ui.row({ gap = 4 }, { H.label(label, 8.5, "on_surface_variant", "bold"), H.label(txt, 9, "on_surface", "medium") }),
      core.led(v, nil, core.segmentColors(H.pal, 8, mode or "deck"), { w = 6, h = 6, gap = 1.5 }),
    })
  end
  local cpu = s and s.cpu and s.cpu.usagePercent
  local gpu = noctalia.state.get("rack.gpu")
  local ram = s and s.ram and s.ram.usagePercent
  local tmp = s and s.cpu and s.cpu.tempC
  local function rate(label, bytes)
    if not bytes or bytes < 0 or bytes > 12.5e9 then return H.label(label .. " —", 9) end
    if bytes < 1000 then return H.label(string.format("%s %.0f B/s", label, bytes), 9, "on_surface", "medium") end
    local n, unit = string.match(core.bytes(bytes), "^([%d%.]+)(%a)$")
    return H.label(string.format("%s %s %sB/s", label, n, unit), 9, "on_surface", "medium")
  end
  local meters = {
    mini("CPU", cpu and cpu / 100, cpu and string.format("%d%%", math.round(cpu)) or "—"),
    mini("RAM", ram and ram / 100, ram and string.format("%d%%", math.round(ram)) or "—"),
    mini("TMP", tmp and math.clamp((tmp - 35) / 65, 0, 1), tmp and string.format("%d°", math.round(tmp)) or "—", "heat"),
    mini("SEND", nil, string.upper(core.normLevel(noctalia.state.get("send"))), "accent"),
  }
  if gpu and gpu >= 0 then table.insert(meters, 2, mini("GPU", gpu / 100, string.format("%d%%", gpu))) end
  return H.card({
    ui.row({ gap = 6, justify = "space_between" }, meters),
    ui.row({ gap = 12, justify = "space_between" }, {
      rate("↓ Download", s and s.net and s.net.rxBytesPerSec),
      rate("↑ Upload", s and s.net and s.net.txBytesPerSec),
    }),
  })
end

local function footer()
  return ui.row({ gap = 6, align = "center", justify = "end" }, {
    H.label("SUPER + X", 9, H.pal.accent, "heavy"),
    H.label("or the deck chip on the bar opens this shelf", 9, "on_surface_variant", "medium"),
  })
end

local function powerRow()
  return ui.row({ gap = 8, justify = "space_between" }, {
    H.action("lock", "lock", function() H.closeThen(function() panel.close(); sys.msg("session", "lock") end) end),
    H.action("power", "power", function()
      H.closeThen(function()
        panel.close()
        sys.act({ "sh", "-c", 'b=$(command -v bro || echo "$HOME/.local/bin/bro"); if [ -x "$b" ] && "$b" help 2>/dev/null | grep -qw peace; then exec "$b" peace; fi; exec noctalia msg panel-toggle session' })
      end)
    end, H.pal.accent2),
    H.action("bell", "notifications", function() H.closeThen(function() panel.close(); sys.msg("panel-toggle", "hyprbro/topshelf:notifications") end) end),
    H.action("apps", "Apps", function()
      H.closeThen(function()
        panel.close()
        local bro = (noctalia.getenv("HOME") or "") .. "/.local/bin/bro"
        sys.act({ if noctalia.fileExists(bro) then bro else "bro", "apps" })
      end)
    end),
  })
end

render = function()
  if not open then return end
  local deck = noctalia.getConfig("deck_name") or ""
  local kids = { H.header("Shelf", deck, W), tiles(), sliders() }
  local m = media()
  if m then kids[#kids + 1] = m end
  kids[#kids + 1] = system()
  kids[#kids + 1] = powerRow()
  -- Share the second row. Five natural-width actions exceed the Shelf at laptop scale.
  kids[#kids + 1] = ui.row({ gap = 8 }, {
    ui.column({ width = (W - 8) / 2 }, {
      H.action("palette", "customize", function() H.closeThen(function() panel.close(); sys.msg("panel-toggle", "hyprbro/topshelf:customize") end) end),
    }),
    ui.column({ width = (W - 8) / 2 }, {
      H.action("bell", "Report a problem", function()
        H.closeThen(function()
          panel.close()
          local bro = (noctalia.getenv("HOME") or "") .. "/.local/bin/bro"
          sys.act({ if noctalia.fileExists(bro) then bro else "bro", "report", "a", "problem" })
        end)
      end),
    }),
  })
  kids[#kids + 1] = footer()
  panel.render(H.stage(kids, { gap = 10, width = W }))
end
H.bind(panel, function() render() end)
if noctalia.nightlight and noctalia.nightlight.watch then
  noctalia.nightlight.watch(function(nl) readNight(nl); render() end)   -- a press on the tile answers at once
end

function onOpen()
  open = true
  openGeneration += 1
  sys.hold("shelf-caffeine", 0)
  H.opened()
  noctalia.setUpdateInterval(2000)
  readStatus()
  render()
end

function onFrameTick() if open then H.tick() end end

-- test bed: press a control by its label (no pointer in the headless bed); see lib/house.luau
function onIpc(event, payload)
  if not H.TEST then return end
  if event == "corner-test" then
    -- round 4 experiment: the same octagon tile with analytic corners (left) and pre-rendered image corners (right)
    local dir = payload or ""
    local function t(imgs)
      return H.frame({ w = 122, h = 58, cut = 9, ew = 1.5, fill = core.alpha(H.pal.accent, 0.19), edge = H.pal.accent,
        lead = H.pal.accent, glow = 1, cornerImages = imgs }, { H.label("Wi-Fi", 10.5, "on_surface", "bold") })
    end
    panel.render(ui.row({ gap = 24, padding = 10 }, {
      t(nil), t({ tl = dir .. "/tl.png", tr = dir .. "/tr.png", bl = dir .. "/bl.png", br = dir .. "/br.png" }),
    }))
    return
  end
  if event == "press-all" then H.pressAll()
  elseif event == "press" then H.press(payload) elseif event == "hover" then H.hoverSim(payload) end
end

function onClose()
  open = false
  noctalia.setUpdateInterval(3600000)
end

function update()
  if open then
    noctalia.setUpdateInterval(2000)
    readStatus()
  end
end

noctalia.setUpdateInterval(3600000)
