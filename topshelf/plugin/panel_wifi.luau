--!nonstrict
-- Top Shelf Wi-Fi picker (replaces the control-center network tab when you click the network widget).
-- Networks from NetworkManager's cached scan (`nmcli ... --rescan no`), strongest first, LED signal bars; click a
-- known or open network to connect, a new secured one asks for the password inline. Rescan on demand only.
-- No plugin network API exists in Noctalia 5.6, so this is nmcli. Cost: queries on open / after actions only.
local core = require("./lib/core.luau")
local H = require("./lib/house.luau")
local sys = require("./lib/sys.luau")
local plan = require("./lib/wifi_plan.luau")

local W = 356   -- panel width 384 - 2 x Noctalia's panel padding (14, Style::panelPadding)
local st = { enabled = true, nets = {}, asking = nil, busy = nil, note = nil, pw = "", mode = "pick",
  saved = {}, devices = {}, airplane = false, hidden = { ssid = "", pw = "" } }
local RUNTIME = noctalia.getenv("XDG_RUNTIME_DIR")
local secrets = {}   -- secret files still on disk (normally none: each lives only while `nmcli connection up` runs)

local function dropSecret(path)
  if not noctalia.fileExists(path) or noctalia.removeFile(path) then
    secrets[path] = nil
  end
end
-- leftovers from a crash mid-join: never leave a secret lying around
if RUNTIME and string.sub(RUNTIME, 1, 1) == "/" then
  for _, n in ipairs(noctalia.listDir(RUNTIME) or {}) do
    if string.match(n, "^topshelf%-wifi%-.*%.secret$") then noctalia.removeFile(RUNTIME .. "/" .. n) end
  end
end
local open = false
local openGeneration = 0
local render

local function unescape(s) return (string.gsub(s or "", "\\:", ":")) end

local function bars(signal)
  return if signal < 10 then 0 else math.clamp(math.floor(signal / 22) + 1, 0, 4)
end

local function broPath()
  local bro = (noctalia.getenv("HOME") or "") .. "/.local/bin/bro"
  return if noctalia.fileExists(bro) then bro else "bro"
end

local function readRoam(callback)
  if sys.FAKE() then callback((sys.fixture().wifi or {}).roam or {}); return end
  local started = noctalia.runAsync({ broPath(), "roam", "@panel" }, function(result)
    local ok, data = pcall(noctalia.json.decode, result.stdout or "")
    callback(if result.exitCode == 0 and ok and type(data) == "table" then data else {})
  end, 2500)
  if not started then callback({}) end
end

local function matchesRadio(net, data)
  if not net.active or not data or type(data.bssid) ~= "string" then return false end
  for _, ap in ipairs(net.aps or {}) do
    if ap.active and ap.bssid == data.bssid:lower() then return true end
  end
  return false
end

local function refreshRoam()
  if not open or st.mode ~= "pick" or not st.enabled then return end
  local generation = openGeneration
  for _, net in ipairs(st.nets) do
    if st.expanded == net.ssid and net.active and #(net.aps or {}) > 0 then
      if st.roamReading then return end
      st.roamReading = true
      readRoam(function(data)
        st.roamReading = false
        if not open or generation ~= openGeneration or st.expanded ~= net.ssid then return end
        st.roam = if matchesRadio(net, data) then data else nil
        st.roamExpires = noctalia.nowMs() + (tonumber(data.fresh_ms) or 0)
        render()
      end)
      return
    end
  end
  st.roam = nil
end

local function hop(net, shown)
  if st.hopReading or (not sys.TEST and noctalia.getenv("HYPRBRO_NO_LIVE") == "1") then return end
  local generation = openGeneration
  st.hopReading = true
  readRoam(function(data)
    st.hopReading = false
    if not open or generation ~= openGeneration or st.expanded ~= net.ssid then return end
    if not data.can_hop or not matchesRadio(net, data) or not data.token
       or noctalia.json.encode(data.token) ~= noctalia.json.encode(shown.token) then
      st.note = if matchesRadio(net, data) and not data.can_hop and type(data.reason) == "string" then data.reason
        else "The Wi-Fi link changed. Check the current access points."
      refreshRoam()
      render()
      return
    end
    local argv
    if noctalia.commandExists("kitty") then argv = { "setsid", "-f", "kitty", "--hold" }
    elseif noctalia.commandExists("alacritty") then argv = { "setsid", "-f", "alacritty", "--hold", "-e" }
    elseif noctalia.commandExists("foot") then argv = { "setsid", "-f", "foot", "--hold" }
    elseif noctalia.commandExists("xdg-terminal-exec") then argv = { "setsid", "-f", "xdg-terminal-exec" } end
    if not argv then st.note = "Couldn't find a terminal for Hop."; render(); return end
    for _, word in ipairs({ "env", "HYPRBRO_ROAM_PANEL_TOKEN=" .. noctalia.json.encode(data.token),
                            broPath(), "roam", "now" }) do table.insert(argv, word) end
    st.note = nil
    if not sys.act(argv) then st.note = "Couldn't open a terminal for Hop." end
    render()
  end)
