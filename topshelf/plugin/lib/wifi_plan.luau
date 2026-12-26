--!nonstrict
-- Top Shelf Wi-Fi: how to join a network without the password ever appearing in a process argument.
--
-- Round 3: the picker used `nmcli device wifi connect SSID password SECRET`, which puts the secret in
-- /proc/<pid>/cmdline (readable by every local user and process for the life of nmcli). Noctalia's runAsync has no
-- stdin, so `nmcli --ask` can't be fed. Instead (nmcli(1), `connection up ... passwd-file`):
--   1. `nmcli connection add type wifi con-name SSID ssid SSID wifi-sec.key-mgmt KM` (a profile without a secret),
--   2. the secret goes into a 0600 file in $XDG_RUNTIME_DIR (a 0700 tmpfs dir; noctalia.writeFile creates new files
--      0600), one line `802-11-wireless-security.psk:SECRET`,
--   3. `nmcli connection up uuid UUID passwd-file FILE`; NetworkManager stores the secret in its own root-only profile,
--   4. the file is removed when nmcli exits (success or not); a failed join deletes the half-made profile again.
-- A saved network whose password changed keeps its profile and takes steps 2 to 4: NetworkManager tries the saved
-- password, asks for another when the network refuses it, and stores the one from the file in its place.
-- Pure functions in the Luau/Lua common subset: test/actions-test.lua checks them with plain `lua` and validates the
-- `connection add` argv against the real nmcli in --offline mode (no daemon contact).
local M = {}

-- Noctalia stops a command after 5 s unless told otherwise. Joining a network often needs longer (a slow router, a
-- busy DHCP server); 60 s is the longest it allows. `bro signin` gives its own answer after 5 s without a server.
M.JOIN_LIMIT_MS = 60000
M.SIGNIN_LIMIT_MS = 15000

-- A failed command can race a later NetworkManager connection. Remember
-- which network the warning is about, independently of the displayed text.
function M.reconcileJoin(state)
  local failure = state.joinFailure
  if not failure then return end
  if state.note ~= failure.text then
    state.joinFailure = nil -- a scan, Hop or another action replaced it
  elseif state.connected == failure.ssid then
    state.joinFailure, state.note = nil, nil
  end
end

function M.joinResult(state, ssid, ok, why)
  if ok then
    if state.joinFailure and state.note == state.joinFailure.text then state.note = nil end
    state.joinFailure = nil
  elseif state.connected ~= ssid then
    state.note = why or ("couldn't join " .. ssid)
    state.joinFailure = { ssid = ssid, text = state.note }
  end
  M.reconcileJoin(state)
end

-- nmcli names the secret NetworkManager asked for after the saved one failed.
function M.refused(result)
  return string.find(result.stderr or "", "802-11-wireless-security.psk", 1, true) ~= nil
end

-- A saved network that didn't join: its row asks for the new password, and these words say why.
function M.asksAgain(n)
  return (n.known and n.uuid and n.secure and n.km) and true or false
end

function M.knownFailure(n, result)
  if not M.asksAgain(n) then return nil end
  if M.refused(result) then return n.ssid .. " didn’t take its saved password. Type the new one." end
  return "Couldn’t join " .. n.ssid .. ". If its password changed, type the new one."
end

-- PluginPanel supplies one tick a second. Read immediately on open and after
-- actions, and do not pile up periodic reads if NetworkManager is slow.
-- A later action or a new open supersedes even a still-running request.
function M.cacheTimer()
  local pending, elapsed = nil, 0
  return {
    begin = function()
      pending, elapsed = {}, 0
      return pending
    end,
    finish = function(token)
      if not pending or token ~= pending then return false end
      pending = nil
      return true
    end,
    cancel = function() pending, elapsed = nil, 0 end,
    tick = function(scanning)
      elapsed = math.min(elapsed + 1, 5)
      return (scanning or elapsed == 5) and not pending
    end,
  }
end

-- A radio preference alone cannot tell us if an adapter exists. An empty
-- or failed NetworkManager read is not evidence that a radio is switched off.
function M.radioState(radio, devices)
  local seen, wifi = false, false
  for row in (devices or ""):gmatch("[^\n]+") do
    local kind = row:match("^([^:]+):")
    if not kind then return nil, "Unavailable" end
    seen = true
    if kind == "wifi" then wifi = true end
  end
  if not seen then return nil, "Unavailable" end
  if not wifi then return nil, "No adapter" end
  if radio == "enabled" then return true end
  if radio == "disabled" then return false end
  return nil, "Unavailable"
end

-- A working cable, from the same device list: "ethernet:connected", or "connected (externally)".
function M.wired(devices)
  return string.find("\n" .. (devices or ""), "\nethernet:connected", 1, true) ~= nil
end

