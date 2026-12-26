--!nonstrict
-- Top Shelf Bluetooth panel (opens from the bar's bluetooth widget, and from Qoopa's pairing agent when a device asks
-- to pair). Qoopa is the only Bluetooth client and the only pairing agent; this panel is a view over its IPC verbs
-- (`noctalia msg bluetooth-devices` and friends, see the lane DESIGN.md). Everything shown comes from one JSON read,
-- so a pending pairing request survives re-renders and close/reopen: it is Qoopa's state, not ours.
-- Typed pairing codes live in `st`, go to Qoopa through a 0600 file in $XDG_RUNTIME_DIR (never an argument) and the
-- file is removed on every path. Cost: nothing while closed; 2 s reads while open, 1 s during a scan, a pairing
-- request or a device that is busy.
local core = require("./lib/core.luau")
local H = require("./lib/house.luau")
local sys = require("./lib/sys.luau")

local W = 356   -- panel width 384 - 2 x Noctalia's panel padding (14, Style::panelPadding)
local SLOW, FAST = 2, 1
local st = {
  data = nil,        -- the last good `bluetooth-devices` object
  shellOld = false,  -- the shell does not know the verb
  unreadable = false,-- no good read yet and the last one failed for another reason
  expanded = nil,    -- address of the row whose details are open
  forgetFor = nil,   -- address waiting for the second Forget press
  note = nil,        -- one plain line in warn color above the footer
  code = "",         -- the PIN / passkey being typed (not a render-local: the panel re-renders while open)
  codeFor = nil,     -- pairing request id the typed code belongs to
  opt = {},          -- address -> { busy, expires }: the chip shown until Qoopa's own busy flag arrives
  fakeState = nil,   -- test bed: name of a bluetooth_states sub-fixture
  reading = false, readSince = 0, again = false, ticks = 0,
  svc = false,       -- one pending service request per open
  access = nil,      -- what the switches of the phone question show while it's open: { id, sound, mic }
}
local HOME_BRO = (noctalia.getenv("HOME") or "") .. "/.local/bin/bro"
local function broPath()
  return if noctalia.fileExists(HOME_BRO) then HOME_BRO else "bro"
end
local RUNTIME = noctalia.getenv("XDG_RUNTIME_DIR")
local secrets = {}   -- code files still on disk (normally none: each lives only while the verb runs)
local open = false
local openGeneration = 0
local render, refresh
-- A read already in flight cannot acknowledge a new search.
local starting, previous
H.focusRings = true
local controllers = require("./lib/controller.luau").new(function() render() end)

local function dropSecret(path)
  if not noctalia.fileExists(path) or noctalia.removeFile(path) then
    secrets[path] = nil
  end
end
-- Only remove files this instance created. Another screen can have an active prompt in the same runtime.
-- ---------------------------------------------------------------------------------------------- vocabulary
local KIND_GLYPH = {
  gamepad = "device-gamepad-2", headset = "headset", headphones = "headphones", earbuds = "device-airpods",
  speaker = "device-speaker", microphone = "microphone", mouse = "mouse-2", keyboard = "keyboard",
  phone = "device-mobile", computer = "device-laptop", watch = "device-watch", tv = "device-tv", unknown = "bluetooth",
}
local KIND_WORD = {
  gamepad = "Game controller", headset = "Headset", headphones = "Headphones", earbuds = "Earbuds", speaker = "Speaker",
  microphone = "Microphone", mouse = "Mouse", keyboard = "Keyboard", phone = "Phone", computer = "Computer",
  watch = "Watch", tv = "TV", unknown = "Bluetooth device",
}
local BUSY_WORD = { connecting = "connecting...", disconnecting = "disconnecting...", pairing = "pairing...",
  forgetting = "forgetting..." }

local function batteryGlyph(p)
  return if p < 13 then "battery" elseif p < 38 then "battery-1" elseif p < 63 then "battery-2"
    elseif p < 88 then "battery-3" else "battery-4"
end

local function shownName(d)
  if d.name_known ~= false and type(d.name) == "string" and d.name ~= "" then return d.name end
  return "Unnamed device " .. string.sub(d.address or "", -5)
end

local function line(text, size, color, weight, lines)
  return ui.label({ text = text or "", fontSize = size or 10, color = color or "on_surface_variant",
    fontWeight = weight or "medium", maxWidth = W - 30, maxLines = lines or 3 })
end

