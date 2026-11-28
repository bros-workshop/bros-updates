--!nonstrict
-- Top Shelf audio panel (replaces Noctalia's control-center audio tab when you click the volume widget).
-- Output LED slider + mute, output devices, per-app volumes, microphone. Data from `pactl -f json` (PipeWire's
-- pulse layer); no plugin audio API exists. Cost: queries only on open, after an action, and every 2 s while open.
local core = require("./lib/core.luau")
local H = require("./lib/house.luau")
local sys = require("./lib/sys.luau")

local W = 376   -- panel width 404 - 2 x Noctalia's panel padding (14, Style::panelPadding)
local st = { sinks = {}, inputs = {}, default = nil, source = nil, sources = {}, defaultSource = nil, mode = "quick", tab = "outputs" }
local open = false

local function avgVol(v)
  local sum, n = 0, 0
  for _, ch in pairs(v or {}) do
    local pct = tonumber(string.match(ch.value_percent or "", "(%d+)"))
    if pct then sum += pct; n += 1 end
  end
  return if n > 0 then sum / n / 100 else 0
end

local function shortName(desc)
  desc = desc or "?"
  -- "500 Series ... (HD Audio) HDMI / DisplayPort 3 Output (Stereo)" -> "HDMI / DisplayPort 3"
  local tail = string.match(desc, "%)%s+(.+)$")
  if tail then desc = tail end
  desc = string.gsub(desc, "%s*Output%s*%(.-%)$", "")
  desc = string.gsub(desc, "%s*%(Stereo%)$", "")
  return desc
end

local render

-- one python process: the five pactl queries, reduced to the fields the panel shows (volume = channel average)
local PACTL_SUMMARY = [[
import json, subprocess
def q(*a):
    try:
        return subprocess.run(["pactl", *a], capture_output=True, text=True, timeout=4).stdout
    except Exception:
        return ""
def j(*a):
    try:
        return json.loads(q("-f", "json", *a) or "[]")
    except ValueError:
        return []
def vol(v):
    try:
        p = [int(str(c.get("value_percent", "0")).rstrip("%")) for c in (v or {}).values()]
        return round(sum(p) / len(p) / 100, 3) if p else 0
    except (ValueError, AttributeError):
        return 0
out = {"default_sink": q("get-default-sink").strip(), "default_source": q("get-default-source").strip()}
out["sinks"] = [{"index": s.get("index"), "name": s.get("name"), "description": s.get("description"), "volume": vol(s.get("volume")),
                 "mute": s.get("mute")} for s in j("list", "sinks")]
out["sources"] = [{"name": s.get("name"), "description": s.get("description"), "volume": vol(s.get("volume")), "mute": s.get("mute")}
                  for s in j("list", "sources") if not str(s.get("name", "")).endswith(".monitor")]
out["inputs"] = [{"index": x.get("index"), "sink": x.get("sink"), "volume": vol(x.get("volume")), "mute": x.get("mute"),
                  "app": (x.get("properties") or {}).get("application.name") or (x.get("properties") or {}).get("media.name") or "app"}
                 for x in j("list", "sink-inputs")]
print(json.dumps(out))
]]

local function refresh()
  if sys.FAKE() then
    local a = sys.fixture().audio or {}
    if #st.sinks == 0 or st.fixture ~= sys.probe() then
      st.fixture = sys.probe()
      st.default = a.default_sink
      st.sinks = a.sinks or {}
      st.inputs = a.inputs or {}
      st.source = a.source
      st.sources = a.sources or {}
      st.defaultSource = a.default_source
    end
    render()
    return
  end
  -- the summary is built in the query process: decoding pactl's full JSON (every property of every node) in Luau
  -- blew Noctalia's per-callback CPU budget on a real machine (found by test/actions-check.sh)
  noctalia.runAsync({ "python3", "-I", "-c", PACTL_SUMMARY }, function(r)
    if r.exitCode ~= 0 then return end
    local d = noctalia.json.decode(r.stdout or "{}") or {}
    st.fixture = "real"   -- this is the machine's data: a later fixture read must replace it (shots never show it)
    -- what the user just changed is held: a poll that still sees the old value can't flip it back (round 4)
    local prev = {}
    for _, x in ipairs(st.sinks) do prev["sink:" .. x.name] = x end
    for _, x in ipairs(st.sources) do prev["source:" .. x.name] = x end
    for _, x in ipairs(st.inputs) do prev["input:" .. tostring(x.index)] = x end
    local function keep(kind, key, fresh)
      local old = prev[kind .. ":" .. tostring(key)]
      if old and sys.held("audio-" .. kind .. ":" .. tostring(key)) then
        fresh.volume, fresh.mute = old.volume, old.mute
        if kind == "input" then fresh.sink = old.sink end
      end
      return fresh
    end
    if not sys.held("audio-default") then st.default = d.default_sink end
    if not sys.held("audio-default-source") then st.defaultSource = d.default_source end
    st.sinks, st.inputs, st.sources, st.source = {}, {}, {}, nil
    for _, s in ipairs(d.sinks or {}) do
      table.insert(st.sinks, keep("sink", s.name, { index = s.index, name = s.name, description = shortName(s.description), volume = s.volume, mute = s.mute }))
    end
    for _, x in ipairs(d.inputs or {}) do
      table.insert(st.inputs, keep("input", x.index, { index = x.index, sink = x.sink, app = x.app, volume = x.volume, mute = x.mute }))
    end
    for _, s in ipairs(d.sources or {}) do
      local src = keep("source", s.name, { name = s.name, description = shortName(s.description), volume = s.volume, mute = s.mute })
      if s.name == st.defaultSource then st.source = src end
      table.insert(st.sources, src)
    end
    render()
  end)
end

local function later() noctalia.setUpdateInterval(150) end   -- re-read right after an action

local function defaultSink()
  for _, s in ipairs(st.sinks) do if s.name == st.default then return s end end
  return st.sinks[1]
end

-- full mixer (replaces Noctalia's control-center audio tab): every output and input with volume, mute and
-- "make default"; every app with volume and its output (click the device chip to move it to the next output)
local function deviceRow(kind, dev, isDefault)
  local setDefault = if kind == "sink" then "set-default-sink" else "set-default-source"
  local setVol = if kind == "sink" then "set-sink-volume" else "set-source-volume"
  local setMute = if kind == "sink" then "set-sink-mute" else "set-source-mute"
  return ui.column({ gap = 4 }, {
    H.listRow((if kind == "sink" then "output " else "input ") .. dev.description, isDefault, {
      ui.glyph({ name = if kind == "source" then "microphone" elseif string.find(string.lower(dev.description), "head") then "headphones"
        elseif string.find(dev.description, "HDMI") then "device-tv" else "device-speaker", size = 14,
        color = if isDefault then H.pal.accent else "on_surface_variant" }),
      H.label(dev.description, 10.5, if isDefault then "on_surface" else "on_surface_variant", if isDefault then "bold" else "medium", W - 120),
      ui.spacer({ flexGrow = 1 }),
      if isDefault then H.label("DEFAULT", 8, H.pal.accent, "heavy") else H.label("make default", 8.5, "on_surface_variant", "medium"),
    }, function()
      if kind == "sink" then st.default = dev.name else st.defaultSource = dev.name end
      sys.hold(if kind == "sink" then "audio-default" else "audio-default-source", 2500)
      render(); sys.act({ "pactl", setDefault, dev.name }); later()
    end, 26),
    ui.row({ gap = 8, align = "center", paddingH = 6 }, {
      H.iconButton(if dev.mute then (if kind == "sink" then "volume-off" else "microphone-off") else (if kind == "sink" then "volume" else "microphone"),
        function() dev.mute = not dev.mute; sys.hold("audio-" .. kind .. ":" .. dev.name, 2500); render(); sys.act({ "pactl", setMute, dev.name, "toggle" }); later() end,
        not dev.mute, (if kind == "sink" then "mute " else "mute input ") .. dev.description),
      H.ledSlider(dev.volume or 0, 18, function(v)
        dev.volume = v; dev.mute = false; render()
        sys.hold("audio-" .. kind .. ":" .. dev.name, 2500)
        sys.act({ "pactl", setVol, dev.name, string.format("%d%%", math.round(v * 100)) }); later()
      end, { w = 8, h = 11, muted = dev.mute, mode = if kind == "source" then "accent" else "deck",
        label = (if kind == "sink" then "volume " else "input volume ") .. dev.description }),
      ui.row({ width = 30, justify = "end" }, { H.label(tostring(math.round((dev.volume or 0) * 100)), 10, "on_surface_variant", "bold") }),
    }),
  })
end

local function mixerKids(kids)
  -- tabs: outputs / inputs / apps (each fits a laptop screen; no scrolling inside a content-height panel)
  local tabs = {}
  for _, t in ipairs({ { "outputs", "Outputs" }, { "inputs", "Inputs" }, { "apps", "Apps" } }) do
    tabs[#tabs + 1] = H.action(if st.tab == t[1] then "point-filled" else "point", t[2], function() st.tab = t[1]; render() end,
      if st.tab == t[1] then H.pal.accent else "#9aa4b2")
  end
  kids[#kids + 1] = ui.row({ gap = 6 }, tabs)
  if st.tab == "outputs" then
    local outs = { H.caption("Outputs") }
    for _, s in ipairs(st.sinks) do outs[#outs + 1] = deviceRow("sink", s, s.name == st.default) end
    kids[#kids + 1] = H.card(outs, { gap = 8, key = "mixer-outputs" })
  end
  if st.tab == "inputs" and #st.sources > 0 then
    local ins = { H.caption("Inputs") }
    for _, s in ipairs(st.sources) do ins[#ins + 1] = deviceRow("source", s, s.name == st.defaultSource) end
    kids[#kids + 1] = H.card(ins, { gap = 8, key = "mixer-inputs" })
  end
  if st.tab == "apps" and #st.inputs > 0 then
    local byIndex = {}
    for _, s in ipairs(st.sinks) do if s.index then byIndex[s.index] = s end end
    local rows = { H.caption("Apps") }
    for _, x in ipairs(st.inputs) do
      local cur = byIndex[x.sink]
      rows[#rows + 1] = ui.column({ gap = 4 }, {
        ui.row({ gap = 8, align = "center" }, {
          H.label(x.app, 10.5, "on_surface", "bold", W - 230),
          ui.spacer({ flexGrow = 1 }),
          H.action("arrows-exchange", (cur and cur.description) or "output", function()
            -- move this app to the next output
            if #st.sinks < 2 then return end
            local i = 1
            for k, s in ipairs(st.sinks) do if cur and s.name == cur.name then i = k end end
            local nxt = st.sinks[(i % #st.sinks) + 1]
            x.sink = nxt.index; render()
            sys.hold("audio-input:" .. tostring(x.index), 2500)
            sys.act({ "pactl", "move-sink-input", tostring(x.index), nxt.name }); later()
          end, nil, 150),
        }),
        H.ledSlider(x.volume, 22, function(v)
          x.volume = v; render()
          sys.hold("audio-input:" .. tostring(x.index), 2500)
          sys.act({ "pactl", "set-sink-input-volume", tostring(x.index), string.format("%d%%", math.round(v * 100)) }); later()
        end, { w = 8, h = 10, muted = x.mute, label = "mixer app " .. x.app }),
      })
    end
    kids[#kids + 1] = H.card(rows, { gap = 10, key = "mixer-apps" })
  end
end

render = function()
  if not open then return end
  local d = defaultSink()
  local kids = { H.header(if st.mode == "mixer" then "Mixer" else "Audio", d and d.description or "no output", W) }
  if st.mode == "mixer" then
    mixerKids(kids)
    kids[#kids + 1] = ui.row({ gap = 8, justify = "end" }, {
      H.action("arrow-back-up", "quick view", function() st.mode = "quick"; H.opened(); render() end),
    })
    panel.render(H.stage(kids, { gap = 10, width = W }))
    return
  end
  if d then
    local vol = d.volume or 0
    kids[#kids + 1] = H.card({
      H.caption("Output"),
      ui.row({ gap = 8, align = "center" }, {
        H.iconButton(if d.mute then "volume-off" else "volume", function()
          d.mute = not d.mute; render()
          sys.hold("audio-sink:" .. d.name, 2500)
          sys.act({ "pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle" }); later()
        end, not d.mute, "mute"),
        H.ledSlider(vol, 20, function(v)
          d.volume = v; d.mute = false; render()
          sys.hold("audio-sink:" .. d.name, 2500)
          sys.act({ "pactl", "set-sink-volume", "@DEFAULT_SINK@", string.format("%d%%", math.round(v * 100)) }); later()
        end, { muted = d.mute, label = "output volume" }),
        ui.row({ width = 36, justify = "end" }, { H.label(if d.mute then "MUTE" else tostring(math.round(vol * 100)), 12, "on_surface", "bold") }),
      }),
    })
  end
  if #st.sinks > 1 then
    local rows = { H.caption("Devices") }
    for _, s in ipairs(st.sinks) do
      local on = s.name == st.default
      rows[#rows + 1] = H.listRow("device " .. s.description, on, {
        ui.glyph({ name = if string.find(string.lower(s.description), "head") then "headphones" elseif string.find(s.description, "HDMI") then "device-tv" else "device-speaker",
          size = 14, color = if on then H.pal.accent else "on_surface_variant" }),
        H.label(s.description, 11, if on then "on_surface" else "on_surface_variant", if on then "bold" else "medium", W - 90),
      }, function()
        st.default = s.name; render()
        sys.hold("audio-default", 2500)
        sys.act({ "pactl", "set-default-sink", s.name }); later()
      end)
    end
    kids[#kids + 1] = H.card(rows, { gap = 4 })
  end
  if #st.inputs > 0 then
    local rows = { H.caption("Apps") }
    for _, x in ipairs(st.inputs) do
      rows[#rows + 1] = ui.row({ gap = 8, align = "center" }, {
        ui.row({ width = 92 }, { H.label(x.app, 10.5, if x.mute then "on_surface_variant" else "on_surface", "bold", 92) }),
        H.ledSlider(x.volume, 16, function(v)
          x.volume = v; render()
          sys.hold("audio-input:" .. tostring(x.index), 2500)
          sys.act({ "pactl", "set-sink-input-volume", tostring(x.index), string.format("%d%%", math.round(v * 100)) }); later()
        end, { w = 7, h = 10, muted = x.mute, label = "app " .. x.app }),
        ui.row({ width = 30, justify = "end" }, { H.label(tostring(math.round(x.volume * 100)), 10, "on_surface_variant", "medium") }),
      })
    end
    kids[#kids + 1] = H.card(rows, { gap = 6 })
  end
  if st.source then
    local m = st.source
    kids[#kids + 1] = H.card({
      H.caption("Microphone · " .. (m.description or ""), W - 44),
      ui.row({ gap = 8, align = "center" }, {
        H.iconButton(if m.mute then "microphone-off" else "microphone", function()
          m.mute = not m.mute; render()
          if m.name then sys.hold("audio-source:" .. m.name, 2500) end
          sys.act({ "pactl", "set-source-mute", "@DEFAULT_SOURCE@", "toggle" }); later()
        end, not m.mute, "mute mic"),
        H.ledSlider(m.volume, 20, function(v)
          m.volume = v; render()
          if m.name then sys.hold("audio-source:" .. m.name, 2500) end
          sys.act({ "pactl", "set-source-volume", "@DEFAULT_SOURCE@", string.format("%d%%", math.round(v * 100)) }); later()
        end, { muted = m.mute, mode = "accent", label = "mic volume" }),
        ui.row({ width = 36, justify = "end" }, { H.label(tostring(math.round(m.volume * 100)), 12, "on_surface", "bold") }),
      }),
    })
  end
  kids[#kids + 1] = ui.row({ gap = 8, justify = "end" }, {
    H.action("adjustments", "full mixer", function() st.mode = "mixer"; H.opened(); render() end),
  })
  panel.render(H.stage(kids, { gap = 10, width = W }))
end
H.bind(panel, function() render() end)

function onOpen()
  open = true
  st.mode = "quick"
  H.opened()
  noctalia.setUpdateInterval(2000)
  refresh()
  render()
end

function onFrameTick() if open then H.tick() end end

-- test bed: press a control by its label (no pointer in the headless bed); see lib/house.luau
function onIpc(event, payload)
  if not H.TEST then return end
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
    refresh()
  end
end

noctalia.setUpdateInterval(3600000)