-- `nmcli -t radio all` prints WIFI-HW:WIFI:WWAN-HW:WWAN. The hardware fields still say "enabled" (or "missing") while
-- Airplane has both radios switched off, so only the second and fourth say whether it is on.
function M.airplane(radios)
  local wifi, wwan = string.match(radios or "", "^%s*[^:]*:([^:]*):[^:]*:([^:%s]*)")
  return wifi == "disabled" and wwan == "disabled"
end

-- nmcli terse output escapes both colons and backslashes. Keep field
-- boundaries even for SSIDs that contain either of them.
function M.scanRow(line)
  local fields, start, escaped = {}, 1, false
  for i in line:gmatch("()[:\\]") do
    if escaped and i == escaped + 1 then
      escaped = false
    elseif line:sub(i, i) == "\\" then
      escaped = i
    else
      fields[#fields + 1] = line:sub(start, i - 1):gsub("\\([:\\])", "%1")
      start, escaped = i + 1, false
    end
  end
  fields[#fields + 1] = line:sub(start):gsub("\\([:\\])", "%1")
  if #fields ~= 6 or fields[2] == "" then return nil end
  local signal = tonumber(fields[3])
  if not signal then return nil end
  local bssid = fields[6]:lower()
  if not bssid:match("^%x%x:%x%x:%x%x:%x%x:%x%x:%x%x$") then bssid = nil end
  return { active = fields[1] == "*", ssid = fields[2], signal = signal, security = fields[4],
    freq = tonumber(fields[5]:match("^%d+")), bssid = bssid }
end

-- nil denotes an ordinary cache read. During a rescan only keep active or
-- newly observed radios, before combining multiple BSSIDs under one SSID.
function M.inScan(ap, fresh)
  return fresh == nil or ap.active or (ap.bssid ~= nil and fresh[ap.bssid] == true)
end

function M.band(freq)
  if not freq then return "Unknown band" end
  if freq >= 57000 then return "60 GHz" end
  if freq >= 5925 then return "6 GHz" end
  if freq >= 4900 then return "5 GHz" end
  if freq >= 2400 and freq <= 2500 then return "2.4 GHz" end
  return tostring(freq) .. " MHz"
end

-- NetworkManager key management for nmcli's SECURITY column ("WPA2", "WPA1 WPA2", "WPA2 WPA3", "WPA3", "WEP",
-- "WPA2 802.1X", "OWE", "" / "--"); nil = needs more than a password (enterprise, WEP): use the settings app
function M.keyMgmt(security)
  local s = security or ""
  if s == "" or s == "--" then return "none-open" end
  if string.find(s, "802.1X", 1, true) then return nil end
  if string.find(s, "WEP", 1, true) then return nil end
  if string.find(s, "OWE", 1, true) and not string.find(s, "WPA", 1, true) then return "owe" end
  if string.find(s, "WPA3", 1, true) and not string.find(s, "WPA2", 1, true) and not string.find(s, "WPA1", 1, true) then
    return "sae"
  end
  if string.find(s, "WPA", 1, true) then return "wpa-psk" end
  return nil
end

-- WPA passphrases are 8..63 printable ASCII characters, or exactly 64 hex digits; SAE allows any length >= 1
function M.passwordOk(km, pw)
  if pw == nil or pw == "" then return false end
  if string.find(pw, "[\r\n]") then return false end           -- one line in the passwd-file
  if km == "wpa-psk" then
    if #pw == 64 and not string.find(pw, "[^%x]") then return true end
    return #pw >= 8 and #pw <= 63
  end
  return true
end

function M.secretLine(pw)
  return "802-11-wireless-security.psk:" .. pw .. "\n"
end

function M.addArgv(ssid, km, hidden)
  local a = { "nmcli", "connection", "add", "type", "wifi", "con-name", ssid, "ssid", ssid }
  if km ~= "none-open" then table.insert(a, "wifi-sec.key-mgmt"); table.insert(a, km) end
  if hidden then table.insert(a, "802-11-wireless.hidden"); table.insert(a, "yes") end
  return a
end

function M.upArgv(uuid, secretPath)
  return { "nmcli", "connection", "up", "uuid", uuid, "passwd-file", secretPath }
end

function M.deleteArgv(uuid)
  return { "nmcli", "connection", "delete", "uuid", uuid }
end

-- "Connection 'name' (6f1c...-...) successfully added." -> uuid
function M.parseUuid(out)
  return string.match(out or "", "%((%x%x%x%x%x%x%x%x%-%x%x%x%x%-%x%x%x%x%-%x%x%x%x%-%x%x%x%x%x%x%x%x%x%x%x%x)%)")
end

-- the secret file: $XDG_RUNTIME_DIR only (never /tmp or $HOME); nil when there is no runtime dir
function M.secretPath(runtimeDir, salt)
  if runtimeDir == nil or runtimeDir == "" or string.sub(runtimeDir, 1, 1) ~= "/" then return nil end
  return runtimeDir .. "/topshelf-wifi-" .. tostring(salt) .. ".secret"
end

return M
