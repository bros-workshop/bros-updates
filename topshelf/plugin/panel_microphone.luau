--!nonstrict
local H = require("./lib/house.luau")
local sys = require("./lib/sys.luau")
local W = 356
local bro = noctalia.getenv("HOME") .. "/.local/bin/bro"
if not noctalia.fileExists(bro) then bro = "bro" end
local mic = noctalia.state.get("audio.mic") or {}
local open, busy, queued, wake, note, render
local phrase = "Hey Bro"

local function refresh()
  noctalia.state.set("audio.mic.refresh", noctalia.nowMs())
  sys.query({ bro, "bigbro", "get" }, function() return '{"hey_bro":true,"wake_phrase":"Hey Bro"}' end, function(r)
    local ok, data = pcall(noctalia.json.decode, r.stdout or "")
    wake = if r.exitCode == 0 and ok and type(data) == "table" then data.hey_bro == true else nil
    if wake ~= nil and type(data.wake_phrase) == "string" and data.wake_phrase ~= "" then phrase = data.wake_phrase end
    render()
  end)
end

local function change(argv)
  if busy then queued = argv; return end  -- the newest click wins; none is lost while one is being saved
  busy, note = true, nil
  render()
  local function done(r)
    busy = false
    local following = queued
    queued = nil
    if following then change(following); return end
    local ok, data = pcall(noctalia.json.decode, r.stdout or "")
    if r.exitCode ~= 0 then
      note = if ok and type(data) == "table" then data.error else noctalia.string.trim(r.stderr or "")
      if not note or note == "" then note = "Couldn’t make that change. Check the Mixer." end
    end
    refresh()
    render()
  end
  if not sys.act(argv, done) then done({ exitCode = 1 }) end
end

local function line(text, color)
  return ui.label({ text = text, fontSize = 10.5, color = color or "on_surface_variant", maxLines = 3, maxWidth = W - 18 })
end

render = function()
  if not open then return end
  local d = mic.current
  local on = d and mic.mute == false
  local kids = { H.header("Microphone", if busy then "working…" elseif on then "on" elseif d then "off" else "unavailable", W) }
  if d then
    local function toggle()
      change({ bro, "mixer", "microphone", if on then "off" else "on", "--json" })
    end
    local function listen()
      if on and wake ~= nil then change({ bro, "bigbro", "set", "hey_bro", if wake then "off" else "on" }) end
    end
    kids[#kids+1] = ui.row({ gap = 8 }, {
      H.tile(if on then "microphone" else "microphone-off", "Microphone", if on then "On" else "Off", on, toggle, 174),
      H.tile("ear", "Listen for “" .. phrase .. "”", if not on then "Turn the mic on first" elseif wake == nil then "Unavailable"
        elseif wake then "On" else "Off", on and wake, listen, 174),
    })
  end
  if mic.error or mic.message then kids[#kids+1] = line(mic.error or mic.message, if mic.error then H.pal.warn else nil) end
  if mic.apps and #mic.apps > 0 then
    kids[#kids+1] = H.card({ H.caption("Using the microphone"), line(table.concat(mic.apps, ", "), "on_surface") })
  end
  local grow
  if d then
    local rows = { H.caption("Input") }
    for _, input in ipairs(mic.inputs) do
      local selected = input.name == d.name
      rows[#rows+1] = H.listRow(input.name, selected, {
        ui.glyph({ name = if selected then "circle-check" else "circle", size = 14, color = if selected then H.pal.accent else "on_surface_variant" }),
        H.label(input.label, 11, "on_surface", "medium", W - 76),
      }, function() if not selected then change({ bro, "mixer", "default", "input", input.name, "--json" }) end end)
    end
    kids[#kids+1] = H.scroll({ key = "microphones" }, { H.card(rows, { gap = 3 }) })
    grow = #kids
    if d.volume then
      kids[#kids+1] = H.card({ ui.row({ align = "center", gap = 10 }, {
        H.label("Level", 11), H.ledSlider(d.volume / 100, 20, function(v)
          change({ bro, "mixer", "volume", d.name, tostring(math.round(v * 100)), "--json" })
        end, { muted = not on, w = 9, label = "Input level" }),
        H.label(d.volume .. "%", 11, H.pal.accent, "bold"),
      }) })
    end
  end
  if note then kids[#kids+1] = line(note, H.pal.warn) end
  kids[#kids+1] = ui.row({ gap = 8 }, {
    H.action("settings", "Big Bro in Toggles", function()
      sys.act({ bro, "studio", "bigbro" })
      panel.close()
    end),
    ui.spacer({ flexGrow = 1 }),
    H.action("refresh", "Refresh", refresh),
  })
  panel.render(H.stage(kids, { gap = 10, width = W, grow = grow }))
end
H.bind(panel, render)
noctalia.state.watch("audio.mic", function(value) mic = value or {}; render() end)
function onOpen()
  open, note = true, nil
  H.opened()
  if H.TEST then
    local usb = { name = "usb", label = "USB microphone", volume = 70 }
    mic = { current = usb, inputs = { usb, { name = "built-in", label = "Built-in microphone" } },
      mute = false, apps = { "Voice Chat" }, message = "USB microphone is on. Other inputs keep their mute settings." }
  end
  render()
  refresh()
end
function onClose() open = false end
function onFrameTick() if open then H.tick() end end
