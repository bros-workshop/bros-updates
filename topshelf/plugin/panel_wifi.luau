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
  if path and noctalia.fileExists(path) then noctalia.removeFile(path) end
  secrets[path] = nil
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
    render()
    return
  end
  noctalia.runAsync({ "sh", "-c",
    "nmcli -t -f WIFI radio; printf '\\036'; nmcli -t -f IN-USE,SSID,SIGNAL,SECURITY dev wifi list --rescan no;"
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
      local inuse, rest = string.match(line, "^(.):(.*)$")
      if rest then
        local ssid, sig, sec = string.match(rest, "^(.*):(%d+):(.*)$")
        ssid = unescape(ssid)
        if ssid and ssid ~= "" then
          local n = bySsid[ssid]
          local km = plan.keyMgmt(sec)
          if n == nil then
            n = { ssid = ssid, signal = 0, secure = km ~= "none-open" and km ~= "owe", km = km, active = false, known = known[ssid] == true }
            bySsid[ssid] = n
            table.insert(nets, n)
          end
          local sg = tonumber(sig) or 0
          if inuse == "*" then
            n.inuse, n.signal = true, sg          -- the access point we are on decides the bars
            observed = ssid
          elseif not n.inuse and sg > n.signal then
            n.signal = sg
          end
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
  if path == nil or noctalia.fileExists(path) then
    return joined(n, false, "can't join: no private runtime dir for the password")
  end
  if not noctalia.writeFile(path, plan.secretLine(password)) then
    return joined(n, false, "can't join: couldn't stage the password")
  end
  secrets[path] = true
  sys.act(plan.addArgv(n.ssid, n.km, n.hidden), function(r)
    local uuid = plan.parseUuid(r.stdout)
    if r.exitCode ~= 0 or uuid == nil then
      dropSecret(path)
      return joined(n, false)
    end
    sys.act(plan.upArgv(uuid, path), function(r2)
      dropSecret(path)
      if r2.exitCode == 0 then return joined(n, true) end
      sys.act(plan.deleteArgv(uuid))      -- wrong password: don't leave a broken profile behind
      joined(n, false, "couldn't join " .. n.ssid .. " - wrong password?")
    end)
  end, "Connection '" .. n.ssid .. "' (00000000-0000-4000-8000-000000000000) successfully added.")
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
      st.enabled = not st.enabled; render()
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
      local lvl = math.clamp(math.floor(n.signal / 22) + 1, 0, 4)
      if n.signal < 10 then lvl = 0 end
      local right = {}
      if n.active then table.insert(right, H.frame({ h = 16, cut = 4, cuts = { tl = true, br = true }, ew = 1, row = true,
        padH = 1, gap = 0, fill = core.alpha(H.pal.accent, 0.2), edge = core.alpha(H.pal.accent, 0.5), lead = H.pal.accent },
        { H.label("CONNECTED", 8, H.pal.accent, "heavy") })) end
      if st.busy == n.ssid then table.insert(right, H.label("joining...", 9, H.pal.warn, "bold")) end
      if n.secure then table.insert(right, ui.glyph({ name = "lock", size = 11, color = "on_surface_variant" })) end
      rows[#rows + 1] = H.listRow("net " .. n.ssid, n.active, {   -- keyed by SSID (listRow): reorders never remount it
        H.signal(lvl),
        H.label(n.ssid, 11, if n.active then "on_surface" else "on_surface_variant", if n.active then "bold" else "medium", W - 150),
        ui.spacer({ flexGrow = 1 }),
        ui.row({ gap = 6, align = "center" }, right),
      }, function()
        if n.active then return end
        if n.secure and not n.known then st.asking = n.ssid; st.pw = ""; render() else connect(n) end
      end, 30)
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
  noctalia.setUpdateInterval(5000)
  refresh()
  render()
end

function onNetworkScroll(offset, maxOffset)
  if sys.TEST then noctalia.log(string.format("topshelf wifi scroll %.0f / %.0f", offset, maxOffset)) end
end

function onFrameTick() if open then H.tick() end end

-- test bed: press a control by its label, or type the password (`type TEXT`): the headless bed has no pointer or
-- keyboard. Only in the bed (H.TEST).
function onIpc(event, payload)
  if not H.TEST then return end
  if event == "press-all" then H.pressAll()
  elseif event == "press" then H.press(payload)
  elseif event == "hover" then H.hoverSim(payload)
  elseif event == "refresh" then refresh()
  elseif event == "type" then st.pw = payload or ""; noctalia.log("topshelf typed " .. #st.pw .. " chars")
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
    st.asking, st.pw = pick.ssid, ""
    render()
  end
end

function onClose()
  open = false
  noctalia.setUpdateInterval(3600000)
  st.pw, st.asking = "", nil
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
