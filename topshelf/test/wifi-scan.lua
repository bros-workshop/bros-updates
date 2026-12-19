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