end

local function refresh()
  if sys.FAKE() then
    local w = sys.fixture().wifi or {}
    if #st.nets == 0 or st.fixture ~= sys.probe() then
      st.enabled, st.nets, st.fixture = w.enabled ~= false, {}, sys.probe()
      for _, n in ipairs(w.networks or {}) do
        local c = table.clone(n)
        c.km = plan.keyMgmt(n.security or (if n.secure then "WPA2" else ""))
        if c.active then st.connected = c.ssid end
        table.insert(st.nets, c)
      end
    end
    refreshRoam()
    render()
    return
  end
  noctalia.runAsync({ "sh", "-c",
    "nmcli -t -f WIFI radio; printf '\\036'; nmcli -t -f IN-USE,SSID,SIGNAL,SECURITY,FREQ,BSSID dev wifi list --rescan no;"
      .. " printf '\\036'; nmcli -t -f NAME,TYPE connection show" }, function(r)
    local parts = {}
    for part in string.gmatch((r.stdout or "") .. "\030", "(.-)\030") do table.insert(parts, part) end
    st.fixture = "real"   -- the machine's networks: a later fixture read must replace them (shots never show them)
    st.enabled = noctalia.string.trim(parts[1] or "") == "enabled"
    local known = {}
    for line in string.gmatch(parts[3] or "", "[^\n]+") do
      local name, typ = string.match(line, "^(.*):([^:]+)$")
      if name and string.find(typ or "", "wireless", 1, true) then known[unescape(name)] = true end
    end
    -- one row per SSID: a network with several access points (2.4 + 5 GHz, mesh) is listed once per BSSID and only
    -- the BSSID in use carries "*". Keeping the first line per SSID showed the connected network as not connected
    -- whenever another of its BSSIDs sorted first.
    local bySsid, nets = {}, {}
    local observed = nil
    for line in string.gmatch(parts[2] or "", "[^\n]+") do
      local ap = plan.scanRow(line)
      if ap then
        local n = bySsid[ap.ssid]
        local km = plan.keyMgmt(ap.security)
        if n == nil then
          n = { ssid = ap.ssid, signal = 0, secure = km ~= "none-open" and km ~= "owe", km = km,
            active = false, known = known[ap.ssid] == true, aps = {}, apIndex = {} }
          bySsid[ap.ssid] = n
          table.insert(nets, n)
        end
        if ap.bssid then
          local index = n.apIndex[ap.bssid]
          if not index then
            table.insert(n.aps, ap)
            n.apIndex[ap.bssid] = #n.aps
          elseif ap.active then
            n.aps[index] = ap
          end
        end
        if ap.active then
          n.inuse, n.signal = true, ap.signal       -- the access point we are on decides the bars
          observed = ap.ssid
        elseif not n.inuse and ap.signal > n.signal then
          n.signal = ap.signal
        end
      end
    end
    -- hold the connection across scans: it changes at once after our own join/leave, otherwise only when two
    -- refreshes in a row agree (a scan caught mid-roam or mid-rescan can't flip the row)
    if observed == st.connected then
      st.pendingConn = nil
    elseif not st.connKnown or sys.held("wifi-conn") or st.pendingConn == (observed or "") then
      st.connKnown = true                 -- the first scan is the truth; after that, two scans must agree
      st.connected, st.pendingConn = observed, nil
      st.connKnown = true
    else
      st.pendingConn = observed or ""
    end
    for _, n in ipairs(nets) do n.active = n.ssid == st.connected end
    if st.connected and bySsid[st.connected] == nil then
      -- held as connected but missing from this scan: keep its row (pinned) until the hold resolves
      table.insert(nets, { ssid = st.connected, signal = 0, secure = true, km = "wpa-psk", active = true, known = true })
    end
    table.sort(nets, function(a, b)
      if a.active ~= b.active then return a.active end
      if a.signal ~= b.signal then return a.signal > b.signal end
      return a.ssid < b.ssid
    end)
    st.nets = nets
    refreshRoam()
    render()
  end)
end

local function joined(n, ok, why)
  st.busy = nil
  if ok then
    st.connected, st.pendingConn = n.ssid, nil
    sys.hold("wifi-conn", 8000)          -- our own join: the next scans may still show the old access point
    for _, x in ipairs(st.nets) do x.active = x.ssid == n.ssid end
    n.known = true
    st.asking = nil
  else
    st.note = why or ("couldn't join " .. n.ssid)
  end
  render()
  if not sys.TEST then refresh() end
end

-- a new secured network: profile without a secret, secret through a 0600 passwd-file (see lib/wifi_plan.luau)
local function joinWithPassword(n, password)
  if n.km == nil then
    return joined(n, false, n.ssid .. ": enterprise / WEP network - use network settings")
  end
  if not plan.passwordOk(n.km, password) then
    return joined(n, false, if n.km == "wpa-psk" then "WPA passwords are 8-63 characters" else "password needed")
  end
  local path = plan.secretPath(RUNTIME, string.format("%d-%d", noctalia.nowMs(), math.random(1e9)))
  if path == nil then
    return joined(n, false, "can't join: no private runtime dir for the password")
  end
  local started = sys.act(plan.addArgv(n.ssid, n.km, n.hidden), function(r)
    local uuid = plan.parseUuid(r.stdout)
    if r.exitCode ~= 0 or uuid == nil then return joined(n, false) end
    local function failed(reason)
      dropSecret(path)
      sys.act(plan.deleteArgv(uuid))
      joined(n, false, reason)
    end
    if noctalia.fileExists(path) then
      sys.act(plan.deleteArgv(uuid))
      return joined(n, false, "can't join: couldn't stage the password")
    end
    secrets[path] = true
    if not noctalia.writeFile(path, plan.secretLine(password)) then
      return failed("can't join: couldn't stage the password")
    end
    local activating = sys.act(plan.upArgv(uuid, path), function(r2)
      if r2.exitCode ~= 0 then return failed("couldn't join " .. n.ssid .. " - wrong password?") end
      dropSecret(path)
      joined(n, true)
    end)
    if not activating then failed("can't join: couldn't start the Wi-Fi command") end
  end, "Connection '" .. n.ssid .. "' (00000000-0000-4000-8000-000000000000) successfully added.")
  if not started then joined(n, false, "can't join: couldn't start the Wi-Fi command") end
end

local function connect(n, password)
  st.busy = n.ssid
  st.note = nil
  st.pw = ""
  render()
  if n.known then
    -- NetworkManager picks the saved profile for this SSID itself (profile names need not equal the SSID)
    sys.act({ "nmcli", "device", "wifi", "connect", n.ssid }, function(r) joined(n, r.exitCode == 0) end)
  elseif n.secure then
    joinWithPassword(n, password)
  else
    sys.act({ "nmcli", "device", "wifi", "connect", n.ssid }, function(r) joined(n, r.exitCode == 0) end)
  end
end

-- network settings (replaces Noctalia's control-center network tab): saved connections (autoconnect, forget),
-- devices, airplane mode, join a hidden network (secret through the same passwd-file path)
local TYPE_GLYPH = { ["802-11-wireless"] = "wifi", ["802-3-ethernet"] = "network", wireguard = "shield-lock", vpn = "shield-lock" }
local function loadSettings()
  if sys.FAKE() then
    local w = sys.fixture().wifi or {}
    if #st.saved == 0 or st.savedFrom ~= "fixture" then
      st.saved = table.clone(w.saved or {}); st.devices = w.devices or {}; st.savedFrom = "fixture"
    end
    render()
    return
  end
  noctalia.runAsync({ "sh", "-c", "nmcli -t -f NAME,UUID,TYPE,AUTOCONNECT,ACTIVE connection show; printf '\\036';"
    .. " nmcli -t -f DEVICE,TYPE,STATE device status; printf '\\036'; nmcli -t radio all" }, function(r)
    local parts = {}
    for part in string.gmatch((r.stdout or "") .. "\030", "(.-)\030") do table.insert(parts, part) end
    st.saved, st.savedFrom = {}, "real"
    for line in string.gmatch(parts[1] or "", "[^\n]+") do
      local name, uuid, typ, auto, active = string.match(line, "^(.*):([%x%-]+):([^:]*):([^:]*):([^:]*)$")
      if name and typ ~= "loopback" and typ ~= "bridge" then
        table.insert(st.saved, { name = unescape(name), uuid = uuid, type = typ, autoconnect = auto == "yes", active = active == "yes" })
      end
    end
    st.devices = {}
    for line in string.gmatch(parts[2] or "", "[^\n]+") do
      local dev, typ, state = string.match(line, "^([^:]*):([^:]*):(.*)$")
      if dev and (typ == "wifi" or typ == "ethernet") then table.insert(st.devices, { device = dev, type = typ, state = state }) end
    end
    st.airplane = string.find(parts[3] or "", "disabled", 1, true) ~= nil and string.find(parts[3] or "", "enabled", 1, true) == nil
    render()
  end)
end

local function joinHidden()
  local ssid, pw = st.hidden.ssid, st.hidden.pw
  if ssid == "" then st.note = "type the network name"; render(); return end
  local n = { ssid = ssid, km = if pw == "" then "none-open" else "wpa-psk", secure = pw ~= "", known = false }
  st.hidden.pw = ""
  if pw == "" then
    sys.act(plan.addArgv(ssid, "none-open", true), function(r)
      local uuid = plan.parseUuid(r.stdout)
      if uuid then sys.act({ "nmcli", "connection", "up", "uuid", uuid }, function(r2) joined(n, r2.exitCode == 0) end)
      else joined(n, false) end
    end, "Connection '" .. ssid .. "' (00000000-0000-4000-8000-000000000001) successfully added.")
  else
    n.hidden = true
    joinWithPassword(n, pw)
  end
end

local function settingsKids(kids)
  local rows = { H.caption("Saved connections") }
  for _, c in ipairs(st.saved) do
    rows[#rows + 1] = H.listRow("saved " .. c.name, c.active, {
      ui.glyph({ name = TYPE_GLYPH[c.type] or "plug-connected", size = 14, color = if c.active then H.pal.accent else "on_surface_variant" }),
      H.label(c.name, 10.5, if c.active then "on_surface" else "on_surface_variant", if c.active then "bold" else "medium", W - 190),
      ui.spacer({ flexGrow = 1 }),
      H.iconButton(if c.autoconnect then "refresh-dot" else "refresh-off", function()
        c.autoconnect = not c.autoconnect; render()
        sys.act({ "nmcli", "connection", "modify", "uuid", c.uuid, "connection.autoconnect", if c.autoconnect then "yes" else "no" })
      end, c.autoconnect, "autoconnect " .. c.name),
      H.iconButton("trash", function()
        local keep = {}
        for _, x in ipairs(st.saved) do if x.uuid ~= c.uuid then table.insert(keep, x) end end
        st.saved = keep; render()
        sys.act({ "nmcli", "connection", "delete", "uuid", c.uuid })
      end, false, "forget " .. c.name),
    }, function()
      if c.active then return end
      sys.act({ "nmcli", "connection", "up", "uuid", c.uuid }, function(r) if r.exitCode == 0 then loadSettings() end end)
    end, 32)
  end
  kids[#kids + 1] = H.card(rows, { gap = 4 })
  local devs = {}
  for _, d in ipairs(st.devices) do
    devs[#devs + 1] = ui.row({ gap = 6, align = "center" }, {
      ui.glyph({ name = if d.type == "wifi" then "wifi" else "network", size = 12, color = "on_surface_variant" }),
      H.label(d.device, 9.5, "on_surface", "bold"), H.label(d.state, 9.5, "on_surface_variant", "medium"),
    })
  end
  kids[#kids + 1] = ui.row({ gap = 8 }, {
    H.tile(if st.airplane then "plane" else "plane-off", "Airplane", if st.airplane then "all radios off" else "off", st.airplane, function()
      st.airplane = not st.airplane; render()
      sys.act({ "nmcli", "radio", "all", if st.airplane then "off" else "on" })
    end, 140),
    H.card(if #devs > 0 then devs else { H.label("no devices", 9.5, "on_surface_variant", "medium") }, { gap = 3 }),
  })
  kids[#kids + 1] = H.card({
    H.caption("Join a hidden network"),
    ui.input({ key = "hidden-ssid", placeholder = "network name (SSID)", controlSize = "sm", onChange = function(v) st.hidden.ssid = v end }),
    ui.row({ gap = 6, align = "center" }, {
      ui.input({ key = "hidden-pw", placeholder = "password (empty = open)", password = true, controlSize = "sm", flexGrow = 1,
        onChange = function(v) st.hidden.pw = v end, onSubmit = function(v) st.hidden.pw = v; joinHidden() end }),
      H.action("arrow-right", "join hidden", function() joinHidden() end),
    }),
  }, { gap = 6 })