-- ------------------------------------------------------------------------------------------- reading state
local function fixtureData()
  local f = sys.fixture()
  local states = f.bluetooth_states
  if st.fakeState and type(states) == "table" and type(states[st.fakeState]) == "table" then return states[st.fakeState] end
  return f.bluetooth
end

local function apply(data)
  if type(data) == "table" and data.shell_old == true then
    st.shellOld, st.data, st.unreadable = true, nil, false
  elseif type(data) == "table" and (data.version ~= nil or data.devices ~= nil or data.service ~= nil) then
    st.shellOld, st.data, st.unreadable = false, data, false
  elseif st.data == nil then
    st.unreadable = true
  end
end

local function anyBusy()
  local d = st.data
  if not d then return false end
  for _, dev in ipairs(d.devices or {}) do if dev.busy then return true end end
  local now = noctalia.nowMs()
  for _, o in pairs(st.opt) do if o.expires > now then return true end end
  return false
end

local function refreshTicks()
  local d = st.data
  local fast = st.svc or (d ~= nil and ((d.scan and d.scan.active) or d.pairing ~= nil or anyBusy()))
  return if fast then FAST else SLOW
end

-- an old shell answers "error: unknown command (try: noctalia msg --help)"
local function looksUnknown(text)
  return string.find(string.lower(text or ""), "unknown command", 1, true) ~= nil
end

refresh = function()
  if not open then return end
  st.ticks = 0
  if sys.FAKE() and not sys.LIVE_BUS() then
    apply(fixtureData())
    render()
    return
  end
  local now = noctalia.nowMs()
  if st.reading and now - st.readSince < 4000 then st.again = true; return end
  st.reading, st.readSince = true, now
  local generation = openGeneration
  local request = starting
  local started = noctalia.runAsync({ "noctalia", "msg", "bluetooth-devices" }, function(r)
    if generation ~= openGeneration or not open then return end   -- stale: closed or reopened since
    st.reading = false
    if request ~= starting then refresh(); return end
    if starting and starting.accepted then starting = nil end
    local text = (r.stdout or "") .. " " .. (r.stderr or "")
    local ok, data = pcall(noctalia.json.decode, r.stdout or "")
    if ok and type(data) == "table" and (data.version ~= nil or data.devices ~= nil) then
      apply(data)
    elseif looksUnknown(text) then
      st.shellOld, st.data, st.unreadable = true, nil, false
    elseif st.data == nil then
      st.unreadable = true
    end
    render()
    if st.again then st.again = false; refresh() end
  end, 3000)
  if not started then
    st.reading = false
    if st.data == nil then st.unreadable = true end
    render()
  end
end

-- ------------------------------------------------------------------------------------------------ acting
-- real shell: the verbs run through sys.act (dry in the test bed). Probe "bluetooth-live": the bed's bus is a private
-- mock, so the very same verbs really run, and each argv is still logged for comparison with the sentences.
local function run(argv, cb)
  if sys.LIVE_BUS() then
    noctalia.log("topshelf panel ran: " .. noctalia.json.encode(argv))
    return noctalia.runAsync(argv, cb or function() end)
  end
  return sys.act(argv, cb)
end

local OLD_SHELL = "This session can’t open Bluetooth controls. Save your work, sign out and sign back in."

-- the verbs reply `ok` or `error: <plain sentence>` (stdout, exit 1)
local function replyProblem(r)
  local out = noctalia.string.trim(r.stdout or "")
  local err = noctalia.string.trim(r.stderr or "")
  if looksUnknown(out .. " " .. err) then return OLD_SHELL end
  local reason = string.match(out, "^[Ee]rror:%s*(.+)$")
  if reason then return reason end
  if r.exitCode ~= 0 then
    if out ~= "" and not string.find(out, "^ok") then return out end
    return "Bluetooth didn't answer. Try again in a moment."
  end
  return nil
end

