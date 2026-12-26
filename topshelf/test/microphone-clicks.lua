-- The microphone panel: a second click while the first is being saved must still count.
local file = assert(io.open("topshelf/plugin/panel_microphone.luau"))
local source = file:read("*a")
file:close()
local body = assert(source:match("\n(local function change%(.-\nend\n)"))
body = body:gsub("note = if (.-) then (.-) else ([^\n]+)", "note = (%1) and %2 or %3")
local sent, reads = {}, 0
local env = setmetatable({ render = function() end, refresh = function() reads = reads + 1 end,
  noctalia = { json = { decode = function() return {} end }, string = { trim = function(s) return s end } },
  sys = { act = function(argv, done) sent[#sent + 1] = { argv[1], done }; return true end } }, { __index = _G })
local change = assert(load(body .. "\nreturn change", "change", "t", env))()
change({ "40" })
change({ "50" })
change({ "60" })
assert(#sent == 1, "one change at a time")
sent[1][2]({ exitCode = 0 })
assert(sent[2] and sent[2][1] == "60", "the newest click was lost")
sent[2][2]({ exitCode = 1, stderr = "no" })
assert(#sent == 2 and reads == 1 and env.note == "no" and not env.busy)