end

local function radioRows(rows, net)
  local aps = table.clone(net.aps or {})
  table.sort(aps, function(a, b)
    if a.active ~= b.active then return a.active end
    if a.signal ~= b.signal then return a.signal > b.signal end
    return a.bssid < b.bssid
  end)
  for _, ap in ipairs(aps) do
    rows[#rows + 1] = ui.row({ key = "ap " .. ap.bssid, align = "center", gap = 6, paddingH = 8 }, {
      H.signal(bars(ap.signal)),
      H.label(plan.band(ap.freq), 9.5, "on_surface", "bold"),
      H.label(ap.bssid, 9, "on_surface_variant", "medium"),
      ui.spacer({ flexGrow = 1 }),
      if ap.active then H.label("Connected", 9, H.pal.accent, "bold") else ui.spacer({ width = 0 }),
    })
  end
  local data = st.roam
  if not matchesRadio(net, data) or noctalia.nowMs() >= (st.roamExpires or 0) then return end
  if data.stronger then
    local hint = { H.label("Stronger AP available", 10, H.pal.accent, "bold"), ui.spacer({ flexGrow = 1 }) }
    if data.can_hop then
      table.insert(hint, H.action("arrow-right", "Hop", function() hop(net, data) end))
    end
    rows[#rows + 1] = ui.row({ key = "stronger-ap", align = "center", gap = 6, paddingH = 8 }, hint)
  end
  if not data.can_hop and type(data.reason) == "string" then
    rows[#rows + 1] = ui.label({ key = "roam-reason", text = data.reason, fontSize = 9,
      color = "on_surface_variant", maxWidth = W - 30, maxLines = 2 })
  end
