-- The Wi-Fi panel's switches: a change that fails goes back at once and says so; one that works is read back at once.
local file = assert(io.open("topshelf/plugin/panel_wifi.luau"))
local source = file:read("*a")
file:close()
local sent, seen = {}, {}
local st = {}
local env = setmetatable({ st = st, render = function() seen.renders = (seen.renders or 0) + 1 end,
  refresh = function() seen.refreshed = (seen.refreshed or 0) + 1 end,
  loadSettings = function() seen.loaded = (seen.loaded or 0) + 1 end,
  cacheTimer = { cancel = function() seen.canceled = (seen.canceled or 0) + 1 end },
  sys = { act = function(argv, done) sent[#sent + 1] = { table.concat(argv, " "), done }; return not seen.refuse end } },
  { __index = _G })
local function part(name)
  local body = assert(source:match("\n(local function " .. name .. "%(.-\nend\n)"), name)
  -- Luau's inline conditions, for the plain Lua that runs this file
  body = body:gsub("if on then (\"[^\"]*\") else (\"[^\"]*\")", "(on and %1 or %2)")
  return assert(load(body .. "\nreturn " .. name, name, "t", env))()
end
local radio, airplane, auto = part("setRadio"), part("setAirplane"), part("setAutoconnect")

st.enabled = true
radio(false)
assert(sent[1][1] == "nmcli radio wifi off" and st.enabled == false)
sent[1][2]({ exitCode = 0 })
assert(st.enabled == false and seen.refreshed == 1 and seen.canceled == 2 and not st.note)
radio(true)
sent[2][2]({ exitCode = 1 })
assert(st.enabled == false and st.note:find("didn’t turn on") and seen.refreshed == 2, "a refused change stayed on screen")

airplane(true)
assert(sent[3][1] == "nmcli radio all off" and st.airplane and not st.note)
sent[3][2]({ exitCode = 1 })
assert(seen.loaded == 1 and st.note:find("Airplane mode"))

local home = { name = "Home", uuid = "u", autoconnect = true }
seen.refuse = true
auto(home, false)
assert(sent[4][1]:find("connection.autoconnect no", 1, true))
assert(seen.loaded == 2 and st.note:find("Home"), "autoconnect was never read back")
print("Wi-Fi switches show what happened.")
