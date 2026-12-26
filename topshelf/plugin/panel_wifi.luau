--!nonstrict
-- Top Shelf Wi-Fi picker (replaces the control-center network tab when you click the network widget).
-- Networks from NetworkManager's cached scan (`nmcli ... --rescan no`), strongest first, LED signal bars; click a
-- known or open network to connect, a new secured one asks for the password inline. Rescan on demand only.
-- No plugin network API exists in Noctalia 5.6, so this is nmcli. While open, read the local cache every five seconds and after actions.
local core = require("./lib/core.luau")
local H = require("./lib/house.luau")
local sys = require("./lib/sys.luau")
local plan = require("./lib/wifi_plan.luau")

local W = 356   -- panel width 384 - 2 x Noctalia's panel padding (14, Style::panelPadding)
local st = { enabled = nil, nets = {}, asking = nil, busy = nil, note = nil, pw = "", mode = "pick",
  saved = {}, homeBase = {}, devices = {}, airplane = false, hidden = { ssid = "", pw = "" } }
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
local cacheTimer = plan.cacheTimer()
local render, loadSettings, loadHomeBase
local scanHelper = noctalia.pluginDir() .. "/bin/wifi-seen.py"
local search, lastScan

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
  if not open or st.mode ~= "pick" or (search and not search.since) then return end
  local scan = cacheTimer.begin()
  if sys.FAKE() then
    cacheTimer.finish(scan)
    local w = sys.fixture().wifi or {}
    if search then
      search.step += 1
      if search.step >= 3 then search = nil end
    end
    if search or #st.nets == 0 or st.fixture ~= sys.probe() then
      st.enabled, st.nets, st.fixture = w.enabled ~= false, {}, sys.probe()
      for _, n in ipairs(w.networks or {}) do
        if search and not n.active and #st.nets >= search.step + 1 then break end
        local c = table.clone(n)
        c.km = plan.keyMgmt(n.security or (if n.secure then "WPA2" else ""))
        if c.active then st.connected = c.ssid; c.inuse = true end
        table.insert(st.nets, c)
      end
    end
    if search then st.fixture = nil end
    refreshRoam()
    render()
    return
  end
  local session = search or lastScan
  local started = noctalia.runAsync({ "sh", "-c",
    "export LC_ALL=C; if [ -n \"$2\" ]; then seen=$(python3 -I \"$1\" \"$2\") || exit 1; fi;"
      .. " nmcli -t -f WIFI radio || exit 1; printf '\\036'; nmcli -t -f IN-USE,SSID,SIGNAL,SECURITY,FREQ,BSSID dev wifi list --rescan no;"
      .. " printf '\\036'; nmcli -t -f NAME,UUID,TYPE connection show;"
      .. " printf '\\036'; nmcli -t -f TYPE,STATE device status || exit 1;"
      .. " if [ -n \"$2\" ]; then printf '\\036%s' \"$seen\"; fi",
    "wifi", scanHelper, if session then tostring(session.since) else "" }, function(r)
    -- A previous open or a slow cached scan must never restore an old sign-in action.
    if not cacheTimer.finish(scan) or not open or st.mode ~= "pick" then return end
    local parts = {}
    for part in string.gmatch((r.stdout or "") .. "\030", "(.-)\030") do table.insert(parts, part) end
    local fresh
    if session then
      -- Never let a later cache read resurrect a stale AP after the scan ends.
      local ok, seen = pcall(noctalia.json.decode, parts[5] or "")
      if not ok or type(seen) ~= "table" or type(seen.addresses) ~= "table" then
        lastScan = nil
        search, st.note = nil, "Couldn’t check the scan. Try Rescan again."
        render()
        return
      end
      fresh = seen.addresses
      if search and (seen.done or noctalia.nowMs() >= session.deadline) then
        if seen.done then lastScan = session end
        search = nil
        if not seen.done then st.note = "The scan timed out. Try Rescan again." end
      end
    end
    st.fixture = "real"   -- the machine's networks: a later fixture read must replace them (shots never show them)
    st.enabled, st.reason = plan.radioState(noctalia.string.trim(parts[1] or ""),
      if r.exitCode == 0 then parts[4] else nil)
    st.wired = plan.wired(parts[4])
    local known = {}
    for line in string.gmatch(parts[3] or "", "[^\n]+") do
      local name, uuid, typ = string.match(line, "^(.*):([%x%-]+):([^:]+)$")
      if name and string.find(typ, "wireless", 1, true) then known[unescape(name)] = known[unescape(name)] or uuid end
    end
    -- one row per SSID: a network with several access points (2.4 + 5 GHz, mesh) is listed once per BSSID and only
    -- the BSSID in use carries "*". Keeping the first line per SSID showed the connected network as not connected
    -- whenever another of its BSSIDs sorted first.
    local bySsid, nets = {}, {}
    local observed = nil
    for line in string.gmatch(parts[2] or "", "[^\n]+") do
      local ap = plan.scanRow(line)
      if ap and plan.inScan(ap, fresh) then
        local n = bySsid[ap.ssid]
        local km = plan.keyMgmt(ap.security)
        if n == nil then
          n = { ssid = ap.ssid, signal = 0, secure = km ~= "none-open" and km ~= "owe", km = km, security = ap.security,
            active = false, known = known[ap.ssid] ~= nil, uuid = known[ap.ssid], aps = {}, apIndex = {} }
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
          -- Access points sharing a name can disagree about security.
          n.km, n.secure = km, km ~= "none-open" and km ~= "owe"
          observed = ap.ssid
        elseif not n.inuse and ap.signal > n.signal then
          n.signal = ap.signal
        end
      end
    end
    -- hold the connection across scans: it changes at once after our own join/leave, otherwise only when two
    -- refreshes in a row agree (a scan caught mid-roam or mid-rescan can't flip the row)
    if search and not observed and st.connected and st.enabled then
      -- A scan in progress can briefly omit the active AP.
      for _, n in ipairs(st.nets) do
        if n.active then
          observed = n.ssid
          if not bySsid[n.ssid] then bySsid[n.ssid] = n; table.insert(nets, n) end
          break
        end
      end
    end
    if observed == st.connected then
      st.pendingConn = nil
    elseif st.enabled and st.connected and st.connKnown and sys.held("wifi-conn") then
      st.pendingConn = nil
    elseif not st.connKnown or st.pendingConn == (observed or "") then
      st.connKnown = true                 -- the first scan is the truth; after that, two scans must agree
      st.connected, st.pendingConn = observed, nil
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
  end, 5000)
  if not started and cacheTimer.finish(scan) then
    search = nil
    st.enabled, st.reason = nil, "Unavailable"
    render()
  end
end

-- A switch shows the wanted state at once, then what NetworkManager says as soon as the command is done.
local function setRadio(on)
  search, lastScan = nil, nil
  cacheTimer.cancel()
  st.enabled, st.roam, st.note = on, nil, nil
  render()
  local function done(r)
    if r.exitCode ~= 0 then
      st.enabled = not on
      st.note = if on then "Wi-Fi didn’t turn on. Try again." else "Wi-Fi didn’t turn off. Try again."
      render()
    end
    cacheTimer.cancel()   -- a read that began before the change would show the old state
    refresh()
  end
  if not sys.act({ "nmcli", "radio", "wifi", if on then "on" else "off" }, done, nil, 5000) then done({ exitCode = 1 }) end
end

local function rescan()
  if search or st.busy then return end
  if not st.enabled then st.note = "Turn on Wi-Fi to look for networks."; render(); return end
  local ticket = cacheTimer.begin()  -- invalidate the previous cache read
  local session = { step = 0, deadline = noctalia.nowMs() + 15000 }
  search = session
  st.note, st.asking, st.pw, st.expanded = nil, nil, "", nil
  local old = st.nets
  st.nets = {}
  for _, n in ipairs(old) do if n.active then table.insert(st.nets, n) end end
  render()
  local function requested(r)
    if search ~= session or not cacheTimer.finish(ticket) then return end
    session.since = tonumber(r.stdout)
    if r.exitCode ~= 0 or not session.since then
      search, st.nets, st.note = nil, old, "Couldn’t start a scan. Try Rescan again."
      render()
    end
  end
  if not sys.act({ "sh", "-c", "cut -d' ' -f1 /proc/uptime; exec nmcli device wifi rescan >/dev/null" },
      requested, "1", 5000) then requested({ exitCode = 1 }) end
end

local function joined(n, ok, why)
  if st.attempt ~= n then return end
  st.attempt, st.busy = nil, nil
  plan.joinResult(st, n.ssid, ok, why)
  if ok then
    st.connected, st.pendingConn, st.connKnown = n.ssid, nil, true
    sys.hold("wifi-conn", 8000)          -- our own join: the next scans may still show the old access point
    for _, x in ipairs(st.nets) do
      x.active = x.ssid == n.ssid
      if x.active then x.known = true end
    end
    st.asking, st.pw = nil, ""
  elseif plan.asksAgain(n) and st.connected ~= n.ssid and st.asking ~= n.ssid then
    st.asking, st.pw = n.ssid, ""
  end
  render()
  if st.mode == "settings" then loadSettings()      -- this page lists the device and the saved network
  elseif not sys.TEST then refresh() end
end

-- the secret goes through a 0600 passwd-file, never an argument (see lib/wifi_plan.luau)
local function activate(n, uuid, path, password, refused, failed)
  if noctalia.fileExists(path) then return failed("can't join: couldn't stage the password") end
  secrets[path] = true
  if not noctalia.writeFile(path, plan.secretLine(password)) then
    dropSecret(path)
    return failed("can't join: couldn't stage the password")
  end
  local activating = sys.act(plan.upArgv(uuid, path), function(r)
    dropSecret(path)
    if r.exitCode ~= 0 then return failed(refused) end
    joined(n, true)
  end, nil, plan.JOIN_LIMIT_MS)
  if not activating then
    dropSecret(path)
    failed("can't join: couldn't start the Wi-Fi command")
  end
end

-- a new secured network gets a profile without a secret first; a saved one (n.uuid) keeps its own
local function joinWithPassword(n, password)
  if n.km == nil then
    return joined(n, false, n.ssid .. (if string.find(n.security or "", "WEP", 1, true) then " uses old WEP security."
      else " needs a user name.") .. " Join it once from a terminal with nmtui.")
  end
  if not plan.passwordOk(n.km, password) then
    return joined(n, false, if n.km == "wpa-psk" then "WPA passwords are 8-63 characters" else "password needed")
  end
  local path = plan.secretPath(RUNTIME, string.format("%d-%d", noctalia.nowMs(), math.random(1e9)))
  if path == nil then
    return joined(n, false, "can't join: no private runtime dir for the password")
  end
  if n.uuid then
    return activate(n, n.uuid, path, password, "Couldn’t join " .. n.ssid
      .. " with that password. If it’s right, forget it in network settings and join again.",
      function(reason) joined(n, false, reason) end)
  end
  local started = sys.act(plan.addArgv(n.ssid, n.km, n.hidden), function(r)
    local uuid = plan.parseUuid(r.stdout)
    if r.exitCode ~= 0 or uuid == nil then return joined(n, false) end
    if st.attempt ~= n then sys.act(plan.deleteArgv(uuid)); return end
    activate(n, uuid, path, password, "couldn't join " .. n.ssid .. " - wrong password?", function(reason)
      sys.act(plan.deleteArgv(uuid))
      joined(n, false, reason)
    end)
  end, "Connection '" .. n.ssid .. "' (00000000-0000-4000-8000-000000000000) successfully added.")
  if not started then joined(n, false, "can't join: couldn't start the Wi-Fi command") end
end

local function connect(n, password)
  n = table.clone(n) -- attempt identity must survive duplicate clicks on the same row
  st.attempt, st.busy = n, n.ssid
  st.note = nil
  -- the field keeps what was typed, so a second press of join sends it again; another network closes the field
  if st.asking ~= n.ssid then st.asking, st.pw = nil, "" end
  render()
  if n.secure and (not n.known or (n.uuid and password)) then
    joinWithPassword(n, password)
    return
  end
  local started = sys.act({ "nmcli", "device", "wifi", "connect", n.ssid }, function(r)
    joined(n, r.exitCode == 0, plan.knownFailure(n, r))
  end, nil, plan.JOIN_LIMIT_MS)
  if not started then joined(n, false, "Couldn't start the connection. Try again.") end
end

-- network settings (replaces Noctalia's control-center network tab): saved connections (autoconnect, forget),
-- devices, airplane mode, join a hidden network (secret through the same passwd-file path)
local TYPE_GLYPH = { ["802-11-wireless"] = "wifi", ["802-3-ethernet"] = "network", wireguard = "shield-lock", vpn = "shield-lock" }
loadSettings = function()
  loadHomeBase()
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
    st.airplane = plan.airplane(parts[3])
    render()
  end)
end

local function joinHidden()
  local ssid, pw = st.hidden.ssid, st.hidden.pw
  st.note, st.joinFailure = nil, nil
  if ssid == "" then st.note = "type the network name"; render(); return end
  local n = { ssid = ssid, km = if pw == "" then "none-open" else "wpa-psk", secure = pw ~= "", known = false }
  -- st.hidden keeps what the fields still show: pressing join again must not ask for an open network
  st.attempt, st.busy = n, ssid
  render()
  if pw == "" then
    local function refused() joined(n, false, "Couldn't start the connection. Try again.") end
    local started = sys.act(plan.addArgv(ssid, "none-open", true), function(r)
      local uuid = plan.parseUuid(r.stdout)
      if r.exitCode ~= 0 or not uuid then return joined(n, false) end
      if st.attempt ~= n then sys.act(plan.deleteArgv(uuid)); return end
      if not sys.act({ "nmcli", "connection", "up", "uuid", uuid }, function(r2)
        -- A timeout can still turn into a successful join. Keep the active attempt's profile.
        joined(n, r2.exitCode == 0)
      end, nil, plan.JOIN_LIMIT_MS) then
        sys.act(plan.deleteArgv(uuid))
        refused()
      end
    end, "Connection '" .. ssid .. "' (00000000-0000-4000-8000-000000000001) successfully added.")
    if not started then refused() end
  else
    n.hidden = true
    joinWithPassword(n, pw)
  end
end

-- Home Base: the saved networks where a swipe unlocks. `bro home-base` keeps them and refuses the ones that can be copied.
loadHomeBase = function()
  local function keep(result)
    local ok, data = pcall(noctalia.json.decode, result.stdout or "")
    st.homeBase = {}
    for _, n in ipairs(if ok and type(data) == "table" and type(data.networks) == "table" then data.networks else {}) do
      if not n.why then st.homeBase[n.uuid] = n.rule end
    end
    render()
  end
  if sys.FAKE() then
    if next(st.homeBase) == nil then keep({ stdout = noctalia.json.encode((sys.fixture().wifi or {}).homeBase or {}) }) end
    return
  end
  noctalia.runAsync({ broPath(), "home-base", "read" }, keep, 5000)
end

local function homeBaseSwitch(c)
  local rule = st.homeBase[c.uuid]
  if not rule then return ui.spacer({ width = 0 }) end
  local on = rule ~= "off"
  return H.iconButton("home", function()
    st.note, st.homeSaid = nil, nil
    st.homeBase[c.uuid] = if on then "off" else "connected"
    render()
    if not sys.act({ broPath(), "home-base", "set", st.homeBase[c.uuid], c.uuid }, function(r)
      if r.exitCode == 0 then st.homeSaid = string.match(r.stdout or "", "[^\r\n]+")
      else st.note = string.match(r.stderr or "", "[^\r\n]+") or "Couldn’t save Home Base. Try again." end
      loadHomeBase()
      render()
    end, if on then c.name .. " asks for your password again." else "Home Base: " .. c.name .. ". Swipe to unlock while you’re connected to it.") then st.note = "Couldn’t save Home Base. Try again."; loadHomeBase() end
  end, on, if on then "ask for the password on " .. c.name else "swipe to unlock on " .. c.name)
end

local function setAirplane(on)
  st.airplane, st.note = on, nil
  render()
  local function done(r)
    if r.exitCode ~= 0 then st.note = "Airplane mode didn’t change. Try again." end
    loadSettings()
  end
  if not sys.act({ "nmcli", "radio", "all", if on then "off" else "on" }, done, nil, 5000) then done({ exitCode = 1 }) end
end

local function setAutoconnect(c, on)
  c.autoconnect, st.note = on, nil
  render()
  local function done(r)
    if r.exitCode ~= 0 then st.note = "Couldn’t change " .. c.name .. ". Try again." end
    loadSettings()
  end
  if not sys.act({ "nmcli", "connection", "modify", "uuid", c.uuid, "connection.autoconnect", if on then "yes" else "no" },
    done, nil, 5000) then done({ exitCode = 1 }) end
end

-- The typed password lives in st.pw, not in a render-local: the panel re-renders every 2 s while open.
local function passwordRow(n)
  return ui.row({ key = "password-" .. n.ssid, gap = 6, align = "center", paddingH = 6 }, {
    ui.input({ key = "pw-" .. n.ssid, placeholder = (if n.known then "new password for " else "password for ") .. n.ssid,
      password = true, focus = true, controlSize = "sm", flexGrow = 1,
      onChange = function(v) st.pw = v end, onSubmit = function(v) connect(n, v) end }),
    H.action("arrow-right", if st.mode == "settings" and st.busy == n.ssid then "joining..." else "join",
      function() connect(n, st.pw) end),
  })
end

local function settingsKids(kids)
  -- a saved connection as a network row: its own profile knows the kind of security, so any password may be tried
  local function saved(c) return { ssid = c.name, uuid = c.uuid, known = true, secure = true, km = "sae" } end
  local rows = { H.caption("Saved connections") }
  for _, c in ipairs(st.saved) do
    local home = st.homeBase[c.uuid] ~= nil
    rows[#rows + 1] = H.listRow("saved " .. c.name, c.active, {
      ui.glyph({ name = TYPE_GLYPH[c.type] or "plug-connected", size = 14, color = if c.active then H.pal.accent else "on_surface_variant" }),
      H.label(c.name, 10.5, if c.active then "on_surface" else "on_surface_variant", if c.active then "bold" else "medium", W - (if home then 228 else 190)),
      ui.spacer({ flexGrow = 1 }),
      homeBaseSwitch(c),
      H.iconButton(if c.autoconnect then "refresh-dot" else "refresh-off", function() setAutoconnect(c, not c.autoconnect) end, c.autoconnect, "autoconnect " .. c.name),
      H.iconButton("trash", function()
        local keep = {}
        for _, x in ipairs(st.saved) do if x.uuid ~= c.uuid then table.insert(keep, x) end end
        st.saved = keep; render()
        sys.act({ "nmcli", "connection", "delete", "uuid", c.uuid }, function() loadSettings() end)
      end, false, "forget " .. c.name),
    }, function()
      if c.active then return end
      local trying = "Connecting to " .. c.name .. "…"
      local function done(r)
        if r.exitCode ~= 0 then
          st.note = "Couldn’t connect to " .. c.name .. "."
          if plan.refused(r) then st.note, st.asking, st.pw = plan.knownFailure(saved(c), r), c.name, "" end
        elseif st.note == trying then st.note = nil end
        loadSettings()
      end
      st.note = trying
      render()
      if not sys.act({ "nmcli", "connection", "up", "uuid", c.uuid }, done, nil, plan.JOIN_LIMIT_MS) then done({ exitCode = 1 }) end
    end, 32)
    if st.asking == c.name and c.type == "802-11-wireless" and not c.active then rows[#rows + 1] = passwordRow(saved(c)) end
  end
  if st.homeSaid then
    rows[#rows + 1] = ui.label({ key = "home-said", text = st.homeSaid, fontSize = 10, color = "on_surface_variant", maxWidth = W - 30, maxLines = 2 })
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
    H.tile(if st.airplane then "plane" else "plane-off", "Airplane", if st.airplane then "Wi-Fi off" else "off", st.airplane,
      function() setAirplane(not st.airplane) end, 140),
    H.card(if #devs > 0 then devs else { H.label("no devices", 9.5, "on_surface_variant", "medium") }, { gap = 3 }),
  })
  kids[#kids + 1] = H.card({
    H.caption("Join a hidden network"),
    ui.input({ key = "hidden-ssid", placeholder = "network name (SSID)", controlSize = "sm", onChange = function(v) st.hidden.ssid = v end }),
    ui.row({ gap = 6, align = "center" }, {
      ui.input({ key = "hidden-pw", placeholder = "password (empty = open)", password = true, controlSize = "sm", flexGrow = 1,
        onChange = function(v) st.hidden.pw = v end, onSubmit = function(v) st.hidden.pw = v; joinHidden() end }),
      H.action("arrow-right", if st.busy == st.hidden.ssid then "joining..." else "join hidden", function() joinHidden() end),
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

-- A connected open network may require sign-in. Check once on request.
local function signinRows(rows, net)
  local si = st.signin
  if si and si.ssid ~= net.ssid then si = nil; st.signin = nil end
  local kind = si and si.kind
  local heading = if kind == "online" then "Online. No sign-in page needed."
    elseif kind == "unreachable" then "Couldn't reach the server. Reconnect to Wi-Fi or try another network."
    elseif kind == "unavailable" then "Couldn't start the check. Try again in a moment."
    elseif kind == "opening" then "Opening the sign-in page in your browser."
    elseif kind == "browser" then "Couldn't open the sign-in page. Check your default browser and try again."
    else "Your browser opens if sign-in is needed."
  local label = if si and si.busy then "Checking…"
    elseif kind == "opening" then "Check after signing in"
    elseif kind == "online" or kind == "browser" then "Check again"
    elseif kind then "Try again" else "Check for sign-in"
  local textW = W - 30 - 46
  rows[#rows + 1] = ui.row({ key = "signin " .. net.ssid, gap = 0, paddingH = 8 }, {
    -- A spacer grows by default. Hold the name column steady when the response changes length.
    ui.spacer({ width = 25, flexGrow = 0 }),
    ui.column({ gap = 4 }, {
      ui.label({ text = heading, fontSize = 10, color = "on_surface", maxWidth = textW, maxLines = 3 }),
      ui.row({ gap = 6, align = "center" }, {
        H.action("arrow-right", label, function()
          -- A pending click can outlive the network or panel it came from.
          if not open or st.mode ~= "pick" or not st.enabled or not table.find(st.nets, net)
             or not net.active or not net.inuse or net.km ~= "none-open" then return end
          if st.signin and st.signin.busy then return end
          local request = { ssid = net.ssid, busy = true }
          st.signin = request
          render()
          local ssid = net.ssid
          -- test bed only (sys.TEST): the fixture may name what the fake `bro signin` prints; never read otherwise
          local fake = "This network is already online; no sign-in page needed.\n"
          if sys.TEST then fake = (sys.fixture().wifi or {}).signinStdout or fake end
          local started = sys.act({ broPath(), "signin" }, function(r)
            if st.signin ~= request then return end   -- the panel closed or the connection changed
            local first = string.match(r.stdout or "", "[^\r\n]+")
            -- The command returns success for both online and opening the browser.
            -- Keep redirects and other arbitrary command output out of the panel.
            local k = "unavailable"
            if first and string.find(first, "already online", 1, true) then k = "online"
            elseif first and (string.find(first, "Couldn't reach Arch Linux's server.", 1, true)
                or string.find(first, "isn't reaching the internet", 1, true)) then k = "unreachable"
            elseif first and string.find(first, "Opening its sign-in page", 1, true) then
              k = if r.exitCode == 0 then "opening" else "browser"
            end
            st.signin = { ssid = ssid, kind = k }
            render()
          end, fake, plan.SIGNIN_LIMIT_MS)
          if not started then st.signin = { ssid = net.ssid, kind = "unavailable" }; render() end
        end),
      }),
      ui.label({ text = "Each check asks Arch Linux’s server once.", fontSize = 10, color = "on_surface_variant",
        maxWidth = textW, maxLines = 2 }),
      ui.spacer({ height = 6 }),   -- more room below the block than above it: it hangs off the row above
    }),
  })
end

local function networkSettings()
  search = nil
  cacheTimer.cancel()
  st.mode = "settings"
  st.hidden = { ssid = "", pw = "" }   -- the fields start empty
  st.homeSaid = nil
  H.opened()
  loadSettings()
end

render = function()
  if not open then return end
  plan.reconcileJoin(st)
  -- Keep the dry press targets in sync with the visible rows on a cache refresh.
  if sys.TEST then H.handlers, H.hovers = {}, {} end
  if sys.TEST and st.mode == "pick" and #st.nets > 0 then
    local shown = "no"
    for _, n in ipairs(st.nets) do if n.active then shown = "yes" end end
    if shown ~= st.lastShown then noctalia.log("topshelf wifi connected-row " .. shown); st.lastShown = shown end
  end
  if st.mode == "settings" then
    local kids = { H.header("Network", "saved connections and devices", W) }
    local body = {}
    settingsKids(body)
    -- Saved networks pile up over the years. The key changes once they are read, so the view is measured with them.
    kids[#kids + 1] = H.scroll({ key = "settings-" .. openGeneration .. (if #st.saved > 0 then "-saved" else ""),
      reveal = st.asking and ("password-" .. st.asking) }, body)
    local grow = #kids
    if st.note then
      kids[#kids + 1] = ui.label({ text = st.note, fontSize = 10, fontWeight = "bold", color = H.pal.warn, maxWidth = W, maxLines = 2 })
    end
    kids[#kids + 1] = ui.row({ gap = 8, justify = "end" }, {
      H.action("arrow-back-up", "networks", function() st.mode = "pick"; H.opened(); refresh(); render() end),
    })
    panel.render(H.stage(kids, { gap = 10, width = W, grow = grow }))
    return
  end
  local active = nil
  for _, n in ipairs(st.nets) do if n.active then active = n end end
  local canSignIn = st.enabled and active and active.inuse and active.km == "none-open"
  if not canSignIn or (st.signin and st.signin.ssid ~= active.ssid) then
    st.signin = nil
  end
  if st.enabled == nil then
    local cable = st.wired and st.reason == "No adapter"
    local kids = { if cable then H.header("Ethernet", "", W) else H.header("Wi-Fi", st.reason or "Checking…", W) }
    if st.reason then
      kids[#kids + 1] = H.label(if cable then "Connected by cable." elseif st.reason == "No adapter" then "Connect a Wi-Fi adapter and try again."
        else "Couldn’t read Wi-Fi from NetworkManager.", 11, "on_surface_variant", "medium")
      kids[#kids + 1] = ui.row({ gap = 8, justify = "end" }, {
        if cable then ui.spacer({ width = 0 }) else H.action("refresh", "try again", refresh),
        H.action("settings", "network settings", networkSettings),
      })
    end
    panel.render(H.stage(kids, { gap = 10, width = W }))
    return
  end
  local kids = { H.header("Wi-Fi", if not st.enabled then "off" elseif active then active.ssid
    elseif st.wired then "Ethernet" else "not connected", W) }
  kids[#kids + 1] = ui.row({ gap = 8, align = "center" }, {
    H.tile(if st.enabled then "wifi" else "wifi-off", "Wi-Fi", if st.enabled then "radio on" else "radio off", st.enabled,
      function() setRadio(not st.enabled) end, (W - 8) / 2),
    H.tile("refresh", "Rescan", if search then "Looking…" else "ask the radio", search ~= nil, rescan, (W - 8) / 2),
  })
  local grow
  if st.enabled then
    local rows = { H.caption(if search then "Looking for networks…" elseif #st.nets == 1 then "1 network" else #st.nets .. " networks") }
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
          if n.active then "bold" else "medium", W - 102 - (if hasDetails then 36 else 0) - (if n.active then 76 else 0) - (if st.busy == n.ssid then 52 else 0)),
        ui.spacer({ flexGrow = 1 }),
        ui.row({ gap = 6, align = "center" }, right),
      }, function()
        if n.active then if hasDetails then toggleDetails() end; return end
        if n.secure and not n.known and n.km then st.asking = n.ssid; st.pw = ""; render() else connect(n) end
      end, 30)
      if canSignIn and n == active then signinRows(rows, n) end
      if st.expanded == n.ssid then radioRows(rows, n) end
      if st.asking == n.ssid then
        rows[#rows + 1] = passwordRow(n)
      end
    end
    -- A reused scroll view keeps its previous height. Remeasure when the sign-in block
    -- appears or disappears, while preserving scroll position on ordinary scan updates.
    local networkKey = "networks-" .. openGeneration .. (if canSignIn then "-signin" else "")
    kids[#kids + 1] = H.scroll({ key = networkKey,
      reveal = st.asking and ("password-" .. st.asking), onScroll = if sys.TEST then "onNetworkScroll" else nil }, {
      H.card(rows, { gap = 3 }),
    })
    grow = #kids
  end
  if st.note then
    kids[#kids + 1] = ui.label({ text = st.note, fontSize = 10, fontWeight = "bold", color = H.pal.warn, maxWidth = W, maxLines = 2 })
  end
  kids[#kids + 1] = ui.row({ gap = 8, justify = "end" }, {
    H.action("settings", "network settings", networkSettings),
  })
  panel.render(H.stage(kids, { gap = 10, width = W, grow = grow }))
end
H.bind(panel, function() render() end)

function onOpen()
  open = true
  openGeneration += 1
  H.opened()
  st.asking, st.note, st.joinFailure, st.mode = nil, nil, nil, "pick"
  st.attempt, st.busy = nil, nil
  st.expanded, st.roam, st.signin = nil, nil, nil
  st.nets, st.connected, st.pendingConn, st.connKnown = {}, nil, nil, false
  st.enabled, st.reason = nil, nil
  -- The interval API only throttles callbacks. Ask for ticks while the panel is open.
  panel.setWantsSecondTicks(true)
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
  search, lastScan = nil, nil
  cacheTimer.cancel()
  panel.setWantsSecondTicks(false)
  st.pw, st.hidden.pw, st.asking = "", "", nil
  st.expanded, st.roam, st.signin = nil, nil, nil
end

function onExit()
  for path in pairs(secrets) do dropSecret(path) end
end

-- while open: the scan cache every 5 s (no rescan), so bars and new networks stay current; the hold keeps the
-- connected row steady
function update()
  if not open or st.mode ~= "pick" or st.asking or st.busy then return end
  if cacheTimer.tick(search ~= nil) then refresh() end
end