end

render = function()
  if not open then return end
  if sys.TEST and st.mode == "pick" and #st.nets > 0 then
    local shown = "no"
    for _, n in ipairs(st.nets) do if n.active then shown = "yes" end end
    if shown ~= st.lastShown then noctalia.log("topshelf wifi connected-row " .. shown); st.lastShown = shown end
  end
  if st.mode == "settings" then
    local kids = { H.header("Network", "saved connections and devices", W) }
    settingsKids(kids)
    if st.note then kids[#kids + 1] = H.label(st.note, 10, H.pal.warn, "bold") end
    kids[#kids + 1] = ui.row({ gap = 8, justify = "end" }, {
      H.action("arrow-back-up", "networks", function() st.mode = "pick"; H.opened(); render() end),
    })
    panel.render(H.stage(kids, { gap = 10, width = W }))
    return
  end
  local active = nil
  for _, n in ipairs(st.nets) do if n.active then active = n end end
  local kids = { H.header("Wi-Fi", if not st.enabled then "off" elseif active then active.ssid else "not connected", W) }
  kids[#kids + 1] = ui.row({ gap = 8, align = "center" }, {
    H.tile(if st.enabled then "wifi" else "wifi-off", "Wi-Fi", if st.enabled then "radio on" else "radio off", st.enabled, function()
      st.enabled = not st.enabled
      st.roam = nil
      render()
      sys.act({ "nmcli", "radio", "wifi", if st.enabled then "on" else "off" })
    end, 168),
    H.tile("refresh", "Rescan", "ask the radio", false, function()
      st.note = "scanning..."; render()
      sys.act({ "nmcli", "device", "wifi", "rescan" }, function() st.note = nil; refresh() end)
    end, 168),
  })
  local grow
  if st.enabled then
    local rows = { H.caption(#st.nets .. " networks") }
    for _, n in ipairs(st.nets) do
      local right = {}
      local hasDetails = #(n.aps or {}) > 0
      local function toggleDetails()
        st.expanded = if st.expanded == n.ssid then nil else n.ssid
        st.roam, st.note = nil, nil
        refreshRoam()
        render()
      end
      if n.active then table.insert(right, H.frame({ h = 16, cut = 4, cuts = { tl = true, br = true }, ew = 1, row = true,
        padH = 1, gap = 0, fill = core.alpha(H.pal.accent, 0.2), edge = core.alpha(H.pal.accent, 0.5), lead = H.pal.accent },
        { H.label("CONNECTED", 8, H.pal.accent, "heavy") })) end
      if st.busy == n.ssid then table.insert(right, H.label("joining...", 9, H.pal.warn, "bold")) end
      if n.secure then table.insert(right, ui.glyph({ name = "lock", size = 11, color = "on_surface_variant" })) end
      if hasDetails then
        table.insert(right, H.iconButton(if st.expanded == n.ssid then "chevron-up" else "chevron-down",
          toggleDetails, st.expanded == n.ssid, "Access points for " .. n.ssid))
      end
      rows[#rows + 1] = H.listRow("net " .. n.ssid, n.active, {   -- keyed by SSID (listRow): reorders never remount it
        H.signal(bars(n.signal)),
        H.label(n.ssid, 11, if n.active then "on_surface" else "on_surface_variant",
          if n.active then "bold" else "medium", W - (if hasDetails then 176 else 150)),
        ui.spacer({ flexGrow = 1 }),
        ui.row({ gap = 6, align = "center" }, right),
      }, function()
        if n.active then if hasDetails then toggleDetails() end; return end
        if n.secure and not n.known then st.asking = n.ssid; st.pw = ""; render() else connect(n) end
      end, 30)
      if st.expanded == n.ssid then radioRows(rows, n) end
      if st.asking == n.ssid then
        -- the typed password lives in st.pw, not in a render-local: the panel re-renders every 2 s while open
        rows[#rows + 1] = ui.row({ key = "password-" .. n.ssid, gap = 6, align = "center", paddingH = 6 }, {
          ui.input({ key = "pw-" .. n.ssid, placeholder = "password for " .. n.ssid, password = true, focus = true,
            controlSize = "sm", flexGrow = 1, onChange = function(v) st.pw = v end, onSubmit = function(v) connect(n, v) end }),
          H.action("arrow-right", "join", function() connect(n, st.pw) end),

        })
      end
    end
    kids[#kids + 1] = H.scroll({ key = "networks-" .. openGeneration,
      reveal = st.asking and ("password-" .. st.asking), onScroll = if sys.TEST then "onNetworkScroll" else nil }, {
      H.card(rows, { gap = 3 }),
    })
    grow = #kids
  end
  if st.note then kids[#kids + 1] = H.label(st.note, 10, H.pal.warn, "bold") end
  kids[#kids + 1] = ui.row({ gap = 8, justify = "end" }, {
    H.action("settings", "network settings", function() st.mode = "settings"; H.opened(); loadSettings() end),
  })
  panel.render(H.stage(kids, { gap = 10, width = W, grow = grow }))
