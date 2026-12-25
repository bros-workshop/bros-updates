-- Offline NetworkManager scan grammar.
local plan = dofile("topshelf/plugin/lib/wifi_plan.luau")
do
  local s = { connected = "Home" }
  plan.joinResult(s, "Guest", false)
  assert(s.note == "couldn't join Guest")
  plan.reconcileJoin(s)
  assert(s.note == "couldn't join Guest", "remaining on Home must not hide Guest's failure")
  s.connected = "Guest"
  plan.reconcileJoin(s)
  assert(not s.note and not s.joinFailure, "the late connection clears its warning")
  plan.joinResult(s, "Guest", false)
  assert(not s.note, "a late failure must not contradict an already connected row")
  s.connected = nil
  plan.reconcileJoin(s)
  assert(not s.note, "an old error must not come back on disconnect")
  plan.joinResult(s, "Guest", false, "password needed")
  assert(s.note == "password needed")
  plan.joinResult(s, "Guest", true)
  assert(not s.note and not s.joinFailure, "successful retry clears its detailed failure")
  plan.joinResult(s, "Home", false)
  s.note, s.connected = "Scan timed out", "Home"
  plan.reconcileJoin(s)
  plan.joinResult(s, "Home", true)
  assert(s.note == "Scan timed out" and not s.joinFailure, "unrelated warnings survive")
end
local available = "ethernet:connected\nwifi:disconnected\n"
assert(plan.radioState("enabled", available) == true)
assert(plan.radioState("disabled", "wifi:unavailable") == false)
local on, why = plan.radioState("enabled", "ethernet:connected")
assert(on == nil and why == "No adapter")
assert(plan.wired(available) and plan.wired("lo:connected\nethernet:connected (externally)\n"))
assert(not plan.wired("ethernet:unavailable\nwifi:connected\n") and not plan.wired("ethernet:connecting (getting IP)") and not plan.wired(nil))
for _, row in ipairs({{"", available}, {"disabled", ""}, {"unknown", available}, {"enabled", "bad"}}) do
  on, why = plan.radioState(row[1], row[2])
  assert(on == nil and why == "Unavailable")
end
local clock = plan.cacheTimer()
local initial = clock.begin()
assert(clock.finish(initial))
for _ = 1, 4 do assert(not clock.tick()) end
assert(clock.tick())
local slow = clock.begin()
for _ = 1, 10 do assert(not clock.tick()) end
assert(clock.finish(slow) and clock.tick())
local previous = clock.begin()
local reopened = clock.begin()
assert(not clock.finish(previous))
for _ = 1, 6 do assert(not clock.tick()) end
assert(clock.finish(reopened))
assert(not clock.finish(previous) and not clock.finish(reopened))
local afterAction = clock.begin()
assert(clock.finish(afterAction))
for _ = 1, 4 do assert(not clock.tick()) end
assert(clock.tick())

local active = assert(plan.scanRow([=[*:Mesh\: Guest\\North:42:WPA2:2412 MHz:02\:00\:00\:00\:00\:01]=]))
assert(active.active and active.ssid == "Mesh: Guest\\North")
assert(active.signal == 42 and active.bssid == "02:00:00:00:00:01" and plan.band(active.freq) == "2.4 GHz")
local other = assert(plan.scanRow([=[ :Mesh\: Guest\\North:76:WPA2:5180 MHz:02\:00\:00\:00\:00\:0A]=]))
assert(not other.active and other.ssid == active.ssid)
assert(other.signal == 76 and other.bssid == "02:00:00:00:00:0a" and plan.band(other.freq) == "5 GHz")
assert(plan.band(6115) == "6 GHz")
assert(plan.scanRow("::76:WPA2:5180 MHz:--") == nil)
assert(plan.scanRow("scan not available") == nil)
assert(plan.scanRow(":Network:23::2462 MHz:--").bssid == nil)
print("Wi-Fi scan parsing and AP bands passed.")

