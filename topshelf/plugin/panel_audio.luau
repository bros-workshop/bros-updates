--!nonstrict
-- Top Shelf Mixer (the panel the bar's volume widget opens). "Firefox at 80%, the game at 50%": one row per app with its
-- own level, mute and the device it plays on; the master and the microphone are quieter rows around them.
-- One implementation: the panel never runs pactl or pw-*. It reads `bro mixer state --json` and changes things only through
-- `bro mixer ... --json` (mixer/mixer.py verifies each change before it reports it). Cost: a query on open, after the
-- last change settles, and every 2 s while open; nothing while closed (a read queued before a close is dropped by the
-- gate file before it starts `bro`).
--
-- Changes are slow-ish (each waits for the audio service to save it), so they are COALESCED: at most one command in
-- flight per target (an app or a device, and one property); while it runs only the newest wanted value is kept and sent
-- when the first returns. A level or mute shows the wanted value at once (`over`, drawn in the accent color while it is
-- in flight) until the audio service says the same. A move or the end of a timed move is never drawn as done before
-- the mixer confirms it: the row says "Moving to ..." / "Ending ...", then shows the mixer's own reply and the re-read.
--
-- What is worth a row: apps that play now, a phone that is connected, and apps somebody set (in one closed line while they
-- are quiet). Names and the sentences about devices come from mixer.py, so the panel, `bro` and Big Bro say the same.
local core = require("./lib/core.luau")
local H = require("./lib/house.luau")
local sys = require("./lib/sys.luau")

local W = 376      -- panel width 404 - 2 x Noctalia's panel padding (14, Style::panelPadding)
-- Card cuts and padding plus rounding, then Qoopa's 3-unit thumb and 8-unit gap.
-- Keep the level controls in the same place whether the list needs to scroll or not.
local CW = W - 26 - 11
local pal = H.pal
local SEG = 30     -- fader segments: 5 points each, 0..150
local MAXPCT = 150
local NOTE_MS = 6500

local S = nil              -- the newest state (`bro mixer state --json`) with the user's pending changes laid over it
local fault = nil          -- plain words when the state could not be read
local open = false
local gen = 0              -- how many times the panel opened
local render
local labels = {}          -- device node name -> label ever seen (a device that was unplugged is not in the state any more)
local heard = {}           -- app key -> true once it played while the panel was open: stopping doesn't take its row away

local V = { view = "first", layout = "list", picker = nil, dest = nil, idle = false, hover = nil, notes = {}, patchApp = nil,
  moving = {} }             -- moving: route key -> { label = what the row says while the mixer works }
local K = { on = false, id = nil, typed = nil, reveal = nil }
local focusList = {}
-- receipts for the guarded bed (TOPSHELF_MIXER_TRACE=1): what each render shows and every command and reply, in the log
local TRACE = noctalia.getenv("TOPSHELF_MIXER_TRACE") == "1"
local lastShown = nil
local function trace(s) if TRACE then noctalia.log("topshelf mixer trace " .. s) end end

-- ----------------------------------------------------------------------------------------------- small helpers
local function clamp(v, lo, hi) return math.max(lo, math.min(hi, v)) end

local function broPath()
  local bro = (noctalia.getenv("HOME") or "") .. "/.local/bin/bro"
  return if noctalia.fileExists(bro) then bro else "bro"
end

local function deepcopy(t)
  if type(t) ~= "table" then return t end
  local out = {}
  for k, v in pairs(t) do out[k] = deepcopy(v) end
  return out
end

local function nowMs() return noctalia.nowMs() end

local function note(id, text, warn)
  V.notes[id] = { text = text, till = nowMs() + NOTE_MS, warn = warn }
  trace("note " .. id .. (if warn then " WARN " else " ") .. text)
end

-- the mixer's own sentence, without the spoken hint (the row has its own End now button)
local function replyText(s)
  s = noctalia.string.trim(s or "")
  s = string.gsub(s, "%s*Say '[^']*' to end it now%.?", "")
  return s
end

local function liveNote(id)
  local n = V.notes[id]
  if n and id ~= "panel" and n.till < nowMs() then V.notes[id] = nil; return nil end
  return n
end

-- ----------------------------------------------------------------------------------------------- the state
local function index(st)
  st.devByName, st.outs, st.ins = {}, {}, {}
  for _, d in ipairs(st.devices or {}) do
    st.devByName[d.name] = d
    labels[d.name] = d.label
    table.insert(if d.kind == "output" then st.outs else st.ins, d)
  end
  -- a jack that shares one device with the built-in microphone: the end not in use can be chosen, and nothing else
  st.mics = table.clone(st.ins)
  for _, d in ipairs(st.other_mics or {}) do table.insert(st.mics, d) end
  st.playing, st.idle, st.recorders, st.phones = {}, {}, {}, {}
  for _, a in ipairs(st.apps or {}) do
    local hears = if a.kind == "recording" then a else a.recording
    if a.phone then
      table.insert(st.phones, a)
    elseif a.running then
      if a.kind ~= "recording" then table.insert(st.playing, a); heard[a.app_key] = true end
    elseif a.kind ~= "recording" and (a.set or heard[a.app_key]) then
      table.insert(st.idle, a)
    end
    if hears and #(hears.streams or {}) > 0 then table.insert(st.recorders, a) end
  end
  st.ovr = {}
  for _, o in ipairs(st.overrides or {}) do st.ovr[(o.app_key or "") .. "|" .. (o.kind or "playback")] = o end
end

local function devLabel(name)
  if not name then return nil end
  local d = S and S.devByName and S.devByName[name]
  if d then return d.label end
  return labels[name] or (S and S.gone and S.gone[name]) or "a device that is gone"
end

local function secOf(a, kind)      -- the playback or recording side of an app
  if kind == "recording" and a.kind ~= "recording" then return a.recording end
  return a
end

local function findApp(st, ak)
  for _, a in ipairs(st.apps or {}) do if a.app_key == ak then return a end end
end

local function defaultName(kind)   -- "output" | "input": where sound really goes / comes from
  local d = S and S.default and S.default[kind]
  return d and (d.effective or d.chosen)
end

-- pending changes: key -> function(state) that lays the wanted value over a fresh state. Kept while the key is busy
-- (command in flight or queued) or held for a moment after it returned; in the fixture bed (FAKE) for good, because
-- nothing there would ever report the change back.
local over = {}
local inflight, pending = {}, {}
local function busy(key) return inflight[key] ~= nil or pending[key] ~= nil or sys.held(key) end

local function applyOver(st)
  for key, fn in pairs(over) do
    if sys.FAKE() or busy(key) then fn(st) else over[key] = nil end
  end
  index(st)
end

local function wanted(key, fn)
  over[key] = fn
  sys.hold(key, 2500)
  fn(S)
  index(S)
end

-- ----------------------------------------------------------------------------------------------- reading
local pollTok = 0
local function anyBusy()
  for _ in pairs(inflight) do return true end
  for _ in pairs(pending) do return true end
  return false
end

-- The gate: while the panel is open this file holds the token of the newest read chain. A delayed read checks it with
-- shell builtins after its sleep and only then starts `bro`, so closing the panel (the file is removed) or a newer read
-- (a new token) stops a queued read before it costs anything but the sleeping shell.
local function gatePath()
  local rt = noctalia.getenv("XDG_RUNTIME_DIR")
  if not rt or rt == "" then return nil end
  return rt .. "/topshelf-mixer-panel.open"
end
local function writeGate(tok)
  local p = gatePath()
  if not p then return false end
  local ok = pcall(noctalia.writeFile, p, tostring(tok) .. "\n")
  return ok and noctalia.fileExists(p)
end
local function dropGate()
  local p = gatePath()
  if p and noctalia.fileExists(p) then pcall(noctalia.removeFile, p) end
end

-- Reads chain themselves while the panel is open: each finished read starts the next one 2 s later (`sleep 2; exec bro ...`
-- is one shell, so the wait costs one extra process, not a timer). The plugin's own update() timer is NOT used: measured in the
-- bed, setUpdateInterval at open never re-armed it (the interval chosen at load stuck), so a 2 s read driven from update() never
-- ran. A newer read (open, after a change settled) supersedes older ones: their answers are dropped and their chain ends.
local function refresh(delayed)
  if sys.FAKE() then
    local probe = sys.probe()
    if S == nil or V.fixture ~= probe then
      V.fixture = probe
      S = deepcopy(sys.fixture().mixer or {})
      over = {}
      index(S)
    end
    fault = nil
    render()
    return
  end
  if not open then return end
  pollTok += 1
  local tok = pollTok
  local argv = { broPath(), "mixer", "state", "--json" }
  local gate = gatePath()
  if gate and not writeGate(gen .. "." .. tok) then gate = nil end
  if delayed and gate then
    argv = { "sh", "-c", 'sleep 2; read -r t < "$1" 2>/dev/null || exit 0; [ "$t" = "$2" ] || exit 0; shift 2; exec "$@"',
      "sh", gate, gen .. "." .. tok, argv[1], argv[2], argv[3], argv[4] }
  elseif delayed then
    argv = { "sh", "-c", 'sleep 2; exec "$@"', "sh", argv[1], argv[2], argv[3], argv[4] }
  end
  sys.query(argv, nil, function(r)
    if tok ~= pollTok or not open then return end
    if delayed and (r.exitCode or 0) == 0 and noctalia.string.trim(r.stdout or "") == "" then return end   -- gated off
    local ok, data = pcall(noctalia.json.decode, r.stdout or "")
    if r.exitCode == 0 and ok and type(data) == "table" and data.apps then
      fault = nil
      V.fixture = "real"
      applyOver(data)
      S = data
      for key, move in pairs(V.moving) do
        if move.ended then V.moving[key] = nil end
      end
    else
      local said = (ok and type(data) == "table" and data.error) or noctalia.string.trim(r.stderr or "")
      fault = if said and said ~= "" then said
        else "The audio service did not answer. Check that sound is running, then try again."
      if r.timedOut then fault = "The audio service took too long to answer. Try again in a moment." end
    end
    render()
    if open then refresh(true) end
  end)
end

-- ----------------------------------------------------------------------------------------------- acting (coalesced)
local function settle()
  if anyBusy() or not open then return end
  refresh()           -- a new read supersedes any still running: it may carry the old value
end

-- the mixer's --json reply: { ok = true, message = ..., ... } or { ok = false, error = ... }
local function reply(r)
  local out = noctalia.string.trim(r.stdout or "")
  if sys.TEST and out == "" and (r.exitCode or 0) == 0 then      -- the bed only logs actions (lib/sys.luau)
    return true, { ok = true, message = "Test bed: logged, not run." }, "Test bed: logged, not run."
  end
  local ok, data = pcall(noctalia.json.decode, out)
  if not ok or type(data) ~= "table" then data = nil end
  local good = (r.exitCode or 0) == 0 and data ~= nil and data.ok ~= false
  local said = (data and (data.message or data.error)) or noctalia.string.trim(r.stderr or "") or ""
  if not good and said == "" then said = "The audio service said no." end
  return good, data or {}, said
end

local function pump(key)
  local job = pending[key]
  if not job then return end
  pending[key] = nil
  inflight[key] = true
  trace("send " .. noctalia.json.encode(job.argv))
  local started = sys.act(job.argv, function(r)
    inflight[key] = nil
    sys.hold(key, 700)
    local good, data, said = reply(r)
    trace("reply " .. key .. " exit=" .. tostring(r.exitCode) .. " ok=" .. tostring(good) .. " " .. said)
    if not good then over[key] = nil end
    if job.onDone then
      job.onDone(good, data, said)
    elseif not good then
      if job.noteId then note(job.noteId, "Not done. " .. said, true) end
    elseif job.noteId and string.find(said, "could not confirm", 1, true) then
      note(job.noteId, replyText(said), true)
    elseif job.noteId and job.okNote then
      note(job.noteId, job.okNote)
    end
    if open then render() end
    if pending[key] then pump(key) else settle() end
  end)
  if started == false then
    inflight[key] = nil
    over[key] = nil
    if job.onDone then job.onDone(false, {}, "The mixer could not be started.")
    elseif job.noteId then note(job.noteId, "Not done. The mixer could not be started.", true) end
  end
end

-- words: the words after `bro mixer`. A newer request for the same key replaces one still waiting.
-- o.noteId: the row that gets the outcome; o.okNote: its text once the mixer confirmed; o.onDone(ok, data, said) instead
local function send(key, words, o)
  o = o or {}
  local argv = { broPath(), "mixer" }
  for _, w in ipairs(words) do table.insert(argv, w) end
  table.insert(argv, "--json")
  pending[key] = { argv = argv, noteId = o.noteId, okNote = o.okNote, onDone = o.onDone }
  if not inflight[key] then pump(key) end
end

local function recFlag(kind, words)
  if kind == "recording" then table.insert(words, 2, "--recording") end
  return words
end

-- the next level for a relative step, exactly as mixer.py's next_level: up never crosses 100 unless already above it
local function stepLevel(cur, d)
  cur = cur or 0
  if d < 0 then return math.max(0, cur + d) end
  if cur > 100 then return math.min(MAXPCT, cur + d) end
  return math.min(100, cur + d)
end

local function setAppLevel(a, kind, v)
  v = clamp(math.round(v), 0, MAXPCT)
  local key = "al:" .. a.app_key .. ":" .. kind
  local id = "app:" .. a.app_key .. ":" .. kind
  wanted(key, function(st)
    local x = findApp(st, a.app_key)
    local s = x and secOf(x, kind)
    if s then
      s.level = v
    end
  end)
  local text = a.app .. " at " .. v .. "%, remembered for next time" .. (if v > 100 then ". Above 100% can distort" else "")
  if #((secOf(a, kind) or {}).streams or {}) > 1 then text = text .. ". Sets all of its " .. #secOf(a, kind).streams .. " sounds" end
  if not a.running then text = a.app .. " starts at " .. v .. "% the next time it plays" end
  send(key, recFlag(kind, { "app-volume", a.app_key, tostring(v) }), { noteId = id, okNote = text .. "." })
  render()
end

local function setAppMute(a, kind, on)
  local key = "am:" .. a.app_key .. ":" .. kind
  local id = "app:" .. a.app_key .. ":" .. kind
  wanted(key, function(st)
    local x = findApp(st, a.app_key)
    local s = x and secOf(x, kind)
    if a.phone and kind == "recording" then
      if x.calls then x.calls.here = not on end
    elseif s then s.mute = on end
  end)
  local text = if on then a.app .. " is muted. Its level stays where it was." else a.app .. " is back on."
  if a.phone and kind == "recording" then
    text = if on then "They stay there next time too." else "They come here next time too."
  end
  send(key, recFlag(kind, { "app-mute", a.app_key, if on then "on" else "off" }), { noteId = id, okNote = text })
  render()
end

local function setDeviceLevel(d, v)
  v = clamp(math.round(v), 0, MAXPCT)
  local key = "dv:" .. d.name
  wanted(key, function(st)
    local x = st.devByName and st.devByName[d.name]
    if x then x.volume = v end
  end)
  send(key, { "volume", d.name, tostring(v) }, { noteId = "dev:" .. d.name })
  render()
end

local function setDeviceMute(d, on)
  local key = "dm:" .. d.name
  wanted(key, function(st)
    local x = st.devByName and st.devByName[d.name]
    if x then x.mute = on end
  end)
  send(key, { "mute", d.name, if on then "on" else "off" }, { noteId = "dev:" .. d.name })
  render()
end

-- route changes are never drawn as done before the mixer says so: V.moving holds what the row says meanwhile
local function routeDone(mkey, noteId)
  return function(good, _, said)
    V.moving[mkey] = nil
    note(noteId, if good then replyText(said) else "Not done. " .. said, not good)
  end
end

local function makeDefault(d)
  local kind = d.kind
  local key = "dd:" .. kind
  V.moving[key] = { label = "Switching to " .. d.label .. "…" }
  send(key, { "default", kind, d.name }, { onDone = routeDone(key, "dev:" .. d.name) })
  V.picker = nil
  render()
end

-- move an app (device nil = follow the default); duration "30 minutes" etc. makes it a timed move
local function moveApp(a, kind, d, duration)
  local key = "ar:" .. a.app_key .. ":" .. kind
  local id = "app:" .. a.app_key .. ":" .. kind
  if K.on then K.id, K.reveal = id, id end
  V.notes[id] = nil
  local label
  if d and duration then label = "Moving to " .. d.label .. " for " .. string.gsub(string.gsub(duration, " minutes", " min"), " hours?", " h") .. "…"
  elseif d then label = "Moving to " .. d.label .. "…"
  else label = "Going back to the default…" end
  V.moving[key] = { label = label }
  local words = { "move", a.app_key, if d then d.name else "default" }
  if duration then for w in string.gmatch("for " .. duration, "%S+") do table.insert(words, w) end end
  send(key, recFlag(kind, words), { onDone = routeDone(key, id) })
  V.dest = nil
  render()
end

local function endMove(o)
  local key = "bk:" .. o.id
  local id = "app:" .. o.app_key .. ":" .. (o.kind or "playback")
  if V.moving[key] then return end
  if K.on then K.id, K.reveal = id, id end
  V.notes[id] = nil
  V.moving[key] = { label = "Ending…" }
  send(key, { "back", o.id }, { onDone = function(good, data, said)
    -- A completed return must not flash the old timer and End button while
    -- the graph is being read again. Cancel outstanding reads of the old route.
    if good and not sys.FAKE() then
      pollTok += 1
      V.moving[key] = { label = "Checking route…", ended = true }
      if anyBusy() then refresh() end  -- otherwise pump calls settle immediately
    else
      V.moving[key] = nil
    end
    local st = data.statuses and data.statuses[1]
    -- "superseded": someone moved it by hand since; "gone": the app is unknown now. Both are said plainly.
    note(id, if good then replyText(said) else "Not ended. " .. said, (not good) or st == "superseded" or st == "gone")
  end })
  render()
end

-- ----------------------------------------------------------------------------------------------- icons and glyphs
local TYPE_GLYPH = { headphones = "headphones", headset = "headset", speakers = "device-speaker", display = "device-tv",
  microphone = "microphone" }
local function typeGlyph(t) return TYPE_GLYPH[t] or "device-unknown" end

-- a device's glyph; an unknown type says so on hover, and its text label says so where there is room
local function devGlyph(d, size, color)
  local g = ui.glyph({ name = typeGlyph(d and d.type), size = size or 14, color = color or "on_surface_variant" })
  if d and TYPE_GLYPH[d.type] == nil then
    return ui.row({ tooltip = "Unknown device type", align = "center" }, { g })
  end
  return g
end

local iconCache = {}
local function appIconPath(a)
  local key = a.app_key
  if iconCache[key] == nil then
    local path
    for _, cand in ipairs({ a.icon, a.binary, a.app }) do
      if cand and cand ~= "" then
        path = noctalia.appIconPath(cand, 40)
        if path then break end
      end
    end
    iconCache[key] = path or false
  end
  return iconCache[key] or nil
end

local function appIcon(a, size)
  local ours = if a.phone then "device-mobile" else string.match(a.icon or "", "^glyph:(.+)$")
  if ours then
    return ui.row({ width = size, height = size, align = "center", justify = "center" }, {
      ui.glyph({ name = ours, size = size - 2, color = pal.accent }) })
  end
  local p = appIconPath(a)
  if p then return ui.image({ path = p, width = size, height = size, radius = 4, fit = "contain" }) end
  return ui.row({ width = size, height = size, align = "center", justify = "center" }, {
    ui.glyph({ name = if string.match(a.icon or "", "^steam_icon_") then "device-gamepad-2" else "app-window", size = size - 4, color = "on_surface_variant" }) })
end

-- ----------------------------------------------------------------------------------------------- text pieces
local function txt(text, size, color, weight, maxW, lines)
  return ui.label({ text = text or "", fontSize = size or 10, color = color or "on_surface", fontWeight = weight or "medium",
    maxLines = lines or 1, maxWidth = maxW })
end

local function pct(v) return if v == nil then "–" else string.format("%d%%", v) end

local function dotted(...) return table.concat({ ... }, " · ") end

-- an interactive row/column (registered for the test bed's press IPC under `key`); hover only restyles
local function clickable(key, onClick, props, kids, column)
  local click = H.target(key, onClick)
  props.onClick = click
  props.onHover = function(state)
    local on = state == "true"
    if (V.hover == key) ~= on then
      V.hover = if on then key else nil
      if open then H.guard("hover", render) end
    end
  end
  return (if column then ui.column else ui.row)(props, kids)
end

local function hoverFill(key) return if V.hover == key then "surface_container/0.55" else "surface_container/0.28" end

-- ----------------------------------------------------------------------------------------------- focus
-- a level row (app, device) or a plain item the keyboard can reach: ↑/↓ move the rail between them
local function focusable(spec)
  table.insert(focusList, spec)
  return K.on and K.id == spec.id
end

local function railed(id, focused, kids, gap)
  return ui.row({ key = "r:" .. id, gap = 4, align = "stretch" }, {
    ui.box({ width = 2.5, height = 0, radius = 1, fill = if focused then pal.accent else "#00000000", softness = if focused then 1.5 else 1 }),
    ui.column({ gap = gap or 4, width = CW - 8, fill = if focused then "surface_container/0.40" else "#00000000", radius = 4,
      paddingH = 3, paddingV = 2 }, kids),
  })
end

local function numberNode(id, level, mute, size, inFlight)
  local typed = K.typed and K.typed.id == id and K.typed.text
  if typed then
    return txt(typed .. "_", size or 12, pal.accent, "heavy")
  elseif mute then
    return txt("Muted", size or 12, if inFlight then pal.accent else pal.warn, "heavy")
  end
  -- accent = asked for, not yet confirmed by the audio service
  return txt(pct(level), size or 12, if inFlight then pal.accent else "on_surface", "bold")
end

-- ----------------------------------------------------------------------------------------------- faders
local function fader(level, onSet, o)
  local v = clamp((level or 0) / MAXPCT, 0, 1)
  return H.ledSlider(v, SEG, function(x) onSet(math.round(x * MAXPCT)) end,
    { w = o.w or 8, h = o.h or 12, gap = o.gap or 2, muted = o.muted, mode = o.mode, label = o.label })
end

local function muteButton(muted, subject, onToggle, mic)
  return H.iconButton(if muted then (if mic then "microphone-off" else "volume-off") else (if mic then "microphone" else "volume"),
    onToggle, not muted, (if muted then "Unmute " else "Mute ") .. subject)
end

-- ----------------------------------------------------------------------------------------------- device picker
local function pickerRows(rows, devs, currentName, onPick, keyPrefix, defaultName_)
  for _, d in ipairs(devs) do
    local on = d.name == currentName
    local id = keyPrefix .. d.name
    local f = focusable({ id = id, item = true, activate = function() onPick(d) end, parent = V.pickerParent })
    rows[#rows + 1] = H.listRow(keyPrefix .. d.label, on or f, {
      devGlyph(d, 14, if on then pal.accent else "on_surface_variant"),
      ui.column({ gap = 0 }, {
        txt(d.label, 10.5, if on then "on_surface" else "on_surface_variant", if on then "bold" else "medium", CW - 130),
        if TYPE_GLYPH[d.type] == nil then txt("Unknown device type", 8, "on_surface_variant", "medium", CW - 130) else ui.spacer({ height = 0 }),
      }),
      ui.spacer({ flexGrow = 1 }),
      if on then ui.row({ gap = 4, align = "center" }, {
        ui.glyph({ name = "check", size = 12, color = pal.accent }),
        txt(defaultName_ or "here", 9, pal.accent, "bold"),
      }) else ui.spacer({ width = 0 }),
    }, function() onPick(d) end, if TYPE_GLYPH[d.type] == nil then 34 else 28)
  end
end

local function deviceChip(key, d, name, open_)
  return clickable(key, function()
    local which = if key == "All sound device" then "master" else "mic"
    V.picker = if V.picker == which then nil else which
    V.dest = nil
    if V.picker then
      V.pickerParent = if which == "master" then "master" else "mic"
    end
    render()
  end, { gap = 5, align = "center", fill = hoverFill(key), radius = 7, paddingH = 7, paddingV = 4 }, {
    devGlyph(d, 14, pal.accent),
    txt(d and d.label or devLabel(name) or "No device", 10.5, "on_surface", "bold", 170),
    ui.glyph({ name = if open_ then "chevron-up" else "chevron-down", size = 12, color = "on_surface_variant" }),
  })
end

-- ----------------------------------------------------------------------------------------------- master and microphone
-- why sound isn't where it was sent, in the mixer's words, or a change on its way; nil when there is nothing to say
local function defaultNote(kind)
  local moving = V.moving["dd:" .. kind]
  local d = S.default and S.default[kind]
  if moving then return txt(moving.label, 9, pal.accent, "medium", CW - 12, 2) end
  if d and d.line then return txt(d.line, 9.5, if d.calm then "on_surface_variant" else pal.warn, "medium", CW - 12, 3) end
end

local function levelRow(id, d, subject, mic, o)
  o = o or {}
  local focused = focusable({ id = id, ident = "dev:" .. d.name, name = d.label, level = function() return d.volume end,
    set = function(v) setDeviceLevel(d, v) end, mute = function() setDeviceMute(d, not d.mute) end, activate = o.activate })
  return railed(id, focused, {
    ui.row({ gap = 8, align = "center" }, {
      muteButton(d.mute, subject, function() setDeviceMute(d, not d.mute) end, mic),
      fader(d.volume, function(v) setDeviceLevel(d, v) end, { w = 5.1, h = o.h or 10, gap = 2, muted = d.mute,
        mode = if mic then "accent" else "deck", label = subject .. " volume" }),
      ui.row({ width = 52, justify = "end" }, { numberNode(id, d.volume, d.mute, 12, busy("dv:" .. d.name) or busy("dm:" .. d.name)) }),
    }),
  })
end

local function deviceNote(d)
  local n = liveNote("dev:" .. d.name)
  if n then return txt(n.text, 9, if n.warn then pal.warn else "on_surface_variant", "medium", CW - 12, 2) end
end

local function masterCard()
  local name = defaultName("output")
  local d = S.devByName[name]
  local kids = {}
  local head = {
    txt("All sound", 11, "on_surface_variant", "bold"),
    ui.spacer({ flexGrow = 1 }),
  }
  if d then head[#head + 1] = deviceChip("All sound device", d, name, V.picker == "master") end
  kids[#kids + 1] = ui.row({ gap = 8, align = "center" }, head)
  kids[#kids + 1] = defaultNote("output")
  if d then
    kids[#kids + 1] = levelRow("master", d, "all sound", false, { activate = function() V.picker = if V.picker == "master" then nil else "master"; V.pickerParent = "master"; render() end })
    local n = deviceNote(d)
    if n then kids[#kids + 1] = n end
  else
    kids[#kids + 1] = txt("No output device is connected.", 10, pal.warn, "bold", CW - 12)
  end
  if V.picker == "master" then
    local rows = { txt("Changes where all apps play unless an app was moved", 9, "on_surface_variant", "medium", CW - 12, 2) }
    pickerRows(rows, S.outs, name, makeDefault, "out ", "default")
    kids[#kids + 1] = ui.column({ gap = 2 }, rows)
  end
  return H.card(kids, { gap = 6, fill = "surface_container/0.10", key = "mx-master" .. (V.picker == "master" and "p" or "") })
end

-- ----------------------------------------------------------------------------------------------- an app
-- A stream can still point at the old PipeWire serial after replug.
-- Check the current device list before calling the remembered name unplugged.
local function unplugged(s)
  return s.chosen and not S.devByName[s.chosen]
end

-- a connected phone that is quiet has no stream, so its place is the one it will take when it plays
local function placed(a, kind)
  local s = secOf(a, kind)
  if not a.phone or #(s.streams or {}) > 0 then return s.chosen, s.effective end
  local route = s.remembered and s.remembered.route
  local fallback = defaultName(if kind == "recording" then "input" else "output")
  return route, if route and S.devByName[route] then route else fallback
end

local function routeText(a, kind)
  local s = secOf(a, kind)
  local mv = V.moving["ar:" .. a.app_key .. ":" .. kind]
  if mv then return mv.label, nil, false, true end
  local timed = S.ovr[a.app_key .. "|" .. kind]
  local back = timed and V.moving["bk:" .. timed.id]
  if back and back.ended then return back.label, nil, false, true end
  local verb = if kind == "recording" then "Records from" else "Plays on"
  local chosen, eff = placed(a, kind)
  local effLabel = devLabel(eff)
  if chosen and eff ~= chosen then
    local now = if eff then verb .. " " .. effLabel else "Nowhere to play yet"
    local gone = S.devByName[chosen] == nil
    return now .. (if gone then ", because " .. devLabel(chosen) .. " isn't connected" else ". Pick " .. devLabel(chosen) .. " again to switch"), eff, true
  end
  if chosen then return verb .. " " .. effLabel, eff, false end
  if eff then return verb .. " " .. effLabel .. (if a.phone then ", like this PC's own sound" else " · follows the default"), eff, false end
  return "Not connected to a device yet", nil, false
end

local function destList(a, kind, id)
  local chosen, effective = placed(a, kind)
  local devs = if kind == "recording" then S.ins else S.outs
  local rows = {}
  local dst = V.dest
  local function apply(d, dur) moveApp(a, kind, d, dur) end
  local verb = if kind == "recording" then "Record " else "Play "
  if dst.step == "timed" then
    local f = focusable({ id = id .. ":back", item = true, parent = id, activate = function() dst.step = "list"; render() end })
    rows[#rows + 1] = H.listRow("Back to " .. a.app, (false) or f, {
      ui.glyph({ name = "chevron-left", size = 12, color = pal.accent }), txt("Back", 10, "on_surface", "bold") },
      function() dst.step = "list"; render() end, 24)
    rows[#rows + 1] = txt("Put it back after", 9, "on_surface_variant", "bold")
    local chips = {}
    for _, o in ipairs({ { "30 min", "30 minutes" }, { "1 h", "1 hour" }, { "2 h", "2 hours" } }) do
      local sel = dst.dur == o[2]
      chips[#chips + 1] = clickable("Put back after " .. o[1], function() dst.dur = o[2]; render() end,
        { gap = 4, align = "center", fill = if sel then core.alpha(pal.accent, 0.22) else hoverFill("pb" .. o[1]), radius = 7,
          border = if sel then pal.accent else "outline_variant/0.5", borderWidth = 1, paddingH = 9, paddingV = 4 }, {
          if sel then ui.glyph({ name = "check", size = 11, color = pal.accent }) else ui.spacer({ width = 0 }),
          txt(o[1], 10, if sel then "on_surface" else "on_surface_variant", "bold") })
    end
    rows[#rows + 1] = ui.row({ gap = 6 }, chips)
    rows[#rows + 1] = txt(verb .. a.app .. " on…", 9, "on_surface_variant", "bold")
    for _, d in ipairs(devs) do
      local f = focusable({ id = id .. ":t:" .. d.name, item = true, parent = id, activate = function() apply(d, dst.dur) end })
      rows[#rows + 1] = H.listRow("Timed " .. a.app .. " to " .. d.label, (false) or f, {
        devGlyph(d, 14), txt(d.label, 10.5, "on_surface_variant", "medium", CW - 110), ui.spacer({ flexGrow = 1 }),
        txt(string.gsub(string.gsub(dst.dur, " minutes", " min"), " hours?", " h"), 9, "on_surface_variant", "medium") },
        function() apply(d, dst.dur) end, 28)
    end
  else
    rows[#rows + 1] = txt(verb .. a.app .. " on", 9, "on_surface_variant", "bold")
    for _, d in ipairs(devs) do
      local on = chosen == d.name
      local f = focusable({ id = id .. ":m:" .. d.name, item = true, parent = id, activate = function() apply(d) end })
      rows[#rows + 1] = H.listRow("Move " .. a.app .. " to " .. d.label, (on) or f, {
        devGlyph(d, 14, if on then pal.accent else "on_surface_variant"),
        ui.column({ gap = 0 }, {
          txt(d.label, 10.5, if on then "on_surface" else "on_surface_variant", if on then "bold" else "medium", CW - 110),
          if TYPE_GLYPH[d.type] == nil then txt("Unknown device type", 8, "on_surface_variant", "medium") else ui.spacer({ height = 0 }) }),
        ui.spacer({ flexGrow = 1 }),
        if on then ui.row({ gap = 4, align = "center" }, { ui.glyph({ name = if effective == d.name then "check" else "refresh", size = 12, color = pal.accent }), txt(if effective == d.name then "here" else "retry", 9, pal.accent, "bold") })
          else ui.spacer({ width = 0 }),
      }, function() apply(d) end, if TYPE_GLYPH[d.type] == nil then 34 else 28)
    end
    local dname = devLabel(defaultName(if kind == "recording" then "input" else "output"))
    local onDefault = chosen == nil
    local f = focusable({ id = id .. ":m:default", item = true, parent = id, activate = function() apply(nil) end })
    rows[#rows + 1] = H.listRow("Follow the default for " .. a.app, (onDefault) or f, {
      ui.glyph({ name = "arrows-exchange", size = 14, color = if onDefault then pal.accent else "on_surface_variant" }),
      txt("Follow the default" .. (if dname then " (" .. dname .. ")" else ""), 10.5, if onDefault then "on_surface" else "on_surface_variant",
        if onDefault then "bold" else "medium", CW - 90),
      ui.spacer({ flexGrow = 1 }),
      if onDefault then ui.glyph({ name = "check", size = 12, color = pal.accent }) else ui.spacer({ width = 0 }),
    }, function() apply(nil) end, 28)
    local f = focusable({ id = id .. ":timed", item = true, parent = id, activate = function() dst.step = "timed"; dst.dur = dst.dur or "1 hour"; if K.on then K.pendingFocus = id .. ":back" end; render() end })
    rows[#rows + 1] = H.listRow("Use for a while for " .. a.app, (false) or f, {
      ui.glyph({ name = "clock", size = 14, color = "on_surface_variant" }),
      txt("Use for 1 hour, then put back", 10.5, "on_surface_variant", "medium", CW - 90),
      ui.spacer({ flexGrow = 1 }),
      ui.glyph({ name = "chevron-right", size = 12, color = "on_surface_variant" }),
    }, function() dst.step = "timed"; dst.dur = dst.dur or "1 hour"; if K.on then K.pendingFocus = id .. ":back" end; render() end, 28)
  end
  return ui.column({ key = "r:" .. id .. ":dest", gap = 2, paddingH = 4 }, rows)
end

local function openDest(id, a, kind)
  if V.dest and V.dest.id == id then V.dest = nil else V.dest = { id = id, step = "list", dur = "1 hour", app = a.app_key, kind = kind } end
  V.picker = nil
  if V.dest and K.on then
    local devs = if kind == "recording" then S.ins else S.outs
    if devs[1] then K.pendingFocus = id .. ":m:" .. devs[1].name end
  end
  render()
end

local function routeLine(a, kind, id)
  local text, shownName, mismatch, moving = routeText(a, kind)
  local eff = S.devByName[shownName or ""]
  local opened = V.dest and V.dest.id == id
  local key = (if kind == "recording" then "Recording route of " else "Plays on: ") .. a.app
  return clickable(key, function() openDest(id, a, kind) end,
    { gap = 5, align = "center", fill = if V.hover == key then "surface_container/0.55" else "#00000000", radius = 5, paddingH = 3, paddingV = 2 }, {
    if moving then ui.glyph({ name = "loader-2", size = 12, color = pal.accent })
      elseif mismatch then ui.glyph({ name = "alert-triangle", size = 12, color = pal.warn }) else devGlyph(eff, 13, "on_surface_variant"),
    txt(text, 9.5, if moving then pal.accent elseif mismatch then pal.warn else "on_surface_variant", if mismatch or moving then "bold" else "medium", CW - (if a.phone then 104 else 60), 2),
    ui.spacer({ flexGrow = 1 }),
    if a.phone and not opened and not moving then txt("Change", 9.5, pal.accent, "bold") else ui.spacer({ width = 0 }),
    ui.glyph({ name = if opened then "chevron-down" else "chevron-right", size = 12, color = pal.accent }),
  })
end

local function endButton(o, app, rowId)
  -- keyboard: End now is its own stop on the rail, right after the row it belongs to
  local focused = rowId and focusable({ id = rowId .. ":end", item = true, parent = rowId, activate = function() endMove(o) end })
  if V.moving["bk:" .. o.id] then
    return ui.row({ gap = 3, align = "center", paddingH = 5, paddingV = 2 }, {
      ui.glyph({ name = "loader-2", size = 11, color = pal.accent }), txt("Ending…", 9.5, pal.accent, "bold") })
  end
  local action = if o.status == "ending" then "Retry return" else "End now"
  return clickable(action .. ": " .. app, function() endMove(o) end,
    { gap = 3, align = "center", fill = if focused then core.alpha(pal.accent, 0.25) else hoverFill(action .. ": " .. app), radius = 5,
      paddingH = 5, paddingV = 2, border = if focused then pal.accent else "#00000000", borderWidth = 1 }, {
      ui.glyph({ name = "player-stop", size = 11, color = pal.accent }), txt(action, 9.5, pal.accent, "bold") })
end

local function timedLine(a, kind)
  local o = S.ovr[a.app_key .. "|" .. kind]
  if not o then return nil end
  local back = V.moving["bk:" .. o.id]
  if back and back.ended then return nil end
  local label = devLabel(o.device)
  local gone = not (S.devByName and S.devByName[o.device])
  local pendingReturn = o.status == "ending"
  local line = if pendingReturn then "Return pending" else label .. (if gone then " (unplugged)" else "") .. " until " .. (o.ends_at or "later")
  return ui.row({ gap = 6, align = "center", paddingH = 3 }, {
    ui.glyph({ name = "clock", size = 12, color = if gone then pal.warn else pal.accent }),
    txt(line, 9.5, if gone or pendingReturn then pal.warn else "on_surface", "bold", CW - 130),
    txt("·", 9.5, "on_surface_variant"),
    endButton(o, a.app, "app:" .. a.app_key .. ":" .. kind),
  })
end

-- where a phone's calls go. Bluetooth keeps the answer (the pairing question and its panel show the same one), and one press changes it
local function phoneMic(a)
  if not a.calls then return nil end
  local id = "app:" .. a.app_key .. ":recording"
  local stop = a.calls.here
  local live = stop and #((a.recording or {}).streams or {}) > 0
  local what = if a.calls.siri then "Calls and Siri" else "Calls"
  local press = function() setAppMute(a, "recording", stop) end
  local focused = focusable({ id = id .. ":mic", item = true, activate = press })
  local said = liveNote(id)
  return railed(id .. ":mic", focused, {
    ui.row({ gap = 7, align = "center" }, {
      ui.glyph({ name = if stop then "microphone" else "microphone-off", size = 14, color = if live then pal.warn else "on_surface_variant" }),
      txt(if live then "Hears this PC's mic now" elseif stop then what .. " come here, with this PC's mic" else what .. " stay on your phone", 10,
        if live then "on_surface" else "on_surface_variant", "bold", CW - 126, 2),
      ui.spacer({ flexGrow = 1 }),
      H.action(if stop then "hand-stop" else "microphone", if stop then "Stop" else "Allow", press, if live then pal.warn else nil, 60,
        (if stop then "Keep calls on " else "Take calls here from ") .. a.app),
    }),
    if said then txt(said.text, 9, if said.warn then pal.warn else "on_surface_variant", "medium", CW - 14, 2) else ui.spacer({ height = 0 }),
  }, 3)
end

-- one app: icon, name, level, mute; the fader; where it plays; moves in progress; the inline note
local function appRow(a, kind, o)
  o = o or {}
  kind = kind or "playback"
  local s = secOf(a, kind)
  if not s then return nil end
  local id = "app:" .. a.app_key .. ":" .. kind
  local idle = not a.running and not a.phone
  local multi = #(s.streams or {}) > 1
  local focused = focusable({ id = id, ident = if idle then id .. ":idle" else id, name = a.app, level = function() return s.level end, set = function(v) setAppLevel(a, kind, v) end,
    mute = function() setAppMute(a, kind, not s.mute) end, activate = function() if not idle then openDest(id, a, kind) end end })
  local right = {}
  local flying = busy("al:" .. a.app_key .. ":" .. kind) or busy("am:" .. a.app_key .. ":" .. kind)
  if (s.level or 0) > 100 and not s.mute then right[#right + 1] = txt("boosted", 8.5, pal.warn, "bold") end
  right[#right + 1] = ui.row({ width = 50, justify = "end" }, { numberNode(id, s.level, s.mute, 12.5, flying) })
  right[#right + 1] = muteButton(s.mute, a.app, function() setAppMute(a, kind, not s.mute) end, kind == "recording")
  local nameKids = {
    appIcon(a, 20),
    txt(a.app, 11.5, "on_surface", "bold", if multi then 120 else 170),
  }
  if multi then
    local tip = string.format("Changing the level sets all %d of %s's sounds", #s.streams, a.app)
    nameKids[#nameKids + 1] = ui.row({ tooltip = tip, fill = "outline_variant/0.28", radius = 4, paddingH = 5, paddingV = 1, align = "center" }, {
      txt(string.format("%d sounds", #s.streams), 8.5, "on_surface_variant", "bold") })
  end
  local kids = {
    ui.row({ gap = 7, align = "center" }, {
      ui.row({ gap = 7, align = "center" }, nameKids),
      ui.spacer({ flexGrow = 1 }),
      ui.row({ gap = 6, align = "center" }, right),
    }),
    fader(s.level, function(v) setAppLevel(a, kind, v) end, { w = 8.2, h = 12, gap = 2, muted = s.mute, label = a.app .. " volume" }),
  }
  if idle then
    local rem = a.remembered and a.remembered.route
    if rem and S.devByName[rem] then
      kids[#kids + 1] = txt("Plays on " .. devLabel(rem), 9.5, "on_surface_variant", "medium", CW - 14, 2)
    elseif rem then
      -- the remembered device is unplugged: say where the sound would really go instead of promising it
      kids[#kids + 1] = txt(string.format("%s isn't connected, so it would play on %s", devLabel(rem), devLabel(defaultName("output")) or "the default"),
        9.5, pal.warn, "bold", CW - 14, 2)
    end
  else
    kids[#kids + 1] = routeLine(a, kind, id)
    local t = timedLine(a, kind)
    if t then kids[#kids + 1] = t end
  end
  local typed = K.typed and K.typed.id == id
  local n = liveNote(id)
  if typed then
    kids[#kids + 1] = txt("Type 0 to 150, then Enter. Backspace undoes a digit.", 9, pal.accent, "medium", CW - 14)
  elseif n then
    kids[#kids + 1] = txt(n.text, 9, if n.warn then pal.warn else "on_surface_variant", "medium", CW - 14, 3)
  elseif multi and not idle then
    kids[#kids + 1] = txt(string.format("%d sounds from %s, one level for all", #s.streams, a.app) .. (if s.mixed then " (they differed; the loudest is shown)" else ""),
      8.5, "on_surface_variant", "medium", CW - 14, 2)
  end
  local col = { railed(id, focused, kids, 4) }
  if V.dest and V.dest.id == id then col[#col + 1] = destList(a, kind, id) end
  if a.phone then col[#col + 1] = phoneMic(a) end
  return ui.column({ key = id, gap = 3 }, col)
end

local function sep() return ui.box({ height = 1, fill = "outline_variant/0.35" }) end

local function appsCard()
  local kids = { H.caption("Apps playing now") }
  if #S.playing == 0 then
    kids[#kids + 1] = txt("Nothing is playing. Apps appear here the moment they make sound.", 10.5, "on_surface_variant", "medium", CW - 12, 3)
  else
    for i, a in ipairs(S.playing) do
      if i > 1 then kids[#kids + 1] = sep() end
      kids[#kids + 1] = appRow(a, "playback")
    end
  end
  return H.card(kids, { gap = 8, key = "mx-apps-" .. #S.playing })
end

-- a phone has a card of its own while it is connected: up top while it plays, after the apps while it is quiet
local function phoneCards(body, running)
  for _, a in ipairs(S.phones) do
    if (a.running == true) == running then
      body[#body + 1] = H.card({ H.caption(if running then "Your phone, playing here" else "Your phone"), appRow(a, "playback") },
        { gap = 8, key = "mx-phone-" .. a.app_key })
    end
  end
end

local function idleBlock()
  if #S.idle == 0 then return nil end
  local n = #S.idle
  local key = string.format("%d quiet app%s", n, if n == 1 then "" else "s")
  local focused = focusable({ id = "idle", item = true, activate = function() V.idle = not V.idle; render() end })
  local head = railed("idle", focused, {
    clickable(key, function() V.idle = not V.idle; render() end, { gap = 6, align = "center", paddingV = 3 }, {
      ui.glyph({ name = if V.idle then "chevron-down" else "chevron-right", size = 12, color = pal.accent }),
      txt(key, 10.5, "on_surface_variant", "bold"),
    }),
  })
  local kids = { head }
  if V.idle then
    kids[#kids + 1] = txt("What you set here starts the next time each one plays.", 9.5, "on_surface_variant", "medium", CW - 14, 2)
    for _, a in ipairs(S.idle) do
      kids[#kids + 1] = sep()
      kids[#kids + 1] = appRow(a, "playback")
    end
  end
  return H.card(kids, { gap = 6, key = "mx-idle-" .. #S.idle .. (if V.idle then "o" else "c"), fill = "surface_container/0.14" })
end

local function micCard()
  local name = defaultName("input")
  local d = S.devByName[name]
  local kids = {}
  local head = { txt("Microphone", 11, "on_surface_variant", "bold"), ui.spacer({ flexGrow = 1 }) }
  if d then head[#head + 1] = deviceChip("Microphone device", d, name, V.picker == "mic") end
  kids[#kids + 1] = ui.row({ gap = 8, align = "center" }, head)
  kids[#kids + 1] = defaultNote("input")
  if d then
    kids[#kids + 1] = levelRow("mic", d, "microphone", true, { activate = function() V.picker = if V.picker == "mic" then nil else "mic"; V.pickerParent = "mic"; render() end })
    local n = deviceNote(d)
    if n then kids[#kids + 1] = n end
  else
    kids[#kids + 1] = txt("No microphone is connected.", 10, "on_surface_variant", "medium", CW - 12)
  end
  if V.picker == "mic" then
    local rows = { txt("Changes which microphone apps hear unless an app was moved", 9, "on_surface_variant", "medium", CW - 12, 2) }
    pickerRows(rows, S.mics, name, makeDefault, "in ", "default")
    kids[#kids + 1] = ui.column({ gap = 2 }, rows)
  end
  if #S.recorders > 0 then
    local names = {}
    for _, a in ipairs(S.recorders) do names[#names + 1] = a.app end
    kids[#kids + 1] = sep()
    kids[#kids + 1] = txt("Recording now: " .. table.concat(names, ", "), 10, "on_surface", "bold", CW - 12, 2)
    for _, a in ipairs(S.recorders) do
      if a.phone then continue end      -- its own card has the button that ends it
      local s = secOf(a, "recording")
      local id = "app:" .. a.app_key .. ":recording"
      local focused = focusable({ id = id, ident = id, name = a.app, level = function() return s.level end, set = function(v) setAppLevel(a, "recording", v) end,
        mute = function() setAppMute(a, "recording", not s.mute) end, activate = function() openDest(id, a, "recording") end })
      local nn = liveNote(id)
      local col = { railed(id, focused, {
        ui.row({ gap = 7, align = "center" }, {
          appIcon(a, 18), txt(a.app, 10.5, "on_surface", "bold", 150), ui.spacer({ flexGrow = 1 }),
          ui.row({ width = 50, justify = "end" }, { numberNode(id, s.level, s.mute, 11.5) }),
          muteButton(s.mute, a.app .. "'s microphone", function() setAppMute(a, "recording", not s.mute) end, true) }),
        routeLine(a, "recording", id),
        if nn then txt(nn.text, 9, if nn.warn then pal.warn else "on_surface_variant", "medium", CW - 14, 2) else ui.spacer({ height = 0 }),
      }, 3) }
      if V.dest and V.dest.id == id then col[#col + 1] = destList(a, "recording", id) end
      kids[#kids + 1] = ui.column({ gap = 3 }, col)
    end
  end
  return H.card(kids, { gap = 6, fill = "surface_container/0.14", key = "mx-mic-" .. #S.recorders .. (V.picker == "mic" and "p" or "") })
end

-- ----------------------------------------------------------------------------------------------- first view
local function wideRow(key, glyph, label, sub, onClick, id)
  local focused = focusable({ id = id, item = true, activate = onClick })
  return H.listRow(key, focused, {
    ui.glyph({ name = glyph, size = 14, color = pal.accent }),
    txt(label, 11, "on_surface", "bold"),
    ui.spacer({ flexGrow = 1 }),
    txt(sub or "", 9, "on_surface_variant", "medium"),
    ui.glyph({ name = "chevron-right", size = 13, color = pal.accent }),
  }, onClick, 32)
end

local function toFull(layout)
  V.view, V.layout = "full", layout or V.layout
  V.dest, V.picker = nil, nil
  K.id, K.typed = nil, nil
  H.opened()
  render()
end

local function toFirst()
  V.view = "first"
  V.dest, V.picker = nil, nil
  K.id, K.typed = nil, nil
  H.opened()
  render()
end

local function waiting(kids, text)
  kids[#kids + 1] = H.card({ txt(text, 10.5, "on_surface_variant", "medium", CW - 12, 4) }, { gap = 6 })
end

local function banner(kids)
  local n = liveNote("panel")
  if n then kids[#kids + 1] = H.card({ txt(n.text, 10, pal.warn, "bold", CW - 12, 3) }, { gap = 4, key = "mx-banner" }) end
end

local function firstView(kids)
  local title = (S and S.title) or "Mixer"
  kids[#kids + 1] = H.header(title, "Each app's volume, and where it plays", W)
  if fault and not S then
    waiting(kids, fault)
    kids[#kids + 1] = wideRow("Try again", "refresh", "Try again", nil, function() fault = nil; refresh(); render() end, "retry")
    return nil
  end
  if not S then
    waiting(kids, "Reading the audio service…")
    return nil
  end
  local body = {}
  if fault then body[#body + 1] = H.card({ txt(fault, 10, pal.warn, "bold", CW - 12, 3) }, { gap = 4 }) end
  banner(kids)  -- A canceled edit must stay in view even when its row has gone.
  body[#body + 1] = masterCard()
  phoneCards(body, true)
  body[#body + 1] = appsCard()
  phoneCards(body, false)
  local idle = idleBlock()
  if idle then body[#body + 1] = idle end
  body[#body + 1] = micCard()
  kids[#kids + 1] = H.scroll({ key = "mx-first-" .. gen, reveal = K.reveal and ("r:" .. K.reveal) or nil, gap = 10 }, body)
  local grow = #kids
  kids[#kids + 1] = wideRow("Details", "adjustments", "Details", "outputs, inputs and moves", function() toFull() end, "details")
  return grow
end

-- ----------------------------------------------------------------------------------------------- full view
local function deviceBlock(d, isDefault)
  local id = "dev:" .. d.name
  local f = focusable({ id = id, ident = id, name = d.label, level = function() return d.volume end, set = function(v) setDeviceLevel(d, v) end,
    mute = function() setDeviceMute(d, not d.mute) end, activate = function() if not isDefault then makeDefault(d) end end })
  local mic = d.kind == "input"
  local right
  if isDefault then
    right = ui.row({ gap = 4, align = "center" }, { ui.glyph({ name = "check", size = 12, color = pal.accent }), txt("In use", 9.5, pal.accent, "heavy") })
  else
    right = H.action("circle-check", "Use this", function() makeDefault(d) end, nil, 60, "Use " .. d.label)
  end
  local n = deviceNote(d)
  return railed(id, f, {
    ui.row({ gap = 7, align = "center" }, {
      devGlyph(d, 16, if isDefault then pal.accent else "on_surface_variant"),
      ui.column({ gap = 0 }, {
        txt(d.label, 11, "on_surface", "bold", CW - 152, 2),
        if (d.about or "") ~= "" then txt(d.about, 8.5, "on_surface_variant", "medium", CW - 152) else ui.spacer({ height = 0 }),
      }),
      ui.spacer({ flexGrow = 1 }),
      right,
    }),
    ui.row({ gap = 8, align = "center" }, {
      muteButton(d.mute, d.label, function() setDeviceMute(d, not d.mute) end, mic),
      fader(d.volume, function(v) setDeviceLevel(d, v) end, { w = 5.1, h = 10, gap = 2, muted = d.mute, mode = if mic then "accent" else "deck", label = d.label .. " volume" }),
      ui.row({ width = 52, justify = "end" }, { numberNode(id, d.volume, d.mute, 12) }),
    }),
    n or ui.spacer({ height = 0 }),
  }, 4)
end

local function movesCard()
  local list = S.overrides or {}
  if #list == 0 then return nil end
  local kids = { H.caption("Moves that put themselves back") }
  for _, o in ipairs(list) do
    local back = V.moving["bk:" .. o.id]
    if back and back.ended then continue end
    kids[#kids + 1] = ui.row({ gap = 6, align = "center", paddingH = 3 }, {
      ui.glyph({ name = "clock", size = 13, color = pal.accent }),
      txt(if o.status == "ending" then o.app .. " · Return pending" else string.format("%s on %s until %s", o.app, devLabel(o.device), o.ends_at or "later"),
        10, if o.status == "ending" then pal.warn else "on_surface", "bold", CW - 110),
      ui.spacer({ flexGrow = 1 }),
      endButton(o, o.app, "move:" .. o.id),
    })
  end
  if #kids == 1 then return nil end
  return H.card(kids, { gap = 6, key = "mx-moves" })
end

-- patch bay: one block per output, the apps playing there listed under it with how they got there. (A drawing of crossing
-- lines was tried first; its labels clipped and a fallback looked pinned. Rows are unambiguous at this width.)
local function patchStatus(a)
  local o = S.ovr[a.app_key .. "|playback"]
  local back = o and V.moving["bk:" .. o.id]
  if back then return back.label, pal.accent, "loader-2" end
  if o and o.status == "ending" then return "Return pending", pal.warn, "clock" end
  if unplugged(a) then
    return devLabel(a.chosen) .. " isn't connected", pal.warn, "alert-triangle"
  elseif a.chosen and a.chosen ~= a.effective then
    return "Pick " .. devLabel(a.chosen) .. " again to switch", pal.warn, "alert-triangle"
  elseif a.chosen then
    if o then return "moved here until " .. (o.ends_at or "later"), pal.accent, "clock" end
    return "moved here", pal.accent, "pin"
  end
  return "follows the default", "on_surface_variant", "arrows-exchange"
end

local function patchBay()
  local groups, order = {}, {}
  local function group(name, dev)
    if not groups[name] then
      groups[name] = { dev = dev, apps = {} }
      order[#order + 1] = name
    end
    return groups[name]
  end
  for _, d in ipairs(S.outs) do group(d.name, d) end
  local all = table.clone(S.playing)
  for _, a in ipairs(S.phones) do if a.running then all[#all + 1] = a end end
  for _, a in ipairs(all) do
    local where = a.effective or ""
    local g = group(where, S.devByName[where] or { name = where, label = devLabel(where) or "No device yet", type = "unknown", missing = true })
    g.apps[#g.apps + 1] = a
  end
  local rows = {}
  local dout = defaultName("output")
  for _, name in ipairs(order) do
    local g = groups[name]
    local d = g.dev
    local isDefault = name == dout
    rows[#rows + 1] = ui.row({ gap = 6, align = "center", paddingH = 4, paddingV = 4, radius = 6,
      fill = "surface_container/0.28", border = if isDefault then pal.accent else "outline_variant/0.4", borderWidth = 1 }, {
      devGlyph(d, 15, if isDefault then pal.accent else "on_surface_variant"),
      txt(d.label, 10.5, "on_surface", "bold", CW - 120),
      ui.spacer({ flexGrow = 1 }),
      txt(if d.missing then "unplugged" elseif isDefault then "in use" else (#g.apps .. " playing"), 8.5,
        if isDefault then pal.accent else "on_surface_variant", "bold"),
    })
    if #g.apps == 0 then
      rows[#rows + 1] = ui.row({ paddingH = 22 }, { txt("Nothing playing here", 9, "on_surface_variant", "medium") })
    end
    for _, a in ipairs(g.apps) do
      local id = "app:" .. a.app_key .. ":playback"
      local focused = focusable({ id = id, ident = id, name = a.app, level = function() return a.level end,
        set = function(v) setAppLevel(a, "playback", v) end, mute = function() setAppMute(a, "playback", not a.mute) end,
        activate = function() openDest(id, a, "playback") end })
      local status, scolor, sglyph = patchStatus(a)
      local mv = V.moving["ar:" .. a.app_key .. ":playback"]
      if mv then status, scolor, sglyph = mv.label, pal.accent, "loader-2" end
      local key = "Patch " .. a.app
      rows[#rows + 1] = clickable(key, function() openDest(id, a, "playback") end,
        { key = "r:" .. id, gap = 6, align = "center", paddingH = 6, paddingV = 3, radius = 6,
          fill = if focused then core.alpha(pal.accent, 0.18) else hoverFill(key),
          border = if (V.dest and V.dest.id == id) then pal.accent else "#00000000", borderWidth = 1 }, {
          ui.glyph({ name = "corner-down-right", size = 12, color = "on_surface_variant" }),
          appIcon(a, 16),
          ui.column({ gap = 0 }, {
            txt(a.app .. "  " .. (if a.mute then "Muted" else pct(a.level)), 10, "on_surface", "bold", CW - 70),
            ui.row({ gap = 3, align = "center" }, { ui.glyph({ name = sglyph, size = 10, color = scolor }),
              txt(status, 9, scolor, "bold", CW - 90, 2) }),
          }),
          ui.spacer({ flexGrow = 1 }),
          ui.glyph({ name = if (V.dest and V.dest.id == id) then "chevron-down" else "chevron-right", size = 12, color = pal.accent }),
        })
      if V.dest and V.dest.id == id then rows[#rows + 1] = destList(a, "playback", id) end
    end
  end
  return ui.column({ gap = 3 }, rows)
end

local function fullView(kids)
  local title = "Details"
  kids[#kids + 1] = H.header(title, nil, W, H.action("chevron-left", (S and S.title) or "Mixer", toFirst))
  if not S then waiting(kids, fault or "Reading the audio service…"); return nil end
  local body = {}
  if fault then body[#body + 1] = H.card({ txt(fault, 10, pal.warn, "bold", CW - 12, 3) }, { gap = 4 }) end
  banner(kids)  -- A canceled edit must stay in view even when its row has gone.
  -- 1. the outputs, which is what this view is opened for (the first view leads with the apps)
  local dout = defaultName("output")
  local din = defaultName("input")
  local function outputs()
    local outs = { H.caption("Outputs") }
    outs[#outs + 1] = defaultNote("output")
    for _, d in ipairs(S.outs) do if d.name == dout then outs[#outs + 1] = deviceBlock(d, true) end end
    for _, d in ipairs(S.outs) do if d.name ~= dout then outs[#outs + 1] = deviceBlock(d, false) end end
    if #S.outs == 0 then outs[#outs + 1] = txt("No output device is connected.", 10, pal.warn, "bold", CW - 12) end
    body[#body + 1] = H.card(outs, { gap = 8, key = "mx-outs" })
  end
  if V.layout == "list" then
    outputs()
    -- 2. what plays, then what is quiet
    phoneCards(body, true)
    body[#body + 1] = appsCard()
  else
    local card = { H.caption("Where each app plays"),
      txt("Each output with the apps playing on it. Tap an app to move it.", 9, "on_surface_variant", "medium", CW - 12, 2),
      patchBay() }
    body[#body + 1] = H.card(card, { gap = 8, key = "mx-patch" })
    for _, a in ipairs(S.phones) do
      local mic = a.running and phoneMic(a)
      if mic then body[#body + 1] = H.card({ H.caption(a.app), mic }, { gap = 8, key = "mx-phonemic-" .. a.app_key }) end
    end
    outputs()
  end
  phoneCards(body, false)
  local idle = idleBlock()
  if idle then body[#body + 1] = idle end
  local rec = { H.caption("Recording now") }
  for _, a in ipairs(S.recorders) do
    if not a.phone then      -- a phone's own card has its microphone line
      if #rec > 1 then rec[#rec + 1] = sep() end
      rec[#rec + 1] = appRow(a, "recording")
    end
  end
  if #rec > 1 then body[#body + 1] = H.card(rec, { gap = 8, key = "mx-rec-full" }) end
  -- 3. microphones, 4. timed moves, 5. the layout toggle
  local ins = { H.caption("Inputs") }
  ins[#ins + 1] = defaultNote("input")
  for _, d in ipairs(S.ins) do ins[#ins + 1] = deviceBlock(d, d.name == din) end
  if #S.ins == 0 then ins[#ins + 1] = txt("No microphone is connected.", 10, "on_surface_variant", "medium", CW - 12) end
  body[#body + 1] = H.card(ins, { gap = 8, key = "mx-ins" })
  local mv = movesCard()
  if mv then body[#body + 1] = mv end
  local seg = {}
  for _, o in ipairs({ { "list", "List", "list-details" }, { "patch", "Patch bay", "arrows-exchange" } }) do
    local on = V.layout == o[1]
    local pick = function() V.layout = o[1]; V.dest = nil; if K.on then K.pendingFocus = "layout:" .. o[1] end; render() end
    local f = focusable({ id = "layout:" .. o[1], item = true, activate = pick })
    seg[#seg + 1] = ui.row({ key = "r:layout:" .. o[1], radius = 6, paddingH = 2, border = if f then pal.accent else "#00000000", borderWidth = 1 }, {
      H.action(o[3], o[2], pick, if on then pal.accent else "#9aa4b2") })
  end
  body[#body + 1] = ui.row({ gap = 8, align = "center" }, { txt("Layout", 9, "on_surface_variant", "bold"), ui.row({ gap = 6 }, seg) })
  kids[#kids + 1] = H.scroll({ key = "mx-full-" .. gen .. V.layout, reveal = K.reveal and ("r:" .. K.reveal) or nil, gap = 10 }, body)
  return #kids
end

-- ----------------------------------------------------------------------------------------------- render
-- a typed value belongs to the row it was typed on: the same app, or the same physical device under the master or
-- microphone row. If that row went away or now means another device, the digits are dropped, never sent elsewhere.
local function dropped(t)
  local why = if t.id == "master" then "The output changed" elseif t.id == "mic" then "The microphone changed"
    elseif string.sub(t.id, 1, 4) == "dev:" then "The device disconnected" else "The app stopped"
  note("panel", "Not applied. " .. why .. " before Enter. Discarded " .. t.text .. "% for " .. (t.name or "that row") .. ".", true)
  K.typed, K.dropped = nil, true
end

local function typedTarget()
  local t = K.typed
  if not t then return nil end
  for _, f in ipairs(focusList) do
    if f.id == t.id then return if f.ident == t.ident then f else nil end
  end
  return nil
end

local function traceShown()
  if not TRACE or not S then return end
  local parts = { "view=" .. V.view .. "/" .. V.layout }
  for _, a in ipairs(S.playing or {}) do
    local text = routeText(a, "playback")
    parts[#parts + 1] = string.format("[%s %s%s | %s]", a.app, if a.mute then "muted " else "", pct(a.level), text)
  end
  for _, a in ipairs(S.idle or {}) do parts[#parts + 1] = string.format("[idle %s %s]", a.app, pct(a.level)) end
  for _, o in ipairs(S.overrides or {}) do
    local back = V.moving["bk:" .. o.id]
    if back and back.ended then continue end
    parts[#parts + 1] = string.format("[timed %s -> %s until %s%s]", o.app, devLabel(o.device), o.ends_at or "?",
      if back or o.status == "ending" then " ending" else "")
  end
  local d = S.default and S.default.output
  parts[#parts + 1] = "[default " .. tostring(devLabel(d and (d.effective or d.chosen))) .. "]"
  if K.typed then parts[#parts + 1] = "[typed " .. K.typed.id .. "=" .. K.typed.text .. "]" end
  if K.on and K.id then parts[#parts + 1] = "[focus " .. K.id .. "]" end
  if fault then parts[#parts + 1] = "[fault " .. fault .. "]" end
  local line = table.concat(parts, " ")
  if line ~= lastShown then lastShown = line; trace("shown " .. line) end
end

render = function()
  if not open then return end
  focusList = {}
  if K.pendingFocus then
    K.id, K.pendingFocus = K.pendingFocus, nil
    if V.dest then K.reveal = V.dest.id .. ":dest" end
  end
  if K.typed then K.reveal = K.typed.id end
  local kids = {}
  local grow
  if V.view == "full" then grow = fullView(kids) else grow = firstView(kids) end
  if K.typed and not typedTarget() then
    dropped(K.typed)
    kids = {}
    focusList = {}
    if V.view == "full" then grow = fullView(kids) else grow = firstView(kids) end
  end
  -- first sight of the panel under the keyboard: the rail starts on the first row
  if K.on and (K.id == nil or K.pendingFocus) then
    K.id = K.pendingFocus or (focusList[1] and focusList[1].id)
    K.pendingFocus = nil
  end
  panel.render(H.stage(kids, { gap = 10, width = W, grow = grow }))
  K.reveal = nil
  traceShown()
end
H.bind(panel, function() render() end)

-- ----------------------------------------------------------------------------------------------- keyboard
local function focusIndex()
  for i, f in ipairs(focusList) do if f.id == K.id then return i end end
end

local function closeLists()
  if V.dest or V.picker then
    local back = (V.dest and V.dest.id) or V.pickerParent
    V.dest, V.picker = nil, nil
    K.id = back or K.id
    return true
  end
  return false
end

local function commitTyped(f)
  local t = K.typed
  K.typed = nil
  if not (t and t.text ~= "") then return false end
  local target = nil
  for _, g in ipairs(focusList) do if g.id == t.id and g.ident == t.ident then target = g end end
  if not target or target ~= f or not f.set then
    dropped(t)
    render()
    return false
  end
  local v = tonumber(t.text) or 0
  if v > MAXPCT then
    -- the mixer's own rule and words: no silent clamp
    note(f.id, string.format("Levels go from 0 to %d percent; %d is too high. Nothing changed.", MAXPCT, v), true)
    return false
  end
  f.set(v)
  return true
end

local DIGITS = { ["0"] = "0", ["1"] = "1", ["2"] = "2", ["3"] = "3", ["4"] = "4", ["5"] = "5", ["6"] = "6", ["7"] = "7", ["8"] = "8", ["9"] = "9" }
for i = 0, 9 do DIGITS["kp_" .. i] = tostring(i) end

local function key(c)
  if sys.TEST then noctalia.log("topshelf mixer key " .. c) end
  -- Consume the Enter intended for vanished digits. Never open the new row's picker.
  if K.dropped then
    K.dropped = nil
    if c == "return" or c == "kp_enter" then return end
  end
  if DIGITS[c] or c == "up" or c == "down" or c == "home" or c == "end" then V.notes.panel = nil end
  local first = not K.on
  K.on = true
  local i = focusIndex()
  if not i then i = 1; K.id = focusList[1] and focusList[1].id end
  local f = focusList[i]
  if f == nil then return end
  local step = 0
  if first and (c == "up" or c == "down") then
    K.reveal = K.id
  elseif c == "up" or c == "down" then
    local j = clamp(i + (if c == "down" then 1 else -1), 1, #focusList)
    K.id, K.typed = focusList[j].id, nil
    local parent = focusList[j].parent
    K.reveal = if V.dest and parent == V.dest.id then parent .. ":dest" else parent or K.id
  elseif c == "left" or c == "right" or c == "shift+left" or c == "shift+right" or c == "page_up" or c == "page_down" then
    if f.item and (c == "left") then
      if not closeLists() then return end
    elseif f.level then
      local d = ({ left = -5, right = 5, ["shift+left"] = -1, ["shift+right"] = 1, page_up = 10, page_down = -10 })[c]
      local cur = f.level() or 0
      K.typed = nil
      local nxt = stepLevel(cur, d)
      if nxt ~= cur then f.set(nxt) end
      if d > 0 and cur == 100 then note(f.id, "100% is the top for the arrow keys. Type a number up to 150 to go above it.") end
      return
    end
  elseif c == "home" then
    K.id, K.typed, K.reveal = focusList[1].id, nil, focusList[1].id
  elseif c == "end" then
    K.id, K.typed, K.reveal = focusList[#focusList].id, nil, focusList[#focusList].id
  elseif DIGITS[c] then
    if f.level then
      local cur = (K.typed and K.typed.id == f.id) and K.typed.text or ""
      if #cur < 3 then K.typed = { id = f.id, ident = f.ident, name = f.name, text = cur .. DIGITS[c] } end
    end
  elseif c == "backspace" or c == "delete" then
    if K.typed and #K.typed.text > 0 then
      K.typed.text = string.sub(K.typed.text, 1, #K.typed.text - 1)
      if K.typed.text == "" then K.typed = nil end
    else
      closeLists()
    end
  elseif c == "escape" then
    if K.typed then K.typed = nil elseif not closeLists() then return end
  elseif c == "m" then
    if f.mute then f.mute(); return end
  elseif c == "return" or c == "kp_enter" or c == "space" then
    if K.typed and f.level then
      commitTyped(f)
      return
    end
    if f.activate then f.activate(); return end
  else
    return
  end
  render()
end

function onKey(chord, pressed)
  if not pressed or not open then return end
  H.guard("key", key, string.lower(tostring(chord)))
end

-- ----------------------------------------------------------------------------------------------- lifecycle
-- context: "details" or "patchbay" opens the full view (what a bar chevron can ask for); anything else, the first view
local function doOpen(context)
  open = true
  gen += 1
  V.picker, V.dest, V.idle, V.hover = nil, nil, false, nil
  V.notes, K.dropped = {}, nil
  lastShown = nil
  K.on, K.id, K.typed, K.reveal = false, nil, nil, nil
  context = string.lower(noctalia.string.trim(context or ""))
  -- the bar's chevron cannot pass a context to togglePanel: it sets noctalia.state "audio.open" first, then toggles
  local req = noctalia.state.get("audio.open")
  if type(req) == "table" then
    if (tonumber(req.at) or 0) > nowMs() - 1500 and (req.mode == "details" or req.mode == "mixer") then context = "details" end
    noctalia.state.set("audio.open", nil)
  end
  if context == "details" or context == "full" then V.view, V.layout = "full", "list"
  elseif context == "patchbay" or context == "patch" or context == "patch bay" then V.view, V.layout = "full", "patch"
  else V.view = "first" end
  H.opened()
  refresh()
  render()
end
function onOpen(context) H.guard("open", doOpen, context) end

function onFrameTick() if open then H.tick() end end

function onClose()
  open = false
  pollTok += 1            -- answers of reads still running are dropped
  dropGate()              -- and a read still sleeping never starts `bro`
  V.picker, V.dest = nil, nil
  K.typed = nil
  trace("closed")
end

-- (reads chain themselves from refresh(); update() stays idle)
function update() end

-- test bed: press a control by its label (no pointer in the headless bed), inject a key, show a view; see lib/house.luau
local function ipc(event, payload)
  if event == "ping" then return end
  if not H.TEST then return end
  if event == "press-all" then H.pressAll()
  elseif event == "press" then H.press(payload)
  elseif event == "hover" then H.hoverSim(payload)
  elseif event == "key" then key(string.lower(tostring(payload)))
  elseif event == "view" then
    if payload == "patch" then V.view, V.layout = "full", "patch" elseif payload == "full" then V.view, V.layout = "full", "list" else V.view = "first" end
    V.dest, V.picker = nil, nil
    H.opened(); render()
  elseif event == "setopen" then
    -- what the bar's chevron will do before it toggles the panel (see doOpen)
    noctalia.state.set("audio.open", { mode = payload, at = nowMs() })
  elseif event == "idle" then V.idle = payload ~= "off"; render()
  elseif event == "unplug" then
    -- fixture bed: the headset disappears (what the Discord row says when its device is gone)
    if S then
      local keep = {}
      for _, d in ipairs(S.devices) do if d.name ~= "mixer-headset" then keep[#keep + 1] = d end end
      S.devices = keep
      for _, a in ipairs(S.apps) do
        if a.chosen == "mixer-headset" then
          a.chosen_missing, a.effective = true, "mixer-speakers"
          for _, s in ipairs(a.streams) do s.chosen_missing, s.effective = true, "mixer-speakers" end
        end
      end
      index(S); render()
    end
  elseif event == "state" then
    noctalia.log("topshelf mixer state apps=" .. tostring(S and #S.apps) .. " focus=" .. tostring(K.id) .. " typed=" .. tostring(K.typed and K.typed.text)
      .. " view=" .. V.view .. "/" .. V.layout .. " fault=" .. tostring(fault))
    for _, a in ipairs((S and S.apps) or {}) do
      noctalia.log(string.format("topshelf mixer app %s level=%s mute=%s chosen=%s effective=%s", a.app, tostring(a.level), tostring(a.mute), tostring(a.chosen), tostring(a.effective)))
    end
  elseif event == "stats" then
    local parts = {}
    for k, e in pairs(H.timing) do parts[#parts + 1] = string.format("%s n=%d worst=%.1f mean=%.1f", k, e.n, e.worst, e.sum / math.max(1, e.n)) end
    table.sort(parts)
    noctalia.log("topshelf mixer stats " .. table.concat(parts, " ; "))
    H.timing = {}
  end
end
function onIpc(event, payload) H.guard("ipc " .. tostring(event), ipc, event, payload) end

noctalia.setUpdateInterval(3600000)
