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
-- Pure functions in the Luau/Lua common subset: test/actions-test.lua checks them with plain `lua` and validates the
-- `connection add` argv against the real nmcli in --offline mode (no daemon contact).
local M = {}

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