local stale = clock.begin()
local request = clock.begin()
assert(not clock.finish(stale) and not clock.tick(true))
assert(clock.finish(request) and clock.tick(true))
local sample = clock.begin()
clock.cancel()
assert(not clock.finish(sample))
assert(plan.inScan(active, {}) and plan.inScan(other, nil))
assert(not plan.inScan(other, {}) and plan.inScan(other, {[other.bssid] = true}))
assert(not plan.inScan({active = false}, {}))
print("Rescan suppresses cached results, keeps the linked radio and accepts fresh APs.")

-- A slow router needs longer than Noctalia's 5 s default, so every command that joins a network names its own limit.
do
  local file = assert(io.open("topshelf/plugin/panel_wifi.luau"))
  local panel = file:read("*a")
  file:close()
  local joins = 0
  for call in (panel .. "sys.act("):gsub("sys%.act%(", "\0"):gmatch("%z([^%z]*)") do
    if call:find("^plan%.upArgv") or call:find('^{ "nmcli", "connection", "up"')
        or call:find('^{ "nmcli", "device", "wifi", "connect"') then
      joins = joins + 1
      assert(call:find("plan.JOIN_LIMIT_MS", 1, true), "this join is cut off after 5 s: " .. call:sub(1, 60))
    end
  end
  assert(joins == 4 and plan.JOIN_LIMIT_MS == 60000)
  assert(panel:find("fake, plan.SIGNIN_LIMIT_MS)", 1, true) and plan.SIGNIN_LIMIT_MS > 6000)
end
print("Joining a network is not cut off early.")

-- A closed and reopened panel must still know that Airplane is on.
assert(plan.airplane("enabled:disabled:missing:disabled\n"))
assert(plan.airplane("enabled:disabled:enabled:disabled"))
assert(not plan.airplane("enabled:enabled:missing:enabled\n"))
assert(not plan.airplane("enabled:disabled:missing:enabled\n"), "only the Wi-Fi switch is off")
assert(not plan.airplane("") and not plan.airplane(nil))
print("Airplane is read from the radio switches.")

-- A dozen saved networks fill a laptop screen, so the list scrolls and the way back stays below it.
do
  local file = assert(io.open("topshelf/plugin/panel_wifi.luau"))
  local settings = file:read("*a"):match('if st%.mode == "settings" then\n(.-)return')
  file:close()
  assert(settings:find("H.scroll(", 1, true) and settings:find("grow = grow", 1, true))
end
print("Network settings scrolls.")

-- The hidden-network fields and what is sent stay the same thing: a second press must not turn into an open join.
do
  local file = assert(io.open("topshelf/plugin/panel_wifi.luau"))
  local panel = file:read("*a")
  file:close()
  local join = panel:match("local function joinHidden%(%)(.-)\nend\n")
  assert(join and not join:find("st%.hidden%.pw%s*="), "the password is still in the field after a failed try")
  assert(panel:match('st%.mode = "settings"\n%s+st%.hidden = { ssid = "", pw = "" }'), "new fields start empty")
end
print("A second try at a hidden network sends the password again.")

-- Network settings lists devices and saved networks, so it reads them again after anything on the page changes them.
do
  local file = assert(io.open("topshelf/plugin/panel_wifi.luau"))
  local panel = file:read("*a")
  file:close()
  local again = "function() loadSettings() end)"
  assert(panel:match("local function joined%(.-\nend\n"):find('st.mode == "settings" then loadSettings()', 1, true))
  assert(panel:find('if st.airplane then "off" else "on" }, ' .. again, 1, true))
  assert(panel:find('"delete", "uuid", c.uuid }, ' .. again, 1, true))
end
print("Network settings shows what just changed.")

-- A password alone never joins a network that needs a user name, so its row must not ask for one.
do
  local file = assert(io.open("topshelf/plugin/panel_wifi.luau"))
  local panel = file:read("*a")
  file:close()
  assert(plan.keyMgmt("WPA2 802.1X") == nil)
  assert(panel:find("if n.secure and not n.known and n.km then st.asking = n.ssid", 1, true))
end
print("A network that needs a user name says so.")
