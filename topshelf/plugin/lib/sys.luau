--!nonstrict
-- System commands for the Top Shelf panels (no plugin API exists for audio, Wi-Fi or Bluetooth in Noctalia 5.6).
-- Every state-changing command goes through M.act; in the test bed (TOPSHELF_TESTBED=1) it is only logged and the
-- panels read a fixture instead of the machine, so a test can never change real volume, Wi-Fi or brightness.
local M = {}
M.TEST = noctalia.getenv("TOPSHELF_TESTBED") == "1"
if M.TEST then
  local raw = noctalia.readFile("assets/fixtures/wifi-test-password.json")
  if raw then M.wifiTestPassword = noctalia.json.decode(raw) end
end

-- the layout test drops a probe file into the bed's HOME: its content names the fixture ("long" = the longest names
-- we must survive) and turns on the content-bounds marks (lib/house.luau, tools/clip-check.py)
function M.probe()
  if not M.TEST then return nil end
  local raw = noctalia.readFile((noctalia.getenv("HOME") or "") .. "/.topshelf-probe")
  return raw and noctalia.string.trim(raw) or nil
end

-- FAKE: the bed reads fixtures instead of the machine. Probe "real" = the bed runs the panels' READ-ONLY queries
-- against the real pactl/nmcli (actions stay dry: M.act only logs), so test/actions-check.sh can validate every
-- logged action against the real devices and networks
function M.FAKE()
  return M.TEST and M.probe() ~= "real"
end

-- probe "bluetooth-live": the bed's system bus is a private mock BlueZ (test/fake-bluez.py), so the Bluetooth panel
-- reads and acts through the shell's real IPC verbs; nothing on this machine is touched
function M.LIVE_BUS() return M.TEST and M.probe() == "bluetooth-live" end

local fixture, fixtureName = nil, nil
function M.fixture()
  local p = M.probe()
  local name = if p and p ~= "" and p ~= "on" then "testbed-" .. p else "testbed"
  if fixture == nil or name ~= fixtureName then
    local raw = noctalia.readFile("assets/fixtures/" .. name .. ".json")
    fixture, fixtureName = (raw and noctalia.json.decode(raw)) or {}, name
  end
  return fixture
end

-- fakeStdout: what the command would print, for test-bed callbacks that parse it
function M.act(argv, cb, fakeStdout, timeoutMs)
  if M.TEST then
    local encoded = noctalia.json.encode(argv)   -- JSON: names with spaces stay whole
    if M.wifiTestPassword and M.wifiTestPassword ~= "" and string.find(encoded, M.wifiTestPassword, 1, true) then
      noctalia.log("topshelf credential leak: blocked test password in argv")
      return false
    end
    noctalia.log("topshelf panel would run: " .. encoded)
    if cb then cb({ exitCode = 0, stdout = fakeStdout or "", stderr = "" }) end
    return true
  end
  -- without a callback Noctalia starts the command on its own: a window opened from the bar has no 5 s limit
  if cb == nil then return noctalia.runAsync(argv) end
  return noctalia.runAsync(argv, cb, timeoutMs)
end

-- read-only query; `fake` (a function returning the stdout) stands in for it in the test bed
function M.query(argv, fake, cb)
  if M.FAKE() then
    cb({ exitCode = 0, stdout = fake and fake() or "", stderr = "" })
    return
  end
  noctalia.runAsync(argv, cb)
end

-- holds: after the user changes something, a poll may still report the old state for a moment (the change is in
-- flight). A held key tells the panel to keep its optimistic value instead of flickering back.
local holds = {}
function M.hold(key, ms) holds[key] = noctalia.nowMs() + (ms or 2500) end
function M.held(key) return (holds[key] or 0) > noctalia.nowMs() end

-- noctalia msg <...> as a state-changing action
function M.msg(...)
  return M.act({ "noctalia", "msg", ... })
end

return M