end
H.bind(panel, function() render() end)

function onOpen()
  open = true
  openGeneration += 1
  H.opened()
  st.asking, st.note, st.mode = nil, nil, "pick"
  st.expanded, st.roam = nil, nil
  noctalia.setUpdateInterval(5000)
  refresh()
  render()
end

function onNetworkScroll(offset, maxOffset)
  if sys.TEST then noctalia.log(string.format("topshelf wifi scroll %.0f / %.0f", offset, maxOffset)) end
end

function onFrameTick() if open then H.tick() end end

-- The headless test bed presses named controls. It loads a fixture password locally when opening the prompt.
function onIpc(event, payload)
  if not H.TEST then return end
  if event == "press-all" then H.pressAll()
  elseif event == "press" then H.press(payload)
  elseif event == "hover" then H.hoverSim(payload)
  elseif event == "refresh" then refresh()
  elseif event == "ask" then
    -- open the password prompt on the first secured network we don't know (real networks under the "real" probe)
    local pick = nil
    for _, n in ipairs(st.nets) do
      if n.secure and not n.known and n.km == "wpa-psk" then pick = n; break end
    end
    if pick == nil then
      -- every secured network around is known: a synthetic one (actions are dry; the add is checked offline)
      pick = { ssid = "topshelf-test-net", signal = 40, secure = true, km = "wpa-psk", known = false, active = false }
      table.insert(st.nets, pick)
    end
    st.asking, st.pw = pick.ssid, sys.wifiTestPassword or ""
    render()
  end
end

function onClose()
  open = false
  noctalia.setUpdateInterval(3600000)
  st.pw, st.hidden.pw, st.asking = "", "", nil
  st.expanded, st.roam = nil, nil
end

function onExit()
  for path in pairs(secrets) do dropSecret(path) end
end

-- while open: the scan cache every 5 s (no rescan), so bars and new networks stay current; the hold keeps the
-- connected row steady
function update()
  if open and st.mode == "pick" then refresh() end
end

noctalia.setUpdateInterval(3600000)