local function verb(name, args, addr, busy, after)
  st.note = nil
  if name == "bluetooth-scan-start" then
    if starting then return end
    starting, previous = {}, {}
    for _, dev in ipairs(st.data and st.data.devices or {}) do
      if dev.group == "nearby" then previous[dev.address] = tostring(dev.rssi) end
    end
    st.expanded, st.forgetFor = nil, nil
    render()
  end
  if addr and busy then st.opt[addr] = { busy = busy, expires = noctalia.nowMs() + 3000 } end
  local argv = { "noctalia", "msg", name }
  for _, a in ipairs(args or {}) do argv[#argv + 1] = tostring(a) end
  local tag = openGeneration
  local function finished(r)
    if tag ~= openGeneration or not open then return end
    local problem = replyProblem(r)
    if name == "bluetooth-scan-start" then
      if problem or (sys.FAKE() and not sys.LIVE_BUS()) then starting = nil
      elseif starting then starting.accepted = true end
    end
    if problem then
      st.note = problem
      if addr then st.opt[addr] = nil end
    end
    if after then after() end
    render()
    refresh()
  end
  local started = run(argv, finished)
  if not started then
    if name == "bluetooth-scan-start" then starting = nil end
    if addr then st.opt[addr] = nil end
    st.note = "Couldn't reach the shell. Try again."
  end
  render()
end

-- PIN / passkey: the code goes through a 0600 file under $XDG_RUNTIME_DIR; only the path is an argument
local function submitCode(pairing)
  local code = st.code or ""
  if pairing.kind == "passkey-entry" then
    if not string.match(code, "^%d%d%d%d%d%d$") then
      st.note = "Type the 6 digits shown on " .. (pairing.name or "the other device") .. "."
      render()
      return
    end
  elseif not string.match(code, "^[ -~]+$") or #code > 16 or noctalia.string.trim(code) ~= code then
    st.note = "Use 1 to 16 letters, digits or symbols for the PIN."
    render()
    return
  end
  if RUNTIME == nil or string.sub(RUNTIME, 1, 1) ~= "/" then
    st.note = "Can't send the code: there is no private folder for it."
    render()
    return
  end
  local path = string.format("%s/topshelf-bluetooth-%d-%d.secret", RUNTIME, noctalia.nowMs(), math.random(1e9))
  if noctalia.fileExists(path) then
    st.note = "Couldn't send the code. Try again."
    render()
    return
  end
  secrets[path] = true
  if not noctalia.writeFile(path, code) then
    dropSecret(path)
    st.note = "Couldn't send the code. Try again."
    render()
    return
  end
  st.code = ""
  st.note = nil
  local tag = openGeneration
  local started = run({ "noctalia", "msg", "bluetooth-pairing-submit", tostring(pairing.id), path }, function(r)
    dropSecret(path)
    if tag ~= openGeneration or not open then return end
    local problem = replyProblem(r)
    if problem then st.note = problem end
    render()
    refresh()
  end)
  if not started then
    dropSecret(path)
    st.note = "Couldn't send the code. Try again."
  end
  render()
end

-- Someone turned the service off. Starting it again brings up the system's password window, which can wait minutes.
local SERVICE_MS = 330000
local function serviceOn()
  if st.svc then return end
  local generation = openGeneration
  st.svc, st.note = true, nil
  local function finished(r)
    if generation ~= openGeneration or not open then return end
    st.svc = false
    if r.exitCode ~= 0 then
      local out = noctalia.string.trim(r.stdout or "")
      st.note = string.match(out, "[^\n]+$") or "Couldn't start Bluetooth. Try again."
    end
    render()
    refresh()
  end
  local argv = { broPath(), "bluetooth", "on" }
  local started
  if sys.LIVE_BUS() and noctalia.fileExists(HOME_BRO) then
    started = noctalia.runAsync(argv, finished, SERVICE_MS)
  else
    started = sys.act(argv, finished, nil, SERVICE_MS)
  end
  if not started then finished({ exitCode = 1 }) end
  render()
end

-- --------------------------------------------------------------------------------------------- the view
local function problemOf(d)
  if st.shellOld then return "old" end
  if d == nil then return if st.unreadable then "unreadable" else "loading" end
  if d.service == "unavailable" then return "service" end
  if d.adapter == nil then return "no_adapter" end
  if d.adapter.blocked == "hard" then return "hard" end
  if d.adapter.blocked == "soft" then return "soft" end
  if d.adapter.powered == false then return "off" end
  return nil
end

local EXPLAIN = {
  old = OLD_SHELL,
  service = "Bluetooth's background service is turned off on this computer, so BrOS can't see the radio.",
  no_adapter = "This computer has no Bluetooth radio that Linux can see. A USB Bluetooth adapter adds one.",
  hard = "Use the wireless switch or key on your computer to unblock Bluetooth.",
  soft = "Airplane mode is blocking Bluetooth. Turn Bluetooth on to look for devices.",
  off = "Bluetooth is off. Remembered devices can't reconnect until it's on.",
  unreadable = "Couldn't read Bluetooth. Check again in a moment.",
}
local SUBTITLE = { old = "session unavailable", service = "service off", no_adapter = "no radio found",
  hard = "radio blocked", soft = "radio blocked", off = "off", unreadable = "can't read", loading = "looking..." }

local function sortedGroups(d)
  local groups = { connected = {}, remembered = {}, nearby = {} }
  for _, dev in ipairs(d.devices or {}) do
    local g = groups[dev.group]
    if dev.group == "nearby" and not dev.busy then
      local scan = d.scan or {}
      if starting then continue end
      if scan.active or scan.finished then
        if dev.heard_in_scan == false then continue end
        -- Older shells only expose a count. While scanning, new addresses
        -- and changed signal readings are the evidence available to us.
        if dev.heard_in_scan == nil and previous then
          if previous[dev.address] ~= tostring(dev.rssi) then previous[dev.address] = nil end
          if scan.active and previous[dev.address] then continue end
          if scan.finished and scan.found == 0 then continue end
        end
      end
    end
    if g then g[#g + 1] = dev end
  end
  local function byName(a, b)
    local x, y = string.lower(shownName(a)), string.lower(shownName(b))
    if x ~= y then return x < y end
    return (a.address or "") < (b.address or "")
  end
  table.sort(groups.connected, byName)
  table.sort(groups.remembered, byName)
  table.sort(groups.nearby, function(a, b)   -- first_seen only: never signal or name, so rows stay put
    local x, y = tonumber(a.first_seen) or 0, tonumber(b.first_seen) or 0
    if x ~= y then return x < y end
    return (a.address or "") < (b.address or "")
  end)
  return groups
end

-- what the row shows as busy: Qoopa's flag, or our own guess for the first moments after a press
local function busyOf(dev)
  if dev.busy then st.opt[dev.address] = nil; return dev.busy end
  local o = st.opt[dev.address]
  if not o then return nil end
  local live = o.expires > noctalia.nowMs() and dev.last_error == nil
    and ((o.busy == "connecting" and not dev.connected) or (o.busy == "disconnecting" and dev.connected)
      or (o.busy == "pairing" and dev.group == "nearby") or o.busy == "forgetting")
  if not live then st.opt[dev.address] = nil; return nil end
  return o.busy
end

-- What a phone or computer may do here. `show` is what the switches say now; `set(key, on)` hears a press. Bluetooth carries
-- both directions of a call on one line, so the mic switch owns up to the call's sound too.
local function accessSwitches(kind, show, set, width, id)
  local there = if kind == "computer" then "that computer" else "the phone"
  local helper = if show.apple then " and Siri" else ""
  return ui.column({ gap = 6 }, {
    H.tile(if show.sound == true then "volume" else "volume-off", "Play its sound here",
      if show.sound == true then "Music, videos and games" else "Music, videos and games stay on " .. there,
      show.sound == true, function() set("sound", show.sound ~= true) end, width, "access-sound-" .. id),
    H.tile(if show.mic == true then "microphone" else "microphone-off", "Calls" .. helper .. " here, with this PC’s mic",
      if show.mic == true then "You hear them here and talk here" else "They stay on " .. there,
      show.mic == true, function() set("mic", show.mic ~= true) end, width, "access-mic-" .. id),
  })
end

local function toggleDetails(dev)
  st.expanded = if st.expanded == dev.address then nil else dev.address
  st.forgetFor, st.note = nil, nil
  render()
end

local function detailRows(rows, dev, d, dups)
  local off = problemOf(d) ~= nil
  local kids = {}
  local name = shownName(dev)
  kids[#kids + 1] = ui.label({ text = name, fontSize = 10.5, fontWeight = "bold", color = "on_surface", maxWidth = W - 40, maxLines = 2 })
  local facts = (KIND_WORD[dev.kind] or KIND_WORD.unknown) .. " - " .. (dev.address or "")
  if type(dev.battery) == "number" then facts = facts .. " - battery " .. math.floor(dev.battery) .. "%" end
  kids[#kids + 1] = ui.label({ text = facts, fontSize = 9, fontWeight = "medium", color = "on_surface_variant", maxWidth = W - 40, maxLines = 2 })
  local err = dev.last_error
  if type(err) == "table" and type(err.reason) == "string" and err.reason ~= "" then
    kids[#kids + 1] = ui.label({ text = err.reason, fontSize = 9.5, fontWeight = "bold", color = H.pal.warn, maxWidth = W - 40, maxLines = 3 })
  end
  local busy = busyOf(dev)
  if busy then
    kids[#kids + 1] = H.label("Working on it...", 9.5, "on_surface_variant", "medium")
  elseif st.forgetFor == dev.address then
    kids[#kids + 1] = ui.label({ text = "This removes the saved pairing. To use this device again, put it in pairing mode and pair it again.",
      fontSize = 9.5, fontWeight = "medium", color = "on_surface", maxWidth = W - 40, maxLines = 3 })
    kids[#kids + 1] = ui.row({ gap = 8, align = "center" }, {
      H.action("trash", "Forget", function()
        st.forgetFor, st.expanded = nil, nil
        verb("bluetooth-forget", { dev.address }, dev.address, "forgetting")
      end, H.pal.bad),
      H.action("x", "Keep", function() st.forgetFor = nil; render() end),
    })
  else
    -- The question about this device has the same two switches, so they're only in one place at a time.
    local asked = type(d.pairing) == "table" and type(d.pairing.access) == "table" and d.pairing.address == dev.address
    if type(dev.access) == "table" and not off and not asked then
      kids[#kids + 1] = accessSwitches(dev.kind, dev.access, function(what, on)
        dev.access[what] = on   -- shown at once; the next read says what is so
        verb("bluetooth-access", { dev.address, what, if on then "on" else "off" })
      end, W - 40, dev.address)
    end
    local acts = {}
    if dev.group == "connected" and not off then
      acts[#acts + 1] = H.action("plug-connected-x", "Disconnect", function()
        verb("bluetooth-disconnect", { dev.address }, dev.address, "disconnecting")
      end)
    elseif dev.group == "remembered" and not off then
      acts[#acts + 1] = H.action("plug", "Connect", function()
        verb("bluetooth-connect", { dev.address }, dev.address, "connecting")
      end)
    elseif dev.group == "nearby" and not off then
      acts[#acts + 1] = H.action("link", "Pair device", function()
        verb("bluetooth-pair", { dev.address }, dev.address, "pairing")
      end)
    end
    if dev.group ~= "nearby" then
      acts[#acts + 1] = H.action("trash", "Forget", function() st.forgetFor = dev.address; render() end)
    end
    if #acts > 0 then kids[#kids + 1] = ui.row({ gap = 8, align = "center" }, acts) end
    if dev.kind == "gamepad" and dev.group ~= "nearby" then
      kids[#kids + 1] = ui.row({ gap = 8 }, {
        H.action("device-gamepad-2", "Button layout", function() controllers.open(dev.address) end),
      })
    end
  end
  rows[#rows + 1] = ui.column({ key = "detail " .. dev.address, gap = 5, paddingH = 10, paddingV = 4 }, kids)
end

local function deviceRow(rows, dev, d, dups)
  local name = shownName(dev)
  local busy = busyOf(dev)
  local connected = dev.group == "connected"
  local off = problemOf(d) ~= nil
  local expanded = st.expanded == dev.address
  local right = {}
  -- Leave space for both frames, the glyph, all three row gaps and a scrollbar.
  -- A long name must ellipsize before the Details button reaches the card edge.
  local rowChrome = 24 + 16 + 14 + 3 * 8 + 10
  local rightW = 30   -- Details button. Each extra item includes its own gap.
  if type(dev.battery) == "number" then
    local p = math.clamp(math.floor(dev.battery + 0.5), 0, 100)
    table.insert(right, ui.row({ gap = 2, align = "center" }, {
      ui.glyph({ name = batteryGlyph(p), size = 12, color = if p <= 15 then H.pal.bad else "on_surface_variant" }),
      H.label(p .. "%", 9, if p <= 15 then H.pal.bad else "on_surface_variant", "medium"),
    }))
    rightW += if p == 100 then 44 elseif p >= 10 then 37 else 31
  end
  if busy then
    table.insert(right, H.label(BUSY_WORD[busy] or "working...", 9, H.pal.warn, "bold"))
    rightW += 76
  elseif connected then
    table.insert(right, H.frame({ h = 16, cut = 4, cuts = { tl = true, br = true }, ew = 1, row = true,
      padH = 1, gap = 0, fill = core.alpha(H.pal.accent, 0.2), edge = core.alpha(H.pal.accent, 0.5), lead = H.pal.accent },
      { H.label("CONNECTED", 8, H.pal.accent, "heavy") }))
    rightW += 68
  elseif type(dev.last_error) == "table" then
    table.insert(right, ui.glyph({ name = "alert-circle", size = 12, color = H.pal.warn }))
    rightW += 18
  end
  local detailTip = "Details for " .. name .. (if dups[name] then " " .. string.sub(dev.address or "", -5) else "")
  table.insert(right, H.iconButton(if expanded then "chevron-up" else "chevron-down", function() toggleDetails(dev) end,
    false, detailTip))
  rows[#rows + 1] = H.listRow("dev " .. dev.address, connected, {   -- keyed by address: reorders and renames never remount it
    ui.glyph({ name = KIND_GLYPH[dev.kind] or KIND_GLYPH.unknown, size = 14,
      color = if connected then H.pal.accent else "on_surface_variant" }),
    H.label(name, 11, if connected then "on_surface" else "on_surface_variant", if connected then "bold" else "medium",
      math.max(60, W - rowChrome - rightW)),
    ui.spacer({ flexGrow = 1 }),
    ui.row({ gap = 6, align = "center" }, right),
  }, function()
    if busy then return end
    if connected or off then toggleDetails(dev)
    elseif dev.group == "remembered" then
      verb("bluetooth-connect", { dev.address }, dev.address, "connecting")
    else
      verb("bluetooth-pair", { dev.address }, dev.address, "pairing")
    end
  end, 30)
  if expanded then detailRows(rows, dev, d, dups)
  elseif not busy and type(dev.last_error) == "table" and type(dev.last_error.reason) == "string" then
    rows[#rows + 1] = line(dev.last_error.reason, 9.5, H.pal.warn, "medium", 3)
  end
end

local function stateCard(kind, d)
  local kids = { line(EXPLAIN[kind], 10.5, "on_surface", "medium", 4) }
  local acts = {}
  if kind == "service" then
    if st.svc then
      kids[#kids + 1] = H.label("Turning on...", 10.5, H.pal.warn, "bold")
    else
      acts[#acts + 1] = H.action("bluetooth", "Turn on Bluetooth", serviceOn)
    end
  end
  if #acts > 0 then kids[#kids + 1] = ui.row({ gap = 8, align = "center" }, acts) end
  return H.card({ ui.column({ key = "state-" .. kind, gap = 8, paddingH = 8, paddingV = 8 }, kids) }, { key = "state-card" })
end

local PAIR_LINE = {
  confirm = "Does %s show this code? If the codes match, pair.",
  authorize = "%s wants to pair with this computer. Pair with it?",
  ["authorize-service"] = "%s wants to %s. Allow it?",
  ["passkey-entry"] = "Type the 6 digits shown on %s, then send them.",
  ["pin-entry"] = "Type the PIN for %s. Check the device or its instructions for the code.",
  ["display-passkey"] = "On %s, type these digits, then press Enter.",
  ["display-pin"] = "On %s, type this PIN, then press Enter.",
}

local function pairingCard(p)
  if st.codeFor ~= p.id then st.code, st.codeFor = "", p.id end   -- a new request starts with an empty field
  local who = (type(p.name) == "string" and p.name ~= "") and p.name or "this device"
  local text
  if p.kind == "authorize-service" then
    text = string.format(PAIR_LINE[p.kind], who, p.wants or "do something BrOS doesn’t recognize")
  else
    text = string.format(PAIR_LINE[p.kind] or "%s wants to pair with this computer.", who)
  end
  local kids = {
    ui.label({ text = who, fontSize = 11.5, fontWeight = "bold", color = "on_surface", maxWidth = W - 30, maxLines = 1 }),
    line(text, 10, "on_surface_variant", "medium", 3),
  }
  local digits = nil
  if p.kind == "confirm" or p.kind == "display-passkey" then
    local s = tostring(p.passkey or "")
    digits = string.rep("0", math.max(0, 6 - #s)) .. s
  elseif p.kind == "display-pin" and p.pin then
    digits = tostring(p.pin)
  end
  if digits then
    kids[#kids + 1] = ui.label({ text = digits, fontSize = 26, fontWeight = "heavy", color = H.pal.accent, maxWidth = W - 30, maxLines = 1 })
  end
  if p.kind == "display-passkey" and type(p.entered) == "number" then
    kids[#kids + 1] = H.label(string.format("%d of 6 typed", math.min(6, p.entered)), 9.5, "on_surface_variant", "medium")
  end
  -- A phone's two switches are part of pairing it: one press answers all of it.
  local choices
  if type(p.access) == "table" then
    if not st.access or st.access.id ~= p.id then
      st.access = { id = p.id, sound = p.access.sound == true, mic = p.access.mic == true, apple = p.access.apple }
    end
    local kind
    for _, dev in ipairs(st.data and st.data.devices or {}) do if dev.address == p.address then kind = dev.kind end end
    kids[#kids + 1] = accessSwitches(kind, st.access, function(what, on) st.access[what] = on; render() end, W - 30, "asked")
    choices = st.access
  end
  local function accept()
    local say = { p.id }
    if choices then
      for _, what in ipairs({ "sound", "mic" }) do say[#say + 1] = what; say[#say + 1] = if choices[what] then "on" else "off" end
    end
    verb("bluetooth-pairing-accept", say)
  end
  local acts = {}
  if p.kind == "passkey-entry" or p.kind == "pin-entry" then
    kids[#kids + 1] = ui.input({ key = "code-" .. tostring(p.id), controlSize = "sm", focus = true, flexGrow = 1,
      placeholder = if p.kind == "passkey-entry" then "6 digits" else "PIN",
      onChange = function(v) st.code = v end,
      onSubmit = function(v) st.code = v; submitCode(p) end })
    acts[#acts + 1] = H.action("arrow-right", "Send code", function() submitCode(p) end)
  elseif p.kind == "display-pin" then
    acts[#acts + 1] = H.action("check", "Done typing", function() verb("bluetooth-pairing-accept", { p.id }) end)
  elseif p.kind == "confirm" then
    acts[#acts + 1] = H.action("check", "Pair", accept)
  elseif p.kind == "authorize" or p.kind == "authorize-service" then
    acts[#acts + 1] = H.action("check", if p.kind == "authorize" then "Pair" else "Allow", accept)
  end
  acts[#acts + 1] = H.action("x", if p.kind == "authorize-service" then "Not now" else "Cancel", function() verb(if p.kind == "authorize-service" then "bluetooth-pairing-reject" else "bluetooth-pairing-cancel", { p.id }) end)
  kids[#kids + 1] = ui.row({ gap = 8, align = "center" }, acts)
  return H.card({ ui.column({ key = "pairing-" .. tostring(p.id), gap = 6, paddingH = 8, paddingV = 8 }, kids) }, { key = "pairing-card" })
end

local function countdown(ms)
  local s = math.max(0, math.ceil((tonumber(ms) or 0) / 1000))
  return string.format("%d:%02d", s // 60, s % 60)
end

render = function()
  if not open then return end
  local d = st.data
  if controllers.visible then
    if d and d.pairing then controllers.close()
    else panel.render(controllers.render()); return end
  end
  local problem = problemOf(d)
  local connectedCount = 0
  if d then for _, dev in ipairs(d.devices or {}) do if dev.group == "connected" then connectedCount += 1 end end end
  local subtitle = if problem then SUBTITLE[problem]
    elseif d and d.pairing then "pairing"
    elseif connectedCount > 0 then connectedCount .. " connected" else "not connected"
  local kids = { H.header("Bluetooth", subtitle, W) }
  local scan = d and d.scan or {}
  local scanning = starting ~= nil or scan.active == true
  local on = d ~= nil and d.adapter ~= nil and d.adapter.powered == true and d.adapter.blocked == nil
  local grow

  -- Only expose actions the radio can accept. With the service down the
  -- installer-backed action in the state card is the sole way to enable it.
  if not problem then
    kids[#kids + 1] = ui.row({ gap = 8, align = "center" }, {
      H.tile("bluetooth", "Bluetooth", "radio on", on, function() verb("bluetooth-disable") end, (W - 8) / 2),
      H.tile(if scanning then "player-stop" else "radar-2", if scanning then "Stop" else "Find devices",
        if starting then "Looking…" elseif scanning then "scanning " .. countdown(scan.ends_in_ms) else "look nearby", scanning, function()
          if starting then return end
          verb(if scanning then "bluetooth-scan-stop" else "bluetooth-scan-start")
        end, (W - 8) / 2),
    })
  elseif problem == "off" or problem == "soft" then
    kids[#kids + 1] = H.tile("bluetooth-off", "Turn on Bluetooth", "radio off", false,
      function() verb("bluetooth-enable") end, W)
  end

  if d and type(d.pairing) == "table" and not st.shellOld then kids[#kids + 1] = pairingCard(d.pairing) end
  if problem and problem ~= "loading" then kids[#kids + 1] = stateCard(problem, d) end

  if d and problem ~= "old" and problem ~= "service" and problem ~= "no_adapter" then
    local groups = sortedGroups(d)
    local dups, seen = {}, {}
    for _, dev in ipairs(d.devices or {}) do
      local n = shownName(dev)
      if seen[n] then dups[n] = true end
      seen[n] = true
    end
    local rows = {}
    local function group(title, list)
      if #list == 0 then return end
      rows[#rows + 1] = H.caption(title)
      for _, dev in ipairs(list) do deviceRow(rows, dev, d, dups) end
    end
    group("Connected", groups.connected)
    group("Remembered", groups.remembered)
    if not problem then
      if #groups.nearby > 0 then
        rows[#rows + 1] = H.caption(if scanning then "Nearby - looking..." else "Nearby")
        for _, dev in ipairs(groups.nearby) do deviceRow(rows, dev, d, dups) end
      elseif scanning then
        rows[#rows + 1] = H.caption("Nearby")
        rows[#rows + 1] = line("Looking...", 10, "on_surface_variant", "medium", 1)
      elseif scan.finished == true and (tonumber(scan.found) or 0) == 0 then
        rows[#rows + 1] = H.caption("Nearby")
        rows[#rows + 1] = ui.column({ key = "empty-scan", gap = 6, paddingH = 8, paddingV = 4 }, {
          line("Nothing found nearby. Put the device in pairing mode (usually hold its Bluetooth button until a light blinks), keep it close, then retry.",
            10, "on_surface_variant", "medium", 4),
          ui.row({ gap = 8 }, { H.action("refresh", "Retry", function() verb("bluetooth-scan-start") end) }),
        })
      end
    end
    if #rows == 0 and not problem then
      rows[#rows + 1] = ui.column({ key = "no-devices", paddingH = 8, paddingV = 6 }, {
        line("No devices yet. Choose Find devices, with the device in pairing mode.", 10, "on_surface_variant", "medium", 3),
      })
    end
    if #rows > 0 then
      kids[#kids + 1] = H.scroll({ key = "devices-" .. openGeneration,
        reveal = st.expanded and ("detail " .. st.expanded) or nil }, { H.card(rows, { gap = 3 }) })
      grow = #kids
    end
  end

  if st.note then kids[#kids + 1] = line(st.note, 10, H.pal.warn, "bold", 3) end
  kids[#kids + 1] = ui.row({ gap = 8, justify = "end" }, {
    H.action("device-gamepad-2", "Controllers", function() controllers.open() end),
    ui.spacer({ flexGrow = 1 }),
    H.action("refresh", "Refresh", function() st.note = nil; refresh() end),
  })
  panel.render(H.stage(kids, { gap = 10, width = W, grow = grow }))
end
H.bind(panel, function() render() end)

-- ----------------------------------------------------------------------------------------- entry points
function onOpen()
  open = true
  openGeneration += 1
  H.opened()
  if sys.LIVE_BUS() then H.PROBE = false end   -- real capture, no bounds marks
  panel.setWantsSecondTicks(true)
  starting, previous = nil, nil
  st.data, st.shellOld, st.unreadable = nil, false, false
  st.expanded, st.forgetFor, st.note, st.ticks, st.reading, st.again = nil, nil, nil, 0, false, false
  render()
  refresh()
end

function onFrameTick() if open then H.tick() end end

-- The headless test bed presses named controls and swaps fixtures (see test/actions-check.sh).
function onIpc(event, payload)
  if not H.TEST then return end
  if event == "press-all" then H.pressAll()
  elseif event == "press" then H.press(payload)
  elseif event == "hover" then H.hoverSim(payload)
  elseif event == "refresh" then refresh()
  elseif event == "state" then
    -- `state NAME`: show a sub-fixture (bluetooth_states.NAME); `state default` or an empty name goes back
    st.fakeState = if payload == nil or payload == "" or payload == "default" then nil else payload
    st.expanded, st.forgetFor, st.note = nil, nil, nil
    refresh()
  end
end

function onClose()
  open = false
  panel.setWantsSecondTicks(false)
  controllers.close()
  st.access = nil
  st.code, st.codeFor, st.note, st.expanded, st.forgetFor, st.opt, st.ticks = "", nil, nil, nil, nil, {}, 0
  st.svc = false
  for path in pairs(secrets) do dropSecret(path) end
end

function onExit()
  for path in pairs(secrets) do dropSecret(path) end
end

-- while open: re-read Qoopa's state (2 s, or 1 s during a scan, a pairing request or a busy device; see refreshTicks)
function update()
  if not open then return end
  st.ticks += 1
  if st.ticks >= refreshTicks() then refresh() end
end
